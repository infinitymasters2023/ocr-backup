import os
import re
import cv2
import numpy as np
from PIL import Image

from app.image_orientation import auto_rotate_and_deskew

# OCR Engines (Lazily imported to keep startup light)
_PADDLE_EXTRACTOR = None
_EASYOCR_EXTRACTOR = None

def _get_paddle_extractor():
    global _PADDLE_EXTRACTOR
    if _PADDLE_EXTRACTOR is not None:
        return _PADDLE_EXTRACTOR
    
    # PaddleOCR is heavy. We only import it if explicitly needed or as a last resort.
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")
    try:
        from app.paddle_ocr_engine import extract_text_paddle as _fn
        _PADDLE_EXTRACTOR = _fn
    except Exception:
        _PADDLE_EXTRACTOR = None
    return _PADDLE_EXTRACTOR

def _get_easyocr_extractor():
    global _EASYOCR_EXTRACTOR
    if _EASYOCR_EXTRACTOR is not None:
        return _EASYOCR_EXTRACTOR
    try:
        from app.easy_ocr_engine import extract_text_easyocr as _fn
        _EASYOCR_EXTRACTOR = _fn
    except Exception:
        _EASYOCR_EXTRACTOR = None
    return _EASYOCR_EXTRACTOR


def _env_flag(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return str(v).strip().lower() in {"1", "true", "yes", "on"}


def _extract_text_tesseract(pil_img: Image.Image) -> str:
    import pytesseract
    from PIL import ImageOps, ImageFilter
    import numpy as np
    import cv2

    img = pil_img.convert("L")

    # Keep preprocessing lightweight for better throughput.
    if img.width < 1200:
        scale = 1.5
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.BICUBIC)

    # Improve contrast and remove tiny noise specks.
    img = ImageOps.autocontrast(img)
    img = img.filter(ImageFilter.MedianFilter(size=3))

    # Binarization (Otsu) works better than a fixed threshold across
    # different scans, improving numeric/decimal recognition.
    arr = np.array(img)
    _, th = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Ensure we have dark text on light background.
    # If the whole image becomes mostly dark, invert.
    if th.mean() < 127:
        th = 255 - th
    img = Image.fromarray(th)

    # Tesseract works best with grayscale; convert to improve speed/quality.
    def run_tesseract(img_to_ocr, config: str) -> str:
        try:
            return pytesseract.image_to_string(img_to_ocr, lang="eng", config=config)
        except Exception:
            return ""

    def text_quality_score(s: str) -> tuple[int, int, int]:
        """
        Higher score means likely better OCR orientation.
        Prioritize meaningful words and digits over noisy single-char lines.
        """
        up = (s or "").upper()
        words = [w for w in re.findall(r"[A-Z0-9]{3,}", up)]
        keyword_hits = sum(
            1
            for k in (
                "INVOICE",
                "BILL",
                "GST",
                "TOTAL",
                "AMOUNT",
                "DATE",
                "PANASONIC",
                "RUPEES",
                "TAX",
            )
            if k in up
        )
        digit_count = sum(ch.isdigit() for ch in up)
        return (keyword_hits, len(words), digit_count)

    # Fast first pass.
    base = img
    text = run_tesseract(base, "--oem 3 --psm 6")
    
    # If screenshot contains UI chrome (top bars/buttons), first pass often
    # becomes low-quality. Try a few crops and pick best-scoring result.
    try:
        q0 = text_quality_score(text)
        up = (text or "").upper()
        weak_first = (len((text or "").strip()) < 250) or (q0[0] < 2 and q0[2] < 20) or (
            "SHORT ON TIME" in up or "GENERATIVE" in up or "SUMMARY" in up
        )
        # Sometimes screenshots/photos only OCR the header area.
        # If totals are missing, try bottom-focused crops too.
        missing_totals = (
            "TOTAL" not in up
            and "GRAND" not in up
            and "NET" not in up
            and "AMOUNT" not in up
        )

        if (weak_first or missing_totals) and pil_img.height > 600:
            # Remove top ~20% and ~35% and also focus on middle strip
            variants: list[Image.Image] = []
            w, h = pil_img.size
            for top_frac in (0.18, 0.28, 0.38):
                top_px = int(h * top_frac)
                if h - top_px > 200:
                    crop = pil_img.crop((0, top_px, w, h))
                    variants.append(crop.convert("L"))
            # Middle band
            mid_top = int(h * 0.25)
            mid_bot = int(h * 0.80)
            if mid_bot - mid_top > 200:
                variants.append(pil_img.crop((0, mid_top, w, mid_bot)).convert("L"))
            # Bottom band (totals often live in the lower part of invoice)
            bot_top = int(h * 0.60)
            if h - bot_top > 200:
                variants.append(pil_img.crop((0, bot_top, w, h)).convert("L"))

            best = text
            best_score = q0
            for v in variants[:4]:
                v = v.convert("L")
                v = ImageOps.autocontrast(v)
                v = v.filter(ImageFilter.MedianFilter(size=3))
                arr = np.array(v)
                _, th = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                if th.mean() < 127:
                    th = 255 - th
                v2 = Image.fromarray(th)
                cand = run_tesseract(v2, "--oem 3 --psm 6")
                sc = text_quality_score(cand)
                if sc > best_score:
                    best = cand
                    best_score = sc
            text = best
    except Exception:
        # Cropping is best-effort; keep original OCR if anything fails.
        pass

    up = text.upper()
    keywords = ("PRICE", "TAX", "TOTAL", "ESTIMATE", "RUPEE", "AMOUNT")
    digit_count = sum(1 for ch in text if ch.isdigit())
    missing_totals2 = (
        "TOTAL" not in up and "GRAND" not in up and "NET" not in up and "AMOUNT" not in up
    )

    should_retry = (
        len(text.strip()) < 20
        or (digit_count < 5 and not any(k in up for k in keywords))
        or (len(text.strip()) < 250 and not any(k in up for k in keywords))
        or (missing_totals2 and digit_count < 30 and len(text.strip()) < 600)
    )

    if not should_retry:
        return text

    # Retry with rotated variants only when first pass is weak.
    rot90 = run_tesseract(base.rotate(90, expand=True), "--oem 3 --psm 6")
    rot270 = run_tesseract(base.rotate(270, expand=True), "--oem 3 --psm 6")
    best_rot = max([text, rot90, rot270], key=text_quality_score)
    if text_quality_score(best_rot) > text_quality_score(text):
        text = best_rot

    # Last-resort fallback passes for very difficult scans/photos
    up2 = text.upper()
    digit_count2 = sum(1 for ch in text if ch.isdigit())
    needs_last_resort = (
        len(text.strip()) < 20
        or (digit_count2 < 5 and not any(k in up2 for k in keywords))
    )
    if not needs_last_resort:
        return text

    alt1 = run_tesseract(base, "--oem 3 --psm 11")
    inv = ImageOps.invert(base)
    alt2 = run_tesseract(inv, "--oem 3 --psm 6")

    # Extra hard-photo pass: stronger upscale + adaptive threshold + psm 6
    try:
        # Upscale more aggressively for WhatsApp / low-res photos
        img2 = pil_img.convert("L")
        if img2.width < 1800:
            scale2 = 2.5 if img2.width < 1200 else 2.0
            img2 = img2.resize((int(img2.width * scale2), int(img2.height * scale2)), Image.BICUBIC)
        img2 = ImageOps.autocontrast(img2)
        arr2 = np.array(img2)
        # CLAHE improves local contrast on phone photos
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        arr2 = clahe.apply(arr2)
        th2 = cv2.adaptiveThreshold(
            arr2, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 11
        )
        if th2.mean() < 127:
            th2 = 255 - th2
        img2b = Image.fromarray(th2)
        alt3 = run_tesseract(img2b, "--oem 3 --psm 6")
    except Exception:
        alt3 = ""

    # Pick the best among available strings
    candidates = [text, alt1, alt2, alt3]
    candidates = [c for c in candidates if c and c.strip()]
    if not candidates:
        return text
    candidates.sort(key=text_quality_score)
    return candidates[-1]


