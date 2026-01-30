"""
Document Intelligence Agent
Extracts structured data from invoice PDFs using LLM-assisted parsing.
Handles clean PDFs, scanned images, and rotated documents.
"""

import os
import sys
import json
import time
from typing import Tuple
from datetime import datetime
from pathlib import Path

# Ensure src is in path
src_dir = Path(__file__).parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

import google.generativeai as genai

from models.schemas import ExtractedInvoice, LineItem, ReconciliationState
from utils.pdf_extractor import extract_text_from_pdf, get_document_info


EXTRACTION_SYSTEM_PROMPT = """You are a Document Intelligence Agent specialized in extracting structured data from invoice documents.

Your task is to extract ALL information from the invoice text and return it as a valid JSON object.

REQUIRED FIELDS (extract all that are present):
- invoice_number: The invoice identifier/number
- invoice_date: Date in YYYY-MM-DD format
- supplier_name: The vendor/supplier company name
- supplier_address: Full supplier address (if present)
- supplier_vat: VAT/Tax registration number (if present)
- po_reference: Purchase Order reference number (CRITICAL - look for "PO", "P.O.", "Purchase Order", "Order Ref")
- payment_terms: Payment terms (e.g., "Net 30 Days")
- currency: Currency code (default to GBP if in £, USD if in $, EUR if in €)
- line_items: Array of items, each with:
  - item_code: Product/SKU code (if present)
  - description: Product description
  - quantity: Numeric quantity
  - unit: Unit of measure (kg, L, units, etc.)
  - unit_price: Price per unit (numeric, no currency symbol)
  - line_total: Total for this line (numeric)
- subtotal: Sum before tax
- vat_rate: VAT rate as decimal (e.g., 0.20 for 20%)
- vat_amount: Total VAT amount
- total: Final total amount due

IMPORTANT:
1. Extract numbers as pure numerics (no currency symbols, no commas)
2. If a field is unclear or missing, use null
3. Be precise with quantities and prices - these are CRITICAL for reconciliation
4. Always look for PO reference - it may be labeled differently
5. Return ONLY valid JSON, no other text

Handle OCR artifacts gracefully - if text is garbled, make your best interpretation."""


def create_document_intelligence_agent():
    """Create a Document Intelligence Agent instance using google.generativeai."""
    
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("GOOGLE_API_KEY environment variable not set")
    
    genai.configure(api_key=api_key)
    
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    
    model = genai.GenerativeModel(
        model_name=model_name,
        generation_config={
            "temperature": 0.1,
            "max_output_tokens": 4096,
        }
    )
    
    return model


