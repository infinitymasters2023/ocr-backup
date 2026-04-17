import re
import json

def clean_amount(amt_str):
    if not amt_str:
        return "0.00"
    # Remove currency symbols and commas
    cleaned = re.sub(r"[^\d.-]", "", str(amt_str))
    try:
        if not cleaned: return "0.00"
        return "{:.2f}".format(float(cleaned))
    except ValueError:
        return "0.00"

def clean_address(addr: str) -> str:
    if not addr: return addr
    # Remove known identifiers from address string
    addr = re.sub(r"[A-Z]{5}\d{4}[A-Z]", "", addr) # PAN
    addr = re.sub(r"\b\d{2}[A-Z]{5}\d{4}[A-Z0-9]{3}\b", "", addr) # GSTIN
    addr = re.sub(r"\b[A-Z0-9]{21}\b", "", addr) # CIN
    addr = re.sub(r"Phone\s*Number\s*[0-9\s\(\)-]+", "", addr, flags=re.IGNORECASE)
    addr = re.sub(r"aka\.ms/[^\s]+", "", addr, flags=re.IGNORECASE)
    addr = re.sub(r"\bWeb\s*Support\s*:?", "", addr, flags=re.IGNORECASE)
    addr = re.sub(r"\bCIN\b", "", addr)
    addr = re.sub(r"\s+", " ", addr).strip()
    return addr

def clean_str(s):
    if not s:
        return None
    return re.sub(r"\s+", " ", str(s)).strip()

