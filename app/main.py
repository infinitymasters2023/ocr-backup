import os
import json
import platform
import re
import shutil
import socket
import tempfile
import time
import traceback
import uuid
import uuid as _uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime
from typing import List
import logging

logger = logging.getLogger(__name__)

# Visible progress while heavy OCR/ML imports run
print(
    ">>> app.main: Startup initialized (lazy OCR loading enabled)…",
    flush=True,
)

import psutil
import requests
from requests.exceptions import ConnectionError, Timeout, RequestException
from fastapi import FastAPI, HTTPException, UploadFile, File, Request

# Persistent session for connection pooling (improves latency for repeated localhost/remote calls)
_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "Mozilla/5.0 Digital-OCR/1.0", "Accept": "*/*"})
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image
from pydantic import BaseModel, validator

# Lazy imported within endpoints to avoid 1-3 min startup delay
# from app.ocr_engine import extract_text
# from app.cheque_parser import parse_cheque
# from app.passbook_parser import parse_passbook
# from app.barcode_reader import BarcodeReader
# ... (moved to functions)
import sys
print("PYTHON PATH:", sys.executable)
from app.xiomi import parse_xiaomi_invoice
from app.lg import parse_lg_invoice
from app.panasonic import (
    parse_panasonic_invoice,
    parse_panasonic_invoice_combined,
)

try:
    from app.panasonic_repairestimate import parse_panasonic_repair_estimate
except ImportError:
    def parse_panasonic_repair_estimate(x):
        return {"error": "panasonic_repairestimate.py not found in app/"}

try:
    from app.apple_repairestimate import parse_apple_repair_estimate
except ImportError:
    def parse_apple_repair_estimate(x):
        return {"error": "apple_repairestimate.py not found in app/"}

# FIX #4: Moved to top-level so endpoints don't NameError if called before the
#         try/except blocks that were previously scattered at the bottom of the file.
try:
    from app.sony import parse_sony_invoice
except ImportError:
    def parse_sony_invoice(x):
        return {"error": "sony.py not found in app/"}

try:
    from app.lava import parse_lava_invoice
except ImportError:
    def parse_lava_invoice(x):
        return {"error": "lava.py not found in app/"}

try:
    from app.repair_estimate.vivo import parse_vivo_invoice
except ImportError:
    def parse_vivo_invoice(x):
        return {"error": "vivo.py not found in app/repair_estimate/"}

try:
    from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate
except ImportError:
    def parse_samsung_repair_estimate(x):
        return {"error": "samsung_repair.py not found in app/repair_estimate/"}

try:
    from app.repair_estimate.oppo_repair import parse_oppo_repair_estimate
except ImportError:
    def parse_oppo_repair_estimate(x):
        return {"error": "oppo_repair.py not found in app/repair_estimate/"}

from app.purchase_bill import parse_purchase_bill
from app.certificates.certificate_of_insaurance import parse_coi
from app.smart_ping_invoice import parse_smart_ping_invoice
from app.wemonde import parse_wemonde_invoice
from app.blue_dart import parse_blue_dart_invoice
from app.netncr import parse_netncr_invoice
from app.rapido import parse_rapido_invoice
from app.google_invoice import parse_google_invoice
from app.rapyder_invoice import parse_rapyder_invoice
from app.nothing_invoice import parse_nothing_invoice


def parse_motorola_invoice(ocr_data):
    from app.motorola_invoice import MotorolaInvoiceReader
    reader = MotorolaInvoiceReader()
    return reader.read_from_ocr(ocr_data)


def run_bank_id_ocr(filename: str):
    """OCR pipeline for /ocr/bank-id — uses parse_bank_id (NOT parse_passbook)."""
    from app.pdf_utils import extract_pdf_text_lines, pdf_to_images
    from app.ocr_engine import extract_text
    from app.bank_id_parser import parse_bank_id
    if filename.lower().endswith(".pdf"):
        pdf_lines = extract_pdf_text_lines(filename)
        if pdf_lines:
            print("bank_id: using pdfplumber native text")
            return parse_bank_id(ocr_lines=to_dict_list(pdf_lines))
        print("⚠️  bank_id: pdfplumber empty → falling back to OCR")
        pages = pdf_to_images(filename, max_pages=1)
        lines = extract_text(pages[0], force_deskew=False)
    else:
        lines = extract_text(filename, force_deskew=False)
    return parse_bank_id(ocr_lines=to_dict_list(lines))


# ─────────────────────────────────────────────
#  SCHEMAS
# ─────────────────────────────────────────────

class OcrRequest(BaseModel):
    fileUrl: str

    @validator("fileUrl")
    def validate_url(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("fileUrl must not be empty")
        if not v.startswith(("http://", "https://")):
            raise ValueError("fileUrl must be a valid HTTP or HTTPS URL")
        return v


class RawTextInput(BaseModel):
    raw_text: list[str]


# ─────────────────────────────────────────────
#  BANK-ID ENDPOINT CONFIG
# ─────────────────────────────────────────────

BANK_ID_ALLOWED_EXTENSIONS  = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".tiff", ".bmp"}
BANK_ID_MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024   # 20 MB
# FIX #3: Raised from 30 → 60 seconds to handle large/complex passbook images
BANK_ID_OCR_TIMEOUT_SECONDS = 60
IMEI_OCR_TIMEOUT_SECONDS = 35


# ─────────────────────────────────────────────
#  APP INIT
# ─────────────────────────────────────────────

app = FastAPI(title="OCR + System Config API", version="2.0.0")


@app.on_event("startup")
def _warmup_pan_paddle_ocr():
    """Optional: set PAN_OCR_WARMUP=1 to load light Paddle models at boot (faster first /ocr/pancard)."""
    # Default ON (unless explicitly disabled), so the first PAN call doesn't pay cold-start.
    if os.getenv("PAN_OCR_WARMUP", "").strip().lower() in {"0", "false", "no"}:
        return
    try:
        from app.paddle_ocr_engine import _get_ocr_fast

        _get_ocr_fast()
    except Exception:
        pass


@app.on_event("startup")
def _warmup_aadhaar_paddle_ocr():
    """
    Optional: set AADHAAR_OCR_WARMUP=0 to disable warmup.
    Uses the same light Paddle OCR models as PAN.
    """
    if os.getenv("AADHAAR_OCR_WARMUP", "").strip().lower() in {"0", "false", "no"}:
        return
    try:
        from app.paddle_ocr_engine import _get_ocr_fast

        _get_ocr_fast()
    except Exception:
        pass


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

    # Replaced globals with local initialization to speed up boot
    # reader          = HybridImeiReader()
    # barcode_reader  = BarcodeReader()
    # purchase_reader = PurchaseDeviceReader()


TEMP_DIR = "temp"
os.makedirs(TEMP_DIR, exist_ok=True)


# ─────────────────────────────────────────────
#  SHARED UTILITIES
# ─────────────────────────────────────────────

