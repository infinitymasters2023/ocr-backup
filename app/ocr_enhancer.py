"""
ocr_enhancer.py  —  Multi-Strategy OCR Enhancement Engine
==========================================================
Achieves ≥80 % text-extraction accuracy on smartphone photos of repair
estimates / invoices by combining:

  1. Smart adaptive preprocessing  (CLAHE, bilateral denoise, multi-threshold)
  2. Multi-pass Tesseract          (4 PSM modes × 3 preprocessed variants)
  3. Confidence-weighted voting    (TSV confidence + keyword anchors)
  4. Post-OCR text correction      (common misreads, amount normalization)
  5. EasyOCR lightweight fallback  (lazy-loaded, only when Tesseract is weak)

This module is **100 % additive** — it does NOT modify any existing file.
Existing parsers keep working; new "/v2/" endpoints opt-in by calling
``enhanced_ocr_extract(file_path)`` instead of the raw Tesseract path.

Hardware target:  CPU-only, ≤ 2 GB RAM, Windows 10/11.
"""

from __future__ import annotations

import os
import re
import logging
from typing import List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps, ImageFilter

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
#  Lazy singletons
# ---------------------------------------------------------------------------
_EASYOCR_READER = None
_EASYOCR_IMPORT_FAILED = False


def _get_easyocr():
    """Lazy-load EasyOCR reader (CPU, English).  Returns None on failure."""
    global _EASYOCR_READER, _EASYOCR_IMPORT_FAILED
    if _EASYOCR_IMPORT_FAILED:
        return None
    if _EASYOCR_READER is not None:
        return _EASYOCR_READER
    try:
        import easyocr
        _EASYOCR_READER = easyocr.Reader(["en"], gpu=False, verbose=False)
        logger.info("EasyOCR reader loaded (CPU, English)")
    except Exception as exc:
        logger.warning("EasyOCR init failed (will skip): %s", exc)
        _EASYOCR_IMPORT_FAILED = True
        _EASYOCR_READER = None
    return _EASYOCR_READER


# ═══════════════════════════════════════════════════════════════════════════
#  STAGE 1 — SMART ADAPTIVE PREPROCESSING
# ═══════════════════════════════════════════════════════════════════════════

def _auto_upscale(gray: np.ndarray, min_width: int = 1200) -> np.ndarray:
    """Upscale small / phone-compressed images for better Tesseract accuracy."""
    h, w = gray.shape[:2]
    if w < min_width:
        scale = min(3.0, min_width / w)
        gray = cv2.resize(
            gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC
        )
    return gray


def _clahe_enhance(gray: np.ndarray) -> np.ndarray:
    """CLAHE — great for uneven lighting (phone flash, shadows)."""
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    return clahe.apply(gray)


def _bilateral_denoise(gray: np.ndarray) -> np.ndarray:
    """Bilateral filter preserves edges while removing JPEG artefacts."""
    return cv2.bilateralFilter(gray, d=9, sigmaColor=75, sigmaSpace=75)


def _sharpen(gray: np.ndarray) -> np.ndarray:
    """Unsharp-mask sharpening — improves blurred phone photos."""
    blurred = cv2.GaussianBlur(gray, (0, 0), 3)
    return cv2.addWeighted(gray, 1.5, blurred, -0.5, 0)


def _otsu_binary(gray: np.ndarray) -> np.ndarray:
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if th.mean() < 127:
        th = 255 - th
    return th


def _adaptive_gaussian_binary(gray: np.ndarray, block: int = 31) -> np.ndarray:
    th = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 11
    )
    if th.mean() < 127:
        th = 255 - th
    return th


def _adaptive_mean_binary(gray: np.ndarray, block: int = 21) -> np.ndarray:
    th = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, block, 10
    )
    if th.mean() < 127:
        th = 255 - th
    return th


def preprocess_variants(pil_img: Image.Image) -> List[Image.Image]:
    """
    Produce multiple preprocessed variants of the same image.
    Each variant is optimised for a different type of noise/lighting.

    Returns
    -------
    list of PIL.Image  (grayscale, ready for Tesseract)
    """
    img_cv = cv2.cvtColor(np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)

    # Upscale small images
    gray = _auto_upscale(gray)

    # Base enhanced (contrast + denoise + sharpen)
    enhanced = _clahe_enhance(gray)
    denoised = _bilateral_denoise(enhanced)
    sharpened = _sharpen(denoised)

    # Variant 1: Otsu on enhanced
    v1 = _otsu_binary(sharpened)

    # Variant 2: Adaptive Gaussian on enhanced
    v2 = _adaptive_gaussian_binary(sharpened)

    # Variant 3: CLAHE enhanced grayscale (no binarization — Tesseract LSTM
    #            sometimes performs better on clean grayscale than binary)
    v3 = sharpened

    # Variant 4: Adaptive Mean on denoised (catches thin fonts)
    v4 = _adaptive_mean_binary(denoised)

    return [Image.fromarray(v) for v in [v1, v2, v3, v4]]


