"""
Human Reviewer Agent (BONUS)
Implements a feedback loop where human corrections can improve future agent decisions.
Stores feedback in a learning database and applies learned patterns to new invoices.
"""

import os
import sys
import json
import time
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional, Any

# Ensure src is in path
src_dir = Path(__file__).parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

from models.schemas import (
    ReconciliationState,
    Discrepancy,
    ExtractedInvoice,
    InvoiceReconciliationResult,
)


class HumanReviewerAgent:
    """
    Human Reviewer Agent that creates a feedback loop for continuous improvement.
    
    Key capabilities:
    1. Store human corrections to agent decisions
    2. Learn patterns from corrections
    3. Apply learned patterns to future invoices
    4. Track accuracy metrics over time
    """
    
    def __init__(self, feedback_db_path: str = None):
        """
        Initialize the Human Reviewer Agent.
        
        Args:
            feedback_db_path: Path to the feedback database JSON file
        """
        if feedback_db_path is None:
            feedback_db_path = Path(__file__).parent.parent.parent / "data" / "feedback_db.json"
        
        self.feedback_db_path = Path(feedback_db_path)
        self.feedback_db = self._load_feedback_db()
    
    def _load_feedback_db(self) -> Dict[str, Any]:
        """Load the feedback database from disk."""
        if self.feedback_db_path.exists():
            with open(self.feedback_db_path, 'r') as f:
                return json.load(f)
        
        # Initialize new database
        return {
            "version": "1.0",
            "created_at": datetime.utcnow().isoformat(),
            "corrections": [],
            "learned_patterns": {
                "supplier_aliases": {},  # Maps alternative names to canonical names
                "price_adjustments": {},  # Known price changes by supplier/product
                "po_mapping_overrides": {},  # Manual PO mappings
            },
            "metrics": {
                "total_reviews": 0,
                "corrections_made": 0,
                "accuracy_by_agent": {
                    "document_intelligence": {"correct": 0, "incorrect": 0},
                    "matching": {"correct": 0, "incorrect": 0},
                    "discrepancy_detection": {"correct": 0, "incorrect": 0},
                    "resolution": {"correct": 0, "incorrect": 0},
                }
            }
        }
    
    def _save_feedback_db(self):
        """Save the feedback database to disk."""
        self.feedback_db_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.feedback_db_path, 'w') as f:
            json.dump(self.feedback_db, f, indent=2, default=str)
    
    def record_human_correction(
        self,
        invoice_id: str,
        original_result: InvoiceReconciliationResult,
        correction_type: str,
        agent_affected: str,
        original_value: Any,
        corrected_value: Any,
        reviewer_notes: str = "",
    ) -> Dict[str, Any]:
        """
        Record a human correction to an agent's decision.
        
        Args:
            invoice_id: ID of the invoice being corrected
            original_result: The original reconciliation result
            correction_type: Type of correction (e.g., "po_match", "price", "action")
            agent_affected: Which agent made the error
            original_value: What the agent originally decided
            corrected_value: What the correct value should be
            reviewer_notes: Human reviewer's notes
            
        Returns:
            Correction record
        """
        correction = {
            "id": f"corr_{len(self.feedback_db['corrections']) + 1:04d}",
            "timestamp": datetime.utcnow().isoformat(),
            "invoice_id": invoice_id,
            "correction_type": correction_type,
            "agent_affected": agent_affected,
            "original_value": original_value,
            "corrected_value": corrected_value,
            "reviewer_notes": reviewer_notes,
            "applied_to_patterns": False,
        }
        
        self.feedback_db["corrections"].append(correction)
        self.feedback_db["metrics"]["total_reviews"] += 1
        self.feedback_db["metrics"]["corrections_made"] += 1
        
        # Update accuracy metrics
        if agent_affected in self.feedback_db["metrics"]["accuracy_by_agent"]:
            self.feedback_db["metrics"]["accuracy_by_agent"][agent_affected]["incorrect"] += 1
        
        # Learn from this correction
        self._learn_from_correction(correction, original_result)
        
        self._save_feedback_db()
        
        return correction
    
    def record_correct_decision(self, agent_name: str):
        """Record that an agent made a correct decision (no correction needed)."""
        if agent_name in self.feedback_db["metrics"]["accuracy_by_agent"]:
            self.feedback_db["metrics"]["accuracy_by_agent"][agent_name]["correct"] += 1
        self.feedback_db["metrics"]["total_reviews"] += 1
        self._save_feedback_db()
    
    def _learn_from_correction(
        self,
        correction: Dict[str, Any],
        original_result: InvoiceReconciliationResult
    ):
        """
        Learn patterns from a correction to improve future decisions.
        
        Args:
            correction: The correction record
            original_result: The original result that was corrected
        """
        patterns = self.feedback_db["learned_patterns"]
        
        # Learn supplier aliases
        if correction["correction_type"] == "supplier_name":
            original_supplier = correction["original_value"]
            correct_supplier = correction["corrected_value"]
            patterns["supplier_aliases"][original_supplier.lower()] = correct_supplier
        
        # Learn PO mapping overrides
        elif correction["correction_type"] == "po_match":
            extracted = original_result.processing_results.extracted_data
            if extracted:
                # Create a key based on supplier + product descriptions
                key = f"{extracted.supplier_name}|{','.join([i.description for i in extracted.line_items[:3]])}"
                patterns["po_mapping_overrides"][key] = correction["corrected_value"]
        
        # Learn price adjustments
        elif correction["correction_type"] == "price":
            # Record that a certain price difference is acceptable
            patterns["price_adjustments"][correction["invoice_id"]] = {
                "original": correction["original_value"],
                "corrected": correction["corrected_value"],
                "notes": correction["reviewer_notes"]
            }
        
        correction["applied_to_patterns"] = True
    
    def apply_learned_patterns(self, state: ReconciliationState) -> ReconciliationState:
        """
        Apply learned patterns to improve agent decisions.
        
        Args:
            state: Current reconciliation state
            
        Returns:
            Modified state with learned patterns applied
        """
        patterns = self.feedback_db["learned_patterns"]
        
        # Apply supplier alias corrections
        if state.extracted_data:
            supplier = state.extracted_data.supplier_name.lower()
            if supplier in patterns["supplier_aliases"]:
                state.extracted_data.supplier_name = patterns["supplier_aliases"][supplier]
        
        # Check for PO mapping overrides
        if state.extracted_data and not state.matched_po:
            key = f"{state.extracted_data.supplier_name}|{','.join([i.description for i in state.extracted_data.line_items[:3]])}"
            if key in patterns["po_mapping_overrides"]:
                # Return the override - matching agent should use this
                state.agent_traces["human_reviewer_override"] = {
                    "suggested_po": patterns["po_mapping_overrides"][key],
                    "reason": "Previous human correction"
                }
        
        return state
    
    def get_accuracy_report(self) -> Dict[str, Any]:
        """
        Generate an accuracy report based on human feedback.
        
        Returns:
            Accuracy metrics and insights
        """
        metrics = self.feedback_db["metrics"]
        
        report = {
            "total_invoices_reviewed": metrics["total_reviews"],
            "total_corrections": metrics["corrections_made"],
            "overall_accuracy": 0.0,
            "agent_accuracy": {},
            "common_correction_types": {},
            "improvement_suggestions": []
        }
        
        # Calculate overall accuracy
        if metrics["total_reviews"] > 0:
            report["overall_accuracy"] = round(
                (metrics["total_reviews"] - metrics["corrections_made"]) / 
                metrics["total_reviews"] * 100, 2
            )
        
        # Calculate per-agent accuracy
        for agent, stats in metrics["accuracy_by_agent"].items():
            total = stats["correct"] + stats["incorrect"]
            if total > 0:
                report["agent_accuracy"][agent] = round(
                    stats["correct"] / total * 100, 2
                )
        
        # Analyze common correction types
        for correction in self.feedback_db["corrections"]:
            ctype = correction["correction_type"]
            report["common_correction_types"][ctype] = \
                report["common_correction_types"].get(ctype, 0) + 1
        
        # Generate improvement suggestions
        if report["agent_accuracy"].get("document_intelligence", 100) < 90:
            report["improvement_suggestions"].append(
                "Consider improving OCR quality or extraction prompts"
            )
        
        if report["agent_accuracy"].get("matching", 100) < 90:
            report["improvement_suggestions"].append(
                "Review fuzzy matching thresholds and supplier name normalization"
            )
        
        return report
    
    def get_pending_reviews(self) -> List[Dict[str, Any]]:
        """Get a list of invoices that need human review."""
        # This would typically be populated from a queue
        # For now, return recent corrections for context
        return self.feedback_db["corrections"][-10:]
    
    def export_training_data(self) -> List[Dict[str, Any]]:
        """
        Export corrections as training data for model fine-tuning.
        
        Returns:
            List of training examples in a format suitable for LLM fine-tuning
        """
        training_data = []
        
        for correction in self.feedback_db["corrections"]:
            training_example = {
                "input": f"Invoice {correction['invoice_id']} - {correction['correction_type']}",
                "original_output": correction["original_value"],
                "corrected_output": correction["corrected_value"],
                "explanation": correction["reviewer_notes"]
            }
            training_data.append(training_example)
        
        return training_data


