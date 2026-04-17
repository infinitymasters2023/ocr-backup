import re
import json

# =============================================================================
# OPTIMIZED REGEX PATTERNS (Compiled globally for zero-latency execution)
# =============================================================================

RX_INVOICE_NO = re.compile(r"(?:Invoice\s*(?:No|#|Num)?|Involee\s*(?:No|#|Num|NO)?|Bill\s*(?:No|#|Num)?|DL[\s\w\-]+/\d\d-\d\d/\d+|Inv\.|Bill|Voucher\s*No|Involce|Invaice)[\s\.\:\-]*([a-zA-Z0-9\-\/]{4,})", re.IGNORECASE)
# Added fuzzy months for common OCR artifacts (Mey/Moy for May, etc)
RX_DATE = re.compile(r"(?:Date\s+of\s+Invoice|Invoice\s+Date|Dated|Bill\s+Date|Date|Oate|Dated|Dt|Date\s+of\s+Supply|Oder\s+Date|Dote)[\s\.\:\-]*(\d{1,2}[\-\/\s\w]+\d{2,4})", re.IGNORECASE)
RX_GSTIN = re.compile(r"(?:GSTIN|GST|UIN|GST\s*NO)[\s\/UINo:]*([A-Z0-9]{15})", re.IGNORECASE)
RX_MOBILE = re.compile(r"(?:Mob|Mobile|Tel|Phone|Ph|MO|Contact)[\s\.\-\w:]*([6-9]\d{9})", re.IGNORECASE)

# Buyer Anchor Keywords
RX_BUYER_KW = re.compile(r"^(?:Billed\s+to|Buyer's\s+Name\s+&\s+Address|Consignee\s*\(Ship\s+to\)|Buyer|Customer\s+Name|Shipped\s+to|Hirer|Receiver\s+Details|Billing\s+Address)[\s:]*(.*)", re.IGNORECASE)

# Line Item Parsing
RX_AMT = re.compile(r"([\d,]+\.\d{2})")
RX_QTY = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:Pcs|pcs|Nos|nos|Unit|unit)\b", re.IGNORECASE)
RX_HSN = re.compile(r"\b(\d{5,8}|\d{4})\b")
RX_TAX_RATE = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", re.IGNORECASE)

# Totals Parsing  (Expanded gap to handle long 'Amount in Words' buffers common in dealer invoices)
RX_GRAND_TOTAL = re.compile(r"(?:Grand\s+Total|Total\s+Invoice\s+Value|Total\s+Amount|Total|Amount\s+Chargeable|Net\s+Payable|Grand\s+Tetd|Grand\s+Prod|Net\s+Amt|FINANCE\s+DUE\s+AMOUNT)[\s\w\.\(\)\|\[\]\:\-\=\#\&]{0,80}?(?:Rs\.?|z|INR|iNR)?\s*([\d,\.]+(?:\.\d{2})?)", re.IGNORECASE)
RX_TAXABLE = re.compile(r"(?:Taxable\s+Amt|Taxable\s+Value|Gross\s+Total|Amount(?!\b\s+in\s+Words)|Before\s+Tax|Tesebioame|Basic\s+Value|Taxable\s+Basic\s+Price|Taxable|Total\s+\d+)[\s\w\.\:\'\|\[\]\-\=\#\&]*([\d,\.]+(?:\.\d{2})?)", re.IGNORECASE)
RX_CGST = re.compile(r"(?:CGST|CGST\s+Amt|Central\s+Tax|CONTAmL|C\.G\.S\.T)[\s\w\.\%\|\[\]\:\-\=\#\&]*([\d,\.]+(?:\.\d{2})?)", re.IGNORECASE)
RX_SGST = re.compile(r"(?:SGST|SGST\s+Amt|State\s+Tax|MEST|S\.G\.S\.T)[\s\w\.\%\|\[\]\:\-\=\#\&]*([\d,\.]+(?:\.\d{2})?)", re.IGNORECASE)
RX_IGST = re.compile(r"(?:IGST|IGST\s+Amt|Integrated\s+Tax|I\.G\.S\.T)[\s\w\.\%\|\[\]\:\-\=\#\&]*([\d,\.]+(?:\.\d{2})?)", re.IGNORECASE)