def run_document_intelligence_agent(state: ReconciliationState) -> ReconciliationState:
    """
    Execute the Document Intelligence Agent.
    
    Args:
        state: Current reconciliation state with invoice path
        
    Returns:
        Updated state with extracted data
    """
    start_time = time.time()
    
    try:
        # Extract text from PDF
        invoice_path = state.invoice_path
        text, text_confidence, quality = extract_text_from_pdf(invoice_path)
        doc_info = get_document_info(invoice_path)
        
        # Try LLM extraction first
        extracted_data = None
        llm_success = False
        
        try:
            model = create_document_intelligence_agent()
            
            prompt = f"""{EXTRACTION_SYSTEM_PROMPT}

Extract structured invoice data from the following text:

---
{text}
---

Return ONLY a valid JSON object with the extracted data. No markdown, no explanation."""

            # Call with retry logic for rate limits
            response = None
            max_retries = 3  # Reduced retries, faster fallback
            for attempt in range(max_retries):
                try:
                    response = model.generate_content(prompt)
                    break
                except Exception as e:
                    error_str = str(e).upper()
                    if "429" in str(e) or "QUOTA" in error_str or "RATE" in error_str or "RESOURCE_EXHAUSTED" in error_str:
                        wait_time = (attempt + 1) * 20
                        print(f"  Rate limited, waiting {wait_time}s (attempt {attempt + 1}/{max_retries})...")
                        time.sleep(wait_time)
                    else:
                        raise e
            
            if response:
                extracted_data = _parse_extraction_response(response.text)
                llm_success = True
                
        except Exception as llm_error:
            print(f"  LLM extraction failed: {llm_error}")
            print(f"  Falling back to regex extraction...")
        
        # Fallback to regex extraction if LLM failed
        if not llm_success or extracted_data is None:
            extracted_data = _regex_fallback_extraction(text)
            text_confidence *= 0.8  # Reduce confidence for fallback extraction
        
        # Calculate confidence based on extraction quality
        extraction_confidence = _calculate_extraction_confidence(extracted_data, text_confidence)
        
        # Update state
        state.extracted_data = extracted_data
        state.extraction_confidence = extraction_confidence
        state.document_quality = quality
        
        # Record trace
        duration_ms = int((time.time() - start_time) * 1000)
        state.agent_traces["document_intelligence_agent"] = {
            "duration_ms": duration_ms,
            "confidence": extraction_confidence,
            "status": "success" if llm_success else "fallback",
            "document_info": doc_info,
            "method": "llm" if llm_success else "regex_fallback"
        }
        
    except Exception as e:
        state.errors.append(f"Document Intelligence Agent error: {str(e)}")
        state.agent_traces["document_intelligence_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "confidence": 0.0,
            "status": "failed",
            "error": str(e)
        }
    
    return state


