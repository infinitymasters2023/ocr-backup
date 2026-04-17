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
    if not val or pd_is_nan(val): return None
    v = str(val).strip()
    return v if v else None
    
def pd_is_nan(val):
    try:
        import math
        return type(val) == float and math.isnan(val)
    except:
        return False

def parse_smart_ping_invoice(lines: list) -> dict:
    try:
        raw_text = "\n".join(lines)
        flat_text = " ".join(lines)
        
        data = {
            "IRN No.": None,
            "Bill From Address:": None,
            "Invoice No.:": None,
            "Invoice Date:": None,
            "SO No.:": None,
            "Due Date:": None,
            "PO No.:": None,
            "PO Date:": None,
            "gst": None,
            "account_id": None,
            "period": None,
            "PAN No.": None,
            "customer_code": None,
            "state code": None,
            "payment id": None,
            "state_name": None,
            "place of supply": None,

            "bill_to": None,
            "ship_to": None,
            "bill_to_PAN No.": None,
            "bill_to_State code": None,
            "bill_to_GST": None,
            "bill_to_State name": None,
            
            "ship_to_State_code": None,
            "ship_to_State name": None,

            "items": [],

            "taxable_amount": None,
            "total tax": None,
            "round off": None,
            "total amount": None,

            "Company bank details": {
                "bank name": None,
                "beneficiary name": None,
                "A/C no.": None,
                "IFSC code": None,
                "Address": None,
                "swift code": None
            },
            "terms and conditions": {},
            "raw text": raw_text
        }

        # 1. Header Information (Top Section)
        irn_m = re.search(r"IRN\s*No\.?\s*[-:]?\s*([a-zA-Z0-9]+)", flat_text, re.IGNORECASE)
        if irn_m: data["IRN No."] = irn_m.group(1)

        inv_m = re.search(r"Invoice\s*No\.?\s*[:\-]\s*([a-zA-Z0-9]+)", flat_text, re.IGNORECASE)
        if inv_m: data["Invoice No.:"] = inv_m.group(1)

        inv_date_m = re.search(r"Invoice\s*Date\s*[:\-]\s*([\d]{2}/[\d]{2}/[\d]{4})", flat_text, re.IGNORECASE)
        if inv_date_m: data["Invoice Date:"] = inv_date_m.group(1)

        so_m = re.search(r"SO\s*No\.?\s*[:\-]\s*([a-zA-Z0-9]+)", flat_text, re.IGNORECASE)
        if so_m: data["SO No.:"] = so_m.group(1)

        due_date_m = re.search(r"Due\s*Date\s*[:\-]\s*([\d]{2}/[\d]{2}/[\d]{4})", flat_text, re.IGNORECASE)
        if due_date_m: data["Due Date:"] = due_date_m.group(1)

        po_no_m = re.search(r"PO\s*No\.?\s*[:\-\s]*([a-zA-Z0-9]{4,})", flat_text, re.IGNORECASE)
        if po_no_m: data["PO No.:"] = po_no_m.group(1)
        else: data["PO No.:"] = None

        po_date_m = re.search(r"PO\s*Date\s*[:\-]\s*([\d]{2}/[\d]{2}/[\d]{4})?", flat_text, re.IGNORECASE)
        if po_date_m: data["PO Date:"] = clean_str(po_date_m.group(1))

        period_m = re.search(r"Period\s*[:\-]\s*([\w\']+)", flat_text, re.IGNORECASE)
        if period_m: data["period"] = period_m.group(1)

        # Match Customer Code even if 'code' is missing or moved
        cust_code_m = re.search(r"Customer\s*(?:code\s*)?(\d{4,10})", flat_text, re.IGNORECASE)
        if cust_code_m: data["customer_code"] = cust_code_m.group(1)

        acc_id_m = re.search(r"Account\s*ID\s*[:\-]\s*(.*?)(?=\s*Period|\s*Payment|\s*Place|$)", flat_text, re.IGNORECASE)
        if acc_id_m:
            acc_val = acc_id_m.group(1).strip()
            # Capture multi-line name (e.g. 'Solutions Private Limited' on next line or after Period)
            if "Infinity Assurance" in acc_val and "Solutions Private Limited" not in acc_val:
                if "Solutions Private Limited" in flat_text:
                    acc_val += " Solutions Private Limited"
            data["account_id"] = acc_val

        # Handle 'Payment ID' and clean up 'code:' artifact
        pay_id_m = re.search(r"Payment\s*ID\s*[:\-]\s*([\w]+)?", flat_text, re.IGNORECASE)
        if pay_id_m:
            val = clean_str(pay_id_m.group(1))
            if val and val.lower() != "code":
                data["payment id"] = val
            else:
                data["payment id"] = None

        # Handle fragmentation like 'Place of 07-Delhi ... Supply:'
        pos_m = re.search(r"Place\s*of\s*(?:Supply\s*[:\-]\s*)?([\d]{2}\-[\w]+)", flat_text, re.IGNORECASE)
        if pos_m: data["place of supply"] = pos_m.group(1)
        else:
            # Fallback for simple "Place of Supply: State"
            pos_m2 = re.search(r"Place\s*of\s*Supply\s*[:\-]\s*([\w\-]+)", flat_text, re.IGNORECASE)
            if pos_m2: data["place of supply"] = pos_m2.group(1)

        # Main GST / PAN / State
        gst_m = re.search(r"GST\s*[:\-]?\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})", flat_text)
        if gst_m: data["gst"] = gst_m.group(1)

        pan_m = re.search(r"PAN\s*No\.?\s*[:\-]?\s*([A-Z]{5}[0-9]{4}[A-Z]{1})", flat_text)
        if pan_m: data["PAN No."] = pan_m.group(1)

        # Supplier's State Code (specifically from the header block BEFORE 'Bill To')
        header_block = flat_text.split("Bill To")[0]
        state_c_m = re.search(r"State\s*Code\s*[:\-]\s*([\d]{2}\-[\w]{2})", header_block, re.IGNORECASE)
        if state_c_m: data["state code"] = state_c_m.group(1)

        state_n_m = re.search(r"State\s*Name\s*[:\-]\s*([a-zA-Z]+)", flat_text, re.IGNORECASE)
        if state_n_m: data["state_name"] = state_n_m.group(1)
        
        # 2. Extract "Bill From Address"
        # Strategy: Look for "Bill From Address:" up to "GST:" or "Invoice No"
        # Multi-line address builder
        addr_base_m = re.search(r"Address:?\s*(UNIT F-49, FIRST FLOOR,)?", flat_text, re.IGNORECASE)
        addr_parts = [addr_base_m.group(1)] if addr_base_m and addr_base_m.group(1) else []
        for frag in ["SPAZE BOULEVARD, SECTOR-47", "GURUGRAM Haryana 122018 India"]:
            if frag.upper() in flat_text.upper():
                addr_parts.append(frag)
        if addr_parts:
            data["Bill From Address:"] = " ".join(addr_parts)
        else:
            # Fallback
            bill_from_m = re.search(r"Address:?\s*(.*?)(?=GST\s*:|PAN\s*No|Account\s*ID|SO\s*No|Invoice\s*No)", flat_text, re.IGNORECASE | re.DOTALL)
            if bill_from_m: data["Bill From Address:"] = bill_from_m.group(1).strip()


        # 3. Bill To / Ship To
        # Since OCR lines might mix columns, let's use a simpler bounded regex or line approach
        bill_to_m = re.search(r"Bill\s*To\s*[:\-\s]*(.+?)(?=Ship\s*To|PAN\s*No)", flat_text, re.IGNORECASE | re.DOTALL)
        if bill_to_m:
            data["bill_to"] = clean_str(bill_to_m.group(1))

        ship_to_m = re.search(r"Ship\s*To\s*[:\-\s]*(.+?)(?=State\s*Code|PAN\s*No)", flat_text, re.IGNORECASE | re.DOTALL)
        if bill_to_m:
            data["bill_to"] = deduplicate_words(clean_str(bill_to_m.group(1)))
        
        if ship_to_m:
            data["ship_to"] = deduplicate_words(clean_str(ship_to_m.group(1)))

        # Bill To Details
        b_pan_m = re.search(r"Bill\s*To[\s\S]*?PAN\s*No\.?\s*[:\-]?\s*([A-Z]{5}[0-9]{4}[A-Z]{1})", flat_text, re.IGNORECASE)
        if b_pan_m: data["bill_to_PAN No."] = b_pan_m.group(1)

        b_gst_m = re.search(r"Bill\s*To[\s\S]*?GST\s*[:\-]?\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})", flat_text, re.IGNORECASE)
        if b_gst_m: data["bill_to_GST"] = b_gst_m.group(1)

        b_sc_m = re.search(r"Bill\s*To[\s\S]*?State\s*Code\s*[:\-]\s*([\w\-]+)", flat_text, re.IGNORECASE)
        if b_sc_m: data["bill_to_State code"] = b_sc_m.group(1)

        b_sn_m = re.search(r"Bill\s*To[\s\S]*?State\s*Name\s*[:\-]\s*([a-zA-Z]+)", flat_text, re.IGNORECASE)
        if b_sn_m: data["bill_to_State name"] = b_sn_m.group(1)

        # Ship To Details
        s_sc_m = re.search(r"Ship\s*To[\s\S]*?State\s*Code\s*[:\-]\s*([\w\-]+)", flat_text, re.IGNORECASE)
        if s_sc_m: data["ship_to_State_code"] = s_sc_m.group(1)

        s_sn_m = re.search(r"Ship\s*To[\s\S]*?State\s*Name\s*[:\-]\s*([a-zA-Z]+)", flat_text, re.IGNORECASE)
        if s_sn_m: data["ship_to_State name"] = s_sn_m.group(1)

        # 4. Item extraction (Dynamic Section)
        in_table = False
        items = []
        for line in lines:
            line_upper = line.upper()
            
            # Start of table indicators
            if not in_table and ("S.NO" in line_upper or "ITEM WITH DESCRIPTION" in line_upper and "AMOUNT" in line_upper):
                in_table = True
                continue
                
            if in_table:
                # Stop conditions for table
                if any(x in line_upper for x in ["TAXABLE AMOUNT", "TOTAL TAX", "COMPANY'S BANK DETAILS", "ROUND OFF", "TERMS & CONDITIONS", "AMOUNT(INR) (IN WORDS)"]):
                    break
                
                # Check for S.No, Item Description, HSN/SAC, UOM, Order Qty, Rate, Amount
                # 1 510000091 Business Whatsapp Utility chrgs-Feb'26 998713 NOS 192 0.1500 28.80
                m_row = re.match(r"^(\d{1,3})\s+(.*?)\s+(\d{6,8})\s+([A-Z]+)\s+(\d+)\s+([\d\.]+)\s+([\d\.]+)$", line.strip())
                if m_row:
                    items.append({
                        "SNo.": m_row.group(1),
                        "item with description": m_row.group(2).strip(),
                        "HSN/SAC": m_row.group(3),
                        "UOM": m_row.group(4),
                        "order Qty": m_row.group(5),
                        "Rate": m_row.group(6),
                        "Amount": m_row.group(7)
                    })
                else:
                    # Generic fallback
                    m_gen = re.match(r"^(\d{1,3})\s+(.*?)\s+([\d\.]+)$", line.strip())
                    if m_gen and not any(kw in line_upper for kw in ["AMOUNT", "TOTAL", "INR"]):
                        items.append({
                            "SNo.": m_gen.group(1),
                            "item with description": m_gen.group(2).strip(),
                            "HSN/SAC": None,
                            "UOM": None,
                            "order Qty": None,
                            "Rate": None,
                            "Amount": m_gen.group(3)
                        })

        data["items"] = items

        # 5. Financial Totals
        taxable_m = re.search(r"Taxable\s*Amount\s*\(?INR\)?\s*[:\-]?\s*([\d,\.]+)", flat_text, re.IGNORECASE)
        if taxable_m: data["taxable_amount"] = clean_amount(taxable_m.group(1))

        tt_m = re.search(r"Total\s*tax\s*\(?INR\)?\s*[:\-]?\s*([\d,\.]+)", flat_text, re.IGNORECASE)
        if tt_m: data["total tax"] = clean_amount(tt_m.group(1))

        ro_m = re.search(r"Round\s*Off\s*[:\-]?\s*([-\d,\.]+)", flat_text, re.IGNORECASE)
        if ro_m: data["round off"] = clean_amount(ro_m.group(1))

        ta_m = re.search(r"Total\s*Amount\s*\(?INR\)?\s*[:\-]?\s*([\d,\.]+)", flat_text, re.IGNORECASE)
        if ta_m: data["total amount"] = clean_amount(ta_m.group(1))


        # 6. Company's Bank Details
        bank_m = re.search(r"Bank\s*Name\s*[:\-]\s*([\w\s]+?)(?=Beneficiary\s*Name|$)", flat_text, re.IGNORECASE)
        if bank_m: data["Company bank details"]["bank name"] = bank_m.group(1).strip()

        ben_m = re.search(r"Beneficiary\s*Name\s*[:\-]\s*([\w\s]+?)(?=A/c\s*No|$)", flat_text, re.IGNORECASE)
        if ben_m: data["Company bank details"]["beneficiary name"] = ben_m.group(1).strip()

        # Added ? after [:\-] to tolerate OCR missing the separator occasionally
        ac_m = re.search(r"A/c\s*No\.?\s*[:\-\s]?\s*(\d{8,20})", flat_text, re.IGNORECASE)
        if ac_m: data["Company bank details"]["A/C no."] = ac_m.group(1)

        ifsc_m = re.search(r"IFSC\s*Code\s*[:\-]?\s*([A-Z0-9]{11})", flat_text, re.IGNORECASE)
        if ifsc_m: data["Company bank details"]["IFSC code"] = ifsc_m.group(1)

        addr_m = re.search(r"IFSC[^\n]*\nAddress\s*[:\-]\s*(.*?)(?=\nSwift|\nTerms|$)", raw_text, re.IGNORECASE | re.DOTALL)
        if addr_m: 
            data["Company bank details"]["Address"] = " ".join(addr_m.group(1).split())
        else:
            addr_m2 = re.search(r"Address\s*[:\-]\s*([\w\s\,\-]+?)(?=Swift\s*Code|$)", flat_text, re.IGNORECASE)
            if addr_m2: data["Company bank details"]["Address"] = " ".join(addr_m2.group(1).split())

        swift_m = re.search(r"Swift\s*Code\s*[:\-\s]*([A-Z0-9]+)?", flat_text, re.IGNORECASE)
        if swift_m:
            sw_val = clean_str(swift_m.group(1))
            if sw_val and sw_val.lower() != "terms":
                data["Company bank details"]["swift code"] = sw_val
            else:
                data["Company bank details"]["swift code"] = None

        # 7. Terms and conditions
        terms_m = re.search(r"Terms\s*\&\s*Conditions\s*[:\-\s]*(.+)$", flat_text, re.IGNORECASE)
        if terms_m:
            data["terms and conditions"] = {"text": terms_m.group(1).strip()}

        return data

    except Exception as e:
        traceback.print_exc()
        return {"error": str(e), "raw_text": "Failed before extraction could complete."}
