import os
import sys
import json
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Disable AI for this test so we can see what local regex fails on
os.environ.pop("GEMINI_API_KEY", None)

from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate

sample_dir = "sample_images"
files = sorted([f for f in os.listdir(sample_dir) if os.path.isfile(os.path.join(sample_dir, f))])

success_count = 0
failed_files = []

for file in files:
    file_path = os.path.join(sample_dir, file)
    print(f"\nProcessing: {file}")
    
    try:
        result = parse_samsung_repair_estimate(file_path)
        
        detected = result.get("detected", False)
        if not detected:
            print(f"  ❌ Failed: Document not detected as Samsung Estimate")
            failed_files.append((file, "not_detected", result))
            continue
            
        dev = result.get("device", {})
        tot = result.get("totals", {})
        cus = result.get("customer", {})
        items = result.get("items", [])
        
        missing = []
        if not dev.get("model_number"): missing.append("model")
        if not tot.get("grand_total"): missing.append("total")
        if not items: missing.append("items")
        if not cus.get("name"): missing.append("customer")
        
        critical_missing_count = sum([1 for m in missing if m in ["model", "total", "items", "customer"]])
        
        if critical_missing_count >= 2:
            print(f"  ❌ Failed: Missing critical fields: {missing}")
            failed_files.append((file, "missing_fields", result))
        else:
            print(f"  ✅ Passed locally! (Missing minor: {missing if missing else 'None'})")
            success_count += 1
            
    except Exception as e:
        print(f"  ❌ Error: {e}")
        failed_files.append((file, f"error: {str(e)}", None))

print("\n" + "="*50)
print(f"Summary: {success_count}/{len(files)} parsed locally without AI")
print("="*50)

if failed_files:
    print("\nFailed documents:")
    for f, reason, res in failed_files:
        print(f"  - {f} ({reason})")
