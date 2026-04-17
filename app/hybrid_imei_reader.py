"""
imei_reader.py — Integrated IMEI + Serial Number Extractor
===========================================================

Single file, zero external app imports.
Drop-in replacement for the old hybrid_imei_reader.py + barcode_reader.py combo.

Architecture
------------

  ┌─────────────────────────────────────────────────────┐
  │                   ImeiReader.read()                 │
  │                                                     │
  │  ① _load_image()   — load once, resize if needed   │
  │        │                                            │
  │  ② BarcodeReader.read()  — pyzbar + dmtx + OpenCV  │
  │        │                                            │
  │        ├─ IMEI found? ──► return immediately        │
  │        │                  (OCR skipped entirely)    │
  │        │                                            │
  │  ③ PaddleOCR  (threaded, hard timeout)             │
  │        │                                            │
  │  ④ _extract_all()  — type-aware regex pipeline     │
  │        ├─ Priority 1: Labeled  IMEI1:/IMEI2: text  │
  │        ├─ Priority 2: Bare Luhn-valid 15-digit      │
  │        ├─ Priority 3: Labeled  PSN:/SN: token       │
  │        └─ Priority 4: Bare alphanumeric SN          │
  └─────────────────────────────────────────────────────┘

Real-world image types handled
-------------------------------
  TYPE A  *#06# / dialpad dialog   → IMEI1/IMEI2/PSN text, no barcode
  TYPE B  iPhone Share Identifiers → IMEI text + EID (ignored) + barcodes
  TYPE C  Android IMEI dialog      → IMEI1/IMEI2 text + SN + barcodes
  TYPE D  Physical box / label     → barcode primary, OCR fallback
"""

from __future__ import annotations

import concurrent.futures
import io
import os
import re
import time
from typing import NamedTuple, TypedDict

import cv2
import numpy as np
from PIL import Image

# ── PaddleOCR engine (your existing module) ───────────────────────────────────
from app.paddle_ocr_engine import extract_text_paddle

# ── Optional barcode libraries ────────────────────────────────────────────────
try:
    from pyzbar.pyzbar import decode as _pyzbar_decode
    PYZBAR_OK = True
except Exception as e:
    _pyzbar_decode = None
    PYZBAR_OK = False
    print(f"[WARN] pyzbar not available: {e}")

try:
    from pylibdmtx.pylibdmtx import decode as _dmtx_decode
    DMTX_OK = True
except Exception:
    _dmtx_decode = None
    DMTX_OK = False

try:
    from pdf2image import convert_from_path, convert_from_bytes
    PDF2IMAGE_OK = True
except Exception:
    PDF2IMAGE_OK = False

try:
    import pypdfium2 as pdfium
    PDFIUM_OK = True
except Exception:
    PDFIUM_OK = False


# ══════════════════════════════════════════════════════════════════════════════
# Constants & module-level objects
# ══════════════════════════════════════════════════════════════════════════════

MAX_IMAGE_DIM    = 1024   # px — resize only if larger
OCR_TIMEOUT_SEC  = 8      # hard wall-clock cap on PaddleOCR

_SHARPEN_KERNEL  = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
_FALLBACK_SCALES = [1.5, 2.0, 3.0]   # 0.75 removed — shrinking hurts barcode decode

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
    source:        str    # "barcode" | "ocr_labeled" | "ocr_bare" | "empty"
    elapsed_ms:    float


# ══════════════════════════════════════════════════════════════════════════════
# Internal image-bundle (pre-processing done ONCE, shared by all engines)
# ══════════════════════════════════════════════════════════════════════════════

class _ImgBundle(NamedTuple):
    original_bgr: np.ndarray
    gray:         np.ndarray   # plain grayscale
    enhanced:     np.ndarray   # CLAHE
    sharpened:    np.ndarray   # CLAHE + sharpen
    adaptive:     np.ndarray   # adaptive threshold
    otsu:         np.ndarray   # Otsu threshold
    inverted:     np.ndarray   # bitwise_not(gray)
    pil_gray:     Image.Image  # PIL gray — for pyzbar / dmtx


def _build_bundle(bgr: np.ndarray, clahe: cv2.CLAHE) -> _ImgBundle:
    gray     = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    enhanced = clahe.apply(gray)
    sharp    = cv2.filter2D(enhanced, -1, _SHARPEN_KERNEL)
    adaptive = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
    )
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    inv     = cv2.bitwise_not(gray)
    return _ImgBundle(bgr, gray, enhanced, sharp, adaptive, otsu, inv, Image.fromarray(gray))


# ══════════════════════════════════════════════════════════════════════════════
# Pure helper functions (module-level — no self, easy to unit-test)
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


def _looks_like_serial(val: str) -> bool:
    s = val.strip()
    return 6 <= len(s) <= 30 and s.isalnum() and not s.isdigit()


