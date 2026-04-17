import os
import json
import sys
import re
from pathlib import Path

# Adjust path for internal imports
sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from app.hitachi_invoice import RX_GRAND_TOTAL, parse_hitachi_invoice
from app.ocr_engine import extract_text

def debug_totals(file_name):
    fp = Path("temp_new_samples") / file_name
    raw_text = extract_text(str(fp))
    print(f"\n--- DEBUG TOTALS for {file_name} ---")
    
    matches = list(RX_GRAND_TOTAL.finditer(raw_text))
    print(f"Found {len(matches)} matches for RX_GRAND_TOTAL:")
    for i, m in enumerate(matches):
        print(f"Match {i}: keyword_context='{m.group(0)[:50]!r}' -> value='{m.group(1)}'")
        
    res = parse_hitachi_invoice(raw_text.splitlines())
    print(f"Final Extracted Totals: {res.get('totals')}")

if __name__ == "__main__":
    debug_totals("08_062025165835_ProdPurchaseInvoice_ROYV.pdf")
    debug_totals("02_092025168803_ProdPurchaseInvoice_unnamed.jpg")
