import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ocr_engine import extract_text

failed_files = [
    "01_032026177158_RepairEstt_inbound8174392128454763692.jpg",
    "06_042026177251_lqgdxmzk_wamidHBgMOTE3NjY3NjM4ODE0FQIAEhggQUNEOERDNjYyNTE0RjBGRTA1MzlBREQ1NEMxNzhBRDcA.jpg",
    "08_032026176936_jdepvzhs_wamidHBgMOTE3ODcwMDAwMTQzFQIAEhggQUNEMkRGNDQ2NEQ4N0JEMDc4ODM0OUIyRUQ1M0MxOEUA.jpg",
    "09_022026176095_RepairEstt_WhatsApp_Image_2026-04-01_at_11.36.20_AM_1.jpeg",
    "10_032026177181_RepairEstt_IMG-20260402-WA0020.jpg",
    "14_032026177123_yockezqo_wamidHBgMOTE2Mjk5Njg1OTQwFQIAEhggQUNBMDJGRkVEOUJBMjRFODAzQTI5OTIxRTAxMjgzRDQA.jpg",
    "15_032026176714_jtxdvxav_wamidHBgMOTE4ODc3NjYyODg4FQIAEhggQUNGREI2MkQyOENEREMxMTE3RTk4MkVDMDRENEIzMzMA.jpg",
    "16_042026177225_RepairEstt_77377938-cc02-48a1-a055-9309d9398008.jpeg",
    "17_032026177163_RepairEstt_20260401_144105.jpg",
    "18_032026177170_RepairEstt_IMG-20260328-WA0012.jpg",
    "19_032026177195_RepairEstt_WhatsApp_Image_2026-03-31_at_7.10.13_PM.jpeg"
]

sample_dir = "sample_images"
out_path = "failed_ocr_dump.txt"

with open(out_path, "w", encoding="utf-8") as f:
    for idx, filename in enumerate(failed_files):
        print(f"Extracting {filename}...")
        text = extract_text(os.path.join(sample_dir, filename))
        f.write(f"=== FILE {idx+1}: {filename} ===\n")
        f.write(text + "\n")
        f.write("="*80 + "\n\n")

print(f"Dumped to {out_path}")
