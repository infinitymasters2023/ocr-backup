"""
imei_reader.py — Integrated IMEI + Serial Number Extractor
===========================================================

Single file orchestrator.
Barcode scanning is outsourced to the external BarcodeReader module.
"""

from __future__ import annotations

import cv2
import numpy as np
import concurrent.futures
import os
import re
import time
from typing import TypedDict

from PIL import Image

# ── External Modules ──────────────────────────────────────────────────────────
from app.barcode_reader import BarcodeReader
from app.paddle_ocr_engine import extract_text_paddle

# ══════════════════════════════════════════════════════════════════════════════
# Constants & module-level objects
# ══════════════════════════════════════════════════════════════════════════════

MAX_IMAGE_DIM    = 800   # px — resize to fix 19-second lag and screen moire
OCR_TIMEOUT_SEC  = 30      # hard wall-clock cap on PaddleOCR

# ── OCR regex patterns (compiled once at import) ──────────────────────────────

# TYPE A / B / C: "IMEI1: 350984210075413" | "IMEI 351183471658723"
_RE_LABELED_IMEI = re.compile(r"IMEI\s*[12]?\s*[:(]?\s*(\d{14,16})", re.IGNORECASE)

# TYPE A / C: "PSN: 153673158E022265" | "SN: 10BF2U14LH0026D" | "S/N ..."
_RE_LABELED_SN   = re.compile(r"\bP?S[/\s]?N\s*[:\-]?\s*([A-Z0-9]{8,20})\b", re.IGNORECASE)

# Fallback: bare 15-16 digit block (Luhn-validated later)
_RE_BARE_DIGITS  = re.compile(r"\b(\d{14,16})\b")

# Last resort: mixed alphanumeric token (at least 1 letter + 1 digit)
_RE_BARE_SN      = re.compile(
    r"\b(?=[A-Z0-9]{10,20}\b)(?=[^A-Z]*[A-Z])(?=[^0-9]*[0-9])[A-Z0-9]{10,20}\b"
)

# EID = 32-digit number (iPhone screen noise — strip before matching)
_RE_EID          = re.compile(r"\b\d{32}\b")


# ══════════════════════════════════════════════════════════════════════════════
# Shared result type
# ══════════════════════════════════════════════════════════════════════════════

class ExtractionResult(TypedDict):
    imei:          list[str]
    serial_number: list[str]
    raw_text:      str
    source:        str
    elapsed_ms:    float


# ══════════════════════════════════════════════════════════════════════════════
# Pure helper functions (OCR specific)
# ══════════════════════════════════════════════════════════════════════════════

def _valid_imei(value: str) -> bool:
    """Luhn algorithm — O(15)."""
    if len(value) != 15 or not value.isdigit():
        return False
    total = 0
    for i, ch in enumerate(value[:14]):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return (10 - total % 10) % 10 == int(value[14])


def _elapsed_ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


# ══════════════════════════════════════════════════════════════════════════════
# ImeiReader  (top-level orchestrator)
# ══════════════════════════════════════════════════════════════════════════════