def run_human_reviewer_agent(
    state: ReconciliationState,
    feedback_db_path: str = None
) -> ReconciliationState:
    """
    Run the Human Reviewer Agent to apply learned patterns.
    
    This agent runs after all other agents have completed, applying
    any learned patterns from previous human corrections.
    
    Args:
        state: Current reconciliation state
        feedback_db_path: Path to feedback database
        
    Returns:
        Modified state with learned patterns applied
    """
    start_time = time.time()
    
    try:
        agent = HumanReviewerAgent(feedback_db_path)
        state = agent.apply_learned_patterns(state)
        
        state.agent_traces["human_reviewer_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "patterns_applied": len(agent.feedback_db["learned_patterns"]["supplier_aliases"]) +
                               len(agent.feedback_db["learned_patterns"]["po_mapping_overrides"]),
            "status": "success"
        }
        
    except Exception as e:
        state.errors.append(f"Human Reviewer Agent error: {str(e)}")
        state.agent_traces["human_reviewer_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "status": "failed",
            "error": str(e)
        }
    
    return state


# CLI for human feedback
def interactive_review_session(result: InvoiceReconciliationResult, feedback_db_path: str = None):
    """
    Interactive CLI session for human review of an invoice result.
    
    Args:
        result: The reconciliation result to review
        feedback_db_path: Path to feedback database
    """
    agent = HumanReviewerAgent(feedback_db_path)
    pr = result.processing_results
    
    print("\n" + "="*60)
    print(f"HUMAN REVIEW SESSION - Invoice: {result.invoice_id}")
    print("="*60)
    
    print(f"\nExtracted Data:")
    if pr.extracted_data:
        print(f"  Supplier: {pr.extracted_data.supplier_name}")
        print(f"  PO Reference: {pr.extracted_data.po_reference or 'Not found'}")
        print(f"  Total: £{pr.extracted_data.total:.2f}")
    
    print(f"\nMatching Result:")
    if pr.matching_results:
        print(f"  Matched PO: {pr.matching_results.matched_po or 'None'}")
        print(f"  Method: {pr.matching_results.match_method}")
        print(f"  Confidence: {pr.matching_results.po_match_confidence*100:.0f}%")
    
    print(f"\nDiscrepancies: {len(pr.discrepancies)}")
    for d in pr.discrepancies:
        print(f"  - [{d.severity}] {d.details}")
    
    print(f"\nRecommended Action: {pr.recommended_action}")
    print(f"Agent Reasoning: {pr.agent_reasoning[:200]}...")
    
    print("\n" + "-"*60)
    print("Is this result correct? (y/n/skip): ", end="")
    response = input().strip().lower()
    
    if response == 'y':
        # Record correct decisions for all agents
        for agent_name in ["document_intelligence", "matching", "discrepancy_detection", "resolution"]:
            agent.record_correct_decision(agent_name)
        print("✓ Recorded as correct")
    
    elif response == 'n':
        print("\nWhat needs correction?")
        print("  1. Supplier name extraction")
        print("  2. PO matching")
        print("  3. Price/quantity detection")
        print("  4. Recommended action")
        print("  5. Other")
        
        choice = input("Enter choice (1-5): ").strip()
        
        correction_types = {
            "1": ("supplier_name", "document_intelligence"),
            "2": ("po_match", "matching"),
            "3": ("price", "discrepancy_detection"),
            "4": ("action", "resolution"),
            "5": ("other", "resolution"),
        }
        
        if choice in correction_types:
            ctype, agent_name = correction_types[choice]
            
            original = input("Original value (what the agent said): ").strip()
            corrected = input("Correct value (what it should be): ").strip()
            notes = input("Notes (optional): ").strip()
            
            correction = agent.record_human_correction(
                invoice_id=result.invoice_id,
                original_result=result,
                correction_type=ctype,
                agent_affected=agent_name,
                original_value=original,
                corrected_value=corrected,
                reviewer_notes=notes
            )
            
            print(f"✓ Correction recorded: {correction['id']}")
    
    else:
        print("Skipped")
    
    # Show current accuracy
    report = agent.get_accuracy_report()
    print(f"\nCurrent System Accuracy: {report['overall_accuracy']}%")