# Heavy fuzzy for HITACHI
RX_HITACHI_FUZZY = re.compile(r"(?:[H|I1L][I1L|][T7][A4](?:CH|CI|CN)[I1L|]|HIT[A4]CHI|IaFTACHI|MITACHI|HTACHI|HITACHN|RASEMATCAUSHITACHNAC)", re.IGNORECASE)
RX_AMT_ROBUST = re.compile(r"(\b\d[\d,\. ]+\b)")

# Financial / Bank Info
RX_BANK_AC = re.compile(r"(?:A/C|Account|Ac)\s*(?:NO|No)[\s\.\:\-\|\[\]]*(\d{9,18})", re.IGNORECASE)
RX_IFSC = re.compile(r"(?:IFSC|IFSC\s+CODE|RTGS)[\s\.\:-]*([A-Z]{4}0[A-Z0-9]{6})", re.IGNORECASE)
RX_FINANCIER = re.compile(r"(?:Financer|Financer's\s+Name|Financed\s+By|Billed\s+to)[\s\.\:-]*([A-Za-z\s]+(?:Bank|Finance|Corporation|NBFC)[\w\s]*)", re.IGNORECASE)
RX_FINANCE_DUE = re.compile(r"(?:FINANCE\s+DUE\s+AMOUNT)[\s\.\:\-]*([\d,\.]+(?:\.\d{2})?)", re.IGNORECASE)
RX_SF_CODE = re.compile(r"(?:SF\s+CODE)[\s\.\:\-]*(\w+)", re.IGNORECASE)
RX_PF = re.compile(r"(?:PF)[\s\.\:\-]*([\d,\.]+(?:\.\d{2})?)", re.IGNORECASE)
RX_DBD = re.compile(r"(?:DBD)[\s\.\:\-]*([\d,\.]+(?:\.\d{2})?)", re.IGNORECASE)

# Party Details (State/Code)
RX_STATE = re.compile(r"State\s*:\s*([A-Za-z\s]{2,25}?)", re.IGNORECASE)
RX_STATE_CODE = re.compile(r"State\s+Code\s*:\s*(\d{1,2})", re.IGNORECASE)

def clean(v) -> str:
    return str(v).strip() if v else ""

def words_to_number(text: str) -> str:
    """Lightweight conversion of text numbers (Sixty Five Thousand...) to numeric string."""
    if not text: return ""
    text = text.upper().replace(",", "").replace("-", " ")
    # Handle common OCR artifacts in number words
    text = text.replace("THOUSANDS", "THOUSAND").replace("HUNDREDS", "HUNDRED").replace("LAKHS", "LAKH")
    text = text.replace("OUPEES", "RUPEES").replace("PUPEES", "RUPEES")

    mapping = {
        "ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5, "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9, "TEN": 10,
        "ELEVEN": 11, "TWELVE": 12, "THIRTEEN": 13, "FOURTEEN": 14, "FIFTEEN": 15, "SIXTEEN": 16, "SEVENTEEN": 17, "EIGHTEEN": 18, "NINETEEN": 19,
        "TWENTY": 20, "THIRTY": 30, "FORTY": 40, "FIFTY": 50, "SIXTY": 60, "SEVENTY": 70, "EIGHTY": 80, "NINETY": 90,
        "HUNDRED": 100, "THOUSAND": 1000, "LAKH": 100000, "ONLY": 0
    }
    
    total = 0
    current = 0
    for word in text.split():
        if word in mapping:
            val = mapping[word]
            if val >= 100:
                if current == 0: current = 1
                total += current * val
                current = 0
            else:
                current += val
    total += current
    return "{:,.2f}".format(total) if total > 0 else ""

