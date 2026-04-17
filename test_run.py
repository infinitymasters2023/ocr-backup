import sys
sys.path.append(r"c:\Users\techm\Desktop\Nikhil\text ocr python\python-text-ocr")
from app.hitachi_invoice import parse_hitachi_invoice
import json
import glob
import pytesseract
from app.ocr_engine import _extract_text_tesseract
from PIL import Image

def hitachi_fast_ocr(filepath: str) -> list:
    if filepath.lower().endswith(".pdf"):
        return []
    pil_img = Image.open(filepath).convert("RGB")
    text = _extract_text_tesseract(pil_img)
    return [l.strip() for l in text.split("\n") if l.strip()]

paths = glob.glob(r"C:\Users\techm\.gemini\antigravity\brain\cab4d0f0-a35b-44f6-b373-4f41e20321f3\media*.*")
print(f"Found {len(paths)} images.")

for p in paths:
    print(f"\n--- {p} ---")
    try:
        text = hitachi_fast_ocr(p)
        print("\n[RAW OCR TEXT]")
        print("\n".join(text))
        print("-" * 20)
        res = parse_hitachi_invoice(text)
        print(json.dumps(res, indent=2))
    except Exception as e:
        print("Error:", e)