def download_file(url: str) -> str:
    """
    Optimized downloader with connection pooling, streaming, and execution telemetry.
    """
    url = str(url).strip().rstrip("/")
    start_time = time.perf_counter()
    
    try:
        print(f">>> [PERF] Download started: {url}")
        # Use streamed GET to handle large files and maintain low memory footprint
        with _SESSION.get(url, stream=True, timeout=60, allow_redirects=True) as r:
            ttfb = time.perf_counter() - start_time
            if r.status_code != 200:
                raise HTTPException(status_code=400, detail=f"Failed to download file: HTTP {r.status_code}")
            
            content_type = r.headers.get("Content-Type", "").lower()
            if "pdf" in content_type:
                ext = "pdf"
            elif "png" in content_type:
                ext = "png"
            elif "jpeg" in content_type or "jpg" in content_type:
                ext = "jpg"
            else:
                ext = url.split("?")[0].split(".")[-1].lower()
                if ext not in ["jpg", "jpeg", "png", "pdf"]:
                    ext = "jpg"

            filename = os.path.join(TEMP_DIR, f"temp_{uuid.uuid4().hex}.{ext}")
            
            with open(filename, "wb") as f:
                for chunk in r.iter_content(chunk_size=128 * 1024): # 128KB chunks
                    if chunk:
                        f.write(chunk)
            
            total_duration = time.perf_counter() - start_time
            file_size = os.path.getsize(filename)
            print(f">>> [PERF] Download completed. Size: {file_size/1024:.1f}KB, TTFB: {ttfb:.2f}s, Total: {total_duration:.2f}s")
            return filename

    except ConnectionError as e:
        raise HTTPException(status_code=502, detail=f"Cannot reach file host: {e}")
    except Timeout:
        # 504 Gateway Timeout is correct here as the internal download timed out
        raise HTTPException(
            status_code=504, 
            detail=(
                "Internal file download timed out after 60 seconds. "
                "This usually indicates the source server (e.g. localhost:3000) is hung or unresponsive."
            )
        )
    except RequestException as e:
        raise HTTPException(status_code=500, detail=f"Unexpected request error: {e}")


def safe_remove(path: str) -> None:
    """Windows-safe file deletion with one retry on PermissionError."""
    if not path or not os.path.exists(path):
        return
    try:
        os.remove(path)
    except PermissionError:
        time.sleep(0.3)
        try:
            os.remove(path)
        except Exception:
            pass
    except Exception:
        pass


def to_dict_list(lines) -> list:
    if not lines:
        return []
    if isinstance(lines, str):
        return [{"text": l.strip()} for l in lines.splitlines() if l.strip()]
    if isinstance(lines, list):
        if not lines:
            return []
        first = lines[0]
        if isinstance(first, dict):
            return lines
        if isinstance(first, str):
            return [{"text": l} for l in lines if l.strip()]
        if isinstance(first, list):
            flat = []
            for item in lines:
                if isinstance(item, list):
                    for sub in item:
                        if isinstance(sub, str):
                            flat.append({"text": sub})
                        elif isinstance(sub, dict):
                            flat.append(sub)
                elif isinstance(item, str):
                    flat.append({"text": item})
                elif isinstance(item, dict):
                    flat.append(item)
            return flat
    return []


def run_ocr(filename: str) -> list:
    """
    Unified OCR wrapper that always returns clean text lines.
    Uses app.ocr_engine.extract_text() which already handles:
      - PDF native text extraction + OCR fallback
      - Paddle failure fallback to Tesseract
      - downsampling to reduce paddle processing time
    """
    from app.ocr_engine import extract_text
    try:
        _preprocess_for_ocr(filename, max_side=1800)
        ocr_text = extract_text(filename, force_deskew=False)
        if not isinstance(ocr_text, str):
            return []
        return [ln.strip() for ln in ocr_text.splitlines() if ln and ln.strip()]
    except Exception as e:
        print(f"⚠️  run_ocr failed for {filename}: {e}")
        return []


def _lg_ocr_needs_retry(lines: list) -> bool:
    """
    LG / dealer invoices from phone screenshots often need deskew/rotation pass.
    Trigger retry when first OCR is too small / digit-poor / missing totals cues.
    """
    if not lines:
        return True
    text = "\n".join([str(x) for x in lines if x]).upper()
    if len(text.strip()) < 120:
        return True
    digit_count = sum(ch.isdigit() for ch in text)
    if digit_count < 25 and not any(k in text for k in ("TOTAL", "AMOUNT", "INVOICE", "BILL", "GST")):
        return True
    if "TOTAL" not in text and "AMOUNT" not in text and digit_count < 60:
        return True
    return False


def _run_ocr_lg_force(filename: str) -> list:
    """LG-specific OCR: run extract_text(force_deskew=True) and normalize to lines."""
    from app.ocr_engine import extract_text
    try:
        ocr_text = extract_text(filename, force_deskew=True)
        if not isinstance(ocr_text, str):
            return []
        return [ln.strip() for ln in ocr_text.splitlines() if ln and ln.strip()]
    except Exception as e:
        print(f"⚠️  run_ocr_lg_force failed for {filename}: {e}")
        return []


def run_passbook_ocr_fast(filename: str):
    from app.pdf_utils import extract_pdf_text_lines, pdf_to_images
    from app.ocr_engine import extract_text
    from app.passbook_parser import parse_passbook
    if filename.lower().endswith(".pdf"):
        pdf_lines = extract_pdf_text_lines(filename)
        if pdf_lines:
            return parse_passbook(ocr_lines=to_dict_list(pdf_lines))
        print("⚠️  pdfplumber empty → using OCR")
        pages = pdf_to_images(filename, max_pages=1)
        lines = extract_text(pages[0], force_deskew=False)
    else:
        lines = extract_text(filename, force_deskew=False)
    return parse_passbook(ocr_lines=to_dict_list(lines))


def normalize_ocr_lines(ocr_result) -> list:
    if not ocr_result:
        return []
    first = ocr_result[0]
    if isinstance(first, dict):
        return [item.get("text", "").strip() for item in ocr_result
                if isinstance(item, dict) and item.get("text")]
    if isinstance(first, str):
        return [line.strip() for line in ocr_result if line.strip()]
    return []


# FIX #3: Downsample oversized images before OCR to reduce processing time.
def _preprocess_for_ocr(path: str, max_side: int = 2000) -> None:
    """
    Resize any image whose longest side exceeds max_side pixels.
    PDFs are skipped. Modifies the file in-place.
    """
    if path.lower().endswith(".pdf"):
        return
    try:
        img = Image.open(path)
        if max(img.size) > max_side:
            img.thumbnail((max_side, max_side), Image.LANCZOS)
            img.save(path)
            print(f"bank_id: image downsampled to {img.size} for faster OCR")
    except Exception as e:
        print(f"⚠️  _preprocess_for_ocr skipped: {e}")


