import os
import json
import sys
from pathlib import Path

# Adjust path for internal imports
sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from app.hitachi_invoice import parse_hitachi_invoice
from app.ocr_engine import extract_text

SAMPLE_DIR = Path("temp_new_samples")
RESULTS_DIR = Path("hitachi_diagnostic_results")
RESULTS_DIR.mkdir(exist_ok=True)

def diag_hitachi(fp: Path):
    print(f"\nProcessing Hitachi Diag: {fp.name}")
    try:
        # 1. OCR
        raw_text = extract_text(str(fp))
        ocr_lines = raw_text.splitlines() if isinstance(raw_text, str) else []
        
        # 2. Parse with Hitachi Parser
        res = parse_hitachi_invoice(ocr_lines)
        
        # 3. Store Result
        result = {
            "file": fp.name,
            "detected_header": res.get("invoice_header"),
            "detected_totals": res.get("totals"),
            "items_count": len(res.get("items", [])),
            "supplier_name": res.get("supplier", {}).get("name"),
            "buyer_name": res.get("buyer", {}).get("name"),
            "raw_text_sneak": raw_text[:500] if isinstance(raw_text, str) else ""
        }
        
        with open(RESULTS_DIR / f"{fp.stem}.json", "w", encoding="utf-8") as f:
            json.dump(result, f, indent=4)
            
    except Exception as e:
        print(f"FAILED {fp.name}: {e}")

if __name__ == "__main__":
    files = sorted(list(SAMPLE_DIR.glob("*")))
    for fp in files:
        diag_hitachi(fp)