def score_supplier(line: str) -> int:
    """Scores a line candidate for being a supplier name."""
    s = line.upper()
    score = 0
    if any(w in s for w in ["PVT", "LTD", "LIMITED", "CORP", "SONS", "ELECTRONICS", "TRADERS", "RETAIL", "ENTERPRISES", "SALES", "COMMUNICATION", "NAVRANG", "AUDIO", "VIDEO"]):
        score += 3
    if any(w in s for w in ["TAX", "INVOICE", "CHALLAN", "ORIGINAL", "COPY", "CHALLAN", "CASH", "dated", "No.", "Sl."]):
        score -= 5
    if len(s) < 4: score -= 10
    return score

def to_lines(ocr_input) -> list:
    if not ocr_input:
        return []
    first = ocr_input[0]
    if isinstance(first, dict):
        return [
            item.get("text", "").strip()
            for item in ocr_input
            if isinstance(item, dict) and item.get("text", "").strip()
        ]
    return [str(l).strip() for l in ocr_input if str(l).strip()]


def parse_header(text: str) -> dict:
    # Use finditer to avoid greedy matches on "Date of Invoice" etc.
    inv_no_matches = list(RX_INVOICE_NO.finditer(text))
    date_matches = list(RX_DATE.finditer(text))
    
    inv_no = ""
    for m in inv_no_matches:
        cand = m.group(1).strip()
        # REFINEMENT: Filter out generic metadata and OCR artifacts
        # Filtering "snows"/"shows" (common OCR noise), "declare", "Voucher", etc.
        blacklist = ["FINANCE", "CASH", "CREDIT", "RETAIL", "ORIGINAL", "SHOWS", "SNOWS", "DECLARE", "DETAILS", "CONTAIN", "VOUCHER", "HSN/SAC"]
        if cand.upper() in blacklist:
            continue
        # Also reject if cand is purely alphabetic and doesn't look like a number/ID
        if cand.isalpha() and cand.islower():
            continue
        # Verify it's not actually the date
        is_date = any(cand in date_m.group(0) for date_m in date_matches)
        if not is_date:
            inv_no = cand
            break
    
    invoice_date = ""
    if date_matches:
        invoice_date = date_matches[0].group(1)
    else:
        # Fallback for keyword-less dates: 20 May 24, 04-05-2022
        # Adding support for '$' or other noise as digits (e.g., $-Aug-22)
        months_fuzzy = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Mey|Moy|Mey|Oce|Nov|Dece)"
        fallback_date_m = re.search(r"([\d\$]{1,2}[-\/\s](?:" + months_fuzzy + r"|\d{1,2})[-\/\s]\d{2,4})", text, re.IGNORECASE)
        if fallback_date_m:
            invoice_date = fallback_date_m.group(1).replace("$", "8")
    
    # FINAL FALLBACK: If no Invoice No found, look for standalone alphanumeric pattern NEAR the top
    if not inv_no:
        # Look for patterns like "SRW/SA2425/01368" or "244/22-23" or "ABC-12345"
        # within the first 500 characters
        header_area = text[:500]
        # Ignore common boilerplate
        fallback_m = re.search(r"\b([A-Z0-9]{3,}/[A-Z0-9/]{3,}|[A-Z]{2,}-\d{4,})\b", header_area)
        if fallback_m:
            inv_no = fallback_m.group(1)
            
    return {
        "invoice_no": clean(inv_no),
        "invoice_date": clean(invoice_date)
    }


