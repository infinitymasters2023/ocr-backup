"""
Nothing CRM Repair Invoice Parser (Hardened Version)
====================================================
Handles Tax Invoices and Work Orders from Nothing Brand Authorized Service Centers.
Optimized for NOISY OCR captures, complex grid layouts, and multi-line data.
Uses techniques from high-precision Apple/Samsung models.
"""

import re
import json
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

# ── utilities ─────────────────────────────────────────────────────────────────

def _clean(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v)).strip() if v else ""

def _amt(v: Any) -> Optional[float]:
    if v is None: return None
    # Remove all except digits and decimal point
    s = re.sub(r"[^\d.]", "", str(v).replace(",", ""))
    if not s: return None
    # Fix OCR noise like triple dots or misread decimals
    if s.count(".") >= 2:
        parts = s.split(".")
        if len(parts[-1]) == 2: # Likely 123.45.67 -> 12345.67
            s = "".join(parts[:-1]) + "." + parts[-1]
    try:
        return float(s)
    except ValueError:
        return None

def _clean_id(v: str) -> str:
    """Cleans IDs of common OCR swaps (V->I, l->1, O->0)."""
    if not v: return ""
    v = v.strip().upper()
    # Remove noise characters
    v = v.strip(" .:-()|#")
    # If it looks like an Invoice No starting with V (noisy I)
    if v.startswith("V") and len(v) >= 4:
        v = "I" + v[1:]
    # Common swap: l -> 1 in numeric parts
    v = v.replace("L", "I") # Sometimes L is read as I or 1
    return v

def to_lines(ocr_input: Any) -> List[str]:
    if not ocr_input: return []
    if isinstance(ocr_input, str):
        return [l.strip() for l in ocr_input.splitlines() if l.strip()]
    if isinstance(ocr_input, list):
        if not ocr_input: return []
        first = ocr_input[0]
        if isinstance(first, dict):
            return [str(item.get("text", "")).strip() for item in ocr_input if item.get("text")]
        return [str(l).strip() for l in ocr_input if str(l).strip()]
    return []

# ── parsing logic ─────────────────────────────────────────────────────────────

def _extract_header_device(text: str, lines: List[str]) -> Dict[str, Any]:
    """Pattern-based extraction for IDs and metadata, resilient to noise."""
    res = {
        "invoice_no":     None,
        "invoice_date":   None,
        "job_card_no":    None,
        "job_card_date":  None,
        "token_no":       None,
        "imei":           None,
        "model":          None,
        "brand":          "Nothing",
        "repair_type":    None
    }

    # IMEI Search: Look for any 15-digit number
    imei_m = re.search(r"\b(\d{15})\b", text)
    if imei_m:
        res["imei"] = imei_m.group(1)

    # Priority 1: Direct Label Search
    inv_m = re.search(r"(?:Invoice|Bill|Inv|Order)\s*(?:No\.?)?\s*[:\-\.\s]*([A-Z0-9/.\-]{3,20})", text, re.I)
    if inv_m and len(re.findall(r"\d", inv_m.group(1))) >= 1:
        res["invoice_no"] = _clean_id(inv_m.group(1))

    jc_m = re.search(r"(?:Job\s*Card|Repair\s*work\s*order|Order)\s*(?:No\.?)?\s*[:\-\.\s]*([A-Z0-9/.\-]{6,25})", text, re.I)
    if jc_m:
        res["job_card_no"] = _clean_id(jc_m.group(1))

    # Priority 2: Fuzzy ID matches (Salvation)
    ids = re.findall(r"\b([IJ][0-9/A-Z\-]{4,25})\b", text, re.I)
    
    valid_ids = []
    for vid in ids:
        if vid.upper() in ["INVOICE", "DETAILS", "PRODUCT", "TAX", "DATE"]: continue
        if len(re.findall(r"\d", vid)) >= 1:
            valid_ids.append(vid)

    if not valid_ids:
         ids = re.findall(r"\b([V1][0-9/A-Z\-]{3,25})\b", text)
         for vid in ids:
              if len(re.findall(r"\d", vid)) >= 1:
                  valid_ids.append(vid)

    for vid in valid_ids:
        vid = _clean_id(vid)
        if re.match(r"^[I1V]", vid) and not res["invoice_no"]:
            res["invoice_no"] = vid
        elif (vid.startswith("J") or "ASP" in vid) and not res["job_card_no"]:
            res["job_card_no"] = vid

    # Date Search: Resilient to varied separators
    dates = re.findall(r"\b(\d{2}[-/.]\d{2}[-/.]\d{4})\b", text)
    if dates:
        # Filter for sane dates (year 2020-2026)
        valid_dates = [d for d in dates if "202" in d]
        if valid_dates:
            res["invoice_date"] = valid_dates[0]
            if len(valid_dates) > 1:
                res["job_card_date"] = valid_dates[1]

    # Model Search
    # Specifically look for Phone 2, Phone 3, CMF, etc. or NT prefix
    # Stop before hitting long HSN/Amount numbers
    model_m = re.search(r"(?:Model|Item|Product)\s*(?:Name)?\s*[:\-\.\s]*((?:NT\s*)?(?:Phone|Phone|CMF)[A-Z0-9\s|]+)", text, re.IGNORECASE)
    if not model_m:
         model_m = re.search(r"\b(NT\s*Phone\s*[23][A-Z0-9\s|]*)", text, re.I)
    
    if model_m:
        val = model_m.group(1).strip()
        # Truncate if we hit a likely HSN or Price (4+ digits or space-decimal)
        val = re.split(r"\b\d{4,}\b|\b\d+\.\d{2}\b", val)[0].strip(" ,.-|")
        res["model"] = _clean(val)

    return res

