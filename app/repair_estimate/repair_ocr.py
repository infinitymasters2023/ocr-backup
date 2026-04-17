"""
repair_ocr.py  —  Repair-Estimate-Specific OCR Wrapper
=======================================================
Thin wrapper that provides ``repair_estimate_ocr(file_path) → str``
specifically tuned for repair estimate documents.

- PDFs: PyMuPDF native text first (100% accurate for digital PDFs)
- Images: Calls ``ocr_enhancer.enhanced_ocr_extract()``
- Provides ``repair_estimate_ocr_lines()`` for parsers expecting a list

**100% additive** — does NOT modify any existing file.
"""

from __future__ import annotations

import os
import logging
from typing import List

logger = logging.getLogger(__name__)


def repair_estimate_ocr(file_path: str) -> str:
    """
    High-accuracy OCR extraction tuned for repair estimate documents.

    Handles:
    - Digital PDFs (PyMuPDF native text — instant, 100% accurate)
    - Scanned PDFs (render → enhanced image OCR)
    - JPEG/PNG images from phone cameras (multi-pass enhanced OCR)

    Parameters
    ----------
    file_path : str
        Path to the image or PDF file.

    Returns
    -------
    str — extracted text (multiline)
    """
    from app.ocr_enhancer import enhanced_ocr_extract

    return enhanced_ocr_extract(
        file_path,
        use_easyocr_fallback=True,
        min_quality_for_skip_easyocr=80.0,
    )


def repair_estimate_ocr_lines(file_path: str) -> List[str]:
    """
    Same as ``repair_estimate_ocr()`` but returns a list of non-empty lines.
    Useful for parsers that expect ``list[str]``.
    """
    text = repair_estimate_ocr(file_path)
    return [ln.strip() for ln in text.splitlines() if ln.strip()]
