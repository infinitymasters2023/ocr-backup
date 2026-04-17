import sys
sys.path.append(r"c:\Users\techm\Desktop\Nikhil\text ocr python\python-text-ocr")
from app.ocr_engine import _extract_text_tesseract
from PIL import Image
import glob
import os

paths = glob.glob(r"C:\Users\techm\.gemini\antigravity\brain\cab4d0f0-a35b-44f6-b373-4f41e20321f3\media*.*")
output_file = "raw_ocr_dump_analysis.txt"

with open(output_file, "w", encoding="utf-8") as f:
    for p in paths:
        f.write(f"\n{'='*50}\n")
        f.write(f"FILE: {os.path.basename(p)}\n")
        f.write(f"{'='*50}\n")
        try:
            pil_img = Image.open(p).convert("RGB")
            text = _extract_text_tesseract(pil_img)
            f.write(text)
        except Exception as e:
            f.write(f"Error: {e}")
        f.write("\n")

print(f"Dumped raw OCR to {output_file}")
