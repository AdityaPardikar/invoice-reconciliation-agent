"""
Fuzzy Matching Utility
Provides string similarity functions for matching suppliers and products.
"""

from typing import List, Tuple, Optional
from rapidfuzz import fuzz, process


def supplier_similarity(name1: str, name2: str) -> float:
    """
    Calculate similarity between two supplier names.
    Handles common variations like Ltd/Limited, Inc/Incorporated, etc.
    
    Args:
        name1: First supplier name
        name2: Second supplier name
        
    Returns:
        Similarity score between 0.0 and 1.0
    """
    # Normalize names
    n1 = _normalize_company_name(name1)
    n2 = _normalize_company_name(name2)
    
    # Use token set ratio for best results with company names
    score = fuzz.token_set_ratio(n1, n2) / 100.0
    
    return score


def product_similarity(desc1: str, desc2: str) -> float:
    """
    Calculate similarity between two product descriptions.
    
    Args:
        desc1: First product description
        desc2: Second product description
        
    Returns:
        Similarity score between 0.0 and 1.0
    """
    # Normalize descriptions
    d1 = _normalize_product_description(desc1)
    d2 = _normalize_product_description(desc2)
    
    # Use token sort ratio for products (order may vary)
    score = fuzz.token_sort_ratio(d1, d2) / 100.0
    
    return score


def find_best_po_match(
    invoice_supplier: str,
    invoice_products: List[str],
    po_database: List[dict],
    min_confidence: float = 0.5
) -> Tuple[Optional[dict], float, str]:
    """
    Find the best matching PO for an invoice.
    
    Args:
        invoice_supplier: Supplier name from invoice
        invoice_products: List of product descriptions from invoice
        po_database: List of PO dictionaries
        min_confidence: Minimum confidence threshold
        
    Returns:
        Tuple of (best_match_po, confidence, match_method)
    """
    best_match = None
    best_confidence = 0.0
    match_method = "no_match"
    
    for po in po_database:
        # Calculate supplier similarity
        supplier_score = supplier_similarity(invoice_supplier, po.get("supplier", ""))
        
        # Calculate product match rate
        po_products = [item.get("description", "") for item in po.get("line_items", [])]
        product_score = _calculate_product_match_rate(invoice_products, po_products)
        
        # Combined confidence (weighted average)
        confidence = (supplier_score * 0.4) + (product_score * 0.6)
        
        if confidence > best_confidence and confidence >= min_confidence:
            best_confidence = confidence
            best_match = po
            
            if supplier_score > 0.85 and product_score > 0.8:
                match_method = "fuzzy_supplier_products"
            else:
                match_method = "product_only_match"
    
    return best_match, best_confidence, match_method


def _calculate_product_match_rate(
    invoice_products: List[str],
    po_products: List[str]
) -> float:
    """
    Calculate what fraction of invoice products match PO products.
    
    Args:
        invoice_products: Product descriptions from invoice
        po_products: Product descriptions from PO
        
    Returns:
        Match rate between 0.0 and 1.0
    """
    if not invoice_products:
        return 0.0
    
    matches = 0
    for inv_prod in invoice_products:
        # Find best match in PO products
        if po_products:
            result = process.extractOne(
                _normalize_product_description(inv_prod),
                [_normalize_product_description(p) for p in po_products],
                scorer=fuzz.token_sort_ratio
            )
            if result and result[1] >= 75:  # 75% similarity threshold
                matches += 1
    
    return matches / len(invoice_products)


def match_line_items(
    invoice_items: List[dict],
    po_items: List[dict]
) -> List[Tuple[dict, Optional[dict], float]]:
    """
    Match invoice line items to PO line items.
    
    Args:
        invoice_items: Line items from invoice
        po_items: Line items from PO
        
    Returns:
        List of (invoice_item, matched_po_item, confidence) tuples
    """
    results = []
    used_po_indices = set()
    
    for inv_item in invoice_items:
        inv_desc = inv_item.get("description", "")
        best_match = None
        best_score = 0.0
        best_idx = -1
        
        for idx, po_item in enumerate(po_items):
            if idx in used_po_indices:
                continue
                
            po_desc = po_item.get("description", "")
            
            # Check item code first (if available)
            inv_code = inv_item.get("item_code", "")
            po_code = po_item.get("item_id", "") or po_item.get("item_code", "")
            
            if inv_code and po_code and inv_code.upper() == po_code.upper():
                score = 0.99  # Near-perfect match on code
            else:
                score = product_similarity(inv_desc, po_desc)
            
            if score > best_score:
                best_score = score
                best_match = po_item
                best_idx = idx
        
        if best_score >= 0.7 and best_idx >= 0:
            used_po_indices.add(best_idx)
            results.append((inv_item, best_match, best_score))
        else:
            results.append((inv_item, None, 0.0))
    
    return results


def _normalize_company_name(name: str) -> str:
    """Normalize a company name for comparison."""
    name = name.lower().strip()
    
    # Replace common variations
    replacements = {
        " limited": "",
        " ltd": "",
        " ltd.": "",
        " inc": "",
        " inc.": "",
        " incorporated": "",
        " co.": "",
        " co": "",
        " plc": "",
        " llc": "",
        " gmbh": "",
        " ab": "",
        " (uk)": "",
    }
    
    for old, new in replacements.items():
        name = name.replace(old, new)
    
    # Remove extra whitespace
    name = " ".join(name.split())
    
    return name


def _normalize_product_description(desc: str) -> str:
    """Normalize a product description for comparison."""
    desc = desc.lower().strip()
    
    # Remove common suffixes/prefixes
    replacements = {
        " ph eur": "",
        " ph. eur": "",
        " usp": "",
        " bp": "",
        " nf": "",
        "pharma grade": "",
        "pharmaceutical grade": "",
    }
    
    for old, new in replacements.items():
        desc = desc.replace(old, new)
    
    # Remove extra whitespace
    desc = " ".join(desc.split())
    
    return desc