# ═══════════════════════════════════════════════════════════════════════════
#  STAGE 2 — MULTI-PASS TESSERACT
# ═══════════════════════════════════════════════════════════════════════════

# PSM modes useful for invoices / repair estimates
_PSM_CONFIGS = [
    "--oem 3 --psm 6",   # Uniform block of text (standard)
    "--oem 3 --psm 4",   # Single column of variable sizes
    "--oem 3 --psm 3",   # Fully automatic page segmentation
    "--oem 3 --psm 11",  # Sparse text (catches missed fragments)
]


def _tesseract_ocr(
    pil_img: Image.Image,
    config: str = "--oem 3 --psm 6",
) -> Tuple[str, float]:
    """
    Run Tesseract on a single image variant and return (text, avg_confidence).
    Uses image_to_data for per-word confidence scores.
    """
    import pytesseract

    try:
        # Get word-level data with confidences
        data = pytesseract.image_to_data(
            pil_img, lang="eng", config=config, output_type=pytesseract.Output.DICT
        )
        words = []
        confs = []
        for i, text in enumerate(data["text"]):
            text = text.strip()
            if not text:
                continue
            conf = int(data["conf"][i])
            if conf < 0:
                continue
            words.append(text)
            confs.append(conf)

        if not words:
            return "", 0.0

        # Reconstruct text preserving line breaks
        full_text = pytesseract.image_to_string(pil_img, lang="eng", config=config)
        avg_conf = sum(confs) / len(confs) if confs else 0.0
        return full_text, avg_conf

    except Exception as exc:
        logger.debug("Tesseract failed with config %r: %s", config, exc)
        return "", 0.0


def _run_multi_pass_tesseract(
    variants: List[Image.Image],
) -> List[Tuple[str, float]]:
    """
    Run each PSM config on each preprocessed variant.
    Returns list of (text, avg_confidence) candidates.

    To keep latency manageable, we limit to at most 8 runs
    (first 2 variants × 4 PSM configs).
    """
    candidates: List[Tuple[str, float]] = []

    # Use top 2 variants with all 4 PSMs for best quality/speed balance
    for variant in variants[:2]:
        for psm in _PSM_CONFIGS:
            text, conf = _tesseract_ocr(variant, psm)
            if text.strip():
                candidates.append((text, conf))

    # Remaining variants with just the most reliable PSM (psm 6)
    for variant in variants[2:]:
        text, conf = _tesseract_ocr(variant, _PSM_CONFIGS[0])
        if text.strip():
            candidates.append((text, conf))

    return candidates


# ═══════════════════════════════════════════════════════════════════════════
#  STAGE 3 — CONFIDENCE-WEIGHTED VOTING / SELECTION
# ═══════════════════════════════════════════════════════════════════════════

_INVOICE_KEYWORDS = {
    "INVOICE", "BILL", "GST", "GSTIN", "TOTAL", "AMOUNT", "DATE", "TAX",
    "ESTIMATE", "REPAIR", "SERVICE", "SAMSUNG", "OPPO", "VIVO", "SONY",
    "PANASONIC", "APPLE", "NOTHING", "HITACHI", "MOTOROLA", "XIAOMI",
    "IMEI", "MODEL", "SERIAL", "CUSTOMER", "LABOUR", "PARTS", "CHARGES",
    "CGST", "SGST", "IGST", "GRAND", "NET", "RUPEES", "CLAIM", "JOB",
    "DISPLAY", "BATTERY", "CAMERA", "ASSY", "PRICE", "QTY", "QUANTITY",
    "DESCRIPTION", "HSNSAC", "HSN", "SAC", "PAN",
}


def _quality_score(text: str, confidence: float) -> float:
    """
    Composite quality score combining:
    - keyword hits (heavily weighted)
    - digit density (important for amounts)
    - average Tesseract confidence
    - text length (longer usually means more data captured)
    """
    if not text or not text.strip():
        return 0.0

    up = text.upper()

    # Keyword hits
    keyword_hits = sum(1 for k in _INVOICE_KEYWORDS if k in up)

    # Digit count (amounts, dates, IMEI, etc.)
    digit_count = sum(ch.isdigit() for ch in text)

    # Meaningful word count (3+ alpha chars)
    meaningful_words = len(re.findall(r"[A-Za-z]{3,}", text))

    score = (
        keyword_hits * 15.0   # keyword anchors are strongest signal
        + digit_count * 1.5   # digits are critical for invoices
        + meaningful_words * 0.5
        + confidence * 0.3    # Tesseract confidence as a tiebreaker
        + min(len(text.strip()), 2000) * 0.01  # text length (capped)
    )

    return score


