import re
import json

def clean_amount(amt_str):
    if not amt_str:
        return None
    # Remove currency symbols and commas
    cleaned = re.sub(r"[^\d.]", "", str(amt_str))
    try:
        return "{:.2f}".format(float(cleaned))
    except ValueError:
        return None

def clean_str(s):
    if not s:
        return None
    # Remove multiple spaces and newlines
    return re.sub(r"\s+", " ", str(s)).strip()

def parse_rapyder_invoice(lines: list) -> dict:
    raw_text = "\n".join(lines).replace("\r", "")
    flat_text = " ".join(lines)
    
    data = {
        "invoice": None,
        "place_of_supply": None,
        "invoice_date": None,
        "terms": None,
        "due_date": None,
        "S.O.#": None,
        "Bill to": {
            "name": None,
            "address": None,
            "gstin": None
        },
        "items": [],
        "Balance_due": None,
        "company_tax_details": {
            "GSTIN": None,
            "SAC/HSN": None,
            "PAN": None,
            "Reverse Charges": None,
            "MSME No.": None,
        },
        "termsandconditions": None,
        "IRN": None,
        "Ack No.": None,
        "Ack Date": None,
        "raw_text": raw_text
    }

    # 1. Header Extraction (Using raw_text for better line-delimited regex)
    inv_no_m = re.search(r"Invoice#\s*:\s*([A-Z0-9\-]+)", raw_text, re.IGNORECASE)
    if inv_no_m: data["invoice"] = inv_no_m.group(1)

    inv_date_m = re.search(r"Invoice\s*Date\s*:\s*([\d]{2}\s+[A-Za-z]+\s+[\d]{4})", raw_text, re.IGNORECASE)
    if inv_date_m: data["invoice_date"] = inv_date_m.group(1)

    terms_m = re.search(r"Terms\s*:\s*(.*?)(?=\s*Due\s*Date|\n|$)", raw_text, re.IGNORECASE)
    if terms_m: data["terms"] = clean_str(terms_m.group(1))

    due_date_m = re.search(r"Due\s*Date\s*:\s*([\d]{2}\s+[A-Za-z]+\s+[\d]{4})", raw_text, re.IGNORECASE)
    if due_date_m: data["due_date"] = due_date_m.group(1)

    so_m = re.search(r"S\.?O\.?#\s*:\s*([A-Z0-9\-]+)", raw_text, re.IGNORECASE)
    if so_m: data["S.O.#"] = so_m.group(1)

    pos_m = re.search(r"Place\s*Of\s*Supply\s*:\s*(.*?)(?=\n|Bill\s*To|$)", raw_text, re.IGNORECASE)
    if pos_m: data["place_of_supply"] = clean_str(pos_m.group(1))

    # 2. Bill To Parsing
    bill_to_start = -1
    for i, line in enumerate(lines):
        if "Bill To" in line:
            bill_to_start = i
            break
    
    if bill_to_start != -1:
        # Bill To name is usually the first non-empty line after "Bill To"
        bill_lines = lines[bill_to_start+1:bill_to_start+8]
        found_name = False
        addr_parts = []
        for bl in bill_lines:
            bl = bl.strip()
            if not bl: continue
            if "#" in bl or "Item" in bl: break # Table started
            if not found_name:
                data["Bill to"]["name"] = bl
                found_name = True
            elif "GSTIN" in bl.upper():
                gst_m = re.search(r"GSTIN\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1})", bl, re.IGNORECASE)
                if gst_m: data["Bill to"]["gstin"] = gst_m.group(1)
            else:
                addr_parts.append(bl)
        if addr_parts:
            data["Bill to"]["address"] = " ".join(addr_parts)

    # 3. Items Table Parsing
    # Look for table headers
    table_started = False
    items = []
    current_item = None

    # Column patterns based on header
    # # Item & Description HSN/SAC Qty Rate Amount Taxable Amount IGST Total
    for i, line in enumerate(lines):
        line = line.strip()
        if not line: continue
        
        # Detect Header
        if "#" in line and "Item" in line and "Qty" in line:
            table_started = True
            continue
        
        if table_started:
            if "Sub Total" in line or "Balance Due" in line:
                if current_item: items.append(current_item)
                table_started = False
                continue
            
            # Row match: S_no Item Qty Rate Amount Taxable IGST_Pct IGST_Amt Total
            # We use a pattern that looks for the numeric/amount columns at the end
            # Example: 1 Azure Managed... 998314 1 22,000.00 22,000.00 22,000.00 18% 3,960.00 25,960.00
            # Often the description and amounts might be on separate lines or fragmented.
            
            # Try to match a new item row starting with a number
            row_match = re.search(r"^(\d+)\s+(.*?)\s+(\d{5,8})\s+(\d+)\s+([\d,\.]+)\s+([\d,\.]+)\s+([\d,\.]+)\s+(\d+[\%]?)\s+([\d,\.]+)\s+([\d,\.]+)", line)
            if row_match:
                if current_item: items.append(current_item)
                current_item = {
                    "S No": row_match.group(1),
                    "item and description": row_match.group(2).strip(),
                    "HSN/SAC": row_match.group(3),
                    "Qty": row_match.group(4),
                    "Rate": clean_amount(row_match.group(5)),
                    "Amount": clean_amount(row_match.group(6)),
                    "Taxable_amount": clean_amount(row_match.group(7)),
                    "IGST": clean_amount(row_match.group(9)), # Group 9 is Amt, 8 is %
                    "total": clean_amount(row_match.group(10))
                }
            elif current_item and table_started:
                # Append to description if it's a continuation line
                # Avoid catching totals or pure column values that leaked
                if not any(x in line for x in ["Sub Total", "Balance Due"]):
                    # If line is JUST numbers like "1 0", skip it or strip trailing numbers
                    cleaned_line = re.sub(r"\s+\d+\s+\d+$", "", line).strip()
                    if cleaned_line:
                        current_item["item and description"] += " " + cleaned_line
    
    data["items"] = items

    # 4. Totals
    bd_m = re.search(r"Balance\s*Due\s*[^\d]*([\d,\.\-]+)", flat_text, re.IGNORECASE)
    if bd_m: data["Balance_due"] = clean_amount(bd_m.group(1))

    # 5. Company Tax Details
    # GSTIN: 29AAICR1118D1ZM (Karnataka)| SAC/HSN: 998314 | PAN: AAICR1118D | Reverse Charges: No MSME No: KR-03-0048003
    tax_section = re.search(r"Company\s*Tax\s*Details(.*?)(?=Terms\s*&|$)", flat_text, re.IGNORECASE | re.DOTALL)
    if tax_section:
        tax_text = tax_section.group(1)
        gstin_m = re.search(r"GSTIN\s*:\s*([A-Z0-9]+)", tax_text, re.IGNORECASE)
        if gstin_m: data["company_tax_details"]["GSTIN"] = gstin_m.group(1)
        
        sac_m = re.search(r"SAC/HSN\s*:\s*(\d+)", tax_text, re.IGNORECASE)
        if sac_m: data["company_tax_details"]["SAC/HSN"] = sac_m.group(1)
        
        pan_m = re.search(r"PAN\s*:\s*([A-Z0-9]+)", tax_text, re.IGNORECASE)
        if pan_m: data["company_tax_details"]["PAN"] = pan_m.group(1)
        
        rc_m = re.search(r"Reverse\s*Charges\s*:\s*(\w+)", tax_text, re.IGNORECASE)
        if rc_m: data["company_tax_details"]["Reverse Charges"] = rc_m.group(1)
        
        msme_m = re.search(r"MSME\s*No\.?\s*:\s*([A-Z0-9\-]+)", tax_text, re.IGNORECASE)
        if msme_m: data["company_tax_details"]["MSME No."] = msme_m.group(1)

    # 6. Terms & Conditions
    terms_list = []
    # Lines starting with digit + dot
    for line in lines:
        if re.match(r"^\d+\.\s+", line.strip()):
            terms_list.append(line.strip())
    if terms_list:
        data["termsandconditions"] = " | ".join(terms_list)

    # 7. Footer (IRN etc)
    irn_m = re.search(r"IRN\s*:\s*([a-fA-F0-9\s\n]{64,130})", raw_text, re.IGNORECASE)
    if irn_m:
        irn_val = "".join(irn_m.group(1).split())
        if len(irn_val) >= 64: data["IRN"] = irn_val[:64]

    ack_n_m = re.search(r"Ack\s*No\.?\s*:\s*(\d+)", flat_text, re.IGNORECASE)
    if ack_n_m: data["Ack No."] = ack_n_m.group(1)

    ack_d_m = re.search(r"Ack\s*Date\s*:\s*([\d\-\s:]+)", flat_text, re.IGNORECASE)
    if ack_d_m: data["Ack Date"] = clean_str(ack_d_m.group(1))

    return data
