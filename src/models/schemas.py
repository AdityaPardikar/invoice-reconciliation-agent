"""
Pydantic models for the Invoice Reconciliation System.
Defines data structures for invoices, purchase orders, and processing results.
"""

from datetime import datetime
from typing import Optional, List, Literal, Any
from pydantic import BaseModel, Field


class LineItem(BaseModel):
    """A single line item on an invoice or purchase order."""
    item_code: Optional[str] = Field(None, description="Product/SKU code")
    description: str = Field(default="Unknown", description="Product description")
    quantity: float = Field(default=0.0, description="Quantity ordered/invoiced")
    unit: str = Field(default="units", description="Unit of measure")
    unit_price: float = Field(default=0.0, description="Price per unit")
    line_total: float = Field(default=0.0, description="Total for this line")
    extraction_confidence: float = Field(default=1.0, description="Confidence in extraction")


class ExtractedInvoice(BaseModel):
    """Structured data extracted from an invoice document."""
    invoice_number: str = Field(default="UNKNOWN", description="Invoice identifier")
    invoice_date: str = Field(default="", description="Invoice date (YYYY-MM-DD)")
    supplier_name: str = Field(default="Unknown Supplier", description="Supplier/vendor name")
    supplier_address: Optional[str] = Field(None, description="Supplier address")
    supplier_vat: Optional[str] = Field(None, description="Supplier VAT number")
    po_reference: Optional[str] = Field(None, description="Purchase order reference")
    payment_terms: Optional[str] = Field(None, description="Payment terms")
    currency: str = Field(default="GBP", description="Currency code")
    line_items: List[LineItem] = Field(default_factory=list, description="Invoice line items")
    subtotal: float = Field(default=0.0, description="Subtotal before tax")
    vat_rate: Optional[float] = Field(None, description="VAT rate as decimal")
    vat_amount: Optional[float] = Field(None, description="VAT amount")
    total: float = Field(default=0.0, description="Total amount due")


class PurchaseOrder(BaseModel):
    """A purchase order from the database."""
    po_number: str = Field(default="", description="PO identifier")
    supplier: str = Field(default="", description="Supplier name")
    date: str = Field(default="", description="PO date (YYYY-MM-DD)")
    total: float = Field(default=0.0, description="PO total amount")
    currency: str = Field(default="GBP", description="Currency code")
    line_items: List[LineItem] = Field(default_factory=list, description="PO line items")


class PurchaseOrderDatabase(BaseModel):
    """Container for all purchase orders."""
    purchase_orders: List[PurchaseOrder] = Field(default_factory=list)


class Discrepancy(BaseModel):
    """A detected discrepancy between invoice and PO."""
    type: str = Field(default="other", description="Type of discrepancy")
    severity: str = Field(default="medium", description="Severity level")
    field: str = Field(default="", description="Field where discrepancy was found")
    invoice_value: Optional[str] = Field(None, description="Value on invoice")
    po_value: Optional[str] = Field(None, description="Value on PO")
    variance_percentage: Optional[float] = Field(None, description="Percentage variance")
    details: str = Field(default="", description="Human-readable description")
    recommended_action: str = Field(default="flag_for_review", description="Recommended action")
    confidence: float = Field(default=0.9, description="Confidence in this discrepancy")
    line_item_index: Optional[int] = Field(None, description="Index of affected line item")


class MatchingResult(BaseModel):
    """Result of matching an invoice to a purchase order."""
    po_match_confidence: float = Field(default=0.0, description="Confidence in PO match")
    matched_po: Optional[str] = Field(None, description="Matched PO number")
    match_method: str = Field(default="no_match", description="Method used for matching")
    supplier_match: bool = Field(default=False, description="Supplier name matched")
    date_variance_days: Optional[int] = Field(None, description="Days between PO and invoice")
    line_items_matched: int = Field(default=0, description="Number of matched line items")
    line_items_total: int = Field(default=0, description="Total line items on invoice")
    match_rate: float = Field(default=0.0, description="Fraction of items matched")
    alternative_matches: List[dict] = Field(default_factory=list, description="Other possible PO matches")


class TotalVariance(BaseModel):
    """Variance between invoice and PO totals."""
    amount: float = Field(default=0.0, description="Absolute variance amount")
    percentage: float = Field(default=0.0, description="Variance as percentage")
    within_tolerance: bool = Field(default=False, description="Whether within acceptable tolerance")


class AgentExecutionTrace(BaseModel):
    """Execution trace for a single agent."""
    duration_ms: int = Field(default=0, description="Execution time in milliseconds")
    confidence: float = Field(default=0.0, description="Agent confidence score")
    status: str = Field(default="pending", description="Execution status")


class ProcessingResults(BaseModel):
    """Complete processing results for an invoice."""
    extraction_confidence: float = Field(default=0.0, description="Overall extraction confidence")
    document_quality: str = Field(default="unknown")
    extracted_data: Optional[ExtractedInvoice] = Field(None, description="Extracted invoice data")
    matching_results: Optional[MatchingResult] = Field(None, description="PO matching results")
    discrepancies: List[Discrepancy] = Field(default_factory=list, description="Detected discrepancies")
    total_variance: Optional[TotalVariance] = Field(None, description="Total amount variance")
    recommended_action: str = Field(default="escalate_to_human")
    risk_level: str = Field(default="unknown")
    confidence: float = Field(default=0.0, description="Overall confidence in recommendation")
    agent_reasoning: str = Field(default="", description="Explanation of agent decision path")


class InvoiceReconciliationResult(BaseModel):
    """Final output for a processed invoice."""
    invoice_id: str = Field(default="UNKNOWN", description="Invoice identifier")
    processing_timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat() + "Z")
    processing_duration_seconds: Optional[float] = Field(None, description="Total processing time")
    document_info: dict = Field(default_factory=dict, description="Document metadata")
    processing_results: ProcessingResults = Field(default_factory=ProcessingResults, description="Complete processing results")
    agent_execution_trace: Optional[dict] = Field(None, description="Per-agent execution traces")


class ReconciliationState(BaseModel):
    """Shared state passed between agents in the workflow."""
    # Input
    invoice_path: str = Field(default="", description="Path to invoice file")
    po_database: PurchaseOrderDatabase = Field(default_factory=PurchaseOrderDatabase, description="PO database")
    
    # Document Intelligence Agent output
    extracted_data: Optional[ExtractedInvoice] = Field(None)
    extraction_confidence: float = Field(default=0.0)
    document_quality: str = Field(default="unknown")
    
    # Matching Agent output
    matching_results: Optional[MatchingResult] = Field(None)
    matched_po: Optional[PurchaseOrder] = Field(None)
    
    # Discrepancy Agent output
    discrepancies: List[Discrepancy] = Field(default_factory=list)
    total_variance: Optional[TotalVariance] = Field(None)
    
    # Resolution Agent output
    recommended_action: Optional[str] = Field(None)
    risk_level: str = Field(default="unknown")
    agent_reasoning: str = Field(default="")
    confidence: float = Field(default=0.0)
    
    # Metadata
    processing_start: Optional[datetime] = Field(None)
    agent_traces: dict = Field(default_factory=dict)
    errors: List[str] = Field(default_factory=list)