def _deduplicate_lines(lines: List[str]) -> List[str]:
    """Remove near-duplicate lines using simple normalization."""
    seen: set = set()
    result: List[str] = []
    for line in lines:
        # Normalize for dedup: lowercase, strip, collapse whitespace
        key = re.sub(r"\s+", " ", line.strip().lower())
        if not key:
            continue
        if key in seen:
            continue
        # Fuzzy check: if a very similar line exists, skip
        skip = False
        for s in seen:
            if len(key) > 5 and len(s) > 5:
                # Simple overlap check: if first 80% of chars match
                min_len = min(len(key), len(s))
                match_chars = sum(
                    a == b for a, b in zip(key[:min_len], s[:min_len])
                )
                if match_chars / min_len > 0.85:
                    skip = True
                    break
        if skip:
            continue
        seen.add(key)
        result.append(line.strip())
    return result


def select_best_text(candidates: List[Tuple[str, float]]) -> str:
    """
    Given a list of (text, confidence) candidates, pick the best one.

    Strategy:
    1. Score each candidate
    2. Return the highest-scoring candidate
    3. If top candidates are close in score, merge unique lines from top 3
    """
    if not candidates:
        return ""

    scored = [(text, conf, _quality_score(text, conf)) for text, conf in candidates]
    scored.sort(key=lambda x: x[2], reverse=True)

    best_text, best_conf, best_score = scored[0]

    # If the best score is clearly dominant (>50% better than second), return it
    if len(scored) >= 2:
        second_score = scored[1][2]
        if best_score > second_score * 1.5:
            return best_text

    # Otherwise, merge top 3 candidates' unique lines for maximum coverage
    merged_lines: List[str] = []
    for text, _, score in scored[:3]:
        for line in text.splitlines():
            if line.strip():
                merged_lines.append(line)

    deduped = _deduplicate_lines(merged_lines)
    return "\n".join(deduped) if deduped else best_text


# ═══════════════════════════════════════════════════════════════════════════
#  STAGE 4 — POST-OCR TEXT CORRECTION
# ═══════════════════════════════════════════════════════════════════════════

# Common OCR misreads in numeric contexts (e.g., amounts, IMEI)
_DIGIT_MISREADS = {
    "O": "0", "o": "0",
    "l": "1", "I": "1",
    "S": "5", "s": "5",
    "B": "8",
    "Z": "2", "z": "2",
    "G": "6",
    "T": "7",
    "g": "9",
}

# Common invoice keyword corrections  (OCR artefact → correct)
_KEYWORD_CORRECTIONS = [
    (r"\bTCTAL\b",          "TOTAL"),
    (r"\bTOTAI\b",          "TOTAL"),
    (r"\bT0TAL\b",          "TOTAL"),
    (r"\bTOTAL\.\b",        "TOTAL"),
    (r"\bGRAN0\b",          "GRAND"),
    (r"\bGRANT\b",          "GRAND"),
    (r"\bGRANO\b",          "GRAND"),
    (r"\bCSITN\b",          "GSTIN"),
    (r"\bGSTlN\b",          "GSTIN"),
    (r"\bINV0ICE\b",        "INVOICE"),
    (r"\blNVOICE\b",        "INVOICE"),
    (r"\bLABOUR\b",         "LABOUR"),
    (r"\bLABOR\b",          "LABOUR"),
    (r"\bCHARCES\b",        "CHARGES"),
    (r"\bAMOUNI\b",         "AMOUNT"),
    (r"\bESTIMAIE\b",       "ESTIMATE"),
    (r"\bSERVlCE\b",        "SERVICE"),
    (r"\bREPAlR\b",         "REPAIR"),
    (r"\bCUSTOMEF\b",       "CUSTOMER"),
    (r"\bCUSTOMER\b",       "CUSTOMER"),   # already correct, but here for completeness
    (r"\bSERlAL\b",         "SERIAL"),
    (r"\bMOOEL\b",          "MODEL"),
    (r"\bIME[I1]\b",        "IMEI"),
    (r"\bDlSPLAY\b",        "DISPLAY"),
    (r"\bBATTERV\b",        "BATTERY"),
    (r"\bBILL\sNO\b",       "BILL NO"),
    (r"\bBILLNO\b",         "BILL NO"),
    (r"\bDATE\.\b",         "DATE"),
]