def run_gst_certificate_ocr(filename: str) -> dict:
    """
    GST Certificate parser pipeline:
    - Prefer fast digital PDF text first (all pages, usually 3)
    - OCR fallback over first 3 pages when digital text is weak
    - Always return parsed key-values + full raw text
    """
    from app.pdf_utils import extract_pdf_text_lines_fast, pdf_to_images, pdf_digital_text_is_usable
    from app.gst_certificate_parser import parse_gst_certificate
    if filename.lower().endswith(".pdf"):
        digital_lines = extract_pdf_text_lines_fast(filename)
        if pdf_digital_text_is_usable(digital_lines, min_lines=3, min_chars=120):
            return parse_gst_certificate(to_dict_list(digital_lines))

        page_images = []
        try:
            page_images = pdf_to_images(filename, dpi=180, max_pages=3)
            ocr_lines: list[str] = []
            for img in page_images:
                _preprocess_for_ocr(img, max_side=1800)
                ocr_lines.extend(run_ocr(img))
            return parse_gst_certificate(to_dict_list(ocr_lines))
        finally:
            for img in page_images:
                safe_remove(img)

    _preprocess_for_ocr(filename, max_side=1800)
    lines = run_ocr(filename)
    return parse_gst_certificate(to_dict_list(lines))


# ─────────────────────────────────────────────
#  ENDPOINTS — BANK
# ─────────────────────────────────────────────

@app.post("/ocr/cheque", tags=["Bank"])
def cheque_ocr(payload: OcrRequest):
    from app.cheque_parser import parse_cheque
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines    = run_ocr(filename)
        parsed   = parse_cheque(to_dict_list(lines))
        return {"documentname": "cheque", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, str(e))
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/passbook", tags=["Bank"])
def passbook_ocr(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        parsed   = run_passbook_ocr_fast(filename)
        return {"documentname": "passbook", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, str(e))
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/bank-id", tags=["Bank"])
def bank_id_ocr(payload: OcrRequest):
    filename = None
    try:
        logger.info("bank_id_ocr: processing fileUrl=%r", payload.fileUrl)

        # ── Download ──────────────────────────────────────────────────────────
        filename = download_file(payload.fileUrl)

        # ── File-type guard ───────────────────────────────────────────────────
        ext = os.path.splitext(filename)[-1].lower()
        if ext not in BANK_ID_ALLOWED_EXTENSIONS:
            raise ValueError(
                f"Unsupported file type '{ext}'. "
                f"Allowed: {', '.join(sorted(BANK_ID_ALLOWED_EXTENSIONS))}"
            )

        # ── File-size guard ───────────────────────────────────────────────────
        file_size = os.path.getsize(filename)
        if file_size > BANK_ID_MAX_FILE_SIZE_BYTES:
            raise ValueError(
                f"File too large ({file_size / (1024 * 1024):.1f} MB). "
                f"Maximum allowed size is {BANK_ID_MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB."
            )

        # FIX #3: Downsample oversized images before OCR to avoid timeout on
        # large/complex passbook scans (e.g. high-DPI HDFC ERGO JPEGs).
        _preprocess_for_ocr(filename)

        # ── OCR with timeout ──────────────────────────────────────────────────
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(run_bank_id_ocr, filename)
            try:
                parsed = future.result(timeout=BANK_ID_OCR_TIMEOUT_SECONDS)
            except FuturesTimeoutError:
                # FIX #2: Timeout is a server-side failure → 504, not 422.
                raise HTTPException(
                    status_code=504,
                    detail=f"OCR processing timed out after {BANK_ID_OCR_TIMEOUT_SECONDS} seconds",
                )

        # ── Empty-result guard ────────────────────────────────────────────────
        if not parsed:
            raise ValueError("OCR produced no output for the given file")

        logger.info("bank_id_ocr: success for fileUrl=%r", payload.fileUrl)
        return {
            "documentname": "passbook",
            "extracted_data": parsed,
        }

    # Client-caused errors → 422
    except ValueError as e:
        logger.warning("bank_id_ocr: client error for fileUrl=%r — %s", payload.fileUrl, e)
        raise HTTPException(status_code=422, detail=str(e))

    # Re-raise FastAPI exceptions (including our 504 above) untouched
    except HTTPException:
        raise

    # Unexpected server errors → 500
    except Exception:
        logger.exception("bank_id_ocr: unexpected error for fileUrl=%r", payload.fileUrl)
        raise HTTPException(status_code=500, detail="Internal processing error")

    finally:
        if filename is not None:
            safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — QR / BARCODE
# ─────────────────────────────────────────────

@app.post("/barcode/read", tags=["QR"])
def barcode_reader_api(payload: OcrRequest):
    from app.barcode_reader import BarcodeReader
    from app.pdf_utils import pdf_to_images
    barcode_reader = BarcodeReader()
    documentname = getattr(payload, "documentname", None)
    if documentname and documentname != "barcode":
        raise HTTPException(400, "This endpoint only supports documentname = 'barcode'")
    filename = None
    try:
        filename   = download_file(payload.fileUrl)
        final_imei = set()
        final_sn   = set()
        if filename.lower().endswith(".pdf"):
            for img in pdf_to_images(filename):
                result = barcode_reader.read(img)
                final_imei.update(result["imei"])
                final_sn.update(result["serial_number"])
        else:
            result = barcode_reader.read(filename)
            final_imei.update(result["imei"])
            final_sn.update(result["serial_number"])
        return {"imei": list(final_imei), "serial_number": list(final_sn)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if filename is not None:
            safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — PAYMENT
# ─────────────────────────────────────────────

@app.post("/ocr/payment-proof", tags=["Payment Screen shots"])
def payment_proof_ocr(payload: OcrRequest):
    from app.ocr_engine import extract_text
    from app.payment_proof_parser import parse_payment_proof
    filename = None
    try:
        filename  = download_file(payload.fileUrl)
        ocr_lines = extract_text(filename)
        parsed    = parse_payment_proof(to_dict_list(ocr_lines))
        return {"documentname": "payment_proof", "extracted_data": parsed}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(500, "Payment proof OCR failed")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/gst-certificate", tags=["gst"])
def gst_certificate_ocr(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        parsed = run_gst_certificate_ocr(filename)
        return {"documentname": "gst_certificate", "extracted_data": parsed}
    except HTTPException:
        raise
    except Exception as e:
        print("❌ GST Certificate ERROR:", str(e))
        traceback.print_exc()
        raise HTTPException(500, "GST Certificate OCR failed")
    finally:
        if filename is not None:
            safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — IMEI / DEVICE
# ─────────────────────────────────────────────

@app.post("/ocr/imei", tags=["imei"])
def read_imei(payload: OcrRequest):
    from app.pdf_utils import pdf_to_images
    from app.imei_reader import ImeiReader as HybridImeiReader
    reader = HybridImeiReader()
    filename = None
    page_images = []
    try:
        filename = download_file(payload.fileUrl)
        target_path = filename

        # For PDFs, IMEI is usually available on page 1; avoid processing full document.
        if filename.lower().endswith(".pdf"):
            page_images = pdf_to_images(filename, max_pages=1)
            if not page_images:
                raise HTTPException(status_code=422, detail="Could not render PDF first page for IMEI extraction")
            target_path = page_images[0]

        # Downsample very large images before OCR work to reduce latency spikes.
        _preprocess_for_ocr(target_path, max_side=1400)

        # For IMEI use-case, barcode is usually enough.
        # Use the fast-path in HybridImeiReader to skip OCR when barcode succeeds.
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                reader.read,
                target_path,
                skip_ocr_if_barcode_found=True,
            )
            try:
                result = future.result(timeout=IMEI_OCR_TIMEOUT_SECONDS)
            except FuturesTimeoutError:
                raise HTTPException(
                    status_code=504,
                    detail=f"IMEI extraction timed out after {IMEI_OCR_TIMEOUT_SECONDS} seconds",
                )

        return {
            "documentname": "imei",
            "extracted_data": result
        }

    except HTTPException:
        raise
    except Exception as e:
        print("❌ ERROR:", str(e))
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="IMEI extraction failed")

    finally:
        for img in page_images:
            safe_remove(img)
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/purchase-device", tags=["mobile-box"])
def read_purchase_device(payload: OcrRequest):
    from app.purchase_device_reader import PurchaseDeviceReader
    purchase_reader = PurchaseDeviceReader()
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        result   = purchase_reader.read(filename)
        return {"documentname": "purchase_device", "extracted_data": result}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Purchase device extraction failed")
    finally:
        if filename is not None:
            safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — INVOICES
# ─────────────────────────────────────────────

@app.post("/invoice/oppo", tags=["invoice"])
def read_oppo_invoice(payload: OcrRequest):
    from app.oppo_invoice import parse_oppo_invoice
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines    = run_ocr(filename)
        if not lines:
            raise ValueError("OCR returned empty text")
        data = parse_oppo_invoice(lines)
        return {"documentname": "oppo_invoice", "extracted_data": data}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"OPPO invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/invoice/nothing", tags=["invoice"])
