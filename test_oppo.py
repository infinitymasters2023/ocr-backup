import sys
import json
from app.repair_estimate.oppo_repair import parse_oppo_repair_estimate
from app.ocr_engine import extract_text

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python test_oppo.py <image_path>")
        sys.exit(1)
        
    image_path = sys.argv[1]
    raw_text = extract_text(image_path)
    lines = raw_text.split('\n')
    
    result = parse_oppo_repair_estimate(lines)
    print(json.dumps(result, indent=2))