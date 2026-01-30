"""
LangGraph Workflow Orchestrator
Coordinates the multi-agent invoice reconciliation pipeline.
"""

import os
import sys
import json
import time
from datetime import datetime
from typing import TypedDict, List, Dict, Any, Optional
from pathlib import Path

# Ensure src is in path
src_dir = Path(__file__).parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from langgraph.graph import StateGraph, END

from models.schemas import (
    PurchaseOrderDatabase,
    PurchaseOrder,
    LineItem,
    InvoiceReconciliationResult,
    ProcessingResults,
    ExtractedInvoice,
    MatchingResult,
    Discrepancy,
    TotalVariance,
)
from utils.pdf_extractor import get_document_info


# Define state as TypedDict for LangGraph compatibility
class ReconciliationStateDict(TypedDict, total=False):
    invoice_path: str
    po_database: Dict[str, Any]
    extracted_data: Optional[Dict[str, Any]]
    extraction_confidence: float
    document_quality: str
    matching_results: Optional[Dict[str, Any]]
    matched_po: Optional[Dict[str, Any]]
    discrepancies: List[Dict[str, Any]]
    total_variance: Optional[Dict[str, Any]]
    recommended_action: Optional[str]
    risk_level: str
    agent_reasoning: str
    confidence: float
    processing_start: str
    agent_traces: Dict[str, Any]
    errors: List[str]


def create_reconciliation_workflow():
    """
    Create the LangGraph workflow for invoice reconciliation.
    
    The workflow executes agents in sequence:
    1. Document Intelligence → Extract data from PDF
    2. Matching → Find corresponding PO
    3. Discrepancy Detection → Flag any issues
    4. Resolution → Recommend action
    
    Returns:
        Compiled LangGraph workflow
    """
    
    # Define the workflow graph
    workflow = StateGraph(ReconciliationStateDict)
    
    # Add nodes (agents)
    workflow.add_node("document_intelligence", _document_intelligence_node)
    workflow.add_node("matching", _matching_node)
    workflow.add_node("discrepancy_detection", _discrepancy_node)
    workflow.add_node("resolution", _resolution_node)
    
    # Define edges (agent handoffs)
    workflow.add_edge("document_intelligence", "matching")
    workflow.add_edge("matching", "discrepancy_detection")
    workflow.add_edge("discrepancy_detection", "resolution")
    workflow.add_edge("resolution", END)
    
    # Set entry point
    workflow.set_entry_point("document_intelligence")
    
    # Compile and return
    return workflow.compile()


def _document_intelligence_node(state: ReconciliationStateDict) -> ReconciliationStateDict:
    """Wrapper for Document Intelligence Agent."""
    from agents.document_intelligence import run_document_intelligence_agent
    from models.schemas import ReconciliationState, PurchaseOrderDatabase
    
    # Convert dict state to Pydantic model
    po_db = _dict_to_po_database(state.get("po_database", {}))
    
    recon_state = ReconciliationState(
        invoice_path=state["invoice_path"],
        po_database=po_db,
        extracted_data=None,
        extraction_confidence=0.0,
        document_quality="unknown",
        matching_results=None,
        matched_po=None,
        discrepancies=[],
        total_variance=None,
        recommended_action=None,
        risk_level="unknown",
        agent_reasoning="",
        confidence=0.0,
        agent_traces=state.get("agent_traces", {}),
        errors=state.get("errors", []),
    )
    
    result = run_document_intelligence_agent(recon_state)
    
    # Convert back to dict
    return {
        **state,
        "extracted_data": result.extracted_data.model_dump() if result.extracted_data else None,
        "extraction_confidence": result.extraction_confidence,
        "document_quality": result.document_quality,
        "agent_traces": result.agent_traces,
        "errors": result.errors,
    }


def _matching_node(state: ReconciliationStateDict) -> ReconciliationStateDict:
    """Wrapper for Matching Agent."""
    from agents.matching_agent import run_matching_agent
    from models.schemas import ReconciliationState
    
    recon_state = _state_dict_to_model(state)
    result = run_matching_agent(recon_state)
    
    return {
        **state,
        "matching_results": result.matching_results.model_dump() if result.matching_results else None,
        "matched_po": result.matched_po.model_dump() if result.matched_po else None,
        "agent_traces": result.agent_traces,
        "errors": result.errors,
    }


def _discrepancy_node(state: ReconciliationStateDict) -> ReconciliationStateDict:
    """Wrapper for Discrepancy Detection Agent."""
    from agents.discrepancy_agent import run_discrepancy_agent
    
    recon_state = _state_dict_to_model(state)
    result = run_discrepancy_agent(recon_state)
    
    return {
        **state,
        "discrepancies": [d.model_dump() for d in result.discrepancies],
        "total_variance": result.total_variance.model_dump() if result.total_variance else None,
        "agent_traces": result.agent_traces,
        "errors": result.errors,
    }