def parse_microsoft_invoice(lines: list) -> dict:
    raw_text = "\n".join(lines).replace("\r", "")
    
    data = {
        "Bill_from/ship_from": {
            "address": None,
            "GSTIN": None,
            "PAN_No.": None,
            "CIN": None,
            "Phone_number": None,
            "Web_support": None
        },
        "sold_to": {
            "address": None,
            "GSTIN": None,
            "PAN No": None
        },
        "Billing_summary": {
            "order_ID": None,
            "Charges": "0.00",
            "billing_period": None,
            "adjustments": "0.00",
            "due_date": None,
            "central_tax": "0.00",
            "state_of_destination": None,
            "state_tax": "0.00",
            "Integrated_tax": "0.00",
            "total-charges": "0.00"
        },
        "billing_details": [],
        "sub-total": "0.00",
        "grand_total": "0.00",
        "raw_text": raw_text
    }

    # 1. Header Logic (Disentangle Columns)
    header_lines = []
    for line in lines:
        if "Billing Summary" in line: break
        header_lines.append(line)
    
    microsoft_lines = []
    sold_to_lines = []
    
    for line in header_lines:
        line_clean = line.strip()
        if not line_clean: continue
        
        # Check for split markers on this line
        m_part, s_part = None, None
        
        # Line 1: Microsoft ... Sold-To
        if "Sold-To" in line_clean:
            parts = re.split(r"\bSold-To\b", line_clean, flags=re.IGNORECASE)
            m_part, s_part = parts[0], parts[1] if len(parts) > 1 else ""
        # Line 2: ... CIN ... Infinity
        elif "Infinity" in line_clean and ("CIN" in line_clean or "Microsoft" in line_clean):
            parts = re.split(r"(?=\bInfinity\b)", line_clean, maxsplit=1, flags=re.IGNORECASE)
            m_part, s_part = parts[0], parts[1] if len(parts) > 1 else ""
        # Line 3: ... 9am-6pm) Assurance
        elif "Assurance" in line_clean and ("Phone" in line_clean or "Shed" in line_clean):
            parts = re.split(r"(?<=9am-6pm\))|(?<=000 800 440 2038)", line_clean, maxsplit=1, flags=re.IGNORECASE)
            if len(parts) > 1:
                m_part, s_part = parts[0], parts[1]
            else:
                s_part = line_clean # Probably just the right column wrapped
        # Line 4: aka.ms ... 120, Mathura Road
        elif ("Mathura" in line_clean and "aka.ms" in line_clean) or ("NEW DELHI" in line_clean and "aka.ms" in line_clean):
            parts = re.split(r"(?<=BusinessSupport\s)|(?<=BusinessSupport)", line_clean, maxsplit=1, flags=re.IGNORECASE)
            m_part, s_part = parts[0], parts[1] if len(parts) > 1 else ""
        else:
            # Exclusive fallback
            low = line_clean.lower()
            is_m = any(k in low for k in ["microsoft", "shed", "haryana", "121004", "aaacm", "aka.ms"])
            is_s = any(k in low for k in ["infinity", "complex", "120", "110076", "aadci", "new delhi"])
            
            if is_m and not is_s:
                m_part = line_clean
            elif is_s and not is_m:
                s_part = line_clean
            elif is_m and is_s:
                # Try a rough middle split if no other marker
                mid = len(line_clean) // 2
                m_part, s_part = line_clean[:mid], line_clean[mid:]

        if m_part: microsoft_lines.append(m_part.strip())
        if s_part: sold_to_lines.append(s_part.strip())

    m_header = "\n".join(microsoft_lines)
    s_header = "\n".join(sold_to_lines)

    # Provider Details (Microsoft)
    mgstin_m = re.search(r"(?:GSTIN\s*No\.\s*|GSTIN\s*:?\s*)(06[A-Z0-9]{13})", raw_text, re.IGNORECASE)
    if mgstin_m: data["Bill_from/ship_from"]["GSTIN"] = mgstin_m.group(1)

    mpan_m = re.search(r"PAN\s*No\.\s*([A-Z]{5}\d{4}[A-Z])", m_header, re.IGNORECASE)
    if mpan_m: data["Bill_from/ship_from"]["PAN_No."] = mpan_m.group(1)

    cin_m = re.search(r"CIN\s*([A-Z0-9]{21})", m_header, re.IGNORECASE)
    if cin_m: data["Bill_from/ship_from"]["CIN"] = cin_m.group(1)

    phone_m = re.search(r"Phone\s*Number\s*([0-9\s-]{10,20})", m_header, re.IGNORECASE)
    if phone_m: data["Bill_from/ship_from"]["Phone_number"] = clean_str(phone_m.group(1))

    web_m = re.search(r"Web\s*Support:\s*([^\s\n]+)", m_header, re.IGNORECASE)
    if web_m: data["Bill_from/ship_from"]["Web_support"] = web_m.group(1)

    # Address Extraction (Microsoft)
    maddr_clean = clean_address(m_header)
    maddr_m = re.search(r"(Microsoft\s*Corporation.*?Haryana\s*121004,\s*India)", maddr_clean, re.DOTALL | re.IGNORECASE)
    if maddr_m:
        data["Bill_from/ship_from"]["address"] = clean_str(maddr_m.group(1))
    else:
        # Final safety cleanup: remove any common Sold-To names from m_header results
        maddr_clean = re.sub(r"Infinity\s*Assurance\s*Solutions.*", "", maddr_clean, flags=re.IGNORECASE)
        data["Bill_from/ship_from"]["address"] = clean_str(maddr_clean)

    # 2. Sold To (Customer)
    sgstin_m = re.search(r"(?:GSTIN/UIN\s*No\.\s*)(0[0-9][A-Z0-9]{13})", raw_text, re.IGNORECASE)
    if sgstin_m: data["sold_to"]["GSTIN"] = sgstin_m.group(1)

    span_m = re.search(r"PAN\s*No\.\s*([A-Z]{5}\d{4}[A-Z])", s_header, re.IGNORECASE)
    if span_m: data["sold_to"]["PAN No"] = span_m.group(1)

    s_header_clean = clean_address(s_header)
    # Surgical fix for interleaved parentheticals
    s_header_clean = re.sub(r"\(Mon\s*-\s*Fri.*?\)", "", s_header_clean, flags=re.IGNORECASE)
    
    saddr_m = re.search(r"(Infinity\s*Assurance\s*Solutions.*?India)", s_header_clean, re.DOTALL | re.IGNORECASE)
    if saddr_m:
        data["sold_to"]["address"] = clean_str(saddr_m.group(1))
    else:
        data["sold_to"]["address"] = clean_str(s_header_clean)

    # 3. Billing Summary

    # 3. Billing Summary
    summary_m = re.search(r"Billing\s*Summary\s*\n(.*?)(?=\s*Billing\s*Details|$)", raw_text, re.DOTALL | re.IGNORECASE)
    if summary_m:
        content = summary_m.group(1)
        
        oid_m = re.search(r"Order\s*ID\s*([a-f\d\-]{36})", content, re.IGNORECASE)
        if oid_m: data["Billing_summary"]["order_ID"] = oid_m.group(1)

        per_m = re.search(r"Billing\s*Period:\s*(\d{2}/\d{2}/\d{4}\s*-\s*\d{2}/\d{2}/\d{4})", content, re.IGNORECASE)
        if per_m: data["Billing_summary"]["billing_period"] = per_m.group(1)

        due_m = re.search(r"Due\s*Date:\s*(\d{2}/\d{2}/\d{4})", content, re.IGNORECASE)
        if due_m: data["Billing_summary"]["due_date"] = due_m.group(1)

        dest_m = re.search(r"State\s*of\s*destination\s*(.+?)(?=\s*[A-Z][a-z]+\s*Tax|\s*Charges|\n|$)", content, re.IGNORECASE)
        if dest_m: data["Billing_summary"]["state_of_destination"] = clean_str(dest_m.group(1))

        # Financial values in summary
        chg_m = re.search(r"Charges\s*([\d,.]+)", content, re.IGNORECASE)
        if chg_m: data["Billing_summary"]["Charges"] = clean_amount(chg_m.group(1))

        adj_m = re.search(r"Adjustments\s*([\d,.]+)", content, re.IGNORECASE)
        if adj_m: data["Billing_summary"]["adjustments"] = clean_amount(adj_m.group(1))

        ctax_m = re.search(r"Central\s*Tax\s*\d*%\s*([\d,.]+)", content, re.IGNORECASE)
        if ctax_m: data["Billing_summary"]["central_tax"] = clean_amount(ctax_m.group(1))

        stax_m = re.search(r"State\s*Tax\s*\d*%\s*([\d,.]+)", content, re.IGNORECASE)
        if stax_m: data["Billing_summary"]["state_tax"] = clean_amount(stax_m.group(1))

        itax_m = re.search(r"Integrated\s*Tax\s*\d*%\s*([\d,.]+)", content, re.IGNORECASE)
        if itax_m: data["Billing_summary"]["Integrated_tax"] = clean_amount(itax_m.group(1))

        tot_m = re.search(r"Total\s*Charges\s*(?:INR)?\s*([\d,.]+)", content, re.IGNORECASE)
        if tot_m: data["Billing_summary"]["total-charges"] = clean_amount(tot_m.group(1))

    # 4. Billing Details (Line Items)
    # The table columns: Service Period, Days, HSN, Qty, Monthly Price, Charges, Central Tax, State Tax, Integrated Tax, Total
    # Row pattern: DateRange | Int | Int | Int | Amount | Amount | ...
    # Example: 18/03/2026 - 10/04/2026 24 997331 11 1,830.00 -15,584.52
    
    # We'll re-scan line by line for table rows
    item_pattern = re.compile(r"(\d{2}/\d{2}/\d{4}\s*-\s*\d{2}/\d{2}/\d{4})\s+(\d+)\s+(\d{6,8})\s+(\d+)\s+([\d,.]+)\s+([\d,.-]+)", re.IGNORECASE)
    
    for line in lines:
        m = item_pattern.search(line)
        if m:
            # We found a potential data row.
            # Now we need to handle the taxes which might be on the same or next line in OCR
            # But in Microsoft invoices they are usually columns.
            # Let's see if there are more numbers on this line
            remaining = line[m.end():].strip()
            tax_parts = re.findall(r"[\d,.-]+", remaining)
            
            row = {
                "service_period": m.group(1),
                "days": m.group(2),
                "HSN": m.group(3),
                "Qty": m.group(4),
                "Monthly_price": clean_amount(m.group(5)),
                "charges": clean_amount(m.group(6)),
                "central_tax": "0.00",
                "state_tax": "0.00",
                "integrated_tax": "0.00",
                "total": "0.00"
            }
            
            # If we extra numbers, map them
            if len(tax_parts) >= 4:
                row["central_tax"] = clean_amount(tax_parts[0])
                row["state_tax"] = clean_amount(tax_parts[1])
                row["integrated_tax"] = clean_amount(tax_parts[2])
                row["total"] = clean_amount(tax_parts[3])
            elif len(tax_parts) == 1:
                # Often total is the only other number
                row["total"] = clean_amount(tax_parts[0])
            
            data["billing_details"].append(row)

    # Sub-total and Grand Total
    sub_m = re.search(r"Sub-Total\s*([\d,.]+)", raw_text, re.IGNORECASE)
    if sub_m: data["sub-total"] = clean_amount(sub_m.group(1))
    
    grand_m = re.search(r"Grand\s*Total\s*([\d,.]+)", raw_text, re.IGNORECASE)
    if grand_m: data["grand_total"] = clean_amount(grand_m.group(1))

    return data
