"""
Dump raw OCR text for specific failing files so we can analyze extraction patterns.
"""
import sys, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app.repair_estimate.samsung_repair as _mod

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "sample_images_new"
OUT = Path(__file__).resolve().parents[1] / "raw_ocr_dump_new.txt"

# Files with score 0 or low we need to analyze
TARGET_FILES = [
    "022026175393_RepairEstt_inbound8628482771808628906.jpg",     # score 0
    "032026176658_RepairEstt_IMG-20260318-WA0033.jpg",             # score 0
    "032026176364_RepairEstt_Screenshot_20260318_132658.jpg",      # score 3 - no model
    "032026176429_RepairEstt_27951.jpg",                           # score 3 - no total
    "032026176774_RepairEstt_WhatsApp_Image_2026_03_23_at_6_46_39_PM.jpeg",  # score 1
    "032026176373_RepairEstt_IMG_20260318_144907.jpg",             # score 5 - no total
    "032026176873_RepairEstt_IMG-20260323-WA0031.jpg",             # score 5 - no labour
    "032026176435_RepairEstt_ESTIMAT.jpg",                         # score 5 - no total
    "032026176597_RepairEstt_inbound7087839365318650375.jpg",      # score 8 but gt=1.0 wrong
    "032026176768_RepairEstt_8a4f8fc0-5404-4021-8f36-e1cd0d6dd2fb.jpeg",  # score 7, gt=2.0 wrong
    "032026176221_RepairEstt_New_Doc_03-20-2026_17.53.pdf",        # score 5, no totals
    "032026176637_RepairEstt_IMG-20260322-WA0024.jpg",             # score 6, no model
]

with open(OUT, "w", encoding="utf-8") as f:
    for fname in TARGET_FILES:
        fp = SAMPLE_DIR / fname
        print(f"Extracting OCR: {fname}")
        try:
            text = _mod._ocr_extract(str(fp))
            f.write(f"\n{'='*80}\n")
            f.write(f"FILE: {fname}\n")
            f.write(f"{'='*80}\n")
            f.write(text)
            f.write("\n")
        except Exception as e:
            f.write(f"ERROR: {e}\n")

print(f"\nDump saved to: {OUT}")