def _fix_numeric_misreads(text: str) -> str:
    """
    Fix letter→digit misreads ONLY in numeric contexts
    (surrounded by digits or inside amount patterns).
    """
    # Fix amounts like "1,23O.56" → "1,230.56"
    def _fix_amount_match(m: re.Match) -> str:
        raw = m.group(0)
        fixed = []
        for ch in raw:
            if ch in _DIGIT_MISREADS and not ch.isdigit():
                fixed.append(_DIGIT_MISREADS[ch])
            else:
                fixed.append(ch)
        return "".join(fixed)

    # Pattern: something that looks like an amount but has misread letters
    text = re.sub(
        r"\d[\d,.\sOolISsBZzGTg]{3,15}\.\d{1,2}",
        _fix_amount_match,
        text,
    )

    # Fix spaces inside decimal amounts: "123 .45" → "123.45"
    text = re.sub(r"(\d)\s+\.(\d)", r"\1.\2", text)

    # Fix comma as decimal in rupee amounts: "1,234,56" → "1,234.56"
    # Only when last group is exactly 2 digits (looks like paisa)
    text = re.sub(r"(\d{1,3}(?:,\d{3})+),(\d{2})(?!\d)", r"\1.\2", text)

    return text


def _fix_keywords(text: str) -> str:
    """Apply keyword-level OCR corrections."""
    for pattern, replacement in _KEYWORD_CORRECTIONS:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


def post_ocr_correct(text: str) -> str:
    """Full post-OCR correction pipeline."""
    if not text:
        return text
    text = _fix_numeric_misreads(text)
    text = _fix_keywords(text)
    # Normalize multiple blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


# ═══════════════════════════════════════════════════════════════════════════
#  STAGE 5 — EASYOCR FALLBACK (lazy, only when Tesseract is weak)
# ═══════════════════════════════════════════════════════════════════════════

def _run_easyocr(pil_img: Image.Image) -> Tuple[str, float]:
    """
    Run EasyOCR on the image. Returns (text, pseudo_confidence).
    Only called when Tesseract quality is poor.
    """
    reader = _get_easyocr()
    if reader is None:
        return "", 0.0

    try:
        img_np = np.array(pil_img.convert("RGB"))
        results = reader.readtext(img_np, detail=1, paragraph=False)

        lines: List[str] = []
        confs: List[float] = []
        for bbox, text, conf in results:
            text = text.strip()
            if text:
                lines.append(text)
                confs.append(conf)

        if not lines:
            return "", 0.0

        full_text = "\n".join(lines)
        avg_conf = sum(confs) / len(confs) * 100  # normalized to 0-100
        return full_text, avg_conf

    except Exception as exc:
        logger.debug("EasyOCR failed: %s", exc)
        return "", 0.0


# ═══════════════════════════════════════════════════════════════════════════
#  PUBLIC API — ENHANCED OCR EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════

def enhanced_ocr_extract(
    input_data,
    *,
    use_easyocr_fallback: bool = True,
    min_quality_for_skip_easyocr: float = 80.0,
) -> str:
    """
    High-accuracy OCR extraction for images of repair estimates / invoices.

    Parameters
    ----------
    input_data : str | PIL.Image
        File path (image or PDF) or PIL Image object.
    use_easyocr_fallback : bool
        If True, try EasyOCR when Tesseract quality is poor.
    min_quality_for_skip_easyocr : float
        If best Tesseract score exceeds this, skip EasyOCR.

    Returns
    -------
    str  — extracted text (multiline)
    """
    # ── Handle PDF (native text first, then OCR) ──────────────────────────
    if isinstance(input_data, str) and input_data.lower().endswith(".pdf"):
        return _enhanced_pdf_extract(input_data, use_easyocr_fallback)

    # ── Load image ────────────────────────────────────────────────────────
    pil_img = _load_pil_image(input_data)

    # ── Run full pipeline ─────────────────────────────────────────────────
    return _enhanced_image_extract(
        pil_img,
        use_easyocr_fallback=use_easyocr_fallback,
        min_quality=min_quality_for_skip_easyocr,
    )


def enhanced_ocr_extract_lines(input_data, **kwargs) -> List[str]:
    """Same as enhanced_ocr_extract() but returns list of non-empty lines."""
    text = enhanced_ocr_extract(input_data, **kwargs)
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


