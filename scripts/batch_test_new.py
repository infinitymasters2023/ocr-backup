"""
Batch test Samsung repair extractor on the new sample_images_new folder.
Outputs per-file extraction summaries to console AND a CSV/text report.
Run: python scripts/batch_test_new.py
"""
import sys, os, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Keep GEMINI_API_KEY from environment to enable AI fallback for low-scoring docs
# Set with: $env:GEMINI_API_KEY="your_key" before running

import app.repair_estimate.samsung_repair as _mod
_mod.SHOP_TEMPLATES = _mod._load_templates()

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "sample_images_new"
REPORT_PATH = Path(__file__).resolve().parents[1] / "batch_test_new_report.txt"

KEY_FIELDS = [
    ("document_info", "date"),
    ("document_info", "bill_no"),
    ("document_info", "job_no"),
    ("document_info", "claim_no"),
    ("service_center", "name"),
    ("service_center", "gstin"),
    ("service_center", "phone"),
    ("customer", "name"),
    ("customer", "phone"),
    ("device", "model_number"),
    ("device", "serial_number"),
    ("device", "imei"),
    ("totals", "parts_total"),
    ("totals", "labour_charges"),
    ("totals", "grand_total"),
    ("totals", "amount_in_words"),
]

def score(result):
    """Score a result: count non-null key fields."""
    present = 0
    for section, field in KEY_FIELDS:
        val = result.get(section, {})
        if isinstance(val, dict) and val.get(field) is not None:
            present += 1
    return present, len(KEY_FIELDS)

def fmt(val):
    if val is None:
        return "❌ null"
    if isinstance(val, float):
        return f"✅ {val:,.2f}"
    return f"✅ {str(val)[:60]}"

files = sorted(SAMPLE_DIR.iterdir())
all_results = []

print(f"\n{'='*80}")
print(f"  BATCH EXTRACTION TEST  ({len(files)} files)")
print(f"{'='*80}\n")

with open(REPORT_PATH, "w", encoding="utf-8") as report:
    total_score = 0
    total_max = 0

    for idx, fp in enumerate(files, 1):
        print(f"\n[{idx:02d}/{len(files)}] {fp.name}")
        report.write(f"\n{'='*70}\n")
        report.write(f"FILE {idx:02d}: {fp.name}\n")
        report.write(f"{'='*70}\n")

        try:
            result = _mod.parse_samsung_repair_estimate(str(fp))
            detected = result.get("detected", False)

            if not detected:
                reason = result.get("reason", "unknown")
                print(f"  ⚠️  NOT DETECTED: {reason}")
                report.write(f"  NOT DETECTED: {reason}\n")
                all_results.append({"file": fp.name, "detected": False, "score": 0, "max": len(KEY_FIELDS)})
                continue

            sc, sm = score(result)
            pct = sc / sm * 100
            total_score += sc
            total_max += sm

            print(f"  ✅ DETECTED  score={sc}/{sm} ({pct:.0f}%)")
            report.write(f"  DETECTED  score={sc}/{sm} ({pct:.0f}%)\n\n")

            for section, field in KEY_FIELDS:
                val = result.get(section, {})
                val = val.get(field) if isinstance(val, dict) else None
                line = f"  {section}.{field:<20}: {fmt(val)}"
                print(line)
                report.write(line + "\n")

            # Print all items
            items = result.get("items", [])
            report.write(f"\n  ITEMS ({len(items)}):\n")
            for it in items:
                line = f"    [{it['sno']}] part={it.get('part_code')} desc={it.get('description','')[:40]} total={it.get('total_amount')}"
                report.write(line + "\n")
                print(line)

            all_results.append({"file": fp.name, "detected": True, "score": sc, "max": sm})

        except Exception as e:
            import traceback
            err = traceback.format_exc()
            print(f"  💥 EXCEPTION: {e}")
            report.write(f"  EXCEPTION: {e}\n{err}\n")
            all_results.append({"file": fp.name, "detected": False, "score": 0, "max": len(KEY_FIELDS), "error": str(e)})

    # Summary
    detected_count = sum(1 for r in all_results if r["detected"])
    avg_score = total_score / total_max * 100 if total_max else 0

    summary = f"""
{'='*80}
  SUMMARY
  Files:          {len(files)}
  Detected:       {detected_count}/{len(files)}
  Avg field fill: {avg_score:.1f}%
  Total score:    {total_score}/{total_max}
{'='*80}
"""
    print(summary)
    report.write(summary)

print(f"\nFull report saved to: {REPORT_PATH}")