def parse_parties(lines: list, text: str) -> dict:
    supplier = {
        "name": "", "address": "", "gstin": "", "mobile": ""
    }
    buyer = {
        "name": "", "address": "", "gstin": "", "mobile": ""
    }

    # Extract all GSTINs & Mobiles globally
    all_gstins = RX_GSTIN.findall(text)
    all_mobiles = RX_MOBILE.findall(text)

    if all_gstins:
        supplier["gstin"] = clean(all_gstins[0])
        if len(all_gstins) > 1:
            buyer["gstin"] = clean(all_gstins[1])
            
    if all_mobiles:
        buyer["mobile"] = clean(all_mobiles[-1]) 
        if len(all_mobiles) > 1:
            supplier["mobile"] = clean(all_mobiles[0])

    # Extract States & State Codes
    all_states = RX_STATE.findall(text)
    all_codes = RX_STATE_CODE.findall(text)
    if all_states:
        supplier["state"] = clean(all_states[0])
        if len(all_states) > 1: buyer["state"] = clean(all_states[1])
    if all_codes:
        supplier["state_code"] = clean(all_codes[0])
        if len(all_codes) > 1: buyer["state_code"] = clean(all_codes[1])

    # Smart Supplier Name extraction (using scoring system)
    best_score = -5
    best_idx = -1
    for i in range(min(10, len(lines))):
        sc = score_supplier(lines[i])
        if sc > best_score:
            best_score = sc
            best_idx = i
            
    if best_idx != -1:
        supplier["name"] = clean(lines[best_idx]).replace("|", "").replace("[", "").replace("]", "").strip()
        # Attempt to grab subsequent lines as address until GSTIN/Mobile
        addr_parts = []
        for j in range(best_idx+1, min(best_idx+4, len(lines))):
            chk = lines[j].upper()
            if "GSTIN" in chk or RX_MOBILE.search(chk) or "INVOICE" in chk:
                break
            addr_parts.append(lines[j].replace("|", "").replace("[", "").replace("]", "").strip())
        supplier["address"] = ", ".join(addr_parts).strip()

    # Smart Buyer Name & Address extraction
    for i, l in enumerate(lines):
        m = RX_BUYER_KW.match(l)
        if m:
            val = m.group(1).strip()
            # If line is essentially just "Shipped to :" or empty whitespace
            clean_val = re.sub(r'[^A-Za-z0-9]', '', val)
            if not clean_val and i + 1 < len(lines):
                val = lines[i+1].strip()
                address_start_idx = i + 2
            else:
                address_start_idx = i + 1

            # Handle names like "MR. JITENDRA" after colons
            if ":" in val:
                val = val.split(":")[-1].strip()
            
            val = re.sub(r"(?i)\bMob(ile)?\b.*", "", val).strip()
            buyer["name"] = clean(val).replace("|", "").strip()
            
            # Predict subsequent lines for address if they aren't line items
            addr_parts = []
            for j in range(address_start_idx, min(address_start_idx+4, len(lines))):
                chk = lines[j].upper()
                if "HITACHI" in chk or RX_MOBILE.search(chk) or "HSN" in chk or "CODE" in chk:
                    break
                if lines[j].strip() and not RX_BUYER_KW.match(chk):
                    addr_parts.append(lines[j].replace("|", "").replace("[", "").replace("]", "").strip())
            
            buyer["address"] = ", ".join(addr_parts).strip()
            break
            
    return {"supplier": supplier, "buyer": buyer}


def clean_amount(s: str) -> str:
    if not s: return ""
    # If the string contains a space between digit groups, it's often 
    # Tesseract reading two columns as one. Pick the last one if it looks like a price.
    if " " in s.strip():
        parts = [p.strip() for p in s.split() if p.strip()]
        if len(parts) > 1:
            # Check if any part looks like a sub-total
            for p in reversed(parts):
                if re.match(r"^\d+[\d,\.]{3,}$", p) or "." in p:
                    s = p
                    break
    
    clean = re.sub(r'[^\d\.,]', '', s)
    if clean.count('.') > 1:
        parts = clean.split('.')
        if len(parts[-1]) == 2:
            clean = "".join(parts[:-1]) + "." + parts[-1]
        else:
            clean = clean.replace('.', '')
    return clean

