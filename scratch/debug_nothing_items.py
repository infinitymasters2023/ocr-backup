import os
import requests
import json
import sys
import re

# Ensure app is in path
sys.path.append(os.getcwd())

from app.nothing_invoice import _amt, _clean, to_lines
from app.pdf_utils import extract_pdf_text_lines

def debug_extract_items(lines):
    items = []
    
    start_idx = -1
    for i, ln in enumerate(lines):
        if re.search(r"PRODUCT DETAIL|DESCRIPTION OF GOODS||ITEM NAME|PARTICULARS", ln, re.I):
            start_idx = i
            break
    print(f"DEBUG: start_idx={start_idx}")
    if start_idx == -1: return []

    end_idx = len(lines)
    for i in range(start_idx + 1, len(lines)):
        if re.search(r"ROUND OFF|SUB TOTAL|PAY AMOUNT|DISCOUNT|REMARK|AMOUNT IN WORDS", lines[i], re.I):
            end_idx = i
            break
    print(f"DEBUG: end_idx={end_idx}")

    table_lines = lines[start_idx+1:end_idx]
    
    current_desc = []
    current_numbers = []
    
    def flush(ln_idx):
        nonlocal current_desc, current_numbers
        if not current_numbers: 
            print(f"DEBUG Line {ln_idx}: Flush skipped - no numbers")
            return None
        
        valid_nums = []
        for n in current_numbers:
            if n > 1000000 and float(n).is_integer():
                continue
            valid_nums.append(n)
        
        print(f"DEBUG Line {ln_idx}: Flush - valid_nums={valid_nums}")
        if not valid_nums or len(valid_nums) < 2:
            print(f"DEBUG Line {ln_idx}: Flush rejected - too few nums")
            current_desc = []
            current_numbers = []
            return None
            
        desc = " ".join(current_desc).strip()
        desc = re.sub(r"^[\d|#]+\s*", "", desc).strip(" ,.-|")
        
        if len(desc) < 2 or re.search(r"Description Of Goods|HSN Code|Serial No", desc, re.I):
            print(f"DEBUG Line {ln_idx}: Flush rejected - header/noise in desc: {desc[:30]}")
            current_desc = []
            current_numbers = []
            return None

        res = {"description": desc, "total": valid_nums[-1]}
        print(f"DEBUG Line {ln_idx}: ITEM FOUND! {desc[:20]}... Total: {res['total']}")
        
        current_desc = []
        current_numbers = []
        return res

    for i, ln in enumerate(table_lines):
        if not ln.strip(): continue
        
        if re.search(r"Description Of Goods|HSN|Qty|Price|Taxable|IGST", ln, re.I):
            print(f"DEBUG TL {i}: Skipping static header line")
            continue

        if re.match(r"^\d+\s", ln.strip()):
            it = flush(i)
            if it: items.append(it)
        
        parts = ln.split()
        for p in parts:
            cp = p.replace("", "").replace(",", "")
            val = _amt(cp)
            if val is not None:
                current_numbers.append(val)
            else:
                if p not in ["|", ""]:
                    current_desc.append(p)

    it = flush("END")
    if it: items.append(it)
    
    return items

if __name__ == "__main__":
    url = "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/January/012026174183_RepairInvoice_Sita_Devi_Nothig_Mobile__1_.pdf"
    r = requests.get(url)
    with open("temp_debug.pdf", 'wb') as f: f.write(r.content)
    
    lines_dict = extract_pdf_text_lines("temp_debug.pdf")
    lines = to_lines(lines_dict)
    
    results = debug_extract_items(lines)
    print("\nFINAL ITEMS:", len(results))
    for item in results:
        print(f"- {item['description'][:50]} -> {item['total']}")
