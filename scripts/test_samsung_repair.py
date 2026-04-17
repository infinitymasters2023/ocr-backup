"""
Local test for Samsung repair estimate extractor.
Run from repo root:
    python scripts/test_samsung_repair.py
Uses the batch image URLs from the already-downloaded temp files,
and also downloads fresh test images to verify all layouts.
"""
import json
import os
import sys
import urllib.request
import tempfile
from pathlib import Path

# Make sure repo root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate

# ──────────────────────────────────────────────────────────────────────────────
# Test image URLs covering all 5 layouts we observed in the samples
# (replace with real URLs from your doc.infyshield.com storage)
# ──────────────────────────────────────────────────────────────────────────────
TEST_URLS = [
    # Add any Samsung repair estimate URLs you want to test here
    # e.g.: "https://doc.infyshield.com/Documents/FGI/.../samsung_estimate.jpg"
]

# ──────────────────────────────────────────────────────────────────────────────
# Also test with any local files already in the project temp dirs
# ──────────────────────────────────────────────────────────────────────────────
def find_local_test_files():
    """Find existing images in temp folders that could be Samsung estimates."""
    local_files = []
    base = Path(__file__).resolve().parents[1]
    for folder in ["temp", "temp_uploads"]:
        folder_path = base / folder
        if folder_path.exists():
            for f in folder_path.iterdir():
                if f.suffix.lower() in {".jpg", ".jpeg", ".png", ".pdf"}:
                    local_files.append(str(f))
    return local_files


def run_test(file_path: str, label: str = "") -> None:
    label = label or os.path.basename(file_path)
    print(f"\n{'='*70}")
    print(f"  FILE : {label}")
    print(f"{'='*70}")
    try:
        result = parse_samsung_repair_estimate(file_path)
        detected = result.get("detected", False)
        print(f"  detected      : {detected}")
        if not detected:
            print(f"  reason        : {result.get('reason', 'N/A')}")
            return

        doc  = result.get("document_info") or {}
        sc   = result.get("service_center") or {}
        cus  = result.get("customer") or {}
        dev  = result.get("device") or {}
        tot  = result.get("totals") or {}
        items = result.get("items") or []

        print(f"\n  ── Document Info ──")
        print(f"  type          : {doc.get('document_type')}")
        print(f"  bill_no       : {doc.get('bill_no')}")
        print(f"  job_no        : {doc.get('job_no')}")
        print(f"  date          : {doc.get('date')}")

        print(f"\n  ── Service Center ──")
        print(f"  name          : {sc.get('name')}")
        print(f"  address       : {sc.get('address')}")
        print(f"  phone         : {sc.get('phone')}")
        print(f"  gstin         : {sc.get('gstin')}")
        print(f"  pan           : {sc.get('pan')}")

        print(f"\n  ── Customer ──")
        print(f"  name          : {cus.get('name')}")
        print(f"  address       : {cus.get('address')}")
        print(f"  phone         : {cus.get('phone')}")

        print(f"\n  ── Device ──")
        print(f"  model         : {dev.get('model_number')}")
        print(f"  serial        : {dev.get('serial_number')}")
        print(f"  imei          : {dev.get('imei')}")

        print(f"\n  ── Items ({len(items)}) ──")
        for it in items:
            print(f"    [{it.get('sno')}] {it.get('part_code','N/A'):18s} "
                  f"{str(it.get('description',''))[:30]:30s} "
                  f"qty={it.get('quantity','?')}  "
                  f"total=₹{it.get('total_amount','?')}")

        print(f"\n  ── Totals ──")
        print(f"  parts_total   : ₹{tot.get('parts_total')}")
        print(f"  labour        : ₹{tot.get('labour_charges')}")
        print(f"  others        : ₹{tot.get('others_charges')}")
        print(f"  service_tax   : ₹{tot.get('service_tax')}")
        print(f"  cgst          : ₹{tot.get('cgst')}")
        print(f"  sgst          : ₹{tot.get('sgst')}")
        print(f"  igst          : ₹{tot.get('igst')}")
        print(f"  total_gst     : ₹{tot.get('total_gst')}")
        print(f"  grand_total   : ₹{tot.get('grand_total')}")
        print(f"  in_words      : {tot.get('amount_in_words')}")

        # Save JSON output
        out_dir = Path(tempfile.gettempdir()) / "samsung_repair_test"
        out_dir.mkdir(exist_ok=True)
        safe_name = re.sub(r"[^A-Za-z0-9]+", "_", label)[:60]
        out_file  = out_dir / f"{safe_name}.json"
        out_file.write_text(
            json.dumps(result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n  ✅  Saved → {out_file}")

    except Exception as e:
        import traceback
        print(f"  ❌  ERROR: {e}")
        traceback.print_exc()


import re   # needed for safe_name in run_test

def main():
    work_dir = Path(tempfile.gettempdir()) / "samsung_repair_test"
    work_dir.mkdir(exist_ok=True)

    # ── A. Test with URL downloads ──────────────────────────────────────────
    for url in TEST_URLS:
        fname  = url.split("/")[-1]
        ext    = Path(fname).suffix.lower()
        if ext not in {".jpg", ".jpeg", ".png", ".pdf"}:
            print(f"  SKIP (unsupported ext): {fname}")
            continue
        local  = work_dir / fname
        if not local.exists():
            print(f"  Downloading {fname}...")
            try:
                urllib.request.urlretrieve(url, str(local))
            except Exception as e:
                print(f"  Download failed: {e}")
                continue
        run_test(str(local), fname)

    # ── B. Test with existing local temp files ──────────────────────────────
    local_files = find_local_test_files()
    if local_files:
        print(f"\n{'─'*70}")
        print(f"  Found {len(local_files)} local temp file(s) — testing first 5 ...")
        for f in local_files[:5]:
            run_test(f)
    else:
        print("\n  No local temp files found. Add URLs to TEST_URLS or drop images in /temp/.")

    if not TEST_URLS and not local_files:
        print("\n  ⚠️  No test files available.")
        print(  "  Add Samsung estimate image URLs to TEST_URLS in this script, or")
        print(  "  copy image files into the project /temp/ folder.")


if __name__ == "__main__":
    main()
