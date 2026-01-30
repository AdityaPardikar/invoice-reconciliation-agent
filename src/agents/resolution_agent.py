"""
Resolution Recommendation Agent
Determines final recommended action based on all previous agent findings.
Provides clear reasoning for the decision.
"""

import os
import sys
import time
from typing import List
from pathlib import Path

# Ensure src is in path
src_dir = Path(__file__).parent.parent
if str(src_dir) not in sys.path:
    sys.path.insert(0, str(src_dir))

import google.generativeai as genai

from models.schemas import ReconciliationState, Discrepancy


RESOLUTION_SYSTEM_PROMPT = """You are a Resolution Recommendation Agent for invoice reconciliation.

Your job is to provide a clear, professional reasoning for the recommended action on an invoice.

The possible actions are:
1. auto_approve - Invoice matches PO perfectly, safe to process automatically
2. flag_for_review - Minor discrepancies need human verification before approval
3. escalate_to_human - Significant issues require immediate human attention

Based on the invoice data, matched PO, and detected discrepancies provided, write a clear 3-5 sentence explanation covering:
1. Summary of the invoice match status
2. Any discrepancies found and their severity
3. Why you recommend this specific action
4. Any specific items that need attention

Be professional, concise, and actionable. This will be read by accounts payable staff."""


def run_resolution_agent(state: ReconciliationState) -> ReconciliationState:
    """
    Execute the Resolution Recommendation Agent.
    
    Determines the recommended action based on:
    1. Extraction confidence
    2. PO match confidence
    3. Number and severity of discrepancies
    4. Overall risk assessment
    
    Args:
        state: Current reconciliation state with all agent outputs
        
    Returns:
        Updated state with recommendation and reasoning
    """
    start_time = time.time()
    
    try:
        # Determine recommendation based on rules
        action, risk_level, base_reasoning = _determine_action(state)
        
        # Calculate overall confidence
        confidence = _calculate_confidence(state)
        
        # Generate detailed reasoning via LLM
        reasoning = _generate_reasoning(state, action, base_reasoning)
        
        state.recommended_action = action
        state.risk_level = risk_level
        state.confidence = confidence
        state.agent_reasoning = reasoning
        
        state.agent_traces["resolution_recommendation_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "confidence": confidence,
            "status": "success"
        }
        
    except Exception as e:
        state.errors.append(f"Resolution Agent error: {str(e)}")
        state.recommended_action = "escalate_to_human"
        state.risk_level = "high"
        state.confidence = 0.5
        state.agent_reasoning = f"Error during resolution: {str(e)}. Escalating for manual review."
        
        state.agent_traces["resolution_recommendation_agent"] = {
            "duration_ms": int((time.time() - start_time) * 1000),
            "confidence": 0.5,
            "status": "failed",
            "error": str(e)
        }
    
    return state


def _determine_action(state: ReconciliationState) -> tuple[str, str, str]:
    """
    Determine recommended action based on reconciliation rules.
    
    Returns:
        Tuple of (action, risk_level, base_reasoning)
    """
    discrepancies = state.discrepancies
    extraction_confidence = state.extraction_confidence
    match_result = state.matching_results
    total_variance = state.total_variance
    
    # Count discrepancies by severity
    critical_count = sum(1 for d in discrepancies if d.severity == "critical")
    high_count = sum(1 for d in discrepancies if d.severity == "high")
    medium_count = sum(1 for d in discrepancies if d.severity == "medium")
    
    # Rule 1: Critical discrepancies → Escalate
    if critical_count > 0:
        return (
            "escalate_to_human",
            "critical",
            "Critical discrepancy detected requiring immediate attention."
        )
    
    # Rule 2: Multiple discrepancies (3+) → Escalate
    if len(discrepancies) >= 3:
        return (
            "escalate_to_human",
            "high",
            f"Multiple discrepancies detected ({len(discrepancies)} issues)."
        )
    
    # Rule 3: Low extraction confidence → Review
    if extraction_confidence < 0.7:
        return (
            "flag_for_review",
            "medium",
            f"Low extraction confidence ({extraction_confidence*100:.0f}%)."
        )
    
    # Rule 4: No PO match → Escalate
    if not match_result or match_result.po_match_confidence < 0.5:
        return (
            "escalate_to_human",
            "high",
            "Could not match invoice to any Purchase Order."
        )
    
    # Rule 5: Fuzzy match (no exact PO reference) → Review
    if match_result.match_method != "exact_po_reference":
        return (
            "flag_for_review",
            "medium",
            f"Invoice matched via fuzzy matching ({match_result.match_method})."
        )
    
    # Rule 6: High severity discrepancies → Review/Escalate
    if high_count > 0:
        if high_count >= 2:
            return (
                "escalate_to_human",
                "high",
                f"Multiple high-severity discrepancies ({high_count} issues)."
            )
        return (
            "flag_for_review",
            "medium",
            "Price or quantity discrepancy detected."
        )
    
    # Rule 7: Medium severity discrepancies → Review
    if medium_count > 0:
        return (
            "flag_for_review",
            "low",
            f"Minor discrepancies detected ({medium_count} issues)."
        )
    
    # Rule 8: Large total variance → Review
    if total_variance and not total_variance.within_tolerance:
        return (
            "flag_for_review",
            "medium",
            f"Total variance outside tolerance (£{total_variance.amount:.2f})."
        )
    
    # All checks passed → Auto-approve
    return (
        "auto_approve",
        "none",
        "All checks passed. Invoice matches PO with no discrepancies."
    )