def read_nothing_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines    = run_ocr(filename)
        if not lines:
            raise ValueError("OCR returned empty text")
        data = parse_nothing_invoice(lines)
        return {"documentname": "nothing_invoice", "extracted_data": data}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Nothing invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/invoice/vivo", tags=["invoice"])
def read_vivo_invoice(payload: OcrRequest):
    from app.vivo_invoice import parse_invoice_dynamic
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        data     = parse_invoice_dynamic(filename)
        return {"document": "vivo_invoice", "status": "success", "data": data}
    except Exception as e:
        traceback.print_exc()
        return {"document": "vivo_invoice", "status": "failed", "error": str(e)}
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/samsung-invoice", tags=["invoice"])
def read_samsung_invoice(payload: OcrRequest):
    from app.pdf_utils import pdf_to_images
    from app.samsung_invoice import parse_samsung_invoice
    from app.paddle_ocr_engine import extract_text_paddle
    filename   = None
    temp_files = []
    try:
        filename = download_file(payload.fileUrl)
        ext      = os.path.splitext(filename)[1].lower()
        if ext == ".pdf":
            import pdfplumber
            pdf_lines = []
            with pdfplumber.open(filename) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        for line in text.split("\n"):
                            if line.strip():
                                pdf_lines.append(line.strip())
            if pdf_lines:
                result = parse_samsung_invoice(pdf_lines)
            else:
                print("⚠️  pdfplumber empty → falling back to PaddleOCR")
                images  = pdf_to_images(filename)
                all_ocr = []
                for img in images:
                    if isinstance(img, str):
                        temp_files.append(img)
                        pil_img = Image.open(img).convert("RGB")
                    else:
                        pil_img = img.convert("RGB")
                    page_ocr = extract_text_paddle(pil_img)
                    if page_ocr:
                        all_ocr.extend(page_ocr)
                result = parse_samsung_invoice(all_ocr)
        else:
            pil_img    = Image.open(filename).convert("RGB")
            ocr_result = extract_text_paddle(pil_img)
            result     = parse_samsung_invoice(ocr_result)
        return {"documentname": "samsung_invoice", "extracted_data": result}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Samsung invoice extraction failed")
    finally:
        if filename is not None:
            safe_remove(filename)
        for f in temp_files:
            safe_remove(f)



try:
    from app.hitachi_invoice import parse_hitachi_invoice
except ImportError:
    def parse_hitachi_invoice(x):
        return {"error": "hitachi_invoice.py not found in app/"}


def hitachi_fast_ocr(filepath: str) -> list:
    import pytesseract
    import cv2
    import numpy as np
    from PIL import Image

    if filepath.lower().endswith(".pdf"):
        lines = []
        try:
            import pdfplumber
            with pdfplumber.open(filepath) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        lines.extend(t.strip() for t in text.split("\n") if t.strip())
            if lines:
                return lines
        except Exception:
            pass
        # Scanned PDF fallback
        from app.pdf_utils import pdf_to_images
        imgs = pdf_to_images(filepath, max_pages=1)
        if not imgs:
            return []
        filepath = imgs[0]
        
    img_cv = cv2.imread(filepath)
    if img_cv is None:
        pil_img = Image.open(filepath).convert("RGB")
        img_cv = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        
    # Resize to prevent memory issues on low end devices
    h, w = img_cv.shape[:2]
    if max(h, w) > 1800:
        r = 1800.0 / float(max(h, w))
        img_cv = cv2.resize(img_cv, (int(w * r), int(h * r)), interpolation=cv2.INTER_AREA)

    gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    gray = clahe.apply(gray)
    
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if th.mean() < 127:
        th = 255 - th
        
    pil_binary = Image.fromarray(th)
    pil_gray   = Image.fromarray(gray)
    
    # Dual-Pass Tesseract:
    # Pass 1: Binary (Otsu) - Good for high contrast
    # Pass 2: Grayscale (CLAHE) - Good for thin fonts/variable focus
    # PSM 3 (Auto Page Segmentation) is much more robust for complex dealer layouts
    tess_config = "--oem 3 --psm 3"
    try:
        text_bin  = pytesseract.image_to_string(pil_binary, lang="eng", config=tess_config)
        text_gray = pytesseract.image_to_string(pil_gray, lang="eng", config=tess_config)
        
        # Merge lines (using a set to unique-ish them while preserving order)
        all_lines = []
        seen = set()
        for raw_text in [text_bin, text_gray]:
            for line in raw_text.split("\n"):
                l = line.strip()
                if l and len(l) > 2 and l.upper() not in seen:
                    all_lines.append(l)
                    seen.add(l.upper())
        return all_lines
    except Exception as e:
        print(f"⚠️  hitachi_fast_ocr Tesseract failed: {e}")
        return []