def _elapsed_ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


def _parse_qr_data(raw: str) -> dict:
    result: dict = {"raw": raw}
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        for sep in ("=", ":"):
            if sep in line:
                k, _, v = line.partition(sep)
                k, v = k.strip(), v.strip()
                if k:
                    result[k] = v
                break
    return result


def _rotate_bgr(img: np.ndarray, angle: int) -> np.ndarray:
    if angle == 90:  return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if angle == 180: return cv2.rotate(img, cv2.ROTATE_180)
    if angle == 270: return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def _dedup_raw(results: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in results:
        k = (r["type"], r["value"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def _has_imei(results: list[dict]) -> bool:
    return any(_valid_imei(r["value"]) for r in results)


# ══════════════════════════════════════════════════════════════════════════════
# BarcodeReader  (integrated — no external app.barcode_reader import needed)
# ══════════════════════════════════════════════════════════════════════════════

class BarcodeReader:
    """
    Fast barcode / QR reader.  One instance per process — reuses CLAHE + QR
    detector objects across calls.

    Engines (early-exit as soon as IMEI found):
      1. pyzbar      – CODE128, CODE39, EAN, UPC, ITF, QR, PDF417 …
      2. pylibdmtx   – Data Matrix
      3. OpenCV       – QR codes (robust fallback)
    """

    def __init__(self) -> None:
        self._cv_qr = cv2.QRCodeDetector()
        self._clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))

    # ── Public ────────────────────────────────────────────────────────────────
    def read(self, image_input, source_label: str = "") -> dict:
        raw = self._route(image_input, source_label)
        return self._classify(raw)

    def decode_invoice_qr(self, file_path: str) -> dict | None:
        try:
            if file_path.lower().endswith(".pdf"):
                for pil in self._pdf_pages(file_path)[:2]:
                    gray = cv2.cvtColor(np.array(pil.convert("RGB")), cv2.COLOR_RGB2GRAY)
                    val  = self._qr_gray(gray)
                    if val:
                        return _parse_qr_data(val)
                return None
            img = cv2.imread(file_path)
            if img is None:
                return None
            val = self._qr_gray(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
            return _parse_qr_data(val) if val else None
        except Exception:
            return None

    # ── Input router ──────────────────────────────────────────────────────────
    def _route(self, src, label: str) -> list[dict]:
        if isinstance(src, str) and src.lower().endswith(".pdf"):
            return self._read_pdf(src)
        if isinstance(src, (bytes, bytearray)):
            if src[:4] == b"%PDF":
                return self._read_pdf_bytes(src)
            return self._from_pil(Image.open(io.BytesIO(src)), label or "bytes")
        if isinstance(src, Image.Image):
            return self._from_pil(src, label or "pil")
        if isinstance(src, np.ndarray):
            return self._from_bgr(src, label or "array")
        if isinstance(src, str):
            img = cv2.imread(src, cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"Cannot read image: {src}")
            return self._from_bgr(img, label or os.path.basename(src))
        raise TypeError(f"Unsupported type: {type(src)}")

    # ── PDF ───────────────────────────────────────────────────────────────────
    def _pdf_pages(self, src) -> list[Image.Image]:
        if PDF2IMAGE_OK:
            return (convert_from_bytes(src, dpi=300)
                    if isinstance(src, (bytes, bytearray))
                    else convert_from_path(src, dpi=300))
        if PDFIUM_OK:
            doc   = pdfium.PdfDocument(src)
            pages = [doc[i].render(scale=300/72).to_pil() for i in range(len(doc))]
            doc.close()
            return pages
        raise RuntimeError("Install pdf2image or pypdfium2 for PDF support.")

    def _read_pdf(self, path: str) -> list[dict]:
        out = []
        for i, p in enumerate(self._pdf_pages(path)):
            out += self._from_pil(p, f"page{i+1}")
        return out

    def _read_pdf_bytes(self, data: bytes) -> list[dict]:
        out = []
        for i, p in enumerate(self._pdf_pages(data)):
            out += self._from_pil(p, f"page{i+1}")
        return out

    # ── Converters ────────────────────────────────────────────────────────────
    def _from_pil(self, pil: Image.Image, label: str) -> list[dict]:
        bgr = cv2.cvtColor(np.array(pil.convert("RGB")), cv2.COLOR_RGB2BGR)
        return self._from_bgr(bgr, label)

    # ── Core scan pipeline ────────────────────────────────────────────────────
    def _from_bgr(self, img: np.ndarray, label: str) -> list[dict]:
        """
        4-stage pipeline; early-exit the moment an IMEI is found.
        Pre-processing (CLAHE/sharpen/threshold) done ONCE per stage.
        """
        # Stage 1 — original
        b = _build_bundle(img, self._clahe)
        r = _dedup_raw(self._scan(b, label))
        if _has_imei(r): return r

        # Stage 2 — upscales
        for scale in _FALLBACK_SCALES:
            scaled = cv2.resize(img, None, fx=scale, fy=scale,
                                interpolation=cv2.INTER_CUBIC)
            b = _build_bundle(scaled, self._clahe)
            r += self._scan(b, label)
            r  = _dedup_raw(r)
            if _has_imei(r): return r

        # Stage 3 — region proposals
        b = _build_bundle(img, self._clahe)
        for (x, y, w, h) in self._regions(b.enhanced):
            rb = _build_bundle(img[y:y+h, x:x+w], self._clahe)
            r += self._scan(rb, label)
            r  = _dedup_raw(r)
            if _has_imei(r): return r

        # Stage 4 — rotation (last resort, only if nothing found yet)
        if not r:
            for angle in [90, 180, 270]:
                b = _build_bundle(_rotate_bgr(img, angle), self._clahe)
                r += self._scan(b, label)
                r  = _dedup_raw(r)
                if r: break

        return _dedup_raw(r)

    # ── Single bundle scan across all engines ─────────────────────────────────
    def _scan(self, b: _ImgBundle, label: str) -> list[dict]:
        r: list[dict] = []

        if PYZBAR_OK:
            r += self._pyzbar(b, label)
            if _has_imei(r): return r

        if DMTX_OK:
            r += self._dmtx(b, label)
            if _has_imei(r): return r

        r += self._opencv_qr(b, label)
        return r

    # ── pyzbar ────────────────────────────────────────────────────────────────
    def _pyzbar(self, b: _ImgBundle, label: str) -> list[dict]:
        for pil_v in [b.pil_gray,
                      Image.fromarray(b.enhanced),
                      Image.fromarray(b.sharpened),
                      Image.fromarray(b.adaptive),
                      Image.fromarray(b.otsu),
                      Image.fromarray(b.inverted)]:
            try:
                decoded = _pyzbar_decode(pil_v)
            except Exception:
                continue
            results = []
            for obj in decoded:
                try:
                    val = obj.data.decode("utf-8", errors="replace").strip()
                except Exception:
                    continue
                if val:
                    results.append({"type": obj.type, "value": val, "source": label})
            if results:
                return results
        return []

    # ── pylibdmtx ─────────────────────────────────────────────────────────────
    def _dmtx(self, b: _ImgBundle, label: str) -> list[dict]:
        for pil_v in [b.pil_gray,
                      Image.fromarray(b.enhanced),
                      Image.fromarray(b.sharpened)]:
            try:
                decoded = _dmtx_decode(pil_v)
            except Exception:
                continue
            results = []
            for obj in decoded:
                try:
                    val = obj.data.decode("utf-8", errors="replace").strip()
                except Exception:
                    continue
                if val:
                    results.append({"type": "DATAMATRIX", "value": val, "source": label})
            if results:
                return results
        return []

    # ── OpenCV QR ─────────────────────────────────────────────────────────────
    def _opencv_qr(self, b: _ImgBundle, label: str) -> list[dict]:
        for gv in [b.gray, b.enhanced, b.sharpened,
                   b.adaptive, b.otsu, b.inverted]:
            val = self._qr_gray(gv)
            if val:
                return [{"type": "QRCODE", "value": val, "source": label}]
        # 2× upscale for tiny QR
        big = cv2.resize(b.gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        val = self._qr_gray(big)
        return [{"type": "QRCODE", "value": val, "source": label}] if val else []

    def _qr_gray(self, gray: np.ndarray) -> str | None:
        try:
            data, _, _ = self._cv_qr.detectAndDecode(gray)
            return data.strip() if data else None
        except Exception:
            return None

    # ── Region proposal ───────────────────────────────────────────────────────
    def _regions(self, enhanced: np.ndarray) -> list[tuple]:
        h, w = enhanced.shape[:2]
        ksize = (21, 7) if w > h * 1.2 else (11, 11)

        gx = cv2.Sobel(enhanced, cv2.CV_32F, 1, 0)
        gy = cv2.Sobel(enhanced, cv2.CV_32F, 0, 1)
        grad = cv2.convertScaleAbs(gx - gy)
        blurred = cv2.GaussianBlur(grad, (9, 9), 0)
        _, thresh = cv2.threshold(blurred, 150, 255, cv2.THRESH_BINARY)

        k = cv2.getStructuringElement(cv2.MORPH_RECT, ksize)
        closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, k)
        closed = cv2.dilate(closed, None, iterations=2)
        closed = cv2.erode(closed, None, iterations=2)

        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        for c in contours:
            x, y, rw, rh = cv2.boundingRect(c)
            if rw > 80 and rh > 30:
                pad = 10
                boxes.append((max(0, x-pad), max(0, y-pad),
                               min(w-x, rw+pad*2), min(h-y, rh+pad*2)))
        return boxes

    # ── Classify raw results ──────────────────────────────────────────────────
    def _classify(self, raw: list[dict]) -> dict:
        imei, qr, serial, other = [], [], [], []
        seen: set[str] = set()
        for r in raw:
            val, btype = r["value"], r["type"]
            if val in seen:
                continue
            if _valid_imei(val):
                imei.append(val); seen.add(val)
            elif btype == "QRCODE":
                qr.append(val)
            elif _looks_like_serial(val):
                serial.append(val)
            else:
                other.append({"type": btype, "value": val})
        return {
            "imei":          list(dict.fromkeys(imei)),
            "qr":            list(dict.fromkeys(qr)),
            "serial_number": list(dict.fromkeys(serial)),
            "other":         _dedup_raw(other),
            "raw":           raw,
        }


# ══════════════════════════════════════════════════════════════════════════════
# ImeiReader  (top-level orchestrator)
# ══════════════════════════════════════════════════════════════════════════════

class ImeiReader:
    """
    Single entry-point for IMEI + SN extraction from any image type.

    Usage
    -----
        reader = ImeiReader()
        result = reader.read("photo.jpg")
        result = reader.read(pil_image)

        print(result["imei"])          # ["350984210075413", ...]
        print(result["serial_number"]) # ["10BF2U14LH0026D", ...]
        print(result["source"])        # "barcode" | "ocr_labeled" | "ocr_bare" | "empty"
        print(result["elapsed_ms"])    # 123.4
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
        print("🚀 ImeiReader.read() started")

        # ── 0. Load + resize once ─────────────────────────────────────────────
        pil_img = self._load_image(image_path)

        # ── 1. Barcode scan (fast path) ───────────────────────────────────────
        print("🔍 [1] Barcode …")
        bc   = self._safe_barcode(pil_img)
        imei: set[str] = set(bc.get("imei", []))
        sn:   set[str] = set(bc.get("serial_number", []))
        print(f"    imei={imei}  sn={sn}")

        if skip_ocr_if_barcode_found and imei:
            elapsed = _elapsed_ms(t0)
            print(f"✅ barcode fast-path — {elapsed:.0f} ms")
            return _mk_result(imei, sn, "", "barcode", elapsed)

        # ── 2. OCR fallback ───────────────────────────────────────────────────
        print(f"🔍 [2] OCR (timeout={OCR_TIMEOUT_SEC}s) …")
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
    def _load_image(self, src) -> Image.Image:
        try:
            img = Image.open(src) if isinstance(src, (str, os.PathLike)) else src
            if not isinstance(img, Image.Image):
                raise TypeError(f"Expected PIL Image, got {type(img)}")
            if img.mode != "RGB":
                img = img.convert("RGB")
            if max(img.size) > MAX_IMAGE_DIM:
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

    # ── OCR with hard timeout ─────────────────────────────────────────────────
    def _run_ocr(self, img: Image.Image) -> str:
        future = self._executor.submit(extract_text_paddle, img)
        try:
            ocr_data = future.result(timeout=OCR_TIMEOUT_SEC)
        except concurrent.futures.TimeoutError:
            print(f"⏰ OCR timed out after {OCR_TIMEOUT_SEC}s")
            future.cancel()
            return ""
        except Exception as exc:
            print(f"❌ OCR error: {exc}")
            return ""

        if not ocr_data:
            return ""

        text = " ".join(item.get("text", "").upper() for item in ocr_data)
        print(f"   📄 OCR (first 250): {text[:250]}")
        return text

    def __del__(self) -> None:
        self._executor.shutdown(wait=False)


# ══════════════════════════════════════════════════════════════════════════════
# OCR extraction pipeline  (pure functions — easy to unit-test independently)
# ══════════════════════════════════════════════════════════════════════════════

def _extract_all(text: str) -> tuple[list[str], list[str], str]:
    """
    Returns (imei_list, sn_list, source_label).

    Priority
    --------
    1. Labeled IMEI  (TYPE A / B / C)  — most reliable
    2. Bare Luhn-valid 15-digit        — reliable, context-free
    3. Labeled SN/PSN                  — TYPE A / C
    4. Bare alphanumeric SN            — last resort
    """
    imei: list[str] = []
    sn:   list[str] = []

    # Strip EID noise (32-digit iPhone EID numbers)
    clean = _RE_EID.sub(" ", text)

    # ── 1. Labeled IMEI ───────────────────────────────────────────────────────
    for m in _RE_LABELED_IMEI.finditer(clean):
        c = m.group(1)[:15]
        if _valid_imei(c) and c not in imei:
            imei.append(c)

    # ── 2. Bare digits (only if labeled search found nothing) ─────────────────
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

    # ── 4. Bare alphanumeric SN (only if labeled search found nothing) ────────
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