def _ocr_text_quality_ok(text: str) -> bool:
    """
    Lightweight quality gate for deciding whether OCR output is usable.
    Keeps image pipeline fast by avoiding expensive fallback when not needed.
    """
    s = (text or "").strip()
    if len(s) < 40:
        return False
    up = s.upper()
    keyword_hits = sum(
        1
        for k in (
            "INVOICE",
            "GST",
            "TOTAL",
            "AMOUNT",
            "DATE",
            "NO",
            "RUPEES",
            "TAX",
            "ITEM",
        )
        if k in up
    )
    digit_count = sum(ch.isdigit() for ch in s)
    return (keyword_hits >= 2 and digit_count >= 8) or (len(s) >= 180 and digit_count >= 12)


def _extract_text_from_image(pil_img: Image.Image):
    """
    Unified image OCR with engine prioritization.
    Priority (Default): Tesseract -> EasyOCR -> PaddleOCR (if enabled)
    """
    # 1. Check preference from environment
    # Supported: 'tesseract', 'easyocr', 'paddle', 'none'
    preferred_engine = os.getenv("OCR_ENGINE", "").strip().lower()
    
    # 2. Try Tesseract (Lightest)
    # Force it if preferred, or try it first if no explicit preference or specifically tesseract-first for images.
    t_first = _env_flag("OCR_TESSERACT_FIRST_FOR_IMAGES", True)
    if preferred_engine == "tesseract" or (not preferred_engine and t_first):
        t_text = _extract_text_tesseract(pil_img)
        if (preferred_engine == "tesseract") or _ocr_text_quality_ok(t_text):
            return t_text

    # 3. Try EasyOCR (Mid-weight)
    if preferred_engine == "easyocr" or not preferred_engine:
        easy_fn = _get_easyocr_extractor()
        if easy_fn:
            try:
                results = easy_fn(pil_img)
                if results:
                    return results
            except Exception as e:
                print(f"EasyOCR failed: {e}")

    # 4. Try PaddleOCR (Heavy-weight)
    # Skip if heavy engines are explicitly avoided
    skip_heavy = os.getenv("OCR_SKIP_HEAVY", "0") == "1"
    if preferred_engine == "paddle" or (not preferred_engine and not skip_heavy):
        paddle_fn = _get_paddle_extractor()
        if paddle_fn:
            try:
                results = paddle_fn(pil_img)
                if results:
                    return results
            except Exception as e:
                print(f"PaddleOCR failed: {e}")

    # 5. Final fallback to Tesseract (always better than nothing)
    return _extract_text_tesseract(pil_img)