def _calculate_confidence(state: ReconciliationState) -> float:
    """Calculate overall confidence in the recommendation."""
    
    base_confidence = 0.9
    
    # Factor in extraction confidence
    if state.extraction_confidence:
        base_confidence *= (0.5 + 0.5 * state.extraction_confidence)
    
    # Factor in match confidence
    if state.matching_results:
        base_confidence *= (0.5 + 0.5 * state.matching_results.po_match_confidence)
    
    # Reduce confidence for each discrepancy
    discrepancy_penalty = len(state.discrepancies) * 0.02
    base_confidence -= discrepancy_penalty
    
    # Reduce confidence for errors
    if state.errors:
        base_confidence *= 0.8
    
    return round(max(0.5, min(0.99, base_confidence)), 2)


def _generate_reasoning(
    state: ReconciliationState, 
    action: str,
    base_reasoning: str
) -> str:
    """Generate detailed reasoning using LLM."""
    
    try:
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return _generate_fallback_reasoning(state, action, base_reasoning)
        
        genai.configure(api_key=api_key)
        model_name = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
        
        model = genai.GenerativeModel(
            model_name=model_name,
            generation_config={
                "temperature": 0.3,
                "max_output_tokens": 1024,
            }
        )
        
        # Build context
        extracted = state.extracted_data
        match_result = state.matching_results
        discrepancies = state.discrepancies
        
        discrepancy_text = "\n".join([
            f"- {d.severity.upper()}: {d.details}" 
            for d in discrepancies
        ]) if discrepancies else "None detected"
        
        context = f"""{RESOLUTION_SYSTEM_PROMPT}

Invoice Summary:
- Invoice: {extracted.invoice_number if extracted else 'Unknown'}
- Supplier: {extracted.supplier_name if extracted else 'Unknown'}
- Total: £{extracted.total if extracted else 0:.2f}
- PO Reference on Invoice: {extracted.po_reference if extracted else 'Not found'}

Matching Results:
- Matched PO: {match_result.matched_po if match_result else 'None'}
- Match Method: {match_result.match_method if match_result else 'N/A'}
- Match Confidence: {match_result.po_match_confidence*100 if match_result else 0:.0f}%

Discrepancies:
{discrepancy_text}

Recommended Action: {action}
Base Reasoning: {base_reasoning}

Please provide a professional 3-5 sentence explanation for this recommendation."""

        # Try with retry logic
        for attempt in range(3):
            try:
                response = model.generate_content(context)
                return response.text.strip()
            except Exception as e:
                if "429" in str(e) or "QUOTA" in str(e).upper():
                    time.sleep((attempt + 1) * 5)
                else:
                    raise e
        
        return _generate_fallback_reasoning(state, action, base_reasoning)
        
    except Exception as e:
        return _generate_fallback_reasoning(state, action, base_reasoning)


def _generate_fallback_reasoning(
    state: ReconciliationState,
    action: str,
    base_reasoning: str
) -> str:
    """Generate reasoning without LLM."""
    
    extracted = state.extracted_data
    match_result = state.matching_results
    discrepancies = state.discrepancies
    
    parts = []
    
    # Extraction summary
    if extracted:
        parts.append(f"Invoice {extracted.invoice_number} from {extracted.supplier_name} for £{extracted.total:.2f} processed with {state.extraction_confidence*100:.0f}% confidence.")
    
    # Matching summary
    if match_result:
        if match_result.matched_po:
            parts.append(f"Matched to {match_result.matched_po} via {match_result.match_method} ({match_result.po_match_confidence*100:.0f}% confidence).")
        else:
            parts.append("Could not match to any Purchase Order.")
    
    # Discrepancy summary
    if discrepancies:
        parts.append(f"{len(discrepancies)} discrepancy(ies) detected: " + 
                    ", ".join([d.type.replace("_", " ") for d in discrepancies[:3]]) + ".")
    else:
        parts.append("No discrepancies detected.")
    
    # Action reasoning
    parts.append(f"System recommends {action.replace('_', ' ')}: {base_reasoning}")
    
    return " ".join(parts)
