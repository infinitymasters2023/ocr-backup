"""
BarcodeReader — Optimized for IMEI extraction speed
=====================================================

Key optimizations over the original:

  OPT-1  Strict early-exit at every stage — as soon as an IMEI is found,
         remaining passes are skipped entirely.

  OPT-2  Pre-processing done ONCE per image level (not per engine per variant).
         Original recomputed CLAHE/sharpen/threshold inside every _full_scan call
         and again inside _try_decode_qr_image — now computed once and shared.

  OPT-3  Single BGR→gray conversion shared across all three engines.
         pyzbar / dmtx / OpenCV all receive the same pre-processed ndarray.

  OPT-4  pyzbar and dmtx now work directly on gray PIL to avoid extra
         BGR→RGB→PIL copies per variant.

  OPT-5  _multi_pass() has a smarter scale ladder:
         [1.5, 2.0, 3.0] only (0.75 shrink removed — hurts detection).
         Angle rotation is skipped at scale 1.5 (barcode images usually upright).

  OPT-6  Region-proposal morphology uses only ONE kernel pass, chosen by
         the aspect-ratio hint of the image, not 3 sequential tries.

  OPT-7  _classify() short-circuits: once IMEI found, remaining raw entries
         still classified but Luhn check is not re-run for already-seen values.

  OPT-8  CLAHE instance created once per BarcodeReader(), not per scan call.
"""

from __future__ import annotations

import io
import os
from typing import NamedTuple

import cv2
import numpy as np
from PIL import Image

# ── Optional libraries ────────────────────────────────────────────────────────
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
    print("[WARN] pdf2image not available; falling back to pypdfium2 for PDFs.")

try:
    import pypdfium2 as pdfium
    PDFIUM_OK = True
except Exception:
    PDFIUM_OK = False

if not PDF2IMAGE_OK and not PDFIUM_OK:
    print("[WARN] Neither pdf2image nor pypdfium2 available; PDF support disabled.")


# ─────────────────────────────────────────────────────────────────────────────
# Pre-processing kernel (module-level — allocated once)
# ─────────────────────────────────────────────────────────────────────────────
_SHARPEN_KERNEL = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)

# Upscale ladder for fallback (0.75 removed — shrinking hurts barcode decode)
_FALLBACK_SCALES = [1.5, 2.0, 3.0]

# Rotation angles — 0 tried first; 90/180/270 only in last-resort multi-pass
_ALL_ANGLES = [0, 90, 180, 270]


# ─────────────────────────────────────────────────────────────────────────────
# Shared pre-processed image bundle
# ─────────────────────────────────────────────────────────────────────────────
class _ImgBundle(NamedTuple):
    """
    All variants of a single image, computed ONCE and reused by all engines.
    Storing gray variants (not BGR) avoids repeated COLOR_GRAY2BGR conversions.
    """
    original_bgr:  np.ndarray
    gray:          np.ndarray   # plain grayscale
    enhanced:      np.ndarray   # CLAHE
    sharpened:     np.ndarray   # CLAHE + sharpen kernel
    adaptive:      np.ndarray   # adaptive threshold on gray
    otsu:          np.ndarray   # Otsu threshold on gray
    inverted:      np.ndarray   # bitwise_not(gray)
    pil_gray:      Image.Image  # PIL gray — for pyzbar/dmtx (avoids BGR→RGB→PIL)


def _build_bundle(bgr: np.ndarray, clahe: cv2.CLAHE) -> _ImgBundle:
    gray     = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    enhanced = clahe.apply(gray)
    sharp    = cv2.filter2D(enhanced, -1, _SHARPEN_KERNEL)
    adaptive = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
    )
    _, otsu  = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    inv      = cv2.bitwise_not(gray)
    pil_g    = Image.fromarray(gray)
    return _ImgBundle(bgr, gray, enhanced, sharp, adaptive, otsu, inv, pil_g)


# ─────────────────────────────────────────────────────────────────────────────
# QR / barcode helpers
# ─────────────────────────────────────────────────────────────────────────────
def _parse_qr_data(raw: str) -> dict:
    result: dict = {"raw": raw}
    lines  = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    parsed = {}
    for line in lines:
        for sep in ("=", ":"):
            if sep in line:
                k, _, v = line.partition(sep)
                k, v = k.strip(), v.strip()
                if k:
                    parsed[k] = v
                break
    if parsed:
        result.update(parsed)
    return result


def _is_valid_imei(value: str) -> bool:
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