def _resolution_node(state: ReconciliationStateDict) -> ReconciliationStateDict:
    """Wrapper for Resolution Recommendation Agent."""
    from agents.resolution_agent import run_resolution_agent
    
    recon_state = _state_dict_to_model(state)
    result = run_resolution_agent(recon_state)
    
    return {
        **state,
        "recommended_action": result.recommended_action,
        "risk_level": result.risk_level,
        "confidence": result.confidence,
        "agent_reasoning": result.agent_reasoning,
        "agent_traces": result.agent_traces,
        "errors": result.errors,
    }


def _state_dict_to_model(state: ReconciliationStateDict):
    """Convert state dict to ReconciliationState model."""
    from models.schemas import ReconciliationState, ExtractedInvoice, MatchingResult, PurchaseOrder, Discrepancy, TotalVariance
    
    po_db = _dict_to_po_database(state.get("po_database", {}))
    
    extracted_data = None
    if state.get("extracted_data"):
        ed = state["extracted_data"]
        line_items = [LineItem(**item) for item in ed.get("line_items", [])]
        extracted_data = ExtractedInvoice(
            invoice_number=ed.get("invoice_number", "UNKNOWN"),
            invoice_date=ed.get("invoice_date", ""),
            supplier_name=ed.get("supplier_name", ""),
            supplier_address=ed.get("supplier_address"),
            supplier_vat=ed.get("supplier_vat"),
            po_reference=ed.get("po_reference"),
            payment_terms=ed.get("payment_terms"),
            currency=ed.get("currency", "GBP"),
            line_items=line_items,
            subtotal=float(ed.get("subtotal", 0)),
            vat_rate=ed.get("vat_rate"),
            vat_amount=ed.get("vat_amount"),
            total=float(ed.get("total", 0)),
        )
    
    matching_results = None
    if state.get("matching_results"):
        matching_results = MatchingResult(**state["matching_results"])
    
    matched_po = None
    if state.get("matched_po"):
        matched_po = _dict_to_po(state["matched_po"])
    
    discrepancies = []
    for d in state.get("discrepancies", []):
        discrepancies.append(Discrepancy(**d))
    
    total_variance = None
    if state.get("total_variance"):
        total_variance = TotalVariance(**state["total_variance"])
    
    return ReconciliationState(
        invoice_path=state["invoice_path"],
        po_database=po_db,
        extracted_data=extracted_data,
        extraction_confidence=state.get("extraction_confidence", 0.0),
        document_quality=state.get("document_quality", "unknown"),
        matching_results=matching_results,
        matched_po=matched_po,
        discrepancies=discrepancies,
        total_variance=total_variance,
        recommended_action=state.get("recommended_action"),
        risk_level=state.get("risk_level", "unknown"),
        agent_reasoning=state.get("agent_reasoning", ""),
        confidence=state.get("confidence", 0.0),
        agent_traces=state.get("agent_traces", {}),
        errors=state.get("errors", []),
    )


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


def _dict_to_po_database(data: dict) -> PurchaseOrderDatabase:
    """Convert dict to PurchaseOrderDatabase."""
    purchase_orders = []
    for po_data in data.get("purchase_orders", []):
        purchase_orders.append(_dict_to_po(po_data))
    return PurchaseOrderDatabase(purchase_orders=purchase_orders)