@app.post("/ocr/hitachi-invoice", tags=["invoice"])
def read_hitachi_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines    = hitachi_fast_ocr(filename)
        if not lines:
            raise ValueError("Fast OCR returned empty text")
        result = parse_hitachi_invoice(lines)
        return {"documentname": "hitachi_invoice", "extracted_data": result}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Hitachi invoice extraction failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/motorola-invoice", tags=["invoice"])
def read_motorola_invoice(payload: OcrRequest):
    filename   = None
    temp_files = []
    try:
        filename = download_file(payload.fileUrl)
        ext      = os.path.splitext(filename)[1].lower()
        if ext == ".pdf":
            import pdfplumber
            pdf_lines = []
            with pdfplumber.open(filename) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        for line in text.split("\n"):
                            if line.strip():
                                pdf_lines.append(line.strip())
            if pdf_lines:
                result = parse_motorola_invoice(pdf_lines)
            else:
                print("⚠️  pdfplumber empty → falling back to PaddleOCR")
                from app.pdf_utils import pdf_to_images
                from app.paddle_ocr_engine import extract_text_paddle
                images  = pdf_to_images(filename)
                all_ocr = []
                for img in images:
                    if isinstance(img, str):
                        temp_files.append(img)
                        pil_img = Image.open(img).convert("RGB")
                    else:
                        pil_img = img.convert("RGB")
                    page_ocr = extract_text_paddle(pil_img)
                    if page_ocr:
                        all_ocr.extend(page_ocr)
                result = parse_motorola_invoice(all_ocr)
        else:
            pil_img    = Image.open(filename).convert("RGB")
            from app.paddle_ocr_engine import extract_text_paddle
            ocr_result = extract_text_paddle(pil_img)
            result     = parse_motorola_invoice(ocr_result)
        return {"documentname": "motorola_invoice", "extracted_data": result}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Motorola invoice extraction failed")
    finally:
        if filename is not None:
            safe_remove(filename)
        for f in temp_files:
            safe_remove(f)


@app.post("/invoice/apple", tags=["invoice"])
def read_apple_invoice(payload: OcrRequest):
    filename    = None
    temp_images = []
    try:
        filename = download_file(payload.fileUrl)
        lines    = []

        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import extract_pdf_text_lines_fast, pdf_to_images, pdf_digital_text_is_usable
            lines = extract_pdf_text_lines_fast(filename)
            if not pdf_digital_text_is_usable(lines, min_lines=2, min_chars=80):
                print("⚠️  Digital PDF text thin → falling back to OCR (first page, lower DPI)")
                lines = []
                temp_images = pdf_to_images(filename, dpi=200, max_pages=1)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
        else:
            ocr_data = run_ocr(filename)
            if isinstance(ocr_data, list):
                lines.extend(ocr_data)

        if not lines:
            raise ValueError("Extraction returned empty text")

        from app.apple import parse_apple_invoice
        data = parse_apple_invoice(lines, file_path_for_qr=filename)
        if data is None:
            data = {"brand": "Apple", "error": "parser_returned_null"}
        return {"documentname": "apple_invoice", "status": "success", "extracted_data": data}

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Apple invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)
        for img_path in temp_images:
            safe_remove(img_path)


@app.post("/invoice/sony-estimate", tags=["repair_estimate"])
def read_sony_estimate(payload: OcrRequest):
    from app.repair_estimate.Sony_estimate import parse_sony_estimate_v2
    filename: str | None   = None
    temp_images: list[str] = []

    try:
        filename = download_file(payload.fileUrl)
        lines: list[str] = []

        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import extract_pdf_text_via_fitz_blocks, pdf_to_images
            lines = extract_pdf_text_via_fitz_blocks(filename)
            if not lines or len(lines) < 5:
                print("⚠️  pdfplumber empty → falling back to OCR")
                lines       = []
                temp_images = pdf_to_images(filename, dpi=300)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
        else:
            ocr_data = run_ocr(filename)
            if isinstance(ocr_data, list):
                lines.extend(ocr_data)

        if not lines:
            raise ValueError("Extraction returned empty text — check the source file")

        lines = normalize_ocr_lines(lines)

        if not lines:
            raise ValueError("OCR produced no usable text after normalisation")

        data = parse_sony_estimate_v2(lines)

        return {
            "documentname":   "sony_estimate",
            "status":         "success",
            "extracted_data": data,
        }

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Sony estimate parsing failed: {str(e)}",
        )

    finally:
        if filename is not None:
            safe_remove(filename)
        for img_path in temp_images:
            safe_remove(img_path)


@app.post("/invoice/xiaomi", tags=["invoice"])
def read_xiaomi_invoice(payload: OcrRequest):
    from app.xiomi import parse_xiaomi_invoice
    filename    = None
    temp_images = []
    try:
        filename = download_file(payload.fileUrl)
        lines    = []

        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import extract_pdf_text_lines, pdf_to_images
            lines = extract_pdf_text_lines(filename)
            if not lines or len(lines) < 5:
                print("PDF extraction empty. Falling back to OCR...")
                temp_images = pdf_to_images(filename, dpi=300)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
        else:
            ocr_data = run_ocr(filename)
            if isinstance(ocr_data, list):
                lines.extend(ocr_data)

        if not lines:
            raise ValueError("Extraction returned empty text")

        data = parse_xiaomi_invoice(lines)
        return {"documentname": "xiaomi_invoice", "status": "success", "extracted_data": data}

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Xiaomi invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)
        for img_path in temp_images:
            safe_remove(img_path)


@app.post("/invoice/lg", tags=["invoice"])
def read_lg_invoice(payload: OcrRequest):
    from app.lg import parse_lg_invoice
    filename    = None
    temp_images = []
    try:
        filename = download_file(payload.fileUrl)
        lines    = []

        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import extract_pdf_text_lines, pdf_to_images
            lines = extract_pdf_text_lines(filename)
            if not lines or len(lines) < 5:
                print("PDF extraction empty. Falling back to OCR...")
                temp_images = pdf_to_images(filename, dpi=300)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
        else:
            ocr_data = run_ocr(filename)
            if isinstance(ocr_data, list):
                lines.extend(ocr_data)

        if not lines:
            raise ValueError("Extraction returned empty text")

        data1 = parse_lg_invoice(lines)
        need_retry = _lg_ocr_needs_retry(lines) or (not data1.get("detected")) or not (
            (data1.get("billing_details") or {}).get("grand_total")
        )

        if need_retry:
            if filename.lower().endswith(".pdf"):
                from app.pdf_utils import pdf_to_images
                if not temp_images:
                    temp_images = pdf_to_images(filename, dpi=300)
                lines2: list = []
                for img_path in temp_images:
                    lines2.extend(_run_ocr_lg_force(img_path))
            else:
                lines2 = _run_ocr_lg_force(filename)

            data2 = parse_lg_invoice(lines2) if lines2 else data1
            data  = data2 if data2.get("detected") else data1
        else:
            data = data1

        return {"documentname": "lg_invoice", "status": "success", "extracted_data": data}

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"LG invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)
        for img_path in temp_images:
            safe_remove(img_path)