def _extract_parties(text: str, lines: List[str]) -> Dict[str, Any]:
    """Side-by-side party extraction for Nothing Brand layouts."""
    seller = {"name": None, "address": None, "gstin": None}
    buyer = {"name": None, "address": None, "gstin": None}

    # 1. Identify raw block lines
    start = -1
    for i, ln in enumerate(lines):
        if re.search(r"INVOICE DETAILS|INVOICE FROM", ln, re.I):
            start = i
            break
    
    if start == -1: return {"seller": seller, "buyer": buyer}

    # Nothing layout is side-by-side. We'll split each line.
    s_parts = []
    b_parts = []
    
    for j in range(start, min(start + 12, len(lines))):
        ln = lines[j]
        if re.search(r"PRODUCT DETAIL|DESCRIPTION|", ln, re.I):
            break
        
        # Skip header noise
        if re.search(r"INVOICE DETAILS", ln, re.I):
            continue

        # Split point: Look for the second half start. 
        # Usually there's a gap of spaces or a repeated keyword like 'Address' or 'GST No'
        # We search after a minimum prefix to avoid splitting at the very beginning.
        split_m = None
        # Try finding a gap of 5+ spaces first
        gap_m = re.search(r"\s{4,}", ln)
        if gap_m and gap_m.start() > 10:
            split_m = gap_m
        else:
            # Look for keywords that indicate the buyer section start
            for kw in ["Address", "State", "GST No", "Invoice To", "Contact No"]:
                 m = re.search(kw, ln[10:], re.I)
                 if m:
                     # Calculate absolute position
                     split_m = type('m', (), {'start': lambda: m.start() + 10})
                     break
        
        if split_m:
            left = ln[:split_m.start()].strip()
            right = ln[split_m.start():].strip()
            if left: s_parts.append(left)
            if right: b_parts.append(right)
        else:
            # If no clear split, lines 1-3 are usually Seller
            if j < start + 3:
                s_parts.append(ln)
            else:
                b_parts.append(ln)

    def parse_side(p_lines, block_type):
        name = None
        addr_frag = []
        gstin = None
        
        for ln in p_lines:
            # Cleanup labels
            ln = re.sub(r"^(Invoice From|Invoice To|Address|Location Details)\s*[:\- ]*", "", ln, flags=re.I).strip()
            
            # Identify GSTIN
            gst_m = re.search(r"(?:GST|GSTIN)\s*(?:NO|IN)?\s*[:\-.\s]*([A-Z0-9]{15})", ln, re.I)
            if gst_m:
                gstin = gst_m.group(1).upper()
                ln = re.sub(r"(?:GST|GSTIN)\s*(?:NO|IN)?\s*[:\-.\s]*[A-Z0-9]{15}", "", ln, flags=re.I).strip()
            
            # Skip metadata
            if re.search(r"^(STATE|CONTACT|EMAIL|PHONE|PLACE|PAN|ASP ID|Pincode|City)\b", ln, re.I):
                continue
            
            if not ln: continue
            
            if not name:
                name = ln
            else:
                addr_frag.append(ln)
        
        # Specific Brand Correction: P5 -> PS
        if name and "P5 ENTERPRISES" in name.upper():
            name = name.replace("P5", "PS").replace("p5", "ps")

        return _clean(name), _clean(" ".join(addr_frag)), gstin

    seller["name"], seller["address"], seller["gstin"] = parse_side(s_parts, "seller")
    buyer["name"], buyer["address"], buyer["gstin"] = parse_side(b_parts, "buyer")

    return {"seller": seller, "buyer": buyer}

