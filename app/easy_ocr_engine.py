import os
import numpy as np
from PIL import Image

# EasyOCR is lazily imported to keep the main application light.
_READER_SINGLETON = None

def _get_reader():
    global _READER_SINGLETON
    if _READER_SINGLETON is not None:
        return _READER_SINGLETON
    
    import easyocr
    # Default to CPU to ensure it's "light". Set EASYOCR_USE_GPU=1 to enable CUDA.
    use_gpu = os.getenv("EASYOCR_USE_GPU", "0").strip().lower() in {"1", "true", "yes"}
    
    # We use 'en' by default. This will download models on first run (~100MB).
    _READER_SINGLETON = easyocr.Reader(['en'], gpu=use_gpu)
    print(f"EasyOCR initialized successfully (GPU: {use_gpu})")
    return _READER_SINGLETON

def extract_text_easyocr(pil_img: Image.Image) -> list:
    """
    Extracts text from a PIL Image using EasyOCR.
    Returns a list of dicts: [{"text": str, "confidence": float}, ...]
    """
    reader = _get_reader()
    if reader is None:
        return []

    # Optimization: resizing large images speeds up inference significantly.
    max_width = int(os.getenv("EASYOCR_MAX_WIDTH", "1200"))
    if pil_img.width > max_width:
        ratio = max_width / pil_img.width
        pil_img = pil_img.resize(
            (max_width, int(pil_img.height * ratio)),
            Image.BILINEAR
        )

    # EasyOCR works best with RGB numpy arrays.
    img_np = np.array(pil_img.convert("RGB"))

    try:
        # detail=1 returns list of [bbox, text, confidence]
        results = reader.readtext(img_np, detail=1)
    except Exception as e:
        print(f"EasyOCR extraction failed: {e}")
        return []

    outputs = []
    for (_, text, prob) in results:
        text = str(text).strip()
        if text:
            outputs.append({
                "text": text,
                "confidence": round(float(prob), 3)
            })
    
    return outputs
