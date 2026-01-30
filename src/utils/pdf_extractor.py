"""
PDF Extraction Utility
Handles extraction of text and tables from PDF documents.
Supports both text-based PDFs and scanned images via OCR.
"""

import os
import re
from typing import Tuple, Optional
from pathlib import Path

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

try:
    from PIL import Image
    import pytesseract
except ImportError:
    Image = None
    pytesseract = None


def extract_text_from_pdf(pdf_path: str) -> Tuple[str, float, str]:
    """
    Extract text from a PDF file.
    
    Args:
        pdf_path: Path to the PDF file
        
    Returns:
        Tuple of (extracted_text, confidence_score, quality_assessment)
    """
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")
    
    if fitz is None:
        raise ImportError("PyMuPDF (fitz) is required. Install with: pip install pymupdf")
    
    doc = fitz.open(pdf_path)
    full_text = ""
    confidence = 1.0
    quality = "excellent"
    
    for page_num, page in enumerate(doc):
        # First, try direct text extraction
        text = page.get_text("text")
        
        if text.strip():
            full_text += text + "\n"
        else:
            # Fall back to OCR for image-based pages
            confidence, quality, ocr_text = _ocr_page(page)
            full_text += ocr_text + "\n"
    
    doc.close()
    
    # Assess quality based on text characteristics
    if len(full_text.strip()) < 100:
        quality = "poor"
        confidence = 0.5
    elif _has_ocr_artifacts(full_text):
        quality = "acceptable"
        confidence = 0.75
    
    return full_text, confidence, quality


def _ocr_page(page) -> Tuple[float, str, str]:
    """
    Perform OCR on a PDF page.
    
    Args:
        page: PyMuPDF page object
        
    Returns:
        Tuple of (confidence, quality, text)
    """
    if pytesseract is None or Image is None:
        return 0.5, "poor", "[OCR not available - install pytesseract]"
    
    try:
        # Convert page to image
        pix = page.get_pixmap(dpi=300)
        img_data = pix.tobytes("png")
        
        # Create PIL Image
        from io import BytesIO
        img = Image.open(BytesIO(img_data))
        
        # Check for rotation and correct if needed
        img = _detect_and_correct_rotation(img)
        
        # Perform OCR
        text = pytesseract.image_to_string(img, config='--psm 6')
        
        # Calculate confidence based on OCR data
        ocr_data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
        confidences = [int(c) for c in ocr_data['conf'] if int(c) > 0]
        avg_confidence = sum(confidences) / len(confidences) if confidences else 50
        
        confidence = avg_confidence / 100.0
        quality = "good" if confidence > 0.85 else "acceptable" if confidence > 0.7 else "poor"
        
        return confidence, quality, text
        
    except Exception as e:
        return 0.5, "poor", f"[OCR failed: {str(e)}]"


def _detect_and_correct_rotation(img: "Image.Image") -> "Image.Image":
    """
    Detect and correct image rotation using Tesseract OSD.
    
    Args:
        img: PIL Image
        
    Returns:
        Corrected PIL Image
    """
    if pytesseract is None:
        return img
    
    try:
        osd = pytesseract.image_to_osd(img, output_type=pytesseract.Output.DICT)
        rotation = osd.get('rotate', 0)
        
        if rotation != 0:
            img = img.rotate(-rotation, expand=True)
            
    except Exception:
        pass  # OSD may fail on some images
    
    return img


def _has_ocr_artifacts(text: str) -> bool:
    """
    Check if text contains common OCR artifacts.
    
    Args:
        text: Extracted text
        
    Returns:
        True if artifacts detected
    """
    artifacts = [
        r'[|]',  # Pipe characters often from misread lines
        r'[0O]{3,}',  # Repeated zeros/Os
        r'[1Il]{4,}',  # Confused 1/I/l
        r'\s{4,}',  # Excessive spaces
    ]
    
    for pattern in artifacts:
        if re.search(pattern, text):
            return True
    
    return False


def get_document_info(pdf_path: str) -> dict:
    """
    Get metadata about a PDF document.
    
    Args:
        pdf_path: Path to PDF file
        
    Returns:
        Dictionary with file info
    """
    path = Path(pdf_path)
    
    info = {
        "filename": path.name,
        "file_size_kb": round(path.stat().st_size / 1024, 1),
        "page_count": 0,
        "document_quality": "unknown"
    }
    
    if fitz:
        try:
            doc = fitz.open(pdf_path)
            info["page_count"] = len(doc)
            doc.close()
        except Exception:
            pass
    
    return info
