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

def strip_tally_labels(text):
    if not text: return ""
    labels = [
        r"Invoice\s*No\.?", r"Dated", r"Delivery\s*Note", r"Mode/Terms\s*of\s*Payment",
        r"Reference\s*No\.?\s*&\s*Date", r"Other\s*References", r"Buyer's\s*Order\s*No\.?",
        r"Dispatch\s*Doc\s*No\.?", r"Delivery\s*Note\s*Date", r"Dispatched\s*through",
        r"Destination", r"Vessel/Flight\s*No\.?", r"Place\s*of\s*receipt\s*by\s*shipper",
        r"City/Port\s*of\s*Loading", r"City/Port\s*of\s*Discharge", r"Terms\s*of\s*Delivery",
        r"GSTIN/UIN", r"State\s*Name", r"Code\s*:", r"E-Mail\s*:", r"Consignee", r"Buyer"
    ]
    temp = text
    for label in labels:
        temp = re.sub(label, "", temp, flags=re.IGNORECASE)
    # Also remove common values that bleed in
    temp = re.sub(r"NET/\d+/\d+-\d+", "", temp)
    temp = re.sub(r"\d{1,2}-[a-zA-Z]{3}-\d{2,4}", "", temp)
    return " ".join(temp.split())

def parse_netncr_invoice(lines: list) -> dict:
    try:
        raw_text = "\n".join(lines)
        flat_text = " ".join(lines)
        
        data = {
            "invoice number": None,
            "dated": None,
            "delivery note": None,
            "model/terms of payment": None,
            "reference number": None,
            "other references": None,
            "buyer's order number": None,
            "buyer_order_dated": None,
            "dispatch doc no.": None,
            "delivery note date": None,
            "dispatched through": None,
            "destination": None,
            "vessel/ flight no": None,
            "place of receipt by shipper": None,
            "city/port of loading": None,
            "city/port of discharge": None,
            "terms of delivery": None,
            "consignee ship to": {
                "address": None,
                "gst": None
            },
            "buyer": {
                "address": None,
                "gst": None
            },
            "items": [],
            "total": None,
            "company bank details": {
                "bankname :": None,
                "account number": None,
                "branch ad ifsc": None
            },
            "raw text": raw_text
        }

        # 1. Header Extraction (Pattern-Based)
        
        # Specific pattern for NetNCR invoice number
        inv_no_m = re.search(r"NET/\d+/\d+-\d+", flat_text)
        if inv_no_m: data["invoice number"] = inv_no_m.group(0)

        # Dates (Find all in the top half)
        dates = re.findall(r"(\d{1,2}-[a-zA-Z]{3}-\d{2,4})", flat_text)
        if len(dates) > 0: data["dated"] = dates[0]
        if len(dates) > 1: data["buyer_order_dated"] = dates[1]

        def extract_tally_field(label, end_labels):
            pattern = rf"{label}\s*([\s\S]*?)(?={'|'.join(end_labels)}|$)"
            m = re.search(pattern, flat_text, re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                # If the value contains another field's label, it's probably bleed
                cleaned = strip_tally_labels(val)
                return cleaned if cleaned else None
            return None

        # These fields are often empty or simple text
        data["delivery note"] = extract_tally_field("Delivery\s*Note", ["Mode/Terms", "Reference"])
        data["model/terms of payment"] = extract_tally_field("Mode/Terms\s*of\s*Payment", ["Reference", "Other"])
        data["reference number"] = extract_tally_field("Reference\s*No\.\s*&\s*Date", ["Other", "Buyer's"])
        data["other references"] = extract_tally_field("Other\s*References", ["Buyer's\s*Order", "Dated"])
        data["buyer's order number"] = extract_tally_field("Buyer's\s*Order\s*No\.", ["Dated", "Dispatch\s*Doc"])
        data["dispatch doc no."] = extract_tally_field("Dispatch\s*Doc\s*No\.", ["Delivery\s*Note", "Dispatched"])
        data["delivery note date"] = extract_tally_field("Delivery\s*Note\s*Date", ["Dispatched", "Destination"])

        # 2. Consignee & Buyer (With Label Stripping)
        consignee_m = re.search(r"Consignee\s*\(Ship\s*to\)\s*(.*?)(?=Buyer\s*\(Bill\s*to\))", flat_text, re.IGNORECASE | re.DOTALL)
        if consignee_m:
            sect = consignee_m.group(1)
            data["consignee ship to"]["address"] = deduplicate_words(strip_tally_labels(sect))
            gst_m = re.search(r"GSTIN/UIN\s*[:\-]\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})", sect, re.IGNORECASE)
            if gst_m: data["consignee ship to"]["gst"] = gst_m.group(1)

        buyer_m = re.search(r"Buyer\s*\(Bill\s*to\)\s*(.*?)(?=Sl\s+Description|SI\s+No|S\.No)", flat_text, re.IGNORECASE | re.DOTALL)
        if buyer_m:
            sect = buyer_m.group(1)
            data["buyer"]["address"] = deduplicate_words(strip_tally_labels(sect))
            gst_m = re.search(r"GSTIN/UIN\s*[:\-]\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})", sect, re.IGNORECASE)
            if gst_m: data["buyer"]["gst"] = gst_m.group(1)

        # 3. Table Parser (Improved Spacing & Merging)
        items = []
        table_lines = []
        in_table = False
        for line in lines:
            line_upper = line.upper()
            if "DESCRIPTION OF GOODS" in line_upper or ("SL" in line_upper and "DESCRIPTION" in line_upper):
                in_table = True
                continue
            if in_table:
                if "TOTAL" in line_upper and "₹" in line_upper: break
                if "AMOUNT CHARGEABLE" in line_upper: break
                if line.strip(): table_lines.append(line.strip())

        # Process table lines to merge broken descriptions
        current_item = None
        for line in table_lines:
            # Match a row start: [SNo] [Desc...] [HSN] [GST Rate] [Amount]
            # 1 300 Mbps Package Services 998422 18 % 1,500.00
            m = re.match(r"^(\d+)\s+(.*?)\s+(\d{4,8})?\s*(\d{1,2}\s*%)?\s*([\d,\.]+)$", line)
            if m:
                if current_item: items.append(current_item)
                current_item = {
                    "SNo.": m.group(1),
                    "item description": m.group(2).strip(),
                    "hsn/sac": m.group(3),
                    "gst_rate": m.group(4),
                    "amount": m.group(5)
                }
            elif current_item and not re.search(r"(?:CGST|SGST|TOTAL)", line, re.IGNORECASE):
                # Continuation of description
                # Filter out small artifacts or tax lines
                if len(line) > 3:
                     current_item["item description"] += " " + line.strip()
        
        if current_item: items.append(current_item)
        data["items"] = items

        # 4. Totals (Targeting the Grand Total at the very end of the table)
        # Look for Total followed by ₹ or just the last large number before notes
        total_matches = re.findall(r"Total\s*[₹\s]*([\d,\.\-]+)", flat_text, re.IGNORECASE)
        if total_matches:
            # Grand total is usually the last one in the table block
            data["total"] = clean_amount(total_matches[-1])

        # 5. Bank Details
        if "Company's Bank Details" in flat_text:
            bank_sect = flat_text.split("Company's Bank Details")[1]
            bn_m = re.search(r"Bank\s*Name\s*[:\-]\s*(.*?)(?=A/c\s*No|$)", bank_sect, re.IGNORECASE)
            if bn_m: data["company bank details"]["bankname :"] = clean_str(bn_m.group(1))
            
            an_m = re.search(r"A/c\s*No\.\s*[:\-]\s*(\d{10,20})", bank_sect, re.IGNORECASE)
            if an_m: data["company bank details"]["account number"] = an_m.group(1)
            
            ifsc_m = re.search(r"Branch\s*&\s*IFS\s*Code\s*[:\-]?\s*([\w\s\-&]+?)(?=Declaration|$)", bank_sect, re.IGNORECASE)
            if ifsc_m: data["company bank details"]["branch ad ifsc"] = clean_str(ifsc_m.group(1))

        return data

    except Exception as e:
        traceback.print_exc()
        return {"error": str(e), "raw_text": "Failed before extraction could complete."}
