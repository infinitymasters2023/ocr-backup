import os
# Skip slow/fragile model hoster checks as early as possible (before any OCR imports).
os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

# Imports moved inside functions to prevent startup hangs
# from paddleocr import PaddleOCR
# import paddleocr

_PADDLEOCR_VERSION = None
_IS_NEW_API = None

def _get_paddle_api_info():
    global _PADDLEOCR_VERSION, _IS_NEW_API
    if _PADDLEOCR_VERSION is not None:
        return _PADDLEOCR_VERSION, _IS_NEW_API
    import paddleocr
    _PADDLEOCR_VERSION = tuple(int(x) for x in paddleocr.__version__.split(".")[:2])
    _IS_NEW_API = _PADDLEOCR_VERSION >= (2, 8)
    print(f"PaddleOCR version: {paddleocr.__version__}, using {'new' if _IS_NEW_API else 'old'} API")
    return _PADDLEOCR_VERSION, _IS_NEW_API
_OCR_SINGLETON = None
_OCR_INIT_FAILED = False
# Lightweight pipeline for small documents (e.g. PAN): skips doc-orientation + unwarp models.
_OCR_FAST_SINGLETON = None
_OCR_FAST_INIT_FAILED = False


def _get_ocr_fast():
    """
    PaddleOCR 3.x loads heavy doc preprocessor models (orientation + unwarp) by default.
    For PAN-sized images, detection + recognition alone is enough and much faster.
    """
    global _OCR_FAST_SINGLETON, _OCR_FAST_INIT_FAILED
    if _OCR_FAST_SINGLETON is not None:
        return _OCR_FAST_SINGLETON
    if _OCR_FAST_INIT_FAILED:
        return _get_ocr()

    try:
        os.environ.setdefault("FLAGS_use_mkldnn", "0")
        os.environ.setdefault("FLAGS_enable_pir_api", "0")
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")

        # Smaller limit speeds detection for PAN-sized images.
        det_limit = int(os.getenv("PAN_PADDLE_DET_LIMIT", "512"))
        
        from paddleocr import PaddleOCR
        _, is_new_api = _get_paddle_api_info()

        if is_new_api:
            try:
                _OCR_FAST_SINGLETON = PaddleOCR(
                    lang="en",
                    device="cpu",
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                    text_det_limit_side_len=det_limit,
                )
            except TypeError:
                _OCR_FAST_SINGLETON = PaddleOCR(
                    use_angle_cls=False,
                    lang="en",
                    device="cpu",
                    enable_mkldnn=False,
                )
            print("PaddleOCR (light / PAN) initialized successfully")
        else:
            _OCR_FAST_SINGLETON = PaddleOCR(
                use_angle_cls=False,
                lang="en",
                rec_batch_num=16,
                enable_mkldnn=True,
                use_gpu=False,
                det_limit_side_len=min(det_limit, 960),
            )
            print("PaddleOCR (light / PAN, old API) initialized successfully")
    except Exception as e:
        print(f"PaddleOCR fast init failed, falling back to default OCR: {e}")
        _OCR_FAST_INIT_FAILED = True
        _OCR_FAST_SINGLETON = None

    return _OCR_FAST_SINGLETON or _get_ocr()


def _get_ocr():
    """
    Lazy OCR initialization:
    - prevents heavy model checks at app import/startup
    - initializes only when Paddle path is actually used
    """
    global _OCR_SINGLETON, _OCR_INIT_FAILED
    if _OCR_SINGLETON is not None:
        return _OCR_SINGLETON
    if _OCR_INIT_FAILED:
        return None

    try:
        # Reduce startup latency/noise on Windows CPU setups.
        os.environ.setdefault("FLAGS_use_mkldnn", "0")
        os.environ.setdefault("FLAGS_enable_pir_api", "0")
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")

        from paddleocr import PaddleOCR
        _, is_new_api = _get_paddle_api_info()

        if is_new_api:
            _OCR_SINGLETON = PaddleOCR(
                use_angle_cls=False,
                lang="en",
                device="cpu",
                enable_mkldnn=False,
            )
            print("PaddleOCR initialized successfully (new API)")
        else:
            try:
                _OCR_SINGLETON = PaddleOCR(
                    use_angle_cls=False,
                    lang="en",
                    rec_batch_num=16,
                    enable_mkldnn=True,
                    use_gpu=False,
                    det_limit_side_len=960,
                )
                print("PaddleOCR initialized successfully (old API)")
            except Exception:
                _OCR_SINGLETON = PaddleOCR(
                    use_angle_cls=False,
                    lang="en",
                    rec_batch_num=16,
                    det_limit_side_len=960,
                )
                print("PaddleOCR initialized successfully (old API fallback)")
    except Exception as e:
        print(f"PaddleOCR init failed: {e}")
        _OCR_INIT_FAILED = True
        _OCR_SINGLETON = None

    return _OCR_SINGLETON


def _paddle_result_to_outputs(result) -> list:
    outputs = []
    if not result:
        return outputs
    # New API returns list of dicts
    if isinstance(result, list) and len(result) > 0 and isinstance(result[0], dict):
        texts = result[0].get("rec_texts", [])
        scores = result[0].get("rec_scores", [])
        for text, score in zip(texts, scores):
            text = str(text).strip()
            if text:
                outputs.append({
                    "text": text,
                    "confidence": round(float(score), 3)
                })
        return outputs

    # Old API returns list of lists: [[box, (text, conf)], ...]
    for block in result:
        if block is None:
            continue
        for item in block:
            try:
                text, conf = item[1]
                if text.strip():
                    outputs.append({
                        "text": text.strip(),
                        "confidence": round(float(conf), 3)
                    })
            except Exception:
                pass

    return outputs


def extract_text_paddle(pil_img: Image.Image):
    ocr = _get_ocr()
    if ocr is None:
        print("PaddleOCR not initialized.")
        return []

    max_width = 1200
    if pil_img.width > max_width:
        ratio = max_width / pil_img.width
        pil_img = pil_img.resize(
            (max_width, int(pil_img.height * ratio)),
            Image.BILINEAR
        )

    img = np.array(pil_img.convert("RGB"))

    try:
        result = ocr.ocr(img)
    except Exception as e:
        print("PaddleOCR failed:", e)
        return []

    return _paddle_result_to_outputs(result)


def extract_text_paddle_light(pil_img: Image.Image, *, max_width: int | None = None):
    """
    Single fast Paddle pass for small images (PAN): light pipeline + smaller resize.
    Returns the same list[dict] shape as extract_text_paddle (xiomi-style).
    """
    ocr = _get_ocr_fast()
    if ocr is None:
        return []

    # Smaller resize = faster inference (PAN font is large enough).
    if max_width is None:
        max_width = int(os.getenv("PAN_PADDLE_MAX_WIDTH", "700"))
    if pil_img.width > max_width:
        ratio = max_width / pil_img.width
        pil_img = pil_img.resize(
            (max_width, int(pil_img.height * ratio)),
            Image.BILINEAR
        )

    img = np.array(pil_img.convert("RGB"))
    try:
        result = ocr.ocr(img)
    except Exception as e:
        print("PaddleOCR (light) failed:", e)
        return []

    return _paddle_result_to_outputs(result)