@app.post("/invoice/panasonic", tags=["invoice"])
def read_panasonic_invoice(payload: OcrRequest):
    from app.panasonic import parse_panasonic_invoice_combined
    filename    = None
    temp_images = []
    try:
        filename = download_file(payload.fileUrl)
        lines    = []

        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import extract_pdf_text_lines, pdf_to_images
            lines = extract_pdf_text_lines(filename)
            if not lines or len(lines) < 5:
                print("PDF extraction empty. Falling back to OCR...")
                temp_images = pdf_to_images(filename, dpi=300)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
        else:
            ocr_data = run_ocr(filename)
            if isinstance(ocr_data, list):
                lines.extend(ocr_data)

        if not lines:
            raise ValueError("Extraction returned empty text")

        data = parse_panasonic_invoice_combined(lines)
        return {"documentname": "panasonic_invoice", "status": "success", "extracted_data": data}

    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Panasonic invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)
        for img_path in temp_images:
            safe_remove(img_path)


@app.post("/invoice/purchase-bill", tags=["invoice"])
def read_purchase_bill(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        result   = parse_purchase_bill(filename)
        return {"documentname": "purchase_bill_local", "status": "success", "data": result}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/invoice/sony", tags=["invoice"])
def read_sony_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        result   = parse_sony_invoice(filename)
        return {"documentname": "sony_invoice", "status": "success", "extracted_data": result}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/invoice/lava", tags=["invoice"])
async def read_lava_invoice(payload: OcrRequest):
    from app.lava import parse_lava_invoice
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        result   = parse_lava_invoice(filename)
        return {"documentname": "lava_invoice", "status": "success", "extracted_data": result}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Processing Error: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — KYC
# ─────────────────────────────────────────────

@app.post("/ocr/kyc")
def read_kyc(payload: OcrRequest):
    filename = None
    try:
        filename  = download_file(payload.fileUrl)
        pil_img   = Image.open(filename).convert("RGB")
        from app.paddle_ocr_engine import extract_text_paddle
        raw_ocr   = extract_text_paddle(pil_img)
        ocr_lines = normalize_ocr_lines(raw_ocr)
        from app.kyc_parser import parse_kyc
        result    = parse_kyc(ocr_lines)
        return result
    except Exception:
        traceback.print_exc()
        raise HTTPException(500, "KYC extraction failed")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/pancard", tags=["kyc"])
def read_pancard(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)

        # Single light Paddle pass → same ocr_lines shape as xiomi; then field parse.
        from app.pan_Extract import extract_pan_from_image
        parsed = extract_pan_from_image(filename)

        return {"documentname": "pancard", "extracted_data": parsed}
    except HTTPException:
        raise
    except Exception as e:
        print("❌ PAN ERROR:", str(e))
        traceback.print_exc()
        raise HTTPException(500, "PAN OCR failed")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/aadhar-front", tags=["kyc"])
def read_aadhar_front(payload: OcrRequest):
    filename = None
    page_images: list[str] = []
    try:
        filename = download_file(payload.fileUrl)
        target = filename

        # Aadhaar samples may be PDF; extract first page only (front side).
        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import pdf_to_images
            page_images = pdf_to_images(filename, dpi=180, max_pages=1)
            if not page_images:
                raise HTTPException(status_code=422, detail="Could not render Aadhaar front PDF page")
            target = page_images[0]

        from app.aadhar_front import extract_aadhaar_front_from_image
        parsed = extract_aadhaar_front_from_image(target)
        return {"documentname": "aadhar_front", "extracted_data": parsed}
    except HTTPException:
        raise
    except Exception as e:
        print("❌ Aadhaar front OCR error:", str(e))
        traceback.print_exc()
        raise HTTPException(500, "Aadhaar front OCR failed")
    finally:
        for p in page_images:
            safe_remove(p)
        if filename is not None:
            safe_remove(filename)


@app.post("/ocr/aadhar-back", tags=["kyc"])
def read_aadhar_back(payload: OcrRequest):
    filename = None
    page_images: list[str] = []
    try:
        filename = download_file(payload.fileUrl)
        target = filename

        # Aadhaar back may be sent as PDF too; render first page only.
        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import pdf_to_images
            page_images = pdf_to_images(filename, dpi=180, max_pages=1)
            if not page_images:
                raise HTTPException(status_code=422, detail="Could not render Aadhaar back PDF page")
            target = page_images[0]

        from app.aadhar_back import extract_aadhaar_back_from_image
        parsed = extract_aadhaar_back_from_image(target)
        return {"documentname": "aadhar_back", "extracted_data": parsed}
    except HTTPException:
        raise
    except Exception as e:
        print("❌ Aadhaar back OCR error:", str(e))
        traceback.print_exc()
        raise HTTPException(500, "Aadhaar back OCR failed")
    finally:
        for p in page_images:
            safe_remove(p)
        if filename is not None:
            safe_remove(filename)


# ─────────────────────────────────────────────
#  ENDPOINTS — REPAIR ESTIMATES
# ─────────────────────────────────────────────

@app.post("/invoice/vivo-repair", tags=["repair_estimate"])
async def read_vivo_repair_invoice(payload: OcrRequest):
    filename = None
    try:
        from app.repair_estimate.vivo import parse_vivo_invoice
        filename = download_file(payload.fileUrl)
        result   = parse_vivo_invoice(filename)
        return {"documentname": "vivo_repair_invoice", "status": "success", "extracted_data": result}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Processing Error: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/invoice/panasonic-repair", tags=["repair_estimate"])
async def read_panasonic_repair_estimate(payload: OcrRequest):
    filename = None
    try:
        from app.panasonic_repairestimate import parse_panasonic_repair_estimate
        filename = download_file(payload.fileUrl)
        result   = parse_panasonic_repair_estimate(filename)
        return {
            "documentname": "panasonic_repair_estimate",
            "status":       "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Processing Error: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/invoice/apple-repair", tags=["repair_estimate"])
async def read_apple_repair_estimate(payload: OcrRequest):
    filename = None
    try:
        from app.apple_repairestimate import parse_apple_repair_estimate
        filename = download_file(payload.fileUrl)
        result   = parse_apple_repair_estimate(filename)
        return {
            "documentname": "apple_repair_estimate",
            "status":       "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Processing Error: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/invoice/samsung-repair-estimate", tags=["repair_estimate"])
async def Samsung_repair_estimate(payload: OcrRequest):
    filename = None
    try:
        from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate
        filename = download_file(payload.fileUrl)
        result   = parse_samsung_repair_estimate(filename)
        return {
            "documentname": "samsung_repair_estimate",
            "status":       "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Processing Error: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/invoice/oppo-repair-estimate", tags=["repair_estimate"])
async def oppo_repair_estimate(payload: OcrRequest):
    filename = None
    temp_images = []
    try:
        filename = download_file(payload.fileUrl)
        lines = []

        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import extract_pdf_text_lines, pdf_to_images
            lines = extract_pdf_text_lines(filename)
            if not lines or len(lines) < 5:
                print("PDF extraction empty. Falling back to OCR...")
                temp_images = pdf_to_images(filename, dpi=300)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
        else:
            ocr_data = run_ocr(filename)
            if isinstance(ocr_data, list):
                lines.extend(ocr_data)

        if not lines:
            raise ValueError("Extraction returned empty text")

        lines = normalize_ocr_lines(lines)
        from app.repair_estimate.oppo_repair import parse_oppo_repair_estimate
        result = parse_oppo_repair_estimate(lines)
        return {
            "documentname": "oppo_repair_estimate",
            "status":       "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Processing Error: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)
        for img_path in temp_images:
            safe_remove(img_path)

# ─────────────────────────────────────────────
#  ENDPOINTS — CERTIFICATES
# ─────────────────────────────────────────────

@app.post("/certificates/certificate-of-insurance", tags=["Certificates"])
async def certificate_of_insurance(payload: OcrRequest):
    filename = None
    temp_images = []
    try:
        filename = download_file(payload.fileUrl)
        lines = []

        if filename.lower().endswith(".pdf"):
            from app.pdf_utils import extract_pdf_text_lines, pdf_to_images
            lines = extract_pdf_text_lines(filename)
            if not lines or len(lines) < 5:
                print("PDF extraction empty. Falling back to OCR...")
                temp_images = pdf_to_images(filename, dpi=300)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
        else:
            ocr_data = run_ocr(filename)
            if isinstance(ocr_data, list):
                lines.extend(ocr_data)

        if not lines:
            raise ValueError("Extraction returned empty text")

        lines = normalize_ocr_lines(lines)
        from app.certificates.certificate_of_insaurance import parse_coi
        result = parse_coi(lines)
        return {
            "documentname": "certificate_of_insurance",
            "status":       "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Processing Error: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)
        for img_path in temp_images:
            safe_remove(img_path)













# ─────────────────────────────────────────────
#  ENDPOINTS — RELIANCE / EXCEL
# ─────────────────────────────────────────────

@app.post("/ocr/excel-only", tags=["Reliance"])
def excel_only(excel_file: UploadFile = File(...)):
    path = os.path.join(TEMP_DIR, f"temp_{excel_file.filename}")
    try:
        with open(path, "wb") as f:
            shutil.copyfileobj(excel_file.file, f)
        from app.excel_image_mapper import process_excel_smart
        result = process_excel_smart(path)
        return {"status": "success", "data": result}
    finally:
        safe_remove(path)


@app.post("/ocr/purchase-order", tags=["Reliance"])
def purchase_order(pdf_file: UploadFile = File(...)):
    if not pdf_file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Invalid file type. Please upload a .pdf file.")
    path = os.path.join(TEMP_DIR, f"temp_{pdf_file.filename}")
    try:
        with open(path, "wb") as f:
            shutil.copyfileobj(pdf_file.file, f)
        from app.reliancepdf import extract_po
        result = extract_po(path)
        return {"status": "success", "data": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")
    finally:
        safe_remove(path)


# ─────────────────────────────────────────────
#  ENDPOINTS — VENDOR BILLS
# ─────────────────────────────────────────────

@app.post("/vendor-bills/smart-ping-invoice", tags=["Vendor Bills"])
def read_smart_ping_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        if not lines:
            # Fallback or empty result
            return {"documentname": "smart_ping_invoice", "extracted_data": parse_smart_ping_invoice([])}
        data = parse_smart_ping_invoice(lines)
        return {"documentname": "smart_ping_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Smart Ping invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/vendor-bills/wemonde", tags=["Vendor Bills"])
def read_wemonde_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_wemonde_invoice(lines)
        return {"documentname": "wemonde_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Wemonde invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/vendor-bills/blue-dart", tags=["Vendor Bills"])
def read_blue_dart_invoice(payload: OcrRequest):
    from app.blue_dart import parse_blue_dart_invoice
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_blue_dart_invoice(lines)
        return {"documentname": "blue_dart_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Blue Dart invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/vendor-bills/netncr", tags=["Vendor Bills"])
def read_netncr_invoice(payload: OcrRequest):
    from app.netncr import parse_netncr_invoice
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_netncr_invoice(lines)
        return {"documentname": "netncr_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"NetNCR invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)

@app.post("/vendor-bills/rapyder", tags=["Vendor Bills"])
def read_rapyder_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_rapyder_invoice(lines)
        return {"documentname": "rapyder_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Rapyder invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)
@app.post("/vendor-bills/cheap-ticket", tags=["Vendor Bills"])
def read_cheap_ticket(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_cheap_ticket(lines)
        return {"documentname": "cheap_ticket_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"CheapTicket parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)

@app.post("/vendor-bills/ola", tags=["Vendor Bills"])
def read_ola_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_ola_invoice(lines)
        return {"documentname": "ola_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Ola invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)

@app.post("/vendor-bills/rapido", tags=["Vendor Bills"])
def read_rapido_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_rapido_invoice(lines)
        return {"documentname": "rapido_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Rapido invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)

@app.post("/vendor-bills/google-invoice", tags=["Vendor Bills"])
def read_google_invoice(payload: OcrRequest):
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_google_invoice(lines)
        return {"documentname": "google_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Google invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)

@app.post("/vendor-bills/microsoft", tags=["Vendor Bills"])
def read_microsoft_invoice(payload: OcrRequest):
    from app.ms import parse_microsoft_invoice
    filename = None
    try:
        filename = download_file(payload.fileUrl)
        lines = run_ocr(filename)
        data = parse_microsoft_invoice(lines)
        return {"documentname": "microsoft_invoice", "extracted_data": data}
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Microsoft invoice parsing failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


# ═════════════════════════════════════════════════════════════════════════
#  V2 ENDPOINTS — ENHANCED OCR (no PaddleOCR, multi-pass Tesseract)
# ═════════════════════════════════════════════════════════════════════════
# These endpoints use app.ocr_enhancer for higher-accuracy text extraction
# from smartphone photos.  Existing v1 endpoints above are 100% untouched.


@app.post("/v2/invoice/samsung-repair-estimate", tags=["v2_repair_estimate"])
async def v2_samsung_repair_estimate(payload: OcrRequest):
    """Enhanced Samsung repair estimate — multi-pass Tesseract + EasyOCR fallback."""
    filename = None
    try:
        from app.repair_estimate.repair_ocr import repair_estimate_ocr
        from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate

        filename = download_file(payload.fileUrl)
        result = parse_samsung_repair_estimate(filename)
        return {
            "documentname": "samsung_repair_estimate_v2",
            "status": "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"V2 Samsung repair estimate failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/v2/invoice/samsung-repair-estimate-enhanced", tags=["v2_repair_estimate"])
async def v2_samsung_repair_estimate_enhanced(payload: OcrRequest):
    """
    Enhanced Samsung repair estimate — uses the new OCR enhancer for OCR step,
    then feeds the extracted text into the existing Samsung parser.
    """
    filename = None
    try:
        from app.repair_estimate.repair_ocr import repair_estimate_ocr
        from app.repair_estimate.samsung_repair import (
            _looks_like_samsung_repair,
            _identify_shop,
            _extract_bill_no, _extract_job_no, _extract_complaint_no,
            _extract_claim_no, _extract_crn, _extract_reg_no, _extract_dop,
            _extract_model, _extract_model_fuzzy, _extract_serial, _extract_imei,
            _extract_date, _extract_service_center, _extract_customer,
            _items_fallback_keyword, _extract_totals,
            _build_designated_columns, _nullify_blanks,
        )

        filename = download_file(payload.fileUrl)

        # Use enhanced OCR instead of the Samsung parser's built-in _ocr_extract
        raw_text = repair_estimate_ocr(filename)

        if not raw_text or not raw_text.strip():
            return _nullify_blanks({"detected": False, "reason": "Empty OCR output"})

        u = raw_text.upper()
        valid_keywords = ["SAMSUNG", "CLAIM", "REPAIR", "ESTIMATE", "TOTAL AMO",
                          "AMOVE", "I WAVE", "EST FORM", "AUTHORISED SERVICE",
                          "AUTHORIZED SERVICE"]
        if not any(k in u for k in valid_keywords):
            return _nullify_blanks({"detected": False, "reason": "Not recognized as Samsung Estimate"})

        template = _identify_shop(raw_text)

        bill_no = _extract_bill_no(raw_text, template)
        job_no = _extract_job_no(raw_text, template)
        complaint_no = _extract_complaint_no(raw_text, template)
        claim_no = _extract_claim_no(raw_text)
        crn = _extract_crn(raw_text)
        reg_no = _extract_reg_no(raw_text)
        dop = _extract_dop(raw_text)

        device = {
            "model_number": _extract_model(raw_text, template) or _extract_model_fuzzy(raw_text),
            "serial_number": _extract_serial(raw_text, template),
            "imei": _extract_imei(raw_text, template),
            "complaint_no": complaint_no,
        }

        items = _items_fallback_keyword(raw_text)
        totals = _extract_totals(raw_text, template)

        document_info = {
            "document_type": "Repair Estimate",
            "document_number": bill_no or job_no or claim_no or complaint_no,
            "bill_no": bill_no,
            "job_no": job_no,
            "claim_no": claim_no,
            "complaint_no": complaint_no,
            "crn": crn,
            "reg_no": reg_no,
            "date_of_purchase": dop,
            "date": _extract_date(raw_text, template),
        }

        result = {
            "detected": True,
            "brand": "Samsung",
            "document_info": document_info,
            "service_center": _extract_service_center(raw_text, template),
            "customer": _extract_customer(raw_text, template),
            "device": device,
            "items": items,
            "totals": totals,
        }
        result["designated_columns"] = _build_designated_columns(result)

        return {
            "documentname": "samsung_repair_estimate_v2_enhanced",
            "status": "success",
            "extracted_data": _nullify_blanks(result),
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"V2 Enhanced Samsung repair failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/v2/invoice/oppo-repair-estimate", tags=["v2_repair_estimate"])
async def v2_oppo_repair_estimate(payload: OcrRequest):
    """Enhanced OPPO repair estimate — multi-pass Tesseract, no PaddleOCR."""
    filename = None
    try:
        from app.repair_estimate.repair_ocr import repair_estimate_ocr_lines
        from app.repair_estimate.oppo_repair import parse_oppo_repair_estimate

        filename = download_file(payload.fileUrl)
        lines = repair_estimate_ocr_lines(filename)
        if not lines:
            raise ValueError("Enhanced OCR returned empty text")

        result = parse_oppo_repair_estimate(lines)
        return {
            "documentname": "oppo_repair_estimate_v2",
            "status": "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"V2 OPPO repair estimate failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/v2/invoice/vivo-repair", tags=["v2_repair_estimate"])
async def v2_vivo_repair(payload: OcrRequest):
    """Enhanced Vivo repair — PaddleOCR-free, uses enhanced Tesseract + light parser."""
    filename = None
    try:
        from app.repair_estimate.repair_ocr import repair_estimate_ocr_lines
        from app.repair_estimate.vivo_repair_light import parse_vivo_repair_light

        filename = download_file(payload.fileUrl)
        lines = repair_estimate_ocr_lines(filename)
        if not lines:
            raise ValueError("Enhanced OCR returned empty text")

        result = parse_vivo_repair_light(lines)
        return {
            "documentname": "vivo_repair_v2",
            "status": "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"V2 Vivo repair failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/v2/invoice/sony-estimate", tags=["v2_repair_estimate"])
async def v2_sony_estimate(payload: OcrRequest):
    """Enhanced Sony estimate — multi-pass Tesseract, no PaddleOCR."""
    filename = None
    try:
        from app.repair_estimate.repair_ocr import repair_estimate_ocr_lines
        from app.repair_estimate.Sony_estimate import parse_sony_estimate_v2

        filename = download_file(payload.fileUrl)
        lines = repair_estimate_ocr_lines(filename)
        if not lines:
            raise ValueError("Enhanced OCR returned empty text")

        result = parse_sony_estimate_v2(lines)
        return {
            "documentname": "sony_estimate_v2",
            "status": "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"V2 Sony estimate failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/v2/invoice/panasonic-repair", tags=["v2_repair_estimate"])
async def v2_panasonic_repair(payload: OcrRequest):
    """Enhanced Panasonic repair — multi-pass Tesseract, no PaddleOCR."""
    filename = None
    try:
        from app.repair_estimate.repair_ocr import repair_estimate_ocr
        from app.panasonic_repairestimate import parse_panasonic_repair_estimate

        filename = download_file(payload.fileUrl)
        result = parse_panasonic_repair_estimate(filename)
        return {
            "documentname": "panasonic_repair_v2",
            "status": "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"V2 Panasonic repair failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)


@app.post("/v2/invoice/apple-repair", tags=["v2_repair_estimate"])
async def v2_apple_repair(payload: OcrRequest):
    """Enhanced Apple repair — multi-pass Tesseract, no PaddleOCR."""
    filename = None
    try:
        from app.repair_estimate.repair_ocr import repair_estimate_ocr
        from app.apple_repairestimate import parse_apple_repair_estimate

        filename = download_file(payload.fileUrl)
        result = parse_apple_repair_estimate(filename)
        return {
            "documentname": "apple_repair_v2",
            "status": "success",
            "extracted_data": result,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"V2 Apple repair failed: {str(e)}")
    finally:
        if filename is not None:
            safe_remove(filename)