def _extract_text_from_pdf(file_path: str) -> str:
    """Fast PDF extraction: pdfplumber first, OCR fallback for scanned PDFs."""
    try:
        import pdfplumber
        lines = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    lines.extend(line.strip() for line in text.split("\n") if line.strip())
        if lines:
            return "\n".join(lines)
    except Exception:
        pass

    # Scanned PDF: convert pages to image + OCR
    try:
        import fitz
        doc = fitz.open(file_path)
        all_lines = []
        max_pages = int(os.getenv("OCR_PDF_MAX_PAGES", "2"))
        for page_num in range(min(len(doc), max_pages)):
            page = doc.load_page(page_num)
            pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5))
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            results = _extract_text_from_image(img)
            page_text = _ocr_results_to_string(results)
            if page_text.strip():
                all_lines.append(page_text)
        doc.close()
        if all_lines:
            return "\n".join(all_lines)
        raise ValueError("OCR found no text in scanned PDF")
    except Exception as e:
        raise ValueError(f"PDF OCR failed: {e}")


def _ocr_results_to_string(results) -> str:
    """Convert PaddleOCR results to plain text string."""
    if isinstance(results, str):
        return results
    all_text = []
    for r in results:
        if isinstance(r, dict) and r.get("text"):
            txt = str(r["text"]).strip()
            if txt:
                all_text.append(txt)
        elif isinstance(r, (list, tuple)) and len(r) >= 2:
            try:
                txt = str(r[1][0]).strip()
                if txt:
                    all_text.append(txt)
            except (IndexError, TypeError):
                pass
        elif isinstance(r, str) and r.strip():
            all_text.append(r.strip())
    return "\n".join(all_text) if all_text else ""


