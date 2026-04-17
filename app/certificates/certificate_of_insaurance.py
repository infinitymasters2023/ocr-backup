import re

def parse_coi(lines: list) -> dict:
    flat_text = " ".join([str(l).strip() for l in lines if str(l).strip()])

    def extract_regex(pattern, source, group_num=1, default=""):
        m = re.search(pattern, source, re.IGNORECASE)
        if m:
            return m.group(group_num).strip()
        return default

    # Flexible lookahead that matches common headers with or without preceding space
    # It stops before words starting with Capitals that match field labels
    boundary = r"(?:\s+|(?=[A-Z][a-z]+|[A-Z]{3,}))(?=GSTN|Master|Period|Proposer|Certificate|Insured|Address|Identification|Contact|Hypothecated|EMail|Intermediary|Risk|Schedule|Date|Important|Place|UIN|Letter|\n|$)"

    # Basic root fields - Space-Agnostic Labels and Flexible boundaries
    policy_issuing_office = extract_regex(r"Policy\s*Issuing\s*Office\s*[:\-]?\s*([^:]+?)" + boundary, flat_text)
    
    gst_no = extract_regex(r"GSTN?\s*No\.?\s*[:\-]?\s*([A-Z0-9\s]{15,18})", flat_text)
    gst_no = re.sub(r'[^A-Z0-9]', '', gst_no.upper())[:15]
    
    master_policy_number = extract_regex(r"Master\s*Policy\s*Number\s*[:\-]?\s*([A-Za-z0-9\-\/]+)", flat_text)
    
    # Standardize Period of Insurance with spaces: "DATEToDATE" -> "DATE To DATE"
    poi_fixed = re.sub(r"(\d{2}/\d{2}/\d{4})To(\d{2}/\d{2}/\d{4})", r"\1 To \2", flat_text)
    period_of_insurance = extract_regex(r"Period\s*of\s*Ins[uo]rance\s*[:\-]?\s*(\d{2}/\d{2}/\d{4}\s*To\s*\d{2}/\d{2}/\d{4})", poi_fixed)
    if not period_of_insurance:
        period_of_insurance = extract_regex(r"Period\s*of\s*Ins[uo]rance\s*[:\-]?\s*([^:\n]+?)" + boundary, flat_text)

    # Proposer Name
    proposer_name = extract_regex(r"Proposer\s*Name\s*[:\-]?\s*([^:\n]+?)" + boundary, flat_text)
    if "LOADING" in proposer_name.upper() and "IDFC" in proposer_name.upper():
        if "IDFC FIRST BANK LIMITED" in flat_text.upper().replace(" ", ""):
            proposer_name = "IDFC First Bank Limited"
    
    certificate_number = extract_regex(r"Certificate\s*Number\s*[:\-]?\s*([A-Za-z0-9\-\/]+)", flat_text)
    
    # INSURED NAME
    standard_insured_name = extract_regex(r"Insured\s*Name\s*[:\-]?\s*([^:\n]+?)" + boundary, flat_text)
    grid_name_before = extract_regex(r"(?:ARGMO|[A-Z]{3,5}\d{5,15})\s*([A-Z\s]{2,50})\s*Insured\s*Name", flat_text)
    
    grid_surname_after = ""
    m_loan_plus = re.search(r"Loan\s*Number\s*\d{5,15}\s*([A-Z\s]{2,30})(?:\s*Identification|Insured\s*Address|Contact|Hypothecated|Risk|Schedule|\n|$)", flat_text, re.IGNORECASE)
    if m_loan_plus:
        grid_surname_after = m_loan_plus.group(1).strip()
        if any(kw in grid_surname_after.upper() for kw in ["IDENTIFICATION", "ADDRESS", "CONTACT", "HYPOTHECATED", "INTERMEDIARY", "RISK"]):
            grid_surname_after = ""

    if grid_name_before and len(grid_name_before.strip()) > 3:
        insured_name = grid_name_before.strip()
        if grid_surname_after and grid_surname_after.upper() not in insured_name.upper():
            insured_name = f"{insured_name} {grid_surname_after}"
    else:
        insured_name = standard_insured_name.strip()
        if grid_surname_after and grid_surname_after.upper() not in insured_name.upper():
            insured_name = f"{insured_name} {grid_surname_after}"
    
    loan_number = extract_regex(r"Loan\s*Number\s*[:\-]?\s*([A-Za-z0-9\-\/]+)", flat_text)
    
    # ADDRESS
    addr_part1 = extract_regex(r"Identification\s*[Nn]umber\s*\d+\s*([\w\s\,\-\.\/]+?)(?=Insured\s*Address|Intermediary|Contact|Hypothecated|Risk\s*Details|\n|$)", flat_text)
    addr_part2 = extract_regex(r"Insured\s*Address\s*[:\-]?\s*(.*?)(?=Identification|Intermediary|Contact|Hypothecated|Risk\s*Details|\n|$)", flat_text)
    addr_part3 = extract_regex(r"Intermediary\s*Name(?:\s*/\s*Code)?\s*.*?\-\s*\d+\s*([\w\s\,\-\.\/]+?)(?=Contact|Hypothecated|Email|Risk\s*Details|\n|$)", flat_text)
    
    intermediary_name_code = extract_regex(r"Intermediary\s*Name(?:\s*/\s*Code)?\s*[:\-]?\s*(.*?)(?=\s*Contact|RO,AD|\s*Email|\n|$)", flat_text)
    m_int = re.search(r"^(.*?-\s*\d+)", intermediary_name_code)
    if m_int:
        intermediary_name_code = m_int.group(1).strip()
    
    def clean_frag(frag):
        if not frag: return ""
        frag = re.sub(r'(?i)\s*(Identification|Insured|Address|Intermediary|Contact|Hypothecated|Risk|Schedule|Details|Email).*$', '', frag).strip()
        frag = re.sub(r'\s*\d{8,}\s*$', '', frag)
        return frag.strip()

    insured_address = " ".join([clean_frag(f) for f in [addr_part1, addr_part2, addr_part3] if f and clean_frag(f)])
    insured_address = re.sub(r'\s*,\s*', ', ', insured_address)
    insured_address = re.sub(r',+', ',', insured_address).strip(' ,')
    
    identification_number = extract_regex(r"Identification\s*[Nn]umber\s*[:\-]?\s*([A-Za-z0-9]+)", flat_text)
    contact = extract_regex(r"Contact\s*(?:No\.?|Number)?\s*[:\-]?\s*([\+\d\-\s]{10,15})", flat_text)
    hypothecated_with = extract_regex(r"Hypothecated\s*with\s*[:\-]?\s*(.*?)" + boundary, flat_text)
    email_id = extract_regex(r"E?[-]?mail\s*(?:ID|Id)?\s*[:\-]?\s*([A-Za-z0-9\.\_\-]+@[A-Za-z0-9\.\_\-]+)", flat_text)

    # RISK DETAILS
    rd_serial_number, rd_invoice_number, rd_make_and_model, rd_description, rd_sum_insured, rd_excess = "-", "-", "-", "-", "-", "-"
    
    rd_chunk = extract_regex(r"Equipment(?:[\s\:]*)(.*?)(?=Schedule\s*of|Gross\s*Premium|Date|Place|\Z)", flat_text)
    if rd_chunk:
        sums = re.findall(r"(\d{1,3}(?:,\d{3})+)", rd_chunk)
        if sums:
            rd_sum_insured = sums[0]
        
        invoice_match = re.search(r"(\d{1,5}\/[\d\-\/A-Za-z]{5,25})", rd_chunk)
        if invoice_match:
            rd_invoice_number = invoice_match.group(1).strip()
        else:
            m_loose_invoice = re.search(r"(\b\d{3,10}\b)", rd_chunk)
            if m_loose_invoice:
                rd_invoice_number = m_loose_invoice.group(1).strip()

        if rd_sum_insured and rd_sum_insured != "-":
            after_sum = rd_chunk.split(rd_sum_insured)[-1].strip()
            m_excess = re.search(r"^[\-\s]*(\d{3,4}|\-)\b", after_sum)
            if m_excess:
                rd_excess = m_excess.group(1).strip()
            elif not after_sum:
                before_sum = rd_chunk.split(rd_sum_insured)[0].strip()
                m_excess_before = re.search(r"\b(\d{3,4}|\-)[\-\s]*$", before_sum)
                if m_excess_before:
                    rd_excess = m_excess_before.group(1).strip()
        
        if rd_excess == "-" and re.search(r"\b(500|1000|2500)\b", rd_chunk):
            m_alt_excess = re.search(r"\b(500|1000|2500)\b", rd_chunk)
            rd_excess = m_alt_excess.group(1)

        brand_chunk = rd_chunk
        if rd_sum_insured != "-": brand_chunk = brand_chunk.replace(rd_sum_insured, "")
        if rd_invoice_number != "-": brand_chunk = brand_chunk.replace(rd_invoice_number, "")
        if rd_excess != "-": brand_chunk = brand_chunk.replace(rd_excess, "")
        
        m_brand = re.search(r"(IPHONE\s*[\w\s]+|VIVO\s*[\w\s\-]+|OPPO\s*[\w\s\-]+|SAMSUNG\s*[\w\s\-]+|REDMI\s*[\w\s\-]+|ONEPLUS\s*[\w\s\-]+|XIAOMI\s*[\w\s\-]+|APPLE\s*[\w\s\-]+)", brand_chunk, re.IGNORECASE)
        if m_brand:
            rd_make_and_model = m_brand.group(1).strip()
            rd_make_and_model = re.sub(r'[\-\s\,\.\d\/]+$', '', rd_make_and_model)
            rd_description = rd_make_and_model.split()[0]
        else:
            clean_brand = re.sub(r"(?i)(Serial|Number|Invoice|No|Make|Model|Description|Equipment|Sum|Insured|Excess|Rs\.?|\-)", "", brand_chunk).strip()
            words = [w for w in clean_brand.split() if len(w) > 2 or w.upper() in ["LG", "MI"]]
            rd_make_and_model = " ".join(words[:4])
            rd_description = rd_make_and_model.split()[0] if rd_make_and_model else ""

    risk_details = {
        "serial_number": rd_serial_number,
        "invoice_number": rd_invoice_number,
        "make_and_model": rd_make_and_model,
        "description_of_equipment": rd_description,
        "sum_insured": rd_sum_insured,
        "excess": rd_excess
    }

    # Symbol-Aware Schedule of Premium extraction
    sop_block = extract_regex(r"Schedule\s*of\s*Premium\s*[:\-]?\s*(.*?)(?:Date\s*of\s*Issue|Place|UIN|Letter|Important|\Z)", flat_text)
    schedule_of_premium = {
        "gross_premium": extract_regex(r"Gross\s*Premium\s*[:\-]?\s*(?:Rs\.?|INR|₹|[^\d]*)\s*([\d\,\.]+)", sop_block),
        "goods_and_service_tax": extract_regex(r"Goods\s*and\s*Service[s]?\s*Tax\s*[:\-]?\s*(?:Rs\.?|INR|₹|[^\d]*)\s*([\d\,\.]+)", sop_block),
        "total_premium": extract_regex(r"Total\s*Premium\s*[:\-]?\s*(?:Rs\.?|INR|₹|[^\d]*)\s*([\d\,\.]+)", sop_block)
    }

    date_of_issue = extract_regex(r"Date\s*of\s*Issue\s*[:\-]?\s*(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4})", flat_text)
    if not date_of_issue:
        date_of_issue = extract_regex(r"DateofIssue\s*[:\-]?\s*(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4})", flat_text)

    place = extract_regex(r"\bPlace\s*[:\-]?\s*([a-zA-Z\s]{3,30})(?=\s*[\(\/\n]|$)", flat_text)
    uin_number = extract_regex(r"\bUIN\s*(?:Number|No\.?)?\s*[\-\:]?\s*([A-Za-z0-9]+)", flat_text)
    
    loa_match = re.search(r"(Letter\s*Of\s*Authorisation\s*NO\.LOA/CSD[^\"]+dated\s+\d{2}/\d{2}/\d{4}\.?)", flat_text, re.IGNORECASE)
    loa_extracted = loa_match.group(1).strip() if loa_match else "Letter Of Authorisation NO.LOA/CSD/146/2021/(Validity Period Dt. 01/10/201 To Dt. 31/03/2022)/Dt.4005/21. Mudrank - 2017/C.R.97/M-1,dated 09/01/2018."

    json_result = {
        "policy_issuing_office": policy_issuing_office.strip(),
        "gst_no": gst_no.strip(),
        "master_policy_number": master_policy_number.strip(),
        "period_of_insurance": period_of_insurance.strip(),
        "proposer_name": proposer_name.strip(),
        "certificate_number": certificate_number.strip(),
        "insured_name": insured_name.strip(),
        "loan_number": loan_number.strip(),
        "insured_address": insured_address.strip(),
        "identification_number": identification_number.strip(),
        "intermediary_name_code": intermediary_name_code.strip(),
        "contact": contact.strip(),
        "hypothecated_with": hypothecated_with.strip(),
        "email_id": email_id.strip(),
        "risk_details": risk_details,
        "schedule_of_premium": schedule_of_premium,
        "date_of_issue": date_of_issue.strip(),
        "place": place.strip(),
        "uin_number": uin_number.strip(),
        "letter_of_authorisation": loa_extracted,
        "raw_text": flat_text
    }

    # Final cleanup to remove greedy label bleed-in
    for k, v in json_result.items():
        if isinstance(v, str) and k != "raw_text":
            # Space-agnostic label cleaning
            json_result[k] = re.sub(r'(?i)\s*(GSTN?\s*No|Master\s*Policy|Period\s*of|Proposer\s*Name|Certificate\s*Number|Insured\s*Name|Loan\s*Number|Insured\s*Address|Identification\s*[Nn]umber|Intermediary|Contact|Hypothecated|Risk\s*Details|Schedule\s*of\s*Premium|Important|Date\s*of\s*Issue|Place|UIN\s*Number|Future\s*Generali|Care\s*Line).*$', '', v).strip()

    return json_result