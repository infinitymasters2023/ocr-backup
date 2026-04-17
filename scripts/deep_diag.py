"""
Deep diagnostic dump - prints EVERY field's raw text context for all 20 files.
Helps identify exact patterns for each failing field.
"""
import sys, os, re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app.repair_estimate.samsung_repair as _mod

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "sample_images_new"
OUT = Path(__file__).resolve().parents[1] / "deep_diag.txt"

all_files = sorted(SAMPLE_DIR.iterdir())

with open(OUT, "w", encoding="utf-8") as f:
    for fp in all_files:
        try:
            text = _mod._ocr_extract(str(fp))
        except Exception as e:
            f.write(f"\n{'='*70}\nFILE: {fp.name}\nOCR FAIL: {e}\n")
            continue
        f.write(f"\n{'='*70}\nFILE: {fp.name}\n{'='*70}\n")
        u = text.upper()
        # Print key patterns
        for label, pat in [
            ("DATE", r"DAT(?:E|ED)[^\n]{0,60}"),
            ("BILL", r"BILL[^\n]{0,60}"),
            ("SUB LINE", r"Sub:[^\n]{0,200}"),
            ("CUSTOMER", r"(?:CUSTOMER|DEAR|C/O)[^\n]{0,80}"),
            ("CUSTNAME", r"(?:TO[,\s]|C/O\.?[:\s]|MR\.?[-\s])[^\n]{0,60}"),
            ("SERIAL", r"(?:SERIAL|SL\.?NO|SL NO|SLND|SUL\.?NO|S/N)[^\n]{0,40}"),
            ("GSTIN", r"(?:GSTIN|GST\.?\s*NO)[^\n]{0,40}"),
            ("GRAND", r"GRAND[^\n]{0,60}"),
            ("TOTAL", r"TOTAL[^\n]{0,60}"),
            ("LABOUR", r"LAB(?:OUR)?[^\n]{0,60}"),
            ("AMOUNT_WORDS", r"(?:IN\s+WORDS|RUPEES)[^\n]{0,80}"),
            ("RS_AMOUNT", r"Rs\.?[^\n]{0,60}"),
        ]:
            ms = list(re.finditer(pat, text, re.IGNORECASE))
            if ms:
                f.write(f"\n-- {label}:\n")
                for m in ms[:3]:
                    f.write(f"  {repr(m.group(0)[:120])}\n")

print(f"Done: {OUT}")
