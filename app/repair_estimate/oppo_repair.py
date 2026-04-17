import os
import re
import traceback

def clean_amount(val) -> str:
    if not val: return "0.00"
    # Aggressively remove noise characters like <, *, ?, RS, RS., etc.
    # We keep digits and potentially one decimal point.
    clean = re.sub(r"[^0-9.]", "", str(val).replace(",", ""))
    # If multiple dots exist (OCR error), keep only the last one for decimal
    if clean.count('.') > 1:
        parts = clean.split('.')
        clean = "".join(parts[:-1]) + "." + parts[-1]
        
    if clean:
        try: return f"{float(clean):.2f}"
        except: pass
    return "0.00"

# -----------------------
# PARSING LOGIC
# -----------------------
def parse_oppo_repair_estimate(lines: list) -> dict:
    try:
        raw_text = "\n".join(lines)
        flat_text = " ".join(lines)
        
        data = {
            "order_number": "",
            "repair_details": [],
            "Receivable_spare_parts_fee_for_repair": "0.00",
            "labour_cost": "0.00",
            "Site_discount_fee": "0.00",
            "Sum": "0.00",
            "raw_text": raw_text
        }

        # 1. Order Number Extraction
        order_m = re.search(r"(?:ORDER\s*NO|ORDER\s*NUMBER|SERVICE\s*ORDER\s*NO)[\s\:\-]+([A-Z0-9\-]+)", flat_text, re.IGNORECASE)
        if order_m:
            data["order_number"] = order_m.group(1).strip()
        else:
            order_m = re.search(r"\b([A-Z0-9]{6,}\-[A-Z0-9]{10,})\b", flat_text)
            if order_m:
                 data["order_number"] = order_m.group(1)

        # 2. Dynamic Table Parsing (Resilient to fragmenting)
        # We look for amounts associated with descriptions between header and footer
        start_idx = -1
        end_idx = len(lines)
        
        for i, ln in enumerate(lines):
            up = ln.upper()
            if start_idx == -1 and any(x in up for x in ["MATERIAL NAME", "REPAIR DETAILS", "SL N", "NO."]):
                start_idx = i
            if start_idx != -1 and any(x in up for x in ["FEE NAME", "SPARE PARTS FEE", "LABOUR", "SUM", "TOTAL"]):
                end_idx = i
                break
        
        if start_idx != -1:
            table_lines = lines[start_idx+1 : end_idx]
            
            # Strategy: Find lines with amounts. Check if they are part of a row.
            i = 0
            while i < len(table_lines):
                ln = table_lines[i].strip()
                # Row indicator: [Optional Sl No] [Description] [Optional Qty] [Price]
                # Price often starts with noise like <, *, ?
                # Regex for an amount at the end or as a standalone token
                amt_match = re.search(r"([<\*\?₹]?\s*[\d,]+\.\d{2})\s*$", ln)
                
                if amt_match:
                    price = clean_amount(amt_match.group(1))
                    remaining = ln[:amt_match.start()].strip()
                    
                    # Try to parse remaining part: [SlNo] [Desc] [Qty]
                    # Common pattern: ^(\d+)?\s+(.+?)\s+(\d+)?$
                    row_parts = re.match(r"^(\d+)?\s*(.+?)\s*(\d+)?$", remaining)
                    if row_parts:
                        sl_no = row_parts.group(1) or ""
                        desc = row_parts.group(2) or ""
                        qty = row_parts.group(3) or ""
                        
                        data["repair_details"].append({
                            "s.No": sl_no,
                            "material_name": desc,
                            "quantity": qty,
                            "material_price": price
                        })
                    else:
                        data["repair_details"].append({
                            "s.No": "",
                            "material_name": remaining,
                            "quantity": "",
                            "material_price": price
                        })
                elif i + 1 < len(table_lines):
                    # Check if next line is an amount (fragmented row)
                    next_ln = table_lines[i+1].strip()
                    amt_match_next = re.search(r"^([<\*\?₹]?\s*[\d,]+\.\d{2})\s*$", next_ln)
                    if amt_match_next:
                        price = clean_amount(amt_match_next.group(1))
                        # Current line is likely description (and maybe qty/sl_no)
                        row_parts = re.match(r"^(\d+)?\s*(.+?)\s*(\d+)?$", ln)
                        if row_parts:
                            data["repair_details"].append({
                                "s.No": row_parts.group(1) or "",
                                "material_name": row_parts.group(2) or "",
                                "quantity": row_parts.group(3) or "",
                                "material_price": price
                            })
                        else:
                            data["repair_details"].append({
                                "s.No": "",
                                "material_name": ln,
                                "quantity": "",
                                "material_price": price
                            })
                        i += 1 # Skip next line as we consumed it
                i += 1

        # 3. Financial Field Extraction (Resilient to noise)
        
        # Helper to find amount with noise characters
        def find_noisy_amt(pattern, text):
            # Keyword followed by anything up to a decimal amount
            try:
                # Increased distance to 100 to handle line breaks and duplicated keywords
                m = re.search(pattern + r".{0,100}?([\d,\.]+\.\d{2})", text, re.IGNORECASE | re.DOTALL)
                if m:
                    return clean_amount(m.group(1))
            except:
                pass
            return "0.00"

        data["Receivable_spare_parts_fee_for_repair"] = find_noisy_amt(r"RECEIVABLE SPARE PARTS FEE|RECEIVABLE FEE|SPARE PARTS FEE", flat_text)
        data["labour_cost"] = find_noisy_amt(r"LABOUR COST|LABOUR FEE|SERVICE CHARGE|LABOR", flat_text)
        data["Site_discount_fee"] = find_noisy_amt(r"SITE DISCOUNT FEE|SITE DISCOUNT|DISCOUNT", flat_text)
        data["Sum"] = find_noisy_amt(r"SUM\s*$|SUM|GRAND TOTAL|TOTAL AMOUNT|TOTAL", flat_text)

        # Global Fallback for Sum if still 0.00
        if data["Sum"] == "0.00":
             # Look for largest amount in bottom 20% of text
             all_amts = re.findall(r"[\d,]+\.\d{2}", raw_text)
             valid = [float(a.replace(",", "")) for a in all_amts]
             if valid:
                 data["Sum"] = f"{max(valid):.2f}"

        return data

    except Exception as e:
        traceback.print_exc()
        return {"error": str(e), "raw_text": "Failed before extraction could complete."}
