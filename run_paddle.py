from app.paddle_ocr_engine import extract_text_paddle
from PIL import Image
import glob
import collections

paths = glob.glob(r"C:\Users\techm\.gemini\antigravity\brain\cab4d0f0-a35b-44f6-b373-4f41e20321f3\media*.*")
for p in paths:
    print(f"--- {p} ---")
    img = Image.open(p).convert("RGB")
    res = extract_text_paddle(img)
    print([r['text'] for r in res] if res else [])