def _extract_items(text: str, lines: List[str]) -> List[Dict[str, Any]]:
    """Numeric-Signature Scrapper tailored for Nothing's multi-line layout."""
    items = []
    
    start_idx = -1
    for i, ln in enumerate(lines):
        if re.search(r"PRODUCT DETAIL|DESCRIPTION OF GOODS||ITEM NAME|PARTICULARS", ln, re.I):
            start_idx = i
            break
    if start_idx == -1: return []

    end_idx = len(lines)
    for i in range(start_idx + 1, len(lines)):
        ln_text = lines[i].upper()
        # Look for the footer anchors, but ensure they aren't column headers
        if any(kw in ln_text for kw in ["ROUND OFF", "PAY AMOUNT", "AMOUNT IN WORDS", "REMARK"]):
            end_idx = i
            break
        # Match "Discount" or "Total" only if they look like a summary line, not a header
        if ("DISCOUNT" in ln_text or "TOTAL" in ln_text) and not ("DESCRIPTION" in ln_text or "HSN" in ln_text or "QTY" in ln_text):
            end_idx = i
            break

    table_lines = lines[start_idx+1:end_idx]
    
    current_desc = []
    current_numbers = []
    
    def flush():
        nonlocal current_desc, current_numbers
        if not current_numbers: return None
        
        # Numbers to ignore (HSN codes, Part Numbers)
        valid_nums = []
        for n in current_numbers:
            # If number is > 1M and is an integer (no decimal part), it's likely an ID/HSN
            if n > 1000000 and float(n).is_integer():
                continue
            valid_nums.append(n)
        
        if not valid_nums or len(valid_nums) < 2:
            current_desc = []
            current_numbers = []
            return None
            
        desc = " ".join(current_desc).strip()
        # Clean description
        desc = re.sub(r"^[\d|#]+\s*", "", desc).strip(" ,.-|")
        # Ignore header fragments incorrectly captured
        if len(desc) < 2 or re.search(r"Description Of Goods|HSN Code|Serial No", desc, re.I):
            current_desc = []
            current_numbers = []
            return None

        res = {
            "description": desc,
            "qty": 1.0, 
            "price": None,
            "taxable": None,
            "total": valid_nums[-1]
        }
        
        # Heuristic field mapping
        vl = len(valid_nums)
        if vl >= 2:
            res["total"] = valid_nums[-1]
            # Nothing total is usually the last number. 
            # Taxable is usually -4 (with tax details) or -2 (without).
            if vl >= 4:
                 res["taxable"] = valid_nums[-4]
                 res["price"] = valid_nums[-6] if vl >= 6 else valid_nums[-4]
                 # Qty search: find a small number in the 2nd-4th position
                 for n in valid_nums[0:min(vl-1, 5)]:
                     if 0.5 <= n <= 50.0:
                         res["qty"] = n
                         break
            else:
                 res["taxable"] = valid_nums[-2]
                 res["price"] = valid_nums[-2]
                 res["qty"] = valid_nums[0] if valid_nums[0] < 50 else 1.0

        # Find Qty
        for n in valid_nums:
            if n > 0.0 and n < 50.0:
                res["qty"] = n
                break
            
        current_desc = []
        current_numbers = []
        return res

    for ln in table_lines:
        line_strip = ln.strip()
        if not line_strip: continue
        
        # Ignore static headers and fragments
        if re.search(r"Description Of Goods|HSN|Qty|Price|Taxable|IGST|Code No|Amount", line_strip, re.I):
            continue

        # Detect new row by SNo start
        # Handles "1 ", "2 ", "#1", "| 1", etc.
        row_start_m = re.match(r"^[\|\#\s]*(\d+)[\s|#]+", line_strip)
        if row_start_m:
            # We found a new row! Flush the previous one.
            it = flush()
            if it: items.append(it)
            
            # Start new accumulation
            # Separate the SNo if it's there
            sno_val = _amt(row_start_m.group(1))
            parts = line_strip.split()
            
            # Populate numbers/desc for the start of the row, EXCLUDING the sno
            for p in parts:
                cp = p.replace("", "").replace(",", "")
                val = _amt(cp)
                if val is not None:
                    if val == sno_val:
                        # Only skip the first occurrence which is likely SNo
                        sno_val = None 
                        continue
                    current_numbers.append(val)
                else:
                    if p not in ["|", ""]:
                        current_desc.append(p)
        else:
            # Multi-line continuation
            parts = line_strip.split()
            for p in parts:
                cp = p.replace("", "").replace(",", "")
                val = _amt(cp)
                if val is not None:
                    # Ignore numbers that are likely part of a model string (e.g. "3a" -> 3.0)
                    if val < 10 and re.search(r"\d[a-zA-Z]", p):
                        current_desc.append(p)
                        continue
                    current_numbers.append(val)
                else:
                    if p not in ["|", ""]:
                        current_desc.append(p)

    it = flush()
    if it: items.append(it)
    
    return items

