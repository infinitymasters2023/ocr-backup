import sys
import json
from pathlib import Path

# Adjust path if running from root
from app.hitachi_invoice import parse_hitachi_invoice
from app.ocr_engine import extract_text
from PIL import Image
try:
    from app.paddle_ocr_engine import extract_text_paddle
except ImportError:
    pass

def run_test(image_path: str):
    print(f"\n📂 Loading: {image_path}\n")
    p = Path(image_path)
    if not p.exists():
        print(f"[ERROR] File not found: {p}")
        return
        
    print("Running OCR on image (might take a moment)...")
    try:
        # Use primary OCR engine (mix of paddle/tesseract)
        ocr_result = extract_text(str(p))
    except Exception as e:
        print(f"Error with primary OCR, falling back to paddle: {e}")
        try:
            pil_img = Image.open(str(p)).convert("RGB")
            ocr_result = extract_text_paddle(pil_img)
        except Exception as e2:
            print(f"Paddle also failed: {e2}")
            return
            
    print("\n--- OCR Extracted Text ---")
    if isinstance(ocr_result, list):
        if len(ocr_result) > 0 and isinstance(ocr_result[0], dict):
            for i in ocr_result:
                print(i.get("text", ""))
        else:
            for i in ocr_result:
                print(i)
    elif isinstance(ocr_result, str):
        print(ocr_result)
    print("--------------------------\n")
    
    # Process through the parser
    if isinstance(ocr_result, str):
        ocr_result = ocr_result.splitlines()

    print("Running Hitachi Parser...")
    data = parse_hitachi_invoice(ocr_result)
    
    SEP = "=" * 65
    print(SEP)
    for section, content in data.items():
        if section == "raw_text":
            continue
        print(f"\n▶ {section.upper()}")
        if isinstance(content, dict):
            for k, v in content.items():
                print(f"   {k:<20}: {v}")
        elif isinstance(content, list):
            for row in content:
                print("  ", row)
            if not content:
                print("   (empty)")
    print(f"\n{SEP}\n")
    
    out = "hitachi_invoice_output.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    print(f"✅  JSON saved → {out}")

if __name__ == "__main__":
    if len(sys.argv) > 1:
        run_test(sys.argv[1])
    else:
        print("Usage: python test_hitachi.py <path_to_hitachi_invoice_image>")