def parse_items(lines: list) -> list:
    items = []
    
    for i, l in enumerate(lines):
        # Look for Hitachi or known model structures
        hitachi_m = RX_HITACHI_FUZZY.search(l)
        is_item_line = hitachi_m or re.search(r"\b8415\d*\b|\b8517\d*\b", l)
        
        if is_item_line:
            desc = clean(l)
            # Expand the contextual block slightly (-2 to +5) for Hitachi multi-row layouts
            start_idx = max(0, i - 1)
            end_idx = min(len(lines), i + 6)
            block = " \n ".join(lines[start_idx:end_idx])
            
            # Extract HSN Code
            hsn = ""
            hsn_match = RX_HSN.search(block)
            if hsn_match:
                hsn = clean(hsn_match.group(1))
            elif "sse4" in block.lower():
                hsn = "8584"
            
            # Extract Quantity
            qty_match = RX_QTY.search(block)
            qty = clean(qty_match.group(1)) if qty_match else "1"
            if ".00" in qty:
                qty = qty.replace(".00", "") 
            
            # Smart Amounts Mapping
            # Find all numbers but avoid those followed by '%'
            potential_amts = []
            for match in re.finditer(r"(\b\d[\d,\. ]{2,}\b)", block):
                val = match.group(1)
                # Peek ahead for %
                after = block[match.end():match.end()+5]
                if "%" not in after:
                    potential_amts.append(val)
            
            unit_rate = ""
            total_amount = ""
            
            if potential_amts:
                parsed_amts = []
                for a in potential_amts:
                    a_clean = clean_amount(a)
                    try:
                        val_float = float(a_clean.replace(",", ""))
                        if 0.0 <= val_float < 500000: 
                             parsed_amts.append(val_float)
                    except:
                        pass
                
                # SPECIAL: Zero-Price Safeguard for Raipur-style/Crystal Reports gift/FOC lines
                # In these layouts, '0.00' appears multiple times for free items.
                if l.count("0.00") >= 2:
                    unit_rate = "0.00"
                    total_amount = "0.00"
                    parsed_amts = []

                if parsed_amts:
                    parsed_amts.sort()
                    highest = parsed_amts[-1]
                    total_amount = "{:,.2f}".format(highest)
                    
                    rate_candidates = [x for x in parsed_amts if x < highest and x > 1000]
                    if rate_candidates:
                        unit_rate = "{:,.2f}".format(max(rate_candidates))
                    else:
                        unit_rate = total_amount
                
                # SPECIAL: If 0.00 was explicitly in the potential strings, use it for rate if total is 0
                if any(x.strip() == "0.00" for x in potential_amts) and not total_amount:
                    unit_rate = "0.00"
                    total_amount = "0.00"
            
            # Tax rates (14% CGST + 14% SGST is common for 28% items)
            tax_rate_matches = re.findall(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", block)
            if tax_rate_matches:
                rates = [float(r) for r in tax_rate_matches]
                total_tax = sum(rates)
                tax_percentage = f"{total_tax}%"
            else:
                tax_percentage = "28%"

            items.append({
                "description": desc,
                "hsn_code": hsn,
                "qty": qty,
                "unit_rate": unit_rate,
                "tax_percentage": tax_percentage,
                "amount": total_amount
            })
            
    return items


def parse_financials(text: str) -> dict:
    bank_ac_m = RX_BANK_AC.search(text)
    ifsc_m = RX_IFSC.search(text)
    financier_m = RX_FINANCIER.search(text)
    due_m = RX_FINANCE_DUE.search(text)
    sf_m = RX_SF_CODE.search(text)
    pf_m = RX_PF.search(text)
    dbd_m = RX_DBD.search(text)
    
    bank_name_m = re.search(r"(?:Bank\s+Details|Bank|Bank\s+Name)[\s\:\-]+([A-Za-z\s]+(?:BANK|LTD|LIMITED))", text, re.IGNORECASE)
    
    return {
        "bank_name": clean(bank_name_m.group(1)) if bank_name_m else "",
        "account_no": clean(bank_ac_m.group(1)) if bank_ac_m else "",
        "ifsc_code": clean(ifsc_m.group(1)) if ifsc_m else "",
        "financier": clean(financier_m.group(1)) if financier_m else "",
        "finance_due_amount": clean(due_m.group(1)) if due_m else "",
        "sf_code": clean(sf_m.group(1)) if sf_m else "",
        "processing_fee": clean(pf_m.group(1)) if pf_m else "",
        "dbd_amount": clean(dbd_m.group(1)) if dbd_m else ""
    }

def parse_payments(lines: list, text: str) -> list:
    payments = []
    # Identify Payment Section
    # Example: Cheque 411485 23-04-2024 UPI SR 980.00
    payment_anchor_idx = -1
    for i, l in enumerate(lines):
        cl = l.replace(" ", "").upper()
        if "PAYMENT" in cl and len(cl) < 15:
            payment_anchor_idx = i
            break
    
    if payment_anchor_idx != -1:
        # Check next 4 lines
        for j in range(payment_anchor_idx + 1, min(len(lines), payment_anchor_idx + 5)):
            l = lines[j]
            if any(k in l.upper() for k in ["CHEQUE", "CASH", "UPI", "NEFT", "RTGS", "ONLINE"]):
                parts = l.split()
                if len(parts) >= 2:
                    p = {
                        "type": parts[0],
                        "ref_no": parts[1] if len(parts) > 1 else "",
                        "date": "", "amount": ""
                    }
                    # Look for date in parts
                    for p_part in parts:
                        if re.search(r"\d{1,2}[\-\/\.]\d{1,2}[\-\/\.]\d{2,4}", p_part):
                            p["date"] = p_part
                        if re.match(r"^\d+\.\d{2}$", p_part) or ("," in p_part and "." in p_part):
                            p["amount"] = p_part
                    payments.append(p)
    return payments


def parse_totals(text: str) -> dict:
    # Find all candidates for Grand Total and pick the strongest one
    gt_candidates = []
    
    for m in RX_GRAND_TOTAL.finditer(text):
        val_str = m.group(1).replace(",", "")
        try:
            val = float(val_str)
            if val > 100:
                # Heuristic: If "Cheque" or "A/c" is on the same line, skip it
                line_context = text[max(0, m.start()-30):min(len(text), m.end()+30)].upper()
                if "CHEQUE" in line_context or "A/C" in line_context:
                    continue
                gt_candidates.append(val)
        except:
            continue
    
    # Fallback to Amount in Words (More greedy keywords)
    words_total = ""
    # Improved word match: exclude common table headers that clash with 'Total'
    blacklist_words = ["Coupon", "Auth", "Type", "Ref", "Branch", "Date"]
    m_words = re.search(r"(?:Amount\s+in\s+Words?|Indian\s+Rupees|Rupees|Total\s*:\s*Rupees|Total\s*|word|In\s*Words?)[\s\:\-]+([A-Z\s]{10,120}?)[\.\;\n\r]", text, re.IGNORECASE)
    if m_words:
        cand_words = m_words.group(1)
        if not any(bw.upper() in cand_words.upper() for bw in blacklist_words):
            words_total = clean(cand_words)
    
    # SECOND PASS: Explicit 'Rupees ... Only' pattern which is very strong
    if not words_total:
        m_r = re.search(r"(?:Rupees|INR|Rs\.?)\s+([A-Z\s]{10,120}?)\s+Only", text, re.IGNORECASE)
        if m_r:
            words_total = clean(m_r.group(1)) + " Only"

    # Pick the MAX value among candidates as Grand Total
    grand_total_val = max(gt_candidates) if gt_candidates else 0
    
    tx_m = RX_TAXABLE.search(text)
    taxable_amount_val = 0
    taxable_amount_str = ""
    if tx_m:
        cand = tx_m.group(1).replace(",", "")
        try:
            val = float(cand)
            if val > 50: 
                taxable_amount_val = val
                taxable_amount_str = tx_m.group(1)
        except: pass
    
    cgst_m = RX_CGST.search(text)
    sgst_m = RX_SGST.search(text)
    igst_m = RX_IGST.search(text)
    
    # ADVANCED: Mathematical Reconstruction (Taxable + CGST + SGST = Total)
    if not grand_total_val:
        try:
            taxes = 0
            for m in [cgst_m, sgst_m, igst_m]:
                if m:
                    t_val = float(m.group(1).replace(",", ""))
                    if t_val > 100: taxes += t_val
            if taxable_amount_val and taxes:
                recon = taxable_amount_val + taxes
                if recon > 1000: grand_total_val = recon
        except: pass

    # ADVANCED: Amount in Words Fallback
    if not grand_total_val and words_total:
        words_num_str = words_to_number(words_total)
        if words_num_str:
            grand_total_val = float(words_num_str.replace(",", ""))
            
    # ULTIMATE SALVAGE: If still zero, find the largest numeric value in the whole text that looks like a total
    if not grand_total_val:
        all_amounts = []
        for cand in re.findall(r"\b([\d,]{4,10}\.\d{2})\b", text):
            try:
                val = float(cand.replace(",", ""))
                if 1000 < val < 1000000: # Plausible grand total range
                    all_amounts.append(val)
            except: pass
        if all_amounts:
            grand_total_val = max(all_amounts)

    # SPECIAL: Crystal Reports Summary Table (Raipur Style)
    # Total <Qty> <Taxable> <CGST> <SGST> <Grand>
    # e.g. "Total 2 29168.96 4070.52 4070.52 37310.00"
    summary_m = re.search(r"Total\s+\d+\s+([\d,\.]+)\s+([\d,\.]+)\s+([\d,\.]+)\s+([\d,\.]+)", text)
    if summary_m:
        try:
            taxable_amount_str = summary_m.group(1)
            taxable_amount_val = float(taxable_amount_str.replace(",", ""))
            total_cgst_val = float(summary_m.group(2).replace(",", ""))
            total_sgst_val = float(summary_m.group(3).replace(",", ""))
            total_igst_val = 0
            # If the 4th value matches our grand_total_val (or we don't have one), it's highly likely correct
            potential_gt = float(summary_m.group(4).replace(",", ""))
            if not grand_total_val or abs(grand_total_val - potential_gt) < 10:
                grand_total_val = potential_gt
                # If these sums match the total, we commit to them
                if abs(taxable_amount_val + total_cgst_val + total_sgst_val - grand_total_val) < 5:
                    # Successfully extracted summary row
                    return {
                        "grand_total": "{:,.2f}".format(grand_total_val),
                        "taxable_amount": "{:,.2f}".format(taxable_amount_val),
                        "total_cgst": "{:,.2f}".format(total_cgst_val),
                        "total_sgst": "{:,.2f}".format(total_sgst_val),
                        "total_igst": "",
                        "amount_in_words": words_total
                    }
        except: pass

    # FINAL AUDIT: Check if Taxable + Taxes matches Grand Total
    # If they are very close, use the sum as the truth
    try:
        if taxable_amount_val and (cgst_m or sgst_m or igst_m):
            tax_sum = 0
            for m in [cgst_m, sgst_m, igst_m]:
                if m: tax_sum += float(m.group(1).replace(",", ""))
            calc_total = taxable_amount_val + tax_sum
            if grand_total_val and abs(grand_total_val - calc_total) < 5:
                # They match! This confirms our taxable and tax values are correct.
                pass
            elif not grand_total_val and calc_total > 1000:
                grand_total_val = calc_total
    except: pass

    grand_total_str = "{:,.2f}".format(grand_total_val) if grand_total_val else ""
    
    return {
        "grand_total": clean(grand_total_str),
        "taxable_amount": clean(taxable_amount_str),
        "total_cgst": clean(cgst_m.group(1)) if cgst_m else "",
        "total_sgst": clean(sgst_m.group(1)) if sgst_m else "",
        "total_igst": clean(igst_m.group(1)) if igst_m else "",
        "amount_in_words": words_total
    }


def parse_hitachi_invoice(ocr_lines) -> dict:
    lines = to_lines(ocr_lines)
    if not lines:
        return {"error": "No usable lines found"}
    
    text = "\n".join(lines)
    parties = parse_parties(lines, text)
    
    return {
        "invoice_header": parse_header(text),
        "supplier": parties["supplier"],
        "buyer": parties["buyer"],
        "items": parse_items(lines),
        "totals": parse_totals(text),
        "financials": parse_financials(text),
        "payment_details": parse_payments(lines, text)
    }

if __name__ == "__main__":
    pass
