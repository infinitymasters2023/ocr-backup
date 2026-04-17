import sys
import json
from app.main import run_ocr, normalize_ocr_lines
from app.certificates.certificate_of_insaurance import parse_coi

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python test_coi.py <coi_pdf_path>")
        sys.exit(1)
        
    file_path = sys.argv[1]
    lines = run_ocr(file_path)
    lines = normalize_ocr_lines(lines)
    
    result = parse_coi(lines)
    print(json.dumps(result, indent=2))
