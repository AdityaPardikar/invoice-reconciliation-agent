"""
Matching Agent
Matches invoice to purchase orders using exact PO reference and fuzzy matching fallback.
"""

import os
import sys
import time
from typing import Optional, List
from pathlib import Path

# Ensure src is in path
src_dir = Path(__file__).parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import SystemMessage, HumanMessage

from models.schemas import (
    ReconciliationState, 
    MatchingResult, 
    PurchaseOrder,
    PurchaseOrderDatabase,
    LineItem,
)
from utils.fuzzy_matcher import (
    supplier_similarity, 
    find_best_po_match,
    match_line_items
)


MATCHING_REASONING_PROMPT = """You are a Matching Agent that explains PO matching decisions.

Given an invoice and a matched purchase order, provide a clear reasoning for the match.

Consider:
1. Was the PO reference found directly on the invoice?
2. How well does the supplier name match?
3. Do the products/line items align?
4. Are the totals comparable?
5. Is the date range reasonable (invoice within 30 days of PO)?

Provide a concise 2-3 sentence explanation of why this PO is (or isn't) the correct match.
If no match was found, explain what was attempted and why it failed."""


def run_matching_agent(state: ReconciliationState) -> ReconciliationState:
    """
    Execute the Matching Agent.
    
    Attempts to match the invoice to a PO using:
    1. Exact PO reference match (primary)
    2. Fuzzy supplier + products match (fallback)
    3. Product-only fuzzy match (last resort)
    
    Args:
        state: Current reconciliation state with extracted data
        
    Returns:
        Updated state with matching results
    """
    start_time = time.time()
    
    try:
        if not state.extracted_data:
            raise ValueError("No extracted data available - Document Intelligence Agent must run first")
        
        extracted = state.extracted_data
        po_db = state.po_database
        
        # Handle po_database being a dict
        if isinstance(po_db, dict):
            purchase_orders = []
            for po_data in po_db.get("purchase_orders", []):
                line_items = []
                for item in po_data.get("line_items", []):
                    line_items.append(LineItem(
                        item_code=item.get("item_code") or item.get("item_id"),
                        description=item.get("description", ""),
                        quantity=float(item.get("quantity", 0)),
                        unit=item.get("unit", "units"),
                        unit_price=float(item.get("unit_price", 0)),
                        line_total=float(item.get("line_total", 0)),
                    ))
                purchase_orders.append(PurchaseOrder(
                    po_number=po_data.get("po_number", ""),
                    supplier=po_data.get("supplier", ""),
                    date=po_data.get("date", ""),
                    total=float(po_data.get("total", 0)),
                    currency=po_data.get("currency", "GBP"),
                    line_items=line_items
                ))
            po_db = PurchaseOrderDatabase(purchase_orders=purchase_orders)
        
        # Strategy 1: Exact PO Reference Match
        if extracted.po_reference:
            matched_po, confidence = _find_exact_po_match(
                extracted.po_reference, 
                po_db.purchase_orders
            )
            
            if matched_po:
                match_result = _create_match_result(
                    extracted, 
                    matched_po, 
                    confidence, 
                    "exact_po_reference"
                )
                state.matching_results = match_result
                state.matched_po = matched_po
                
                state.agent_traces["matching_agent"] = {
                    "duration_ms": int((time.time() - start_time) * 1000),
                    "confidence": confidence,
                    "status": "success"
                }
                return state
        
        # Strategy 2: Fuzzy Supplier + Products Match
        invoice_products = [item.description for item in extracted.line_items]
        po_dicts = [po.model_dump() for po in po_db.purchase_orders]
        
        best_match, confidence, method = find_best_po_match(
            extracted.supplier_name,
            invoice_products,
            po_dicts,
            min_confidence=0.5
        )
        
        if best_match:
            # Convert dict back to PurchaseOrder model
            matched_po = _dict_to_po(best_match)
            
            match_result = _create_match_result(
                extracted,
                matched_po,
                confidence,
                method
            )
            
            # Add alternative matches
            alternatives = _find_alternative_matches(
                extracted.supplier_name,
                invoice_products,
                po_dicts,
                best_match.get("po_number")
            )
            match_result.alternative_matches = alternatives
            
            state.matching_results = match_result
            state.matched_po = matched_po
            
        else:
            # No match found
            state.matching_results = MatchingResult(
                po_match_confidence=0.0,
                matched_po=None,
                match_method="no_match",
                supplier_match=False,
                line_items_matched=0,
                line_items_total=len(extracted.line_items),
                match_rate=0.0,
                alternative_matches=[]
            )
        
        state.agent_traces["matching_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "confidence": state.matching_results.po_match_confidence,
            "status": "success" if state.matched_po else "partial"
        }
        
    except Exception as e:
        state.errors.append(f"Matching Agent error: {str(e)}")
        state.matching_results = MatchingResult(
            po_match_confidence=0.0,
            matched_po=None,
            match_method="no_match",
            supplier_match=False,
            line_items_matched=0,
            line_items_total=0,
            match_rate=0.0
        )
        state.agent_traces["matching_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "confidence": 0.0,
            "status": "failed",
            "error": str(e)
        }
    
    return state