def _regex_fallback_extraction(text: str) -> ExtractedInvoice:
    """
    Fallback extraction using regex patterns when LLM is unavailable.
    This provides basic extraction capability even without API access.
    """
    import re
    
    # Extract invoice number - look for specific formats
    invoice_number = "UNKNOWN"
    inv_patterns = [
        r'(INV-\d{4}-\d+)',  # INV-2024-1001 format
        r'Invoice\s*No[:\s]+([A-Z]{2,4}-\d{3,})',  # GPS-8842 format
        r'Invoice\s*Number[:\s]+([A-Z0-9\-]+)',
        r'([A-Z]{2,4}-\d{4,})',  # Generic XXX-#### format
    ]
    for pattern in inv_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            candidate = match.group(1).strip()
            # Skip generic words
            if candidate.upper() not in ['INVOICE', 'DATE', 'TOTAL', 'VAT']:
                invoice_number = candidate
                break
    
    # Extract PO reference - look for PO-2024 format
    po_reference = None
    po_patterns = [
        r'(PO-\d{4}-\d+)',  # PO-2024-001 format
        r'PO\s*(?:Number|Reference)?[:\s]+(PO-?\d{4}-?\d+)',
        r'P\.?O\.?\s*Number[:\s]+([A-Z0-9\-]+)',
    ]
    for pattern in po_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            candidate = match.group(1).strip()
            # Validate: must be meaningful PO reference, not "N/A", "to", etc.
            if len(candidate) >= 8 and candidate.upper() not in ['N/A', 'NA', 'NONE']:
                po_reference = candidate
                break
    
    # Extract date (multiple formats)
    invoice_date = datetime.now().strftime("%Y-%m-%d")
    # Try "15 January 2024" format
    date_match = re.search(r'(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})', text, re.IGNORECASE)
    if date_match:
        try:
            months = {'january': 1, 'february': 2, 'march': 3, 'april': 4, 
                     'may': 5, 'june': 6, 'july': 7, 'august': 8,
                     'september': 9, 'october': 10, 'november': 11, 'december': 12}
            day, month_name, year = date_match.groups()
            month = months.get(month_name.lower(), 1)
            invoice_date = f"{year}-{month:02d}-{int(day):02d}"
        except:
            pass
    else:
        # Try "25/01/2024" format
        date_match = re.search(r'(\d{2})/(\d{2})/(\d{4})', text)
        if date_match:
            d, m, y = date_match.groups()
            invoice_date = f"{y}-{m}-{d}"
    
    # Extract supplier name (first line that looks like a company)
    supplier_name = "Unknown Supplier"
    lines = text.strip().split('\n')
    for line in lines[:5]:
        line = line.strip()
        if line and len(line) > 5 and any(word in line.lower() for word in ['ltd', 'inc', 'limited', 'supplies', 'pharma', 'corp', 'co.']):
            supplier_name = line
            break
    
    # Extract line items with improved pattern
    line_items = []
    
    # Multiple patterns for different invoice formats
    item_patterns = [
        # Pattern 1: GPS-A101  Description  100 kg  £88.00  £8,800.00
        r'([A-Z]{2,4}-[A-Z]?\d{2,4})\s+(.+?)\s+(\d+)\s*(?:kg|L|units?)?\s+£([\d,.]+)\s+£([\d,.]+)',
        # Pattern 2: API-001  Description  50 kg  £125.00  £6,250.00
        r'([A-Z]{2,4}-\d{3})\s+(.+?)\s+(\d+)\s*(?:kg|L|units?)?\s+£?([\d,.]+)\s+£?([\d,.]+)',
    ]
    
    for pattern in item_patterns:
        for match in re.finditer(pattern, text):
            try:
                item_code = match.group(1).strip()
                description = match.group(2).strip()
                quantity = float(match.group(3))
                unit_price = float(match.group(4).replace(',', ''))
                line_total = float(match.group(5).replace(',', ''))
                
                # Validate: skip header rows or invalid data
                if quantity > 0 and unit_price > 0 and len(description) > 3:
                    # Avoid duplicates
                    existing_codes = [li.item_code for li in line_items]
                    if item_code not in existing_codes:
                        line_items.append(LineItem(
                            item_code=item_code,
                            description=description,
                            quantity=quantity,
                            unit="units",
                            unit_price=unit_price,
                            line_total=line_total
                        ))
            except:
                continue
    
    # Pattern 3: Invoice 5 format - Each field on SEPARATE lines
    # Line 22: "Mannitol Granular USP" (description)
    # Line 23: "EC-M-440" (code)
    # Line 24: "120 kg" (quantity)
    # Line 25: "£14.50" (unit price)
    # Line 26: "£1,740.00" (line total)
    if not line_items:
        lines = text.split('\n')
        i = 0
        while i < len(lines) - 4:
            line = lines[i].strip()
            
            # Look for product descriptions (pharma-related terms)
            if any(word in line.lower() for word in ['mannitol', 'talc', 'silicon', 'hypromellose', 'colloidal', 'povidone', 'cellulose', 'stearate', 'dioxide', 'ibuprofen', 'paracetamol', 'granular', 'pharma grade']):
                desc = line
                
                # Check if next lines form the pattern: Code, Qty, Price, Total
                code_line = lines[i+1].strip() if i+1 < len(lines) else ""
                qty_line = lines[i+2].strip() if i+2 < len(lines) else ""
                price_line = lines[i+3].strip() if i+3 < len(lines) else ""
                total_line = lines[i+4].strip() if i+4 < len(lines) else ""
                
                # Validate code format (EC-X-###)
                code_match = re.match(r'^(EC-[A-Z]-\d{3})$', code_line)
                qty_match = re.match(r'^(\d+)\s*kg$', qty_line)
                price_match = re.match(r'^£([\d,.]+)$', price_line)
                total_match = re.match(r'^£([\d,.]+)$', total_line)
                
                if code_match and qty_match and price_match and total_match:
                    try:
                        line_items.append(LineItem(
                            item_code=code_match.group(1),
                            description=desc,
                            quantity=float(qty_match.group(1)),
                            unit="kg",
                            unit_price=float(price_match.group(1).replace(',', '')),
                            line_total=float(total_match.group(1).replace(',', ''))
                        ))
                        i += 5  # Skip the 5 lines we just processed
                        continue
                    except:
                        pass
            i += 1
    
    # Extract totals
    total = 0.0
    subtotal = 0.0
    vat_amount = None
    
    # Look for TOTAL DUE or Total Due:
    total_match = re.search(r'TOTAL\s*(?:DUE)?[:\s]*£?([\d,]+\.\d{2})', text, re.IGNORECASE)
    if total_match:
        total = float(total_match.group(1).replace(',', ''))
    
    subtotal_match = re.search(r'Sub\s*-?\s*total[:\s]*£?([\d,]+\.\d{2})', text, re.IGNORECASE)
    if subtotal_match:
        subtotal = float(subtotal_match.group(1).replace(',', ''))
    
    vat_match = re.search(r'VAT\s*(?:@\s*\d+%)?[:\s]*£?([\d,]+\.\d{2})', text, re.IGNORECASE)
    if vat_match:
        vat_amount = float(vat_match.group(1).replace(',', ''))
    
    return ExtractedInvoice(
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        supplier_name=supplier_name,
        po_reference=po_reference,
        currency="GBP",
        line_items=line_items,
        subtotal=subtotal,
        vat_amount=vat_amount,
        total=total,
    )