def process_invoice(
    invoice_path: str,
    po_database: PurchaseOrderDatabase,
    verbose: bool = False
) -> InvoiceReconciliationResult:
    """
    Process a single invoice through the reconciliation workflow.
    
    Args:
        invoice_path: Path to the invoice PDF
        po_database: Purchase order database
        verbose: If True, print progress updates
        
    Returns:
        Complete reconciliation result
    """
    start_time = time.time()
    
    if verbose:
        print(f"\n{'='*60}")
        print(f"Processing: {Path(invoice_path).name}")
        print(f"{'='*60}")
    
    # Create initial state as dict
    initial_state: ReconciliationStateDict = {
        "invoice_path": invoice_path,
        "po_database": po_database.model_dump(),
        "extracted_data": None,
        "extraction_confidence": 0.0,
        "document_quality": "unknown",
        "matching_results": None,
        "matched_po": None,
        "discrepancies": [],
        "total_variance": None,
        "recommended_action": None,
        "risk_level": "unknown",
        "agent_reasoning": "",
        "confidence": 0.0,
        "processing_start": datetime.now().isoformat(),
        "agent_traces": {},
        "errors": [],
    }
    
    # Create and run workflow
    workflow = create_reconciliation_workflow()
    
    if verbose:
        print("→ Running Document Intelligence Agent...")
    
    # Execute the workflow
    final_state = None
    for step_output in workflow.stream(initial_state):
        step_name = list(step_output.keys())[0]
        final_state = step_output[step_name]
        
        if verbose:
            if step_name == "document_intelligence":
                print(f"  ✓ Extracted data (confidence: {final_state.get('extraction_confidence', 0)*100:.0f}%)")
                print("→ Running Matching Agent...")
            elif step_name == "matching":
                match_result = final_state.get("matching_results", {})
                if match_result:
                    print(f"  ✓ Matched to {match_result.get('matched_po', 'N/A')} ({match_result.get('match_method', 'unknown')})")
                print("→ Running Discrepancy Detection Agent...")
            elif step_name == "discrepancy_detection":
                discrepancies = final_state.get("discrepancies", [])
                print(f"  ✓ Found {len(discrepancies)} discrepancy(ies)")
                print("→ Running Resolution Agent...")
            elif step_name == "resolution":
                print(f"  ✓ Recommendation: {final_state.get('recommended_action', 'unknown')}")
    
    if final_state is None:
        raise RuntimeError("Workflow did not produce any output")
    
    # Calculate processing time
    processing_time = time.time() - start_time
    
    # Build final result
    result = _build_result(invoice_path, final_state, processing_time)
    
    if verbose:
        print(f"\n📋 Result: {result.processing_results.recommended_action.upper()}")
        print(f"⏱️  Processing time: {processing_time:.2f}s")
        if result.processing_results.discrepancies:
            print(f"⚠️  Discrepancies:")
            for d in result.processing_results.discrepancies:
                print(f"   - [{d.severity}] {d.details}")
    
    return result


def _build_result(
    invoice_path: str,
    final_state: dict,
    processing_time: float
) -> InvoiceReconciliationResult:
    """Build the final result object from workflow state."""
    
    # Get document info
    doc_info = get_document_info(invoice_path)
    
    # Reconstruct models from dicts
    extracted_data = final_state.get("extracted_data")
    if extracted_data and isinstance(extracted_data, dict):
        # Convert line items
        if "line_items" in extracted_data:
            extracted_data["line_items"] = [
                LineItem(**item) if isinstance(item, dict) else item
                for item in extracted_data["line_items"]
            ]
        extracted_data = ExtractedInvoice(**extracted_data)
    
    matching_results = final_state.get("matching_results")
    if matching_results and isinstance(matching_results, dict):
        matching_results = MatchingResult(**matching_results)
    
    discrepancies = []
    for d in final_state.get("discrepancies", []):
        if isinstance(d, dict):
            discrepancies.append(Discrepancy(**d))
        else:
            discrepancies.append(d)
    
    total_variance = final_state.get("total_variance")
    if total_variance and isinstance(total_variance, dict):
        total_variance = TotalVariance(**total_variance)
    
    # Determine document quality
    doc_quality = final_state.get("document_quality", "unknown")
    if doc_quality == "unknown":
        ext_conf = final_state.get("extraction_confidence", 0)
        if ext_conf >= 0.9:
            doc_quality = "excellent"
        elif ext_conf >= 0.8:
            doc_quality = "good"
        elif ext_conf >= 0.7:
            doc_quality = "acceptable"
        else:
            doc_quality = "poor"
    
    # Build processing results
    processing_results = ProcessingResults(
        extraction_confidence=final_state.get("extraction_confidence", 0),
        document_quality=doc_quality,
        extracted_data=extracted_data,
        matching_results=matching_results,
        discrepancies=discrepancies,
        total_variance=total_variance,
        recommended_action=final_state.get("recommended_action", "escalate_to_human"),
        risk_level=final_state.get("risk_level", "unknown"),
        confidence=final_state.get("confidence", 0),
        agent_reasoning=final_state.get("agent_reasoning", ""),
    )
    
    # Build final result
    invoice_id = extracted_data.invoice_number if extracted_data else "UNKNOWN"
    
    return InvoiceReconciliationResult(
        invoice_id=invoice_id,
        processing_timestamp=datetime.utcnow().isoformat() + "Z",
        processing_duration_seconds=round(processing_time, 2),
        document_info=doc_info,
        processing_results=processing_results,
        agent_execution_trace=final_state.get("agent_traces", {}),
    )


def load_po_database(json_path: str) -> PurchaseOrderDatabase:
    """Load purchase orders from JSON file."""
    with open(json_path, 'r') as f:
        data = json.load(f)
    
    return _dict_to_po_database(data)