class ImeiReader:
    """
    Single entry-point for IMEI + SN extraction from any image type.
    """

    def __init__(self) -> None:
        self._barcode  = BarcodeReader()
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

    # ── Public API ────────────────────────────────────────────────────────────
    def read(
        self,
        image_path,
        *,
        skip_ocr_if_barcode_found: bool = True,
    ) -> ExtractionResult:

        t0 = time.perf_counter()
        print("🚀 ImeiReader.read() started (Direct OCR Mode)")

        pil_img = self._load_image(image_path, resize=True)
        
        # ── 1. BARCODE COMPLETELY SKIPPED ─────────────────────────────────────
        imei: set[str] = set()
        sn:   set[str] = set()
        print("⏭️  [1] Barcode scanning bypassed.")

        # ── 2. Direct OCR Execution ───────────────────────────────────────────
        print(f"🔍 [2] OCR Extracting Text …")
        raw_text = self._run_ocr(pil_img)

        source = "empty"
        if raw_text:
            new_imei, new_sn, source = _extract_all(raw_text)
            imei.update(new_imei)
            sn.update(new_sn)

        elapsed = _elapsed_ms(t0)
        print(f"✅ done — imei={imei}  sn={sn}  source={source}  {elapsed:.0f} ms")
        return _mk_result(imei, sn, raw_text, source, elapsed)

    # ── Image loading ─────────────────────────────────────────────────────────
    def _load_image(self, src, *, resize: bool = True) -> Image.Image:
        try:
            img = Image.open(src) if isinstance(src, (str, os.PathLike)) else src
            if not isinstance(img, Image.Image):
                raise TypeError(f"Expected PIL Image, got {type(img)}")
            if img.mode != "RGB":
                img = img.convert("RGB")
            if resize and max(img.size) > MAX_IMAGE_DIM:
                img = img.copy()
                img.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.LANCZOS)
                print(f"   📉 Resized to {img.size}")
            return img
        except Exception as exc:
            print(f"❌ Image load failed: {exc}")
            raise

    # ── Barcode (safe wrapper) ────────────────────────────────────────────────
    def _safe_barcode(self, img: Image.Image) -> dict:
        try:
            return self._barcode.read(img) or {}
        except Exception as exc:
            print(f"⚠️  Barcode error: {exc}")
            return {}

    # ── OCR (Direct execution without Thread Deadlocks) ───────────────────────
    def _run_ocr(self, img: Image.Image) -> str:
        print("   ⏳ Running PaddleOCR...")
        try:
            # Seedha PIL Image bhej rahe hain taaki paddle_ocr_engine crash na ho
            ocr_data = extract_text_paddle(img)
        except Exception as exc:
            print(f"❌ PaddleOCR crashed with error: {exc}")
            return ""

        # Debug ke liye dekhne ki engine ne kya diya
        print(f"   🔍 Engine Raw Output length: {len(ocr_data) if ocr_data else 0}")

        if not ocr_data:
            print("❌ OCR completed but returned empty data.")
            return ""

        # Safe extraction
        text = " ".join(item.get("text", "").upper() for item in ocr_data)
        print(f"   📄 OCR Final Read Text: {text[:250]}")
        return text

    def __del__(self) -> None:
        self._executor.shutdown(wait=False)


# ══════════════════════════════════════════════════════════════════════════════
# OCR extraction pipeline
# ══════════════════════════════════════════════════════════════════════════════

def _extract_all(text: str) -> tuple[list[str], list[str], str]:
    imei: list[str] = []
    sn:   list[str] = []

    # Strip EID noise
    clean = _RE_EID.sub(" ", text)

    # ── 1. Labeled IMEI ───────────────────────────────────────────────────────
    for m in _RE_LABELED_IMEI.finditer(clean):
        c = m.group(1)[:15]
        if _valid_imei(c) and c not in imei:
            imei.append(c)

    # ── 2. Bare digits ────────────────────────────────────────────────────────
    if not imei:
        for m in _RE_BARE_DIGITS.finditer(clean):
            c = m.group(1)[:15]
            if _valid_imei(c) and c not in imei:
                imei.append(c)

    # ── 3. Labeled SN ─────────────────────────────────────────────────────────
    for m in _RE_LABELED_SN.finditer(clean):
        tok = m.group(1).upper()
        if not _valid_imei(tok) and tok not in sn:
            sn.append(tok)

    # ── 4. Bare alphanumeric SN ───────────────────────────────────────────────
    if not sn:
        for tok in _RE_BARE_SN.findall(clean):
            if not _valid_imei(tok) and tok not in sn:
                sn.append(tok)

    if imei and _RE_LABELED_IMEI.search(clean):
        source = "ocr_labeled"
    elif imei:
        source = "ocr_bare"
    else:
        source = "empty"

    return imei, sn, source


def _mk_result(
    imei: set[str], sn: set[str],
    raw_text: str, source: str, elapsed: float,
) -> ExtractionResult:
    return {
        "imei":          list(imei),
        "serial_number": list(sn),
        "raw_text":      raw_text,
        "source":        source,
        "elapsed_ms":    round(elapsed, 1),
    }


# ══════════════════════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python imei_reader.py <image> [image2 ...]")
        sys.exit(1)

    reader = ImeiReader()

    for path in sys.argv[1:]:
        print(f"\n{'='*60}\nFile: {path}\n{'='*60}")
        try:
            res = reader.read(path)
            print(f"  IMEI:          {res['imei']}")
            print(f"  Serial #s:     {res['serial_number']}")
            print(f"  Source:        {res['source']}")
            print(f"  Time:          {res['elapsed_ms']} ms")
        except Exception as e:
            print(f"  ERROR: {e}")