def _parse_extraction_response(content: str) -> ExtractedInvoice:
    """Parse LLM response into ExtractedInvoice model."""
    
    # Clean up the response (remove markdown code blocks if present)
    content = content.strip()
    if content.startswith("```"):
        lines = content.split("\n")
        # Find the JSON content between ```
        start_idx = 1 if lines[0].startswith("```") else 0
        end_idx = len(lines) - 1 if lines[-1].strip() == "```" else len(lines)
        content = "\n".join(lines[start_idx:end_idx])
    
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        # Try to extract JSON from the response
        import re
        json_match = re.search(r'\{[\s\S]*\}', content)
        if json_match:
            data = json.loads(json_match.group())
        else:
            raise ValueError(f"Could not parse JSON from response: {content[:200]}")
    
    # Convert line items
    line_items = []
    for item in data.get("line_items", []):
        line_items.append(LineItem(
            item_code=item.get("item_code"),
            description=item.get("description", "Unknown"),
            quantity=float(item.get("quantity", 0)),
            unit=item.get("unit", "units"),
            unit_price=float(item.get("unit_price", 0)),
            line_total=float(item.get("line_total", 0)),
        ))
    
    return ExtractedInvoice(
        invoice_number=data.get("invoice_number", "UNKNOWN"),
        invoice_date=data.get("invoice_date", datetime.now().strftime("%Y-%m-%d")),
        supplier_name=data.get("supplier_name", "Unknown Supplier"),
        supplier_address=data.get("supplier_address"),
        supplier_vat=data.get("supplier_vat"),
        po_reference=data.get("po_reference"),
        payment_terms=data.get("payment_terms"),
        currency=data.get("currency", "GBP"),
        line_items=line_items,
        subtotal=float(data.get("subtotal", 0)),
        vat_rate=float(data.get("vat_rate", 0)) if data.get("vat_rate") else None,
        vat_amount=float(data.get("vat_amount", 0)) if data.get("vat_amount") else None,
        total=float(data.get("total", 0)),
    )


def _calculate_extraction_confidence(data: ExtractedInvoice, text_confidence: float) -> float:
    """
    Calculate overall extraction confidence.
    
    Args:
        data: Extracted invoice data
        text_confidence: Confidence from text extraction/OCR
        
    Returns:
        Overall confidence score
    """
    # Start with text extraction confidence
    confidence = text_confidence
    
    # Check for critical fields
    critical_fields = [
        data.invoice_number != "UNKNOWN",
        data.supplier_name != "Unknown Supplier",
        len(data.line_items) > 0,
        data.total > 0,
    ]
    
    # Reduce confidence for missing critical fields
    fields_present = sum(critical_fields) / len(critical_fields)
    confidence *= (0.5 + 0.5 * fields_present)
    
    # Boost confidence if PO reference found
    if data.po_reference:
        confidence = min(confidence * 1.1, 0.99)
    
    return round(confidence, 2)