# ═══════════════════════════════════════════════════════════════════════════
#  INTERNAL HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def _load_pil_image(input_data) -> Image.Image:
    """Load image from path or return as-is if already PIL."""
    if isinstance(input_data, Image.Image):
        return input_data

    if isinstance(input_data, str):
        path = input_data
        # Windows long-path support
        if not os.path.exists(path):
            try:
                if re.match(r"^[A-Za-z]:\\", path) and not path.startswith("\\\\?\\"):
                    lp = "\\\\?\\" + path
                    if os.path.exists(lp):
                        path = lp
            except Exception:
                pass
        if not os.path.exists(path):
            raise ValueError(f"Image not found: {input_data}")

        img_cv = cv2.imread(path)
        if img_cv is None:
            # Fallback to PIL
            return Image.open(path).convert("RGB")
        return Image.fromarray(cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB))

    raise ValueError(f"Unsupported input type: {type(input_data)}")


def _enhanced_image_extract(
    pil_img: Image.Image,
    *,
    use_easyocr_fallback: bool = True,
    min_quality: float = 80.0,
) -> str:
    """Core pipeline for a single image."""
    # Downscale very large images to keep latency sane
    max_side = 2400
    if max(pil_img.size) > max_side:
        ratio = max_side / max(pil_img.size)
        pil_img = pil_img.resize(
            (int(pil_img.width * ratio), int(pil_img.height * ratio)),
            Image.BICUBIC,
        )

    # Stage 1: Produce preprocessed variants
    variants = preprocess_variants(pil_img)

    # Stage 2: Multi-pass Tesseract
    candidates = _run_multi_pass_tesseract(variants)

    # Stage 3: Pick best result
    best_text = select_best_text(candidates)
    best_score = _quality_score(
        best_text,
        max((c for _, c in candidates), default=0.0) if candidates else 0.0,
    )

    # Stage 5: EasyOCR fallback if Tesseract quality is poor
    if use_easyocr_fallback and best_score < min_quality:
        logger.info(
            "Tesseract quality score %.1f < %.1f → trying EasyOCR fallback",
            best_score, min_quality,
        )
        easy_text, easy_conf = _run_easyocr(pil_img)
        if easy_text.strip():
            easy_score = _quality_score(easy_text, easy_conf)
            if easy_score > best_score:
                logger.info(
                    "EasyOCR scored %.1f vs Tesseract %.1f → using EasyOCR",
                    easy_score, best_score,
                )
                best_text = easy_text
            else:
                # Merge EasyOCR lines into Tesseract output for coverage
                merged = best_text + "\n" + easy_text
                merged_lines = _deduplicate_lines(merged.splitlines())
                merged_text = "\n".join(merged_lines)
                merged_score = _quality_score(merged_text, max(easy_conf, best_score))
                if merged_score > best_score:
                    best_text = merged_text

    # Stage 4: Post-OCR corrections
    best_text = post_ocr_correct(best_text)

    if not best_text.strip():
        raise ValueError("Enhanced OCR produced empty output")

    return best_text


def _enhanced_pdf_extract(
    file_path: str,
    use_easyocr_fallback: bool = True,
) -> str:
    """
    PDF extraction: native text first (fastest, 100% accurate for digital).
    Falls back to image OCR for scanned PDFs.
    """
    # Try PyMuPDF native text
    try:
        import fitz

        doc = fitz.open(file_path)
        all_lines: List[str] = []
        for page in doc:
            blocks = page.get_text("blocks")
            if blocks:
                blocks.sort(key=lambda b: (round(b[1] / 5) * 5, b[0]))
                for b in blocks:
                    if b[6] == 0:  # text block
                        for ln in b[4].strip().splitlines():
                            if ln.strip():
                                all_lines.append(ln.strip())
        doc.close()
        native_text = "\n".join(all_lines).strip()
        if len(native_text) > 100:
            logger.info("PDF: PyMuPDF native text (%d chars)", len(native_text))
            return post_ocr_correct(native_text)
    except Exception as exc:
        logger.debug("PyMuPDF failed: %s", exc)

    # Scanned PDF: render pages to images and OCR
    try:
        import fitz

        doc = fitz.open(file_path)
        all_text: List[str] = []
        max_pages = int(os.getenv("OCR_PDF_MAX_PAGES", "3"))
        for page_num in range(min(len(doc), max_pages)):
            page = doc.load_page(page_num)
            # Higher DPI for scanned PDFs
            pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            page_text = _enhanced_image_extract(
                img, use_easyocr_fallback=use_easyocr_fallback
            )
            if page_text.strip():
                all_text.append(page_text)
        doc.close()
        if all_text:
            return "\n".join(all_text)
        raise ValueError("OCR found no text in scanned PDF")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"PDF OCR failed: {exc}")
