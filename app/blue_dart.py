import re
import traceback

def clean_amount(val) -> str:
    if not val: return None
    # Character rectification for common OCR errors (O->0, o->0, B->8)
    s = str(val).replace(",", "").replace("o", "0").replace("O", "0").replace("B", "8").replace("₹", "")
    m = re.search(r"(-?\d+\.\d+|-?\d+)", s)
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

def strip_bluedart_metadata(text):
    if not text: return ""
    labels = [
        r"Customer\s*A/C\s*:", r"Invoice\s*No\.?\s*:", r"Invoice\s*Date\s*:", r"Product\s*:",
        r"RCM\s*Applicable\s*:", r"Description\s*of\s*Service\s*:", r"HSN\s*No\.?\s*:",
        r"State\s*code\s*:", r"Place\s*of\s*Supply\s*:", r"IRN\s*No", r"IRN\s*Date",
        r"Page\s*\d+\s*of\s*\d+", r"Original\s*copy\s*for\s*the\s*recipient"
    ]
    temp = text
    for label in labels:
        temp = re.sub(label, "", temp, flags=re.IGNORECASE)
    return " ".join(temp.split())

def parse_blue_dart_invoice(lines: list) -> dict:
    try:
        raw_text = "\n".join(lines).replace("\r", "")
        flat_text = " ".join(lines)
        
        data = {
            "company_gst": None,
            "customer_AC": None,
            "invoice_no": None,
            "invoice_date": None,
            "product": None,
            "rcm_applicable": None,
            "description_of_service": None,
            "hsn_no": None,
            "state_code": None,
            "place_of_supply": None,
            "irn_date": None,
            "irn_number": None,
            "shipment_details": [],
            "total": None, 
            "freight + VAS": None,
            "PSS": None,
            "IDC": None,
            "Fuel Surcharge": None,
            "currency adjustment factor": None,
            "final_total": None,
            "net_amount": None,
            "cgst": None,
            "sgst": None,
            "grand_total": None,
            "seller_PAN_number": None,
            "customer_PAN": None,
            "bank_details": {
                "bank_name": None,
                "ifsc_code": None,
                "account_number": None,
                "payment_advice_to": None
            },
            "email": None,
            "termsandcondition": None,
            "raw_text": raw_text
        }

        # 1. Header Extraction
        inv_no_m = re.search(r"Invoice\s*No\.?\s*[:\s]*([A-Z0-9]+)", flat_text, re.IGNORECASE)
        if inv_no_m: data["invoice_no"] = inv_no_m.group(1)

        inv_date_m = re.search(r"Invoice\s*Date\s*[:\s]*([\d]{2}/[\d]{2}/[\d]{4})", flat_text, re.IGNORECASE)
        if inv_date_m: data["invoice_date"] = inv_date_m.group(1)

        cac_m = re.search(r"Customer\s*A/C\s*[:\s]*([A-Z0-9]+\s*(?:\(.*?\))?)", flat_text, re.IGNORECASE)
        if cac_m: data["customer_AC"] = clean_str(cac_m.group(1))

        prod_m = re.search(r"Product\s*[:\s]*([\w\s]+?)(?=\s*RCM\s*Applicable|$)", flat_text, re.IGNORECASE)
        if prod_m: data["product"] = clean_str(prod_m.group(1))

        rcm_m = re.search(r"RCM\s*Applicable\s*[:\s]*([YN])", flat_text, re.IGNORECASE)
        if rcm_m: data["rcm_applicable"] = rcm_m.group(1)

        # Description of Service 
        desc_s_m = re.search(r"Description\s*of\s*(?:Courier\s*)?Service[s]?\s*[:\s]*\s*(.*?)(?=\s+Service|\s+HSN|$)", flat_text, re.IGNORECASE)
        val = clean_str(desc_s_m.group(1)) if desc_s_m else None
        if not val or len(val) < 2:
            # Fallback for "Description of Courier Services : Service"
            val_m = re.search(r"Service[s]?\s*[:\s\n]*\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)", raw_text, re.IGNORECASE)
            if val_m: val = val_m.group(1)
        data["description_of_service"] = val

        hsn_m = re.search(r"HSN\s*No\.?\s*[:\s]*[:\s]*(\d+)", flat_text, re.IGNORECASE)
        if hsn_m: data["hsn_no"] = hsn_m.group(1)

        sc_m = re.search(r"State\s*code\s*[:\s]*(\d+)", flat_text, re.IGNORECASE)
        if sc_m: data["state_code"] = sc_m.group(1)

        pos_m = re.search(r"Place\s*of\s*Supply\s*[:\s]*([A-Z\s]+?)(?=\s*(?:Billing|IRN|$))", flat_text, re.IGNORECASE)
        if pos_m: data["place_of_supply"] = clean_str(pos_m.group(1))

        # IRN Info
        irn_m = re.search(r"IRN\s*No\s*[:\-]?\s*([a-fA-F0-9\s\n]{64,130})", raw_text, re.IGNORECASE)
        if irn_m:
            irn_val = "".join(irn_m.group(1).split())
            if len(irn_val) >= 64: data["irn_number"] = irn_val[:64]

        irn_d_m = re.search(r"IRN\s*Date\s*:\s*([\d]{2}/[\d]{2}/[\d]{4})", flat_text, re.IGNORECASE)
        if irn_d_m: data["irn_date"] = irn_d_m.group(1)

        # 2. Entity Info
        gst_matches = re.findall(r"([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1})", flat_text)
        if len(gst_matches) > 0: data["company_gst"] = gst_matches[0]

        pan_matches = re.findall(r"(?:PAN\s*No\.?|Customer\s*PAN)\s*[:\s]*([A-Z]{5}[0-9]{4}[A-Z]{1})", flat_text, re.IGNORECASE)
        if len(pan_matches) > 0: data["seller_PAN_number"] = pan_matches[0]
        if len(pan_matches) > 1: data["customer_PAN"] = pan_matches[1]

        # 3. Shipment Details Table
        shipment_rows = []
        for line in lines:
            line = line.strip()
            # Match sample: 1 02/09/2025 90210446686 NEW DELHI NDx 0.50 90.07
            m = re.search(r"^(\d+)\s+([\d]{2}/[\d]{2}/[\d]{4})\s+(\d{9,12})\s+(.*?)\s+([A-Za-z\d]+)\s+([\d\.\,]+)\s+([\d\.\,]+)", line)
            if m:
                shipment_rows.append({
                    "S_no": m.group(1),
                    "ship_data": m.group(2),
                    "awb": m.group(3),
                    "dest": m.group(4).strip(),
                    "type": m.group(5).strip(),
                    "chrg": m.group(6),
                    "amount": m.group(7)
                })
        data["shipment_details"] = shipment_rows

        # 4. Financial Summary
        def find_amount(label, text):
            # Target the last decimal number on a line containing the label
            pattern = rf"{re.escape(label)}.*?\s([\d,]+\.\d{{2}})\s*$"
            m = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if not m:
                 pattern = rf"{re.escape(label)}[^\d\.\n\r]*([\d,\.]+)"
                 m = re.search(pattern, text, re.IGNORECASE)
            if m: return clean_amount(m.group(1))
            return None

        # Table total 
        data["total"] = find_amount("Total", raw_text) 

        data["freight + VAS"] = find_amount("Freight + VAS", raw_text)
        data[ "PSS"] = find_amount("PSS", raw_text)
        data["IDC"] = find_amount("IDC", raw_text)
        data["Fuel Surcharge"] = find_amount("Fuel Surcharge", raw_text)
        data["currency adjustment factor"] = find_amount("Currency Adjustment Factor", raw_text)
        
        # Final summary
        data["net_amount"] = find_amount("Net Amount", raw_text)
        data["cgst"] = find_amount("CGST", raw_text)
        data["sgst"] = find_amount("SGST", raw_text)
        data["grand_total"] = find_amount("Grand Total", raw_text)

        # Catch second total as final total if Net Amount not found
        if not data["net_amount"]:
             all_totals = re.findall(r"Total\s*([\d,\.]+)", raw_text, re.IGNORECASE | re.MULTILINE)
             if len(all_totals) > 1: data["final_total"] = clean_amount(all_totals[1])
        else:
            data["final_total"] = data["net_amount"]

        # 5. Bank & Extra
        # Look for receivables email
        email_m = re.search(r"receivables@bluedart\.com", raw_text, re.IGNORECASE)
        if email_m:
            data["email"] = email_m.group(0).lower()
            data["bank_details"]["payment_advice_to"] = data["email"]

        # Bank Name - strictly exclude labels and placeholders
        bn_m = re.search(r"Bank\s+Name\s*[:\s\-]+(?![I\- ])([A-Za-z][^IFSC\n\r]*)", flat_text, re.IGNORECASE)
        if bn_m:
            data["bank_details"]["bank_name"] = bn_m.group(1).strip()

        # Terms and Conditions
        terms_list = []
        for line in lines:
            if re.match(r"^\s*\d\s+[A-Z]", line):
                terms_list.append(line.strip())
        if terms_list:
            data["termsandcondition"] = " | ".join(terms_list)

        return data

    except Exception as e:
        traceback.print_exc()
        return {"error": str(e), "raw_text": "Failed before extraction could complete."}