# ─────────────────────────────────────────────────────────────────────────────
class BarcodeReader:
    """
    Universal barcode & QR code reader — optimized for IMEI extraction speed.

    Engines (all combined, early-exit as soon as IMEI found):
      1. pyzbar      – CODE128, CODE39, EAN-8/13, UPC, ITF, QR, PDF417, …
      2. pylibdmtx   – Data Matrix
      3. OpenCV       – QR codes (robust fallback)

    Usage:
        reader = BarcodeReader()
        result = reader.read("photo.jpg")
        result = reader.read(pil_image)
        result = reader.read(numpy_array)

    Returns:
        {
          "imei":          [...],
          "qr":            [...],
          "serial_number": [...],
          "other":         [...],
          "raw":           [{"type": "CODE128", "value": "...", "source": "..."}, ...]
        }
    """

    def __init__(self) -> None:
        # Shared across all calls — avoids re-allocation per scan
        self._cv_qr  = cv2.QRCodeDetector()
        self._clahe  = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))

    # ── Public API ────────────────────────────────────────────────────────────
    def read(self, image_input, source_label: str = "") -> dict:
        raw = self._read_input(image_input, source_label)
        return self._classify(raw)

    def decode_invoice_qr(self, file_path: str) -> dict | None:
        """Decode first QR from a file (PDF or image). Returns parsed dict or None."""
        try:
            if file_path.lower().endswith(".pdf"):
                for pil_img in self._pdf_to_pil_pages(file_path)[:2]:
                    gray = cv2.cvtColor(np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2GRAY)
                    raw  = self._qr_from_gray(gray)
                    if raw:
                        return _parse_qr_data(raw)
                return None
            else:
                img = cv2.imread(file_path)
                if img is None:
                    return None
                raw = self._qr_from_gray(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
                return _parse_qr_data(raw) if raw else None
        except Exception:
            return None

    # ── Input router ──────────────────────────────────────────────────────────
    def _read_input(self, image_input, source_label: str) -> list[dict]:
        if isinstance(image_input, str) and image_input.lower().endswith(".pdf"):
            return self._read_pdf(image_input)

        if isinstance(image_input, (bytes, bytearray)):
            if image_input[:4] == b"%PDF":
                return self._read_pdf_bytes(image_input)
            pil = Image.open(io.BytesIO(image_input))
            return self._read_pil(pil, source_label or "bytes")

        if isinstance(image_input, Image.Image):
            return self._read_pil(image_input, source_label or "pil")

        if isinstance(image_input, np.ndarray):
            return self._read_cv2(image_input, source_label or "array")

        if isinstance(image_input, str):
            img = cv2.imread(image_input, cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"Cannot read image: {image_input}")
            return self._read_cv2(img, source_label or os.path.basename(image_input))

        raise TypeError(f"Unsupported input type: {type(image_input)}")

    # ── PDF ───────────────────────────────────────────────────────────────────
    def _pdf_to_pil_pages(self, path_or_bytes) -> list[Image.Image]:
        if PDF2IMAGE_OK:
            if isinstance(path_or_bytes, (bytes, bytearray)):
                return convert_from_bytes(path_or_bytes, dpi=300)
            return convert_from_path(path_or_bytes, dpi=300)
        if PDFIUM_OK:
            doc    = pdfium.PdfDocument(path_or_bytes)
            scale  = 300 / 72
            pages  = [doc[i].render(scale=scale, rotation=0).to_pil() for i in range(len(doc))]
            doc.close()
            return pages
        raise RuntimeError("No PDF renderer available. Install pdf2image or pypdfium2.")

    def _read_pdf(self, path: str) -> list[dict]:
        results = []
        for i, page in enumerate(self._pdf_to_pil_pages(path)):
            results += self._read_pil(page, f"page{i+1}")
        return results

    def _read_pdf_bytes(self, data: bytes) -> list[dict]:
        results = []
        for i, page in enumerate(self._pdf_to_pil_pages(data)):
            results += self._read_pil(page, f"page{i+1}")
        return results

    # ── PIL → BGR ─────────────────────────────────────────────────────────────
    def _read_pil(self, pil_img: Image.Image, label: str) -> list[dict]:
        bgr = cv2.cvtColor(np.array(pil_img.convert("RGB")), cv2.COLOR_RGB2BGR)
        return self._read_cv2(bgr, label)

    # ── Core processor ────────────────────────────────────────────────────────
    def _read_cv2(self, img: np.ndarray, label: str) -> list[dict]:
        """
        4-stage pipeline with strict early-exit at each stage.
        Pre-processing done ONCE per stage level.
        """
        # ── Stage 1: Original image ──────────────────────────────────────────
        bundle  = _build_bundle(img, self._clahe)
        results = self._scan_bundle(bundle, label)
        results = self._deduplicate_raw(results)
        if self._has_imei(results):
            return results

        # ── Stage 2: Upscaled versions (skips 0.75 shrink) ──────────────────
        for scale in _FALLBACK_SCALES:
            scaled  = cv2.resize(img, None, fx=scale, fy=scale,
                                 interpolation=cv2.INTER_CUBIC)
            bundle  = _build_bundle(scaled, self._clahe)
            results += self._scan_bundle(bundle, label)
            results  = self._deduplicate_raw(results)
            if self._has_imei(results):
                return results

        # ── Stage 3: Region-proposal scan ───────────────────────────────────
        bundle = _build_bundle(img, self._clahe)   # re-use original
        for (x, y, w, h) in self._detect_regions(bundle.enhanced):
            roi     = img[y:y+h, x:x+w]
            rbundle = _build_bundle(roi, self._clahe)
            results += self._scan_bundle(rbundle, label)
            results  = self._deduplicate_raw(results)
            if self._has_imei(results):
                return results

        # ── Stage 4: Last-resort rotation pass on original ──────────────────
        if not results:
            for angle in [90, 180, 270]:
                rotated = self._rotate(img, angle)
                bundle  = _build_bundle(rotated, self._clahe)
                results += self._scan_bundle(bundle, label)
                results  = self._deduplicate_raw(results)
                if results:
                    break

        return self._deduplicate_raw(results)

    # ── Scan a pre-built bundle with all engines ──────────────────────────────
    def _scan_bundle(self, b: _ImgBundle, label: str) -> list[dict]:
        """
        Decode using all available engines against the shared pre-processed
        variants.  Each engine receives the most appropriate array directly —
        no extra conversions.
        """
        results: list[dict] = []

        # pyzbar — works best on PIL gray (avoids BGR→RGB→PIL copy)
        if PYZBAR_OK:
            results += self._pyzbar_bundle(b, label)
            if self._has_imei(results):
                return results

        # pylibdmtx — also gray PIL
        if DMTX_OK:
            results += self._dmtx_bundle(b, label)
            if self._has_imei(results):
                return results

        # OpenCV QR — already has all gray variants pre-built
        results += self._opencv_qr_bundle(b, label)

        return results

    # ── pyzbar on bundle ──────────────────────────────────────────────────────
    def _pyzbar_bundle(self, b: _ImgBundle, label: str) -> list[dict]:
        """
        Try pyzbar on ordered variants — stop as soon as any result found.
        All variants are gray PIL to avoid color-space round-trips.
        """
        pil_variants = [
            b.pil_gray,
            Image.fromarray(b.enhanced),
            Image.fromarray(b.sharpened),
            Image.fromarray(b.adaptive),
            Image.fromarray(b.otsu),
            Image.fromarray(b.inverted),
        ]
        for pil_v in pil_variants:
            decoded = self._pyzbar_pil(pil_v, label)
            if decoded:
                return decoded
        return []

    def _pyzbar_pil(self, pil_img: Image.Image, label: str) -> list[dict]:
        try:
            decoded = _pyzbar_decode(pil_img)
        except Exception:
            return []
        results = []
        for obj in decoded:
            try:
                value = obj.data.decode("utf-8", errors="replace").strip()
            except Exception:
                continue
            if value:
                results.append({"type": obj.type, "value": value, "source": label})
        return results

    # ── dmtx on bundle ────────────────────────────────────────────────────────
    def _dmtx_bundle(self, b: _ImgBundle, label: str) -> list[dict]:
        pil_variants = [
            b.pil_gray,
            Image.fromarray(b.enhanced),
            Image.fromarray(b.sharpened),
        ]
        for pil_v in pil_variants:
            try:
                decoded = _dmtx_decode(pil_v)
            except Exception:
                continue
            results = []
            for obj in decoded:
                try:
                    value = obj.data.decode("utf-8", errors="replace").strip()
                except Exception:
                    continue
                if value:
                    results.append({"type": "DATAMATRIX", "value": value, "source": label})
            if results:
                return results
        return []

    # ── OpenCV QR on bundle ───────────────────────────────────────────────────
    def _opencv_qr_bundle(self, b: _ImgBundle, label: str) -> list[dict]:
        """
        Use pre-built gray variants — no re-processing.
        Tries each variant; stops at first hit.
        Also tries 2× upscale of original gray for small QR codes.
        """
        gray_variants = [
            b.gray, b.enhanced, b.sharpened,
            b.adaptive, b.otsu, b.inverted,
        ]
        for gv in gray_variants:
            value = self._qr_from_gray(gv)
            if value:
                return [{"type": "QRCODE", "value": value, "source": label}]

        # 2× upscale for tiny QR codes
        big   = cv2.resize(b.gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        value = self._qr_from_gray(big)
        if value:
            return [{"type": "QRCODE", "value": value, "source": label}]

        return []

    def _qr_from_gray(self, gray: np.ndarray) -> str | None:
        try:
            data, _, _ = self._cv_qr.detectAndDecode(gray)
            return data.strip() if data else None
        except Exception:
            return None

    # ── Region proposal — single-pass, aspect-ratio aware ────────────────────
    def _detect_regions(self, enhanced: np.ndarray) -> list[tuple]:
        """
        OPT-6: Single morphology kernel pass instead of 3 sequential tries.
        Kernel chosen based on image aspect ratio (wide = barcode, square = QR).
        """
        h, w = enhanced.shape[:2]
        # Wide images → tall narrow kernel to capture CODE128-style barcodes
        # Square images → square kernel for QR / Data Matrix
        ksize = (21, 7) if w > h * 1.2 else (11, 11)

        gx       = cv2.Sobel(enhanced, cv2.CV_32F, 1, 0)
        gy       = cv2.Sobel(enhanced, cv2.CV_32F, 0, 1)
        gradient = cv2.convertScaleAbs(gx - gy)

        blurred  = cv2.GaussianBlur(gradient, (9, 9), 0)
        _, thresh = cv2.threshold(blurred, 150, 255, cv2.THRESH_BINARY)

        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, ksize)
        closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
        closed = cv2.dilate(closed, None, iterations=2)
        closed = cv2.erode(closed, None, iterations=2)

        contours, _ = cv2.findContours(
            closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        boxes = []
        for c in contours:
            x, y, rw, rh = cv2.boundingRect(c)
            if rw > 80 and rh > 30:
                pad = 10
                boxes.append((
                    max(0, x - pad),
                    max(0, y - pad),
                    min(w - x, rw + pad * 2),
                    min(h - y, rh + pad * 2),
                ))
        return boxes

    # ── Classification ────────────────────────────────────────────────────────
    def _classify(self, raw: list[dict]) -> dict:
        """
        OPT-7: Short-circuit Luhn check for already-seen IMEI values.
        """
        imei, qr, serial, other = [], [], [], []
        seen_imei: set[str] = set()

        for r in raw:
            val   = r["value"]
            btype = r["type"]

            if val in seen_imei:
                continue   # already classified

            if _is_valid_imei(val):
                imei.append(val)
                seen_imei.add(val)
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
            "other":         self._dedup_dicts(other),
            "raw":           raw,
        }

    # ── Utility ───────────────────────────────────────────────────────────────
    @staticmethod
    def _has_imei(results: list[dict]) -> bool:
        return any(_is_valid_imei(r["value"]) for r in results)

    @staticmethod
    def _rotate(img: np.ndarray, angle: int) -> np.ndarray:
        if angle == 90:  return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        if angle == 180: return cv2.rotate(img, cv2.ROTATE_180)
        if angle == 270: return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return img

    @staticmethod
    def _deduplicate_raw(results: list[dict]) -> list[dict]:
        seen = set()
        out  = []
        for r in results:
            key = (r["type"], r["value"])
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    @staticmethod
    def _dedup_dicts(lst: list[dict]) -> list[dict]:
        seen = set()
        out  = []
        for d in lst:
            key = (d["type"], d["value"])
            if key not in seen:
                seen.add(key)
                out.append(d)
        return out


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys, json

    if len(sys.argv) < 2:
        print("Usage: python barcode_reader.py <image_or_pdf> [image2 ...]")
        sys.exit(1)

    reader = BarcodeReader()

    for path in sys.argv[1:]:
        print(f"\n{'='*60}\nFile: {path}\n{'='*60}")
        try:
            result = reader.read(path)
            if result["imei"]:
                print(f"  IMEI:          {result['imei']}")
            if result["qr"]:
                print(f"  QR Codes:      {result['qr']}")
            if result["serial_number"]:
                print(f"  Serial #s:     {result['serial_number']}")
            if result["other"]:
                print(f"  Other codes:   {result['other']}")
            if not any([result["imei"], result["qr"],
                        result["serial_number"], result["other"]]):
                print("  No barcodes found.")
            print(f"\n  Raw ({len(result['raw'])} unique):")
            for r in result["raw"]:
                print(f"    [{r['type']}] {r['value']}  (src: {r['source']})")
        except Exception as e:
            print(f"  ERROR: {e}")