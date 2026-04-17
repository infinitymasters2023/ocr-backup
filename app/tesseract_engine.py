import os
import pytesseract
from PIL import Image

# Search paths for Tesseract executable
TESSERACT_PATHS = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Users\{}\AppData\Local\Tesseract-OCR\tesseract.exe".format(os.getlogin()),
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    r"tesseract.exe", # If in PATH
]

def _init_tesseract():
    if getattr(_init_tesseract, "done", False):
        return
    
    found = False
    for path in TESSERACT_PATHS:
        if os.path.exists(path):
            pytesseract.pytesseract.tesseract_cmd = path
            found = True
            break
    
    if not found:
        # Check if it's in system PATH
        try:
            import subprocess
            subprocess.run(["tesseract", "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            pytesseract.pytesseract.tesseract_cmd = "tesseract"
        except Exception:
            print("WARNING: Tesseract executable not found. Please install it to use Tesseract OCR.")
    
    _init_tesseract.done = True

def extract_text_tesseract_fast(image_input) -> list:
    """
    Unified Tesseract extractor. 
    Accepts pil_img or path.
    Returns list of dicts: [{"text": str, "confidence": float}, ...]
    """
    _init_tesseract()
    
    if isinstance(image_input, str):
        img = Image.open(image_input).convert("L")
    else:
        img = image_input.convert("L")

    # resize for speed/accuracy balance
    max_width = 1400
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, int(img.height * ratio)), Image.BICUBIC)

    # config: oem 3 (LSTM), psm 6 (Assume a single uniform block of text)
    custom_config = r'--oem 3 --psm 6 -c preserve_interword_spaces=1'

    try:
        text = pytesseract.image_to_string(img, config=custom_config)
    except Exception as e:
        print(f"Tesseract failed: {e}")
        return []

    lines = []
    for line in text.split("\n"):
        line = line.strip()
        if line:
            # Tesseract image_to_string doesn't return confidence per line easily, 
            # set a default or use image_to_data for high granularity if needed.
            lines.append({"text": line, "confidence": 0.85})

    return lines
