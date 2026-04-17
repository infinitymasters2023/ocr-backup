import os
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.ocr_engine import extract_text
import re

def identify_samples():
    sample_dir = Path("sample_images_new")
    if not sample_dir.exists():
        print(f"Directory {sample_dir} not found.")
        return

    files = list(sample_dir.glob("*.[jp][pn][g]*")) + list(sample_dir.glob("*.pdf"))
    
    for f in files[:10]:
        print(f"\nScanning: {f.name}")
        try:
            text = extract_text(str(f))
            text_upper = text.upper()
            
            brands = ["PANASONIC", "SONY", "SAMSUNG", "HITACHI", "APPLE", "VIVO", "OPPO"]
            found_brands = [b for b in brands if b in text_upper]
            
            if found_brands:
                print(f"   Detected Brands: {', '.join(found_brands)}")
            else:
                # Try to see if it's a known dealer
                dealers = ["RAIPUR", "NANDILATH", "IDEAL", "VASANTH", "SATHYA", "MEENAKSHI"]
                found_dealers = [d for d in dealers if d in text_upper]
                if found_dealers:
                    print(f"   Detected Dealers: {', '.join(found_dealers)}")
                else:
                    print("   No obvious brand/dealer detected.")
                    
            if "ESTIMATE" in text_upper or "QUOTATION" in text_upper:
                print("   Document Type: Likely REPAIR ESTIMATE")
            elif "INVOICE" in text_upper or "BILL" in text_upper:
                print("   Document Type: Likely INVOICE")
                
        except Exception as e:
            print(f"   Error processing {f.name}: {e}")

if __name__ == "__main__":
    identify_samples()
