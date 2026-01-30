"""
Discrepancy Detection Agent
Detects price mismatches, quantity differences, and other discrepancies
between invoices and purchase orders.
"""

import sys
import time
from typing import List, Optional
from pathlib import Path

# Ensure src is in path
src_dir = Path(__file__).parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from models.schemas import (
    ReconciliationState,
    Discrepancy,
    TotalVariance,
)
from utils.fuzzy_matcher import match_line_items, supplier_similarity


# Thresholds from Reconciliation Rules
PRICE_AUTO_APPROVE_THRESHOLD = 0.02  # ±2%
PRICE_REVIEW_THRESHOLD = 0.15  # ≤15% → review
PRICE_ESCALATE_THRESHOLD = 0.15  # >15% → escalate

TOTAL_TOLERANCE_AMOUNT = 5.0  # £5
TOTAL_TOLERANCE_PERCENT = 0.01  # 1%


def run_discrepancy_agent(state: ReconciliationState) -> ReconciliationState:
    """
    Execute the Discrepancy Detection Agent.
    
    Checks for:
    1. Price variances on individual line items
    2. Quantity mismatches
    3. Missing or extra line items
    4. Total amount variance
    5. Supplier name discrepancies
    
    Args:
        state: Current reconciliation state with extracted data and matched PO
        
    Returns:
        Updated state with discrepancies
    """
    start_time = time.time()
    discrepancies = []
    
    try:
        extracted = state.extracted_data
        matched_po = state.matched_po
        match_result = state.matching_results
        
        if not extracted:
            raise ValueError("No extracted data available")
        
        # Check for missing PO reference
        if not extracted.po_reference:
            matched_po_name = match_result.matched_po if match_result else None
            confidence = match_result.po_match_confidence if match_result else 0.0
            
            discrepancies.append(Discrepancy(
                type="missing_po_reference",
                severity="medium",
                field="po_reference",
                details=f"Invoice does not contain a PO reference. " + 
                       (f"Fuzzy matching suggests {matched_po_name} ({confidence*100:.0f}% confidence)."
                        if matched_po_name else "Could not match to any PO."),
                recommended_action="flag_for_review" if matched_po_name else "escalate_to_human",
                confidence=confidence
            ))
        
        if matched_po:
            # Check line item discrepancies
            line_discrepancies = _check_line_items(extracted, matched_po)
            discrepancies.extend(line_discrepancies)
            
            # Check total variance
            total_variance = _check_total_variance(extracted, matched_po)
            state.total_variance = total_variance
            
            if not total_variance.within_tolerance:
                severity = "high" if total_variance.percentage > 10 else "medium"
                discrepancies.append(Discrepancy(
                    type="total_variance",
                    severity=severity,
                    field="total",
                    invoice_value=str(extracted.total),
                    po_value=str(matched_po.total),
                    variance_percentage=total_variance.percentage,
                    details=f"Invoice total £{extracted.total:.2f} differs from PO total £{matched_po.total:.2f} by £{total_variance.amount:.2f} ({total_variance.percentage:.1f}%)",
                    recommended_action="escalate_to_human" if total_variance.percentage > 10 else "flag_for_review",
                    confidence=0.95
                ))
            
            # Check supplier name
            supplier_discrepancy = _check_supplier_match(extracted, matched_po)
            if supplier_discrepancy:
                discrepancies.append(supplier_discrepancy)
        
        else:
            # No matched PO - this is a major discrepancy
            if match_result and match_result.po_match_confidence < 0.5:
                discrepancies.append(Discrepancy(
                    type="other",
                    severity="critical",
                    field="po_match",
                    details="Could not match invoice to any Purchase Order with sufficient confidence. Manual review required.",
                    recommended_action="escalate_to_human",
                    confidence=0.95
                ))
        
        state.discrepancies = discrepancies
        
        state.agent_traces["discrepancy_detection_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "confidence": 0.95,
            "status": "success",
            "discrepancies_found": len(discrepancies)
        }
        
    except Exception as e:
        state.errors.append(f"Discrepancy Detection Agent error: {str(e)}")
        state.agent_traces["discrepancy_detection_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "confidence": 0.0,
            "status": "failed",
            "error": str(e)
        }
    
    return state