def _correct_rotation(img_cv: np.ndarray) -> np.ndarray:
    """
    Detect and correct image rotation for cheques.

    Strategy
    ────────
    1. Portrait orientation (h > w * 1.2) → rotate 90° clockwise.
       Most sideways cheque photos are portrait-framed landscape cheques.

    2. Upside-down detection via text density heuristic:
       Split image into top and bottom halves. Cheques have more text in the
       upper half (bank name, branch, IFSC). If bottom half has more dark
       pixel density than top, the image is likely upside-down → rotate 180°.

    3. Slight skew (tilt < 15°) correction via minAreaRect on dark pixels.
       Skips large angles to avoid mis-rotating already-correct images.
    """
    h, w = img_cv.shape[:2]

    # ── Step 1: portrait → landscape (90° rotation) ──────────────────────────
    if h > w * 1.2:
        # Try both 90° rotations and pick the one with more text in upper half
        rot_cw  = cv2.rotate(img_cv, cv2.ROTATE_90_CLOCKWISE)
        rot_ccw = cv2.rotate(img_cv, cv2.ROTATE_90_COUNTERCLOCKWISE)

        def upper_text_density(img: np.ndarray) -> float:
            """Fraction of dark pixels in the top 40% of the image."""
            gray     = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            top_half = gray[: int(gray.shape[0] * 0.4), :]
            _, thresh = cv2.threshold(top_half, 180, 255, cv2.THRESH_BINARY_INV)
            return thresh.sum() / thresh.size

        # Prefer the rotation that puts more text in the upper portion
        img_cv = rot_cw if upper_text_density(rot_cw) >= upper_text_density(rot_ccw) \
                        else rot_ccw
        h, w   = img_cv.shape[:2]

    # ── Step 2: upside-down detection ────────────────────────────────────────
    gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
    top_region    = gray[: h // 2, :]
    bottom_region = gray[h // 2:, :]
    top_dark    = np.sum(top_region    < 128)
    bottom_dark = np.sum(bottom_region < 128)
    # If bottom has >60% more dark pixels than top → likely upside-down
    if bottom_dark > top_dark * 1.6:
        img_cv = cv2.rotate(img_cv, cv2.ROTATE_180)

    # ── Step 3: slight skew correction (tilt ≤ 15°) ──────────────────────────
    gray   = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
    coords = np.column_stack(np.where(gray < 180))
    if len(coords) > 200:
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = 90 + angle
        # Only correct small tilts — large angles mean wrong orientation, not skew
        if 0.5 < abs(angle) <= 15:
            center = (img_cv.shape[1] // 2, img_cv.shape[0] // 2)
            M      = cv2.getRotationMatrix2D(center, angle, 1.0)
            img_cv = cv2.warpAffine(
                img_cv, M,
                (img_cv.shape[1], img_cv.shape[0]),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_REPLICATE,
            )

    return img_cv


def extract_text(input_data, force_deskew: bool = False):
    """
    Unified OCR entry point.

    Accepts
    ───────
    - File path (str) — image or PDF
    - PIL.Image

    Behaviour
    ─────────
    - PDF       : pdfplumber (fast) → OCR fallback for scanned pages
    - force_deskew=True (cheques): full rotation + skew correction pipeline
      OLD: only called auto_rotate_and_deskew() which did not handle 90°
           rotation from portrait photos of landscape cheques.
      NEW: calls _correct_rotation() which handles portrait→landscape,
           upside-down, and slight skew in sequence.
    - Large images resized to max 1200px width before OCR (speed)
    - PaddleOCR called exactly once
    """

    fast_image_mode = _env_flag("OCR_FAST_IMAGE_MODE", True)
    enable_general_skew = _env_flag("OCR_ENABLE_GENERAL_SKEW", False)

    # ── 1. Load image ─────────────────────────────────────────────────────────
    if isinstance(input_data, Image.Image):
        pil_img = input_data

    elif isinstance(input_data, str):
        # Windows long-path support: os.path.exists/cv2.imread can fail for >260 chars
        path = input_data
        if not os.path.exists(path):
            try:
                if re.match(r"^[A-Za-z]:\\", path) and not path.startswith("\\\\?\\"):
                    lp = "\\\\?\\" + path
                    if os.path.exists(lp):
                        path = lp
            except Exception:
                pass

        if not os.path.exists(path):
            raise ValueError("extract_text expects image path or PIL.Image")

        if path.lower().endswith(".pdf"):
            return _extract_text_from_pdf(path)

        img_cv = cv2.imread(path)
        if img_cv is None:
            # Try a last fallback with PIL open (handles some long-path cases better)
            try:
                pil_img = Image.open(path).convert("RGB")
                img_cv = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
            except Exception:
                raise ValueError(f"Unable to read image: {input_data}")

        if force_deskew:
            # NEW: use full rotation-correction pipeline instead of only
            # auto_rotate_and_deskew (which only fixed slight skew).
            # This handles the three failure cases from Union Bank cheques:
            #   • Portrait photo of landscape cheque  → 90° rotate
            #   • Upside-down photo                   → 180° rotate
            #   • Slight tilt                         → skew correct
            img_cv = _correct_rotation(img_cv)
        else:
            # Fast path for normal JPEG/PNG invoices:
            # - Resize early to reduce CPU pressure.
            # - Skip expensive skew detection by default.
            h0, w0 = img_cv.shape[:2]
            if fast_image_mode and max(h0, w0) > 1800:
                ratio = 1800.0 / float(max(h0, w0))
                nw = int(w0 * ratio)
                nh = int(h0 * ratio)
                img_cv = cv2.resize(img_cv, (nw, nh), interpolation=cv2.INTER_AREA)

            if enable_general_skew:
                # Optional skew-correction for difficult images.
                gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
                edges = cv2.Canny(gray, 50, 150)
                coords = np.column_stack(np.where(edges > 0))
                angle = 0.0
                if len(coords) > 200:
                    rect = cv2.minAreaRect(coords)
                    angle = rect[-1]
                    if angle < -45:
                        angle = -(90 + angle)
                    else:
                        angle = -angle
                if 1 < abs(angle) <= 15:
                    (h, w) = img_cv.shape[:2]
                    center = (w // 2, h // 2)
                    M = cv2.getRotationMatrix2D(center, angle, 1.0)
                    img_cv = cv2.warpAffine(
                        img_cv,
                        M,
                        (w, h),
                        flags=cv2.INTER_CUBIC,
                        borderMode=cv2.BORDER_REPLICATE,
                    )

        pil_img = Image.fromarray(cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB))

    # ── 2. Resize large images ────────────────────────────────────────────────
    # Keep more resolution for OCR quality (important for Tesseract fallback).
    # Keep this close to Paddle's own cap to avoid double-resize overhead.
    max_width = int(os.getenv("OCR_MAX_IMAGE_WIDTH", "1400"))
    if pil_img.width > max_width:
        ratio    = max_width / pil_img.width
        new_size = (max_width, int(pil_img.height * ratio))
        pil_img  = pil_img.resize(new_size, Image.BILINEAR)

    # ── 3. OCR ────────────────────────────────────────────────────────────────
    results = _extract_text_from_image(pil_img)

    # ── 4. Convert to string ──────────────────────────────────────────────────
    final_text = _ocr_results_to_string(results)
    if not final_text.strip():
        raise ValueError("Empty OCR output")
    return final_text