def _find_exact_po_match(
    po_reference: str, 
    purchase_orders: List[PurchaseOrder]
) -> tuple[Optional[PurchaseOrder], float]:
    """Find exact match by PO number."""
    
    # Normalize the reference
    ref = po_reference.upper().strip()
    
    for po in purchase_orders:
        po_num = po.po_number.upper().strip()
        
        if ref == po_num:
            return po, 0.99
        
        # Try partial matches (e.g., "2024-001" matches "PO-2024-001")
        if ref in po_num or po_num in ref:
            return po, 0.95
    
    return None, 0.0


def _create_match_result(
    extracted,
    matched_po: PurchaseOrder,
    confidence: float,
    method: str
) -> MatchingResult:
    """Create a MatchingResult from matched data."""
    
    # Calculate supplier similarity
    supplier_match = supplier_similarity(
        extracted.supplier_name, 
        matched_po.supplier
    ) > 0.8
    
    # Match line items
    inv_items = [item.model_dump() for item in extracted.line_items]
    po_items = [{"item_id": item.item_code, **item.model_dump()} for item in matched_po.line_items]
    
    item_matches = match_line_items(inv_items, po_items)
    matched_count = sum(1 for _, po_item, _ in item_matches if po_item is not None)
    
    # Calculate date variance
    try:
        from datetime import datetime
        inv_date = datetime.strptime(extracted.invoice_date, "%Y-%m-%d")
        po_date = datetime.strptime(matched_po.date, "%Y-%m-%d")
        date_variance = abs((inv_date - po_date).days)
    except:
        date_variance = None
    
    return MatchingResult(
        po_match_confidence=round(confidence, 2),
        matched_po=matched_po.po_number,
        match_method=method,
        supplier_match=supplier_match,
        date_variance_days=date_variance,
        line_items_matched=matched_count,
        line_items_total=len(extracted.line_items),
        match_rate=round(matched_count / len(extracted.line_items), 2) if extracted.line_items else 0.0,
        alternative_matches=[]
    )


def _find_alternative_matches(
    supplier: str,
    products: List[str],
    po_dicts: List[dict],
    exclude_po: str
) -> List[dict]:
    """Find alternative PO matches for review."""
    
    alternatives = []
    
    for po in po_dicts:
        if po.get("po_number") == exclude_po:
            continue
        
        # Quick supplier check
        sup_sim = supplier_similarity(supplier, po.get("supplier", ""))
        
        if sup_sim > 0.6:
            alternatives.append({
                "po_number": po.get("po_number"),
                "supplier": po.get("supplier"),
                "confidence": round(sup_sim * 0.7, 2),
                "reason": "Similar supplier name"
            })
    
    # Return top 2 alternatives
    return sorted(alternatives, key=lambda x: x["confidence"], reverse=True)[:2]


def _dict_to_po(po_dict: dict) -> PurchaseOrder:
    """Convert a dictionary to PurchaseOrder model."""
    
    line_items = []
    for item in po_dict.get("line_items", []):
        line_items.append(LineItem(
            item_code=item.get("item_id") or item.get("item_code"),
            description=item.get("description", ""),
            quantity=float(item.get("quantity", 0)),
            unit=item.get("unit", "units"),
            unit_price=float(item.get("unit_price", 0)),
            line_total=float(item.get("line_total", 0)),
        ))
    
    return PurchaseOrder(
        po_number=po_dict.get("po_number", ""),
        supplier=po_dict.get("supplier", ""),
        date=po_dict.get("date", ""),
        total=float(po_dict.get("total", 0)),
        currency=po_dict.get("currency", "GBP"),
        line_items=line_items
    )
