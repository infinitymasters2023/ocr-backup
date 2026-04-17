import sys
import os
sys.path.append(os.getcwd())
import re
from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate, _ocr_extract, _PART_CODE_PAT

def debug_file(path):
    print(f"--- Debugging {path} ---")
    raw_text = _ocr_extract(path)
    print(f"Raw Text Length: {len(raw_text)}")
    print("First 200 chars of raw text:")
    print(raw_text[:200])
    print("-" * 20)
    
    # Check part codes
    matches = list(_PART_CODE_PAT.finditer(raw_text.upper()))
    print(f"Part Code matches found: {len(matches)}")
    for m in matches:
        print(f"  Match: {m.group(1)} at {m.start()}")
        
    res = parse_samsung_repair_estimate(path)
    import json
    # Filter items to see if they're there
    it = res.get("items", [])
    print(f"Items extracted: {len(it)}")
    for i in it:
        print(f"  Item: {i.get('part_code')} | {i.get('total_amount')}")

if __name__ == "__main__":
    import sys
    path = "c:\\Users\\techm\\Desktop\\Nikhil\\text ocr python\\python-text-ocr\\sample_images_batch2\\06_032026177101_RepairEstt_mansoor.pdf"
    if len(sys.argv) > 1:
        path = sys.argv[1]
    debug_file(path)