def _extract_totals(text: str, lines: List[str]) -> Dict[str, Any]:
    """Robust totals extraction."""
    res = {
        "sub_total": None,
        "tax_total": None,
        "grand_total": None,
        "amount_in_words": None
    }

    # Amount in words: look for Rupees ... Only
    words_m = re.search(r"(?:Words?|Rupees|Total)[\s\:\-]*\s*([A-Za-z\s\-]{8,140}?)\s+Only", text, re.I)
    if words_m:
        res["amount_in_words"] = _clean(words_m.group(1))

    # Pattern based totals
    gt_m = re.search(r"(?:Pay\s*Amount|Gross\s*Amount|Total\s*Payable)[\s\:\-]*\s*([\d,]+\.\d{2})", text, re.I)
    if gt_m:
        res["grand_total"] = _amt(gt_m.group(1))
    
    if not res["grand_total"]:
        # Fallback to the largest number near the bottom
        cands = []
        for ln in lines[-10:]:
            # Find all currency-like strings
            for p in ln.split():
                val = _amt(p.replace("", "").replace(",", ""))
                if val and val > 10:
                    cands.append(val)
        if cands:
            res["grand_total"] = max(cands)

    return res

# ── main ──────────────────────────────────────────────────────────────────────

def parse_nothing_invoice(ocr_lines: Any) -> Dict[str, Any]:
    lines = to_lines(ocr_lines)
    text = "\n".join(lines)
    
    # Detection
    if not any(k in text.upper() for k in ["NOTHING", "NTASP", "CMF", "PHON 2", "PHON 3", "PHONE 2", "PHONE 3", "I1886", "NTAS"]):
        return {"detected": False, "reason": "Not a Nothing brand invoice"}

    header = _extract_header_device(text, lines)
    parties = _extract_parties(text, lines)
    items = _extract_items(text, lines)
    totals = _extract_totals(text, lines)

    return {
        "detected": True,
        "header": header,
        "parties": parties,
        "items": items,
        "totals": totals
    }

if __name__ == "__main__":
    # Internal test with the user's noisy string
    noisy_m_mock = [
        "Ves6 2 lle Invoice Date WF ld ke Job Card No STAGE, IN TASB dee IMEI RELY EOE Ca Gay",
        "PS Emme y oes",
        "Gren Rogs Mund hak Se agelaus",
        "Infinity AssOFurance Soltis B",
        "DESCRIPTION  GOODS Qty Price Total",
        "1 Back Cover White 1.00 1694.00 1999.00",
        "PAY AMOUNT : 2614.00",
        "Amount In Words: Two Thousand Six Hundred Fourteen Only"
    ]
    print(json.dumps(parse_nothing_invoice(noisy_m_mock), indent=2))