def _check_line_items(extracted, matched_po) -> List[Discrepancy]:
    """Check for discrepancies in line items."""
    discrepancies = []
    
    inv_items = [item.model_dump() for item in extracted.line_items]
    po_items = [{"item_id": item.item_code, **item.model_dump()} for item in matched_po.line_items]
    
    matches = match_line_items(inv_items, po_items)
    
    for idx, (inv_item, po_item, match_score) in enumerate(matches):
        if po_item is None:
            # Unmatched item
            discrepancies.append(Discrepancy(
                type="item_mismatch",
                severity="medium",
                field="line_item",
                line_item_index=idx,
                invoice_value=inv_item.get("description"),
                po_value=None,
                details=f"Line item '{inv_item.get('description')}' not found in PO",
                recommended_action="flag_for_review",
                confidence=0.85
            ))
            continue
        
        # Check price variance
        inv_price = float(inv_item.get("unit_price", 0))
        po_price = float(po_item.get("unit_price", 0))
        
        if po_price > 0:
            price_variance = (inv_price - po_price) / po_price
            
            if abs(price_variance) > PRICE_AUTO_APPROVE_THRESHOLD:
                variance_pct = abs(price_variance) * 100
                
                if abs(price_variance) > PRICE_ESCALATE_THRESHOLD:
                    severity = "critical"
                    action = "escalate_to_human"
                elif abs(price_variance) > 0.05:  # >5%
                    severity = "high"
                    action = "flag_for_review"
                else:
                    severity = "medium"
                    action = "flag_for_review"
                
                discrepancies.append(Discrepancy(
                    type="price_mismatch",
                    severity=severity,
                    field="unit_price",
                    line_item_index=idx,
                    invoice_value=str(inv_price),
                    po_value=str(po_price),
                    variance_percentage=round(variance_pct, 1),
                    details=f"Line item '{inv_item.get('description')}': Invoice price £{inv_price:.2f} vs PO price £{po_price:.2f} ({variance_pct:.1f}% {'increase' if price_variance > 0 else 'decrease'})",
                    recommended_action=action,
                    confidence=0.99  # High confidence in price comparison
                ))
        
        # Check quantity variance
        inv_qty = float(inv_item.get("quantity", 0))
        po_qty = float(po_item.get("quantity", 0))
        
        if inv_qty != po_qty and po_qty > 0:
            qty_variance = ((inv_qty - po_qty) / po_qty) * 100
            
            discrepancies.append(Discrepancy(
                type="quantity_mismatch",
                severity="medium",
                field="quantity",
                line_item_index=idx,
                invoice_value=str(inv_qty),
                po_value=str(po_qty),
                variance_percentage=round(qty_variance, 1),
                details=f"Line item '{inv_item.get('description')}': Invoice quantity {inv_qty} vs PO quantity {po_qty}",
                recommended_action="flag_for_review",
                confidence=0.95
            ))
    
    return discrepancies


def _check_total_variance(extracted, matched_po) -> TotalVariance:
    """Calculate total amount variance.
    
    Compares invoice total (with VAT if available) against PO total.
    This ensures like-with-like comparison.
    """
    
    # Get invoice total - if we have VAT, add it; otherwise use the full total/subtotal
    inv_total = extracted.total
    
    # If invoice total is subtotal (no VAT included) and we have VAT amount, add it
    if extracted.vat_amount and extracted.vat_amount > 0:
        # Invoice has VAT amount separate - this means 'total' is likely the full total with VAT
        # But some invoices store subtotal in 'total' field - check by comparing
        if extracted.subtotal and abs(extracted.total - extracted.subtotal) < 1:
            # 'total' is actually subtotal, need to add VAT
            inv_total = extracted.total + extracted.vat_amount
    elif extracted.subtotal and extracted.subtotal > 0:
        # No VAT on invoice but has subtotal - calculate implied VAT
        # Check if total equals subtotal (no VAT in total yet)
        if abs(extracted.total - extracted.subtotal) < 1:
            # Total equals subtotal, need to add standard 20% VAT
            inv_total = extracted.total * 1.20
    
    po_total = matched_po.total
    
    variance_amount = abs(inv_total - po_total)
    variance_percent = (variance_amount / po_total * 100) if po_total > 0 else 100
    
    # Within tolerance if:
    # - Variance ≤ £5, OR
    # - Variance ≤ 1% of PO total
    within_tolerance = (
        variance_amount <= TOTAL_TOLERANCE_AMOUNT or
        variance_percent <= TOTAL_TOLERANCE_PERCENT * 100
    )
    
    return TotalVariance(
        amount=round(variance_amount, 2),
        percentage=round(variance_percent, 2),
        within_tolerance=within_tolerance
    )


def _check_supplier_match(extracted, matched_po) -> Optional[Discrepancy]:
    """Check for supplier name discrepancy."""
    
    similarity = supplier_similarity(extracted.supplier_name, matched_po.supplier)
    
    if similarity < 0.85:
        return Discrepancy(
            type="supplier_mismatch",
            severity="low" if similarity > 0.7 else "medium",
            field="supplier_name",
            invoice_value=extracted.supplier_name,
            po_value=matched_po.supplier,
            details=f"Supplier name mismatch: Invoice '{extracted.supplier_name}' vs PO '{matched_po.supplier}' ({similarity*100:.0f}% similarity)",
            recommended_action="flag_for_review" if similarity > 0.6 else "escalate_to_human",
            confidence=0.9
        )
    
    return None
