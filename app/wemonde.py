import re
import traceback

def clean_amount(val) -> str:
    if not val: return None
    # Allow negative sign for round-offs
    m = re.search(r"(-?\d+\.\d+|-?\d+)", str(val).replace(",", ""))
    if m:
        try: return f"{float(m.group(1)):.2f}"
        except: pass
    return None

def deduplicate_words(val):
    if not val: return None
    words = str(val).split()
    if not words: return None
    new_words = []
    for i, word in enumerate(words):
        if i == 0 or word.lower() != words[i-1].lower():
            new_words.append(word)
    return " ".join(new_words)

def clean_str(val):
    if not val: return None
    v = str(val).strip()
    return v if v else None

def parse_wemonde_invoice(lines: list) -> dict:
    try:
        raw_text = "\n".join(lines)
        flat_text = " ".join(lines)
        
        data = {
            "address": None,
            "gst-": None,
            "#": None,
            "place of supply": None,
            "invoice date": None,
            "terms": None,
            "due date": None,
            "bill to": None,
            "ship to": None,
            "gst no -": None,
            "items": [],
            "sub total": None,
            "cgst": None,
            "sgst": None,
            "total": None,
            "balance due": None,
            "bank_details": {
                "account_name": None,
                "account_no": None,
                "bank_name": None,
                "ifsc": None,
                "swift_code": None
            },
            "raw text": raw_text
        }

        # 1. Supplier Address & GSTIN (Top Section)
        # Look for the address before the '#' label
        header_area = flat_text.split("#")[0]
        gst_m = re.search(r"GSTIN\s*[:\-]?\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})", header_area, re.IGNORECASE)
        if gst_m: data["gst-"] = gst_m.group(1)
        
        # Address usually ends before GSTIN or after Dwarka
        addr_m = re.search(r"Wemonde\s*Private\s*Limited\s*(.*?)(?=GSTIN|$)", header_area, re.IGNORECASE | re.DOTALL)
        if addr_m: data["address"] = clean_str(addr_m.group(1))

        # 2. Header Fields
        inv_no_m = re.search(r"#\s*[:\-]\s*([a-zA-Z0-9\-]+)", flat_text, re.IGNORECASE)
        if inv_no_m: data["#"] = inv_no_m.group(1)

        pos_m = re.search(r"Place\s*Of\s*Supply\s*[:\-]\s*([\w\s\(\)]+?)(?=\s*Invoice|Date|Terms|$)", flat_text, re.IGNORECASE)
        if pos_m: data["place of supply"] = clean_str(pos_m.group(1))

        date_m = re.search(r"Invoice\s*Date\s*[:\-]\s*([\d]{2}/[\d]{2}/[\d]{4})", flat_text, re.IGNORECASE)
        if date_m: data["invoice date"] = date_m.group(1)

        terms_m = re.search(r"Terms\s*[:\-]\s*([a-zA-Z0-9\s]+?)(?=Due|$)", flat_text, re.IGNORECASE)
        if terms_m: data["terms"] = clean_str(terms_m.group(1))

        due_m = re.search(r"Due\s*Date\s*[:\-]\s*([\d]{2}/[\d]{2}/[\d]{4})", flat_text, re.IGNORECASE)
        if due_m: data["due date"] = due_m.group(1)

        # 3. Bill To / Ship To
        # Isolate the section between 'Bill To' and '#' or 'Item & Description'
        client_sect = ""
        if "Bill To" in flat_text:
            client_sect = flat_text.split("Bill To")[1].split("#")[0]
        
        if client_sect:
            # Extract client GSTIN
            b_gst_m = re.search(r"GSTIN\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})", client_sect, re.IGNORECASE)
            if b_gst_m: data["gst no -"] = b_gst_m.group(1)
            
            # Split Bill To and Ship To
            if "Ship To" in client_sect:
                parts = client_sect.split("Ship To")
                data["bill to"] = deduplicate_words(clean_str(parts[0]))
                data["ship to"] = deduplicate_words(clean_str(parts[1]))

        # 4. Items Table
        in_table = False
        items = []
        for line in lines:
            line_upper = line.upper()
            if "#" in line_upper and "ITEM & DESCRIPTION" in line_upper:
                in_table = True
                continue
            if in_table:
                if any(kw in line_upper for kw in ["SUB TOTAL", "TOTAL IN WORDS", "NOTES"]):
                    break
                # Pattern: [SNo] [Desc...] [HSN] [Qty] [Rate] [Amount]
                # 1 DID Mar 25 998313 2.00 100.00 200.00
                m_row = re.match(r"^(\d{1,3})\s+(.*?)\s+(\d{4,8})\s+([\d,\.]+)\s+([\d,\.]+)\s+([\d,\.]+)$", line.strip())
                if m_row:
                    items.append({
                        "item description": m_row.group(2).strip(),
                        "hsn/sac": m_row.group(3),
                        "qty": m_row.group(4),
                        "rate": m_row.group(5),
                        "amount": m_row.group(6)
                    })
        data["items"] = items

        # 5. Financial Totals
        # Sub Total
        st_m = re.search(r"Sub\s*Total\s*([\d,\.]+)", flat_text, re.IGNORECASE)
        if st_m: data["sub total"] = clean_amount(st_m.group(1))

        # Tax (CGST / SGST)
        cgst_m = re.search(r"CGST\d*\s*\(\d+%\)\s*([\d,\.]+)", flat_text, re.IGNORECASE)
        if cgst_m: data["cgst"] = clean_amount(cgst_m.group(1))
        
        sgst_m = re.search(r"SGST\d*\s*\(\d+%\)\s*([\d,\.]+)", flat_text, re.IGNORECASE)
        if sgst_m: data["sgst"] = clean_amount(sgst_m.group(1))

        # Total & Balance Due
        total_m = re.search(r"Total\s*₹([\d,\.]+)", flat_text, re.IGNORECASE)
        if not total_m:
            total_m = re.search(r"Total\s*([\d,\.]+)", flat_text, re.IGNORECASE)
        if total_m: data["total"] = clean_amount(total_m.group(1))

        bal_m = re.search(r"Balance\s*Due\s*₹([\d,\.]+)", flat_text, re.IGNORECASE)
        if not bal_m:
            bal_m = re.search(r"Balance\s*Due\s*([\d,\.]+)", flat_text, re.IGNORECASE)
        if bal_m: data["balance due"] = clean_amount(bal_m.group(1))

        # 6. Bank Details (Footer)
        acc_n_m = re.search(r"Account\s*Name\s*[:\-]*\s*(.*?)(?=\s*Account\s*No|Bank\s*Name|$)", flat_text, re.IGNORECASE)
        if acc_n_m: data["bank_details"]["account_name"] = acc_n_m.group(1).strip()

        bnk_n_m = re.search(r"Bank\s*Name\s*[:\-]\s*([\w\s]+?)(?=Branch|$)", flat_text, re.IGNORECASE)
        if bnk_n_m: data["bank_details"]["bank_name"] = bnk_n_m.group(1).strip()
        
        # Handle fragmented account numbers (e.g. '464503260' space '0')
        an_m = re.search(r"Account\s*No\.?\s*[:\-]?\s*(\d{8,20})(?:\s+(\d+))?", flat_text, re.IGNORECASE)
        if an_m:
            an_val = an_m.group(1)
            if an_m.group(2): an_val += an_m.group(2)
            data["bank_details"]["account_no"] = an_val
        
        ifsc_m = re.search(r"IFSC\s*[:\-]?\s*([A-Z0-9]{11})", flat_text, re.IGNORECASE)
        if ifsc_m: data["bank_details"]["ifsc"] = ifsc_m.group(1)

        swift_m = re.search(r"Swift\s*Code\s*[:\-]?\s*([A-Z0-9]+)", flat_text, re.IGNORECASE)
        if swift_m: data["bank_details"]["swift_code"] = swift_m.group(1)

        return data

    except Exception as e:
        traceback.print_exc()
        return {"error": str(e), "raw_text": "Failed before extraction could complete."}
