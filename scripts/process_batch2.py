import os
import requests
import urllib.parse
import sys
from pathlib import Path

urls = [
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/042026177225_RepairEstt_77377938-cc02-48a1-a055-9309d9398008.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177163_RepairEstt_20260401_144105.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177170_RepairEstt_IMG-20260328-WA0012.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177195_RepairEstt_WhatsApp_Image_2026-03-31_at_7.10.13_PM.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176819_jqcyqpys_wamidHBgMOTE3OTc5ODUxMjExFQIAEhggQUNBQUZBQTRENjA1NThFOEE0MTUxOTQ1NUVBOEE2MDcA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177101_RepairEstt_mansoor.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176600_RepairEstt_inbound3045856739367906932.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176520_RepairEstt_Media_-_2026-03-30T175746.776.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176644_RepairEstt_New_Doc_03-30-2026_14.40.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176857_RepairEstt_AnyScanner_03_30_2026.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176832_JobSheet_IMG-20260330-WA0026.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176752_RepairEstt_WhatsApp_Image_2026-03-28_at_6.46.05_PM.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177057_RepairEstt_IMG-20260329-WA0048.jpg"
]

out_dir = "sample_images_batch2"
os.makedirs(out_dir, exist_ok=True)

for i, url in enumerate(urls):
    filename = os.path.basename(urllib.parse.urlparse(url).path)
    file_path = os.path.join(out_dir, f"{i+1:02d}_{filename}")
    
    if os.path.exists(file_path):
        print(f"Skipping {filename}, already exists.")
        continue
        
    print(f"Downloading {filename}...")
    try:
        response = requests.get(url, stream=True)
        response.raise_for_status()
        with open(file_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
    except Exception as e:
        print(f"Error downloading {filename}: {e}")

print("Downloads complete. Evaluating...")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate

files = sorted([f for f in os.listdir(out_dir) if os.path.isfile(os.path.join(out_dir, f))])

from app.ocr_engine import extract_text

failed_files = []

for file in files:
    file_path = os.path.join(out_dir, file)
    print(f"\nProcessing: {file}")
    
    try:
        result = parse_samsung_repair_estimate(file_path)
        
        detected = result.get("detected", False)
        if not detected:
            print(f"  ❌ Failed: Document not detected as Samsung Estimate")
            failed_files.append((file, "not_detected"))
            continue
            
        dev = result.get("device", {})
        tot = result.get("totals", {})
        cus = result.get("customer", {})
        items = result.get("items", [])
        
        missing = []
        if not dev.get("model_number"): missing.append("model")
        if not tot.get("grand_total"): missing.append("total")
        if not items: missing.append("items")
        
        critical_missing_count = sum([1 for m in missing if m in ["model", "total", "items"]])
        
        if critical_missing_count > 0:
            print(f"  ❌ Failed: Missing critical fields: {missing}")
            failed_files.append((file, "missing_fields"))
        else:
            print(f"  ✅ Passed locally! (Missing minor: {missing if missing else 'None'})")
            
    except Exception as e:
        print(f"  ❌ Error: {e}")
        failed_files.append((file, f"error: {str(e)}"))

if failed_files:
    print("\n--- DUMPING OCR FOR FAILED FILES ---")
    out_path = "failed_ocr_dump_batch2.txt"
    with open(out_path, "w", encoding="utf-8") as f:
        for fname, reason in failed_files:
            f.write(f"=== FILE: {fname} ({reason}) ===\n")
            text = extract_text(os.path.join(out_dir, fname))
            f.write(text + "\n")
            f.write("="*80 + "\n\n")
    print(f"Dumped failed OCR texts to {out_path}")
