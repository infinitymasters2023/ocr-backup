import os
import json
import sys
import traceback
from pathlib import Path

# Adjust path for internal imports
sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate
from app.samsung_invoice import parse_samsung_invoice
from app.repair_estimate.oppo_repair import parse_oppo_repair_estimate
from app.ocr_engine import extract_text

SAMPLE_DIR = Path("temp_new_samples")
RESULTS_DIR = Path("diagnostic_results")
RESULTS_DIR.mkdir(exist_ok=True)

def diag_file(fp: Path):
    print(f"\nProcessing: {fp.name}")
    try:
        # 1. OCR
        raw_text = extract_text(str(fp))
        ocr_lines = raw_text.splitlines() if isinstance(raw_text, str) else []
        
        # 2. Try Parsers
        results = {
            "file": fp.name,
            "raw_ocr": raw_text[:2000] if isinstance(raw_text, str) else "",
            "samsung_repair": None,
            "samsung_invoice": None,
            "oppo_repair": None
        }
        
        # Try Samsung Repair
        try:
            res = parse_samsung_repair_estimate(str(fp))
            results["samsung_repair"] = {
                "detected": res.get("detected"),
                "score": sum(1 for v in res.values() if v and v != "0.00" and v != "null")
            }
        except:
            results["samsung_repair"] = {"error": traceback.format_exc()}

        # Try Samsung Invoice
        try:
            res = parse_samsung_invoice(ocr_lines)
            results["samsung_invoice"] = {
                "invoice_no": res.get("invoice_header", {}).get("invoice_no"),
                "buyer": res.get("buyer", {}).get("name")
            }
        except:
            results["samsung_invoice"] = {"error": traceback.format_exc()}

        # Try Oppo Repair
        try:
            res = parse_oppo_repair_estimate(ocr_lines)
            results["oppo_repair"] = {
                "order_number": res.get("order_number"),
                "sum": res.get("Sum")
            }
        except:
            results["oppo_repair"] = {"error": traceback.format_exc()}

        # Save result
        with open(RESULTS_DIR / f"{fp.stem}.json", "w", encoding="utf-8") as f:
            json.dump(results, f, indent=4)
            
    except Exception as e:
        print(f"FAILED {fp.name}: {e}")
        traceback.print_exc()

if __name__ == "__main__":
    files = sorted(list(SAMPLE_DIR.glob("*")))
    for fp in files:
        diag_file(fp)
