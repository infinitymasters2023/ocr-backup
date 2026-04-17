import re
import requests
from typing import Dict, Optional
from app.pdf_utils import extract_pdf_text_lines
from app.name_extractor import extract_customer_name


# ─────────────────────────────────────────────────────────────────────────────
# Razorpay IFSC API
# Free, no API key needed. Returns full branch details for any Indian bank.
# Docs: https://razorpay.com/docs/payments/payments/ifsc/
# ─────────────────────────────────────────────────────────────────────────────

RAZORPAY_IFSC_URL = "https://ifsc.razorpay.com/"


def fetch_branch_details(ifsc: str) -> Optional[Dict]:
    """
    Fetch full branch details from Razorpay IFSC API.
    Returns None if IFSC is invalid or API is unreachable.
    """
    if not ifsc or len(ifsc) != 11:
        return None

    try:
        response = requests.get(
            f"{RAZORPAY_IFSC_URL}{ifsc.upper()}",
            timeout=5,
            headers={"User-Agent": "Mozilla/5.0"},
        )

        if response.status_code == 404:
            return None

        if response.status_code != 200:
            print(f"WARNING: Razorpay IFSC API returned {response.status_code} for {ifsc}")
            return None

        data = response.json()

        return {
            "bank_name":   data.get("BANK"),
            "branch_name": data.get("BRANCH"),
            "address":     data.get("ADDRESS"),
            "city":        data.get("CITY"),
            "district":    data.get("DISTRICT"),
            "state":       data.get("STATE"),
            "contact":     data.get("CONTACT"),
            "rtgs":        data.get("RTGS", False),
            "neft":        data.get("NEFT", False),
            "imps":        data.get("IMPS", False),
            "upi":         data.get("UPI", False),
        }

    except requests.exceptions.Timeout:
        print(f"WARNING: Razorpay IFSC API timed out for {ifsc}")
        return None
    except Exception as e:
        print(f"WARNING: Razorpay IFSC API error for {ifsc}: {e}")
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

# Keywords that signal we are reading the BRANCH block, NOT the customer block
_BRANCH_NOISE = [
    "OMBUDSMAN", "BANKING OMBUDSMAN", "RESERVE BANK", "CRPC",
    "CENTRALIZED RECEIPT", "PROCESSING CENTRE", "TOLL FREE",
    "COMPLAINT", "PORTAL", "SWIFT", "FOREIGN EXCHANGE",
]

# Anchors that mark the start of the CUSTOMER address block
_CUSTOMER_ADDR_ANCHORS = [
    r'ADDRESS\s*[:\-]?\s*$',
    r'ADEROS',           # common OCR variant of "Address"
    r'ADDRESS\s*OF\s*(CUSTOMER|ACCOUNT\s*HOLDER)',
    r'PERMANENT\s*ADDRESS',
    r'RESIDENTIAL\s*ADDRESS',
]

# Keywords that mark the END of the customer address block
_CUSTOMER_ADDR_STOP = [
    "CUSTOMER ID", "CUSTOMER 1D", "DOB", "DOR", "AC OPENED",
    "ACCOUNT OPENED", "MODE OF OPERATION", "MOBILE", "EMAIL",
    "PAN", "KYC", "NOMINEE", "PIN/ZIP", "PRODUCT",
]

# Bank/institutional email domains to reject when looking for customer email
_BANK_EMAIL_RE = re.compile(
    r'@(ocanara|canara|sbi|pnb|hdfcbank|icicibank|axisbank|'
    r'unionbankofindia|canarabank|indianbank|iob|bankofindia)',
    re.I
)


def _is_branch_noise(text: str) -> bool:
    return any(kw in text.upper() for kw in _BRANCH_NOISE)


def _clean_name(name: str) -> str:
    """Strip label prefixes AND salutations from a name string.

    Handles pollution like:
        "Name: Mr. Gaddam"        -> "Gaddam"
        "Account Holder: Ramesh"  -> "Ramesh"
        "Mr. Binod Kumar"         -> "Binod Kumar"
    """
    # Strip known label prefixes (NAME:, ACCOUNT HOLDER:, A/C HOLDER NAME:, etc.)
    name = re.sub(
        r'^(?:ACCOUNT\s*HOLDER(?:\s*NAME)?|A/C\s*HOLDER(?:\s*NAME)?|'
        r'HOLDER(?:\s*NAME)?|NAME)\s*[:\-]\s*',
        '', name.strip(), flags=re.I
    )
    # Strip salutations
    name = re.sub(r'\b(MR|MRS|MS|DR|SHRI|SMT|MD)\.?\s*', '', name, flags=re.I)
    return name.strip()


def _is_valid_name(name: str) -> bool:
    """Return True if the string looks like a real full name (not a label or fragment).

    Rules:
    - Must be at least 3 chars
    - Must not still contain a colon/dash (un-cleaned label)
    - Must not be a relationship marker like S/D/H/O, W/O, S/O
    - Must not be pure digits
    - Must not start with known field-label words
    - Must be at least 2 words OR a single word > 12 chars
      (single short words like "Gaddam", "Shivaraju", "YEDUKONDALU"
       are surname/given-name fragments, not full names)
    """
    if not name or len(name) < 3:
        return False
    # Reject if still contains a label colon
    if re.search(r'[:\-]', name):
        return False
    # Reject relationship markers: S/D/H/O, W/O, S/O, D/O
    if re.search(r'\b[A-Z]/[A-Z](/[A-Z])*\b', name):
        return False
    # Reject pure digits
    if re.search(r'^\d+$', name):
        return False
    # Reject strings starting with known field-label words
    if re.search(r'^(?:NAME|HOLDER|ACCOUNT|BRANCH|BANK|IFSC|MICR|STATEMENT)\b', name, re.I):
        return False
    # Require at least 2 words; single words only pass if > 12 chars
    # (e.g. "Krishnamurthy", "Venkataramaiah" are complete single-word names)
    words = name.split()
    if len(words) == 1 and len(name) <= 12:
        return False
    return True


# ─────────────────────────────────────────────────────────────────────────────
# Main parser
# ─────────────────────────────────────────────────────────────────────────────

def parse_passbook(ocr_lines=None, file_url=None):

    # =====================================================
    # PDF -> pdfplumber
    # =====================================================
    if file_url and file_url.lower().endswith(".pdf"):
        pdf_lines = extract_pdf_text_lines(file_url)
        if pdf_lines:
            ocr_lines = pdf_lines
        else:
            print("WARNING: pdfplumber found no text, using OCR fallback")

    if not ocr_lines:
        raise ValueError("No OCR lines provided")

    # =====================================================
    # TEXT PREP
    # =====================================================
    texts = [x["text"] for x in ocr_lines if x.get("text")]
    raw = "\n".join(texts).upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    result = {
        # -- Core OCR fields
        "bank_name":            None,
        "branch":               None,
        "account_number":       None,
        "ifsc":                 None,
        "account_holder_name":  None,
        "cif_number":           None,
        "customer_id":          None,
        "email":                None,
        "mobile":               None,
        "micr":                 None,
        "address":              None,

        # -- Extended fields
        "pan_number":           None,
        "kyc_identifier":       None,
        "dob":                  None,
        "occupation":           None,
        "product_name":         None,
        "product_code":         None,
        "account_opened_date":  None,
        "mode_of_operation":    None,
        "passbook_issue_date":  None,
        "nominee_registered":   None,
        "nominee_name":         None,
        "swift_code":           None,
        "pin_code":             None,

        # -- Razorpay IFSC enrichment
        "branch_details": {
            "branch_name": None,
            "address":     None,
            "city":        None,
            "district":    None,
            "state":       None,
            "contact":     None,
            "rtgs":        None,
            "neft":        None,
            "imps":        None,
            "upi":         None,
        },

        "raw_text": texts
    }

    # =====================================================
    # PREPROCESSING: Build label-value map for structured docs
    # =====================================================
    label_value_map = {}
    is_structured = any("CUSTOMER DETAILS" in line for line in lines)

    if is_structured:
        print("Detected structured document format - building label-value map")

        i = 0
        while i < len(lines):
            line = lines[i]

            is_label = (
                line.endswith(':') or
                line in ['CUSTOMER ID', 'ACCOUNT NO', 'ACCOUNT HOLDER NAME',
                         'CONTACT NO', 'EMAIL ID', 'IFS CODE', 'BRANCH CODE',
                         'BRANCH ADDRESS', 'ADDRESS OF CUSTOMER']
            )

            if is_label:
                label = line.rstrip(':').strip()
                value_parts = []
                j = i + 1

                while j < len(lines):
                    next_line = lines[j].strip()

                    if next_line.startswith(':'):
                        value_parts.append(next_line[1:].strip())
                        j += 1
                        continue

                    if (next_line.endswith(':') or
                            next_line in ['CUSTOMER ID', 'ACCOUNT NO', 'ACCOUNT HOLDER NAME',
                                          'CONTACT NO', 'EMAIL ID', 'IFS CODE', 'BRANCH CODE',
                                          'BRANCH ADDRESS', 'ADDRESS OF CUSTOMER']):
                        break

                    if value_parts and j == i + 1:
                        value_parts.append(next_line)
                        j += 1
                        continue

                    if value_parts and not next_line.startswith(':'):
                        if len(next_line) > 5 and not re.search(r'^\d{15,}$', next_line):
                            value_parts.append(next_line)
                            j += 1
                            continue

                    if j == i + 1 and not next_line.startswith(':'):
                        value_parts.append(next_line)
                        j += 1

                    break

                if value_parts:
                    label_value_map[label] = ' '.join(value_parts).strip()

                i = j
            else:
                i += 1

    # =====================================================
    # 1. IFSC
    # =====================================================
    if label_value_map and not result["ifsc"]:
        if 'IFS CODE' in label_value_map:
            m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', label_value_map['IFS CODE'])
            if m:
                result["ifsc"] = m.group(0)

    if not result["ifsc"]:
        # Normalize O->0 and also handle TFSC OCR typo for IFSC
        normalized_raw = re.sub(r'\b([A-Z]{4})O([A-Z0-9]{6})\b', r'\g<1>0\g<2>', raw)
        normalized_raw = re.sub(r'\bTFSC\b', 'IFSC', normalized_raw)

        if "INDIAN OVERSEAS BANK" in raw or "IOB" in raw:
            for i, line in enumerate(lines):
                if re.search(r'IFS\s*CODE', line, re.I):
                    m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', line)
                    if m:
                        result["ifsc"] = m.group(0)
                        break
                    if i + 1 < len(lines):
                        m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', lines[i + 1])
                        if m:
                            result["ifsc"] = m.group(0)
                            break

        if not result["ifsc"]:
            m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', normalized_raw)
            if m:
                result["ifsc"] = m.group(0)

    # =====================================================
    # 2. SWIFT Code
    # =====================================================
    m = re.search(r'SWIFT\s*(?:CODE)?\s*[:\-]?\s*([A-Z]{4}IN[A-Z0-9]{2,5})', raw)
    if m:
        result["swift_code"] = m.group(1)
    else:
        m = re.search(r'(?:FOREIGN\s*EXCHANGE|SWIFT)[^\n]*?([A-Z]{6,11})', raw)
        if m:
            candidate = m.group(1)
            if "IN" in candidate:
                result["swift_code"] = candidate

    # =====================================================
    # 3. Bank Name
    # =====================================================
    banks = [
        ("KOTAK MAHINDRA BANK", ["KOTAK MAHINDRA", "KOTAK"]),
        ("HDFC BANK", ["HDFC BANK", "HDFC"]),
        ("ICICI BANK", ["ICICI BANK", "ICICI"]),
        ("STATE BANK OF INDIA", ["STATE BANK OF INDIA", "STATE BANK", "SBI"]),
        ("AXIS BANK", ["AXIS BANK", "AXIS"]),
        ("INDUSIND BANK", ["INDUSIND BANK", "INDUSIND"]),
        ("INDIAN OVERSEAS BANK", ["INDIAN OVERSEAS BANK", "INDIAN OVERSEAS", "IOB"]),
        ("IDFC FIRST BANK", ["IDFC FIRST", "IDFC"]),
        ("PUNJAB NATIONAL BANK", ["PUNJAB NATIONAL BANK", "PNB"]),
        ("BANK OF BARODA", ["BANK OF BARODA", "BOB"]),
        ("CANARA BANK", ["CANARA BANK", "CANARA"]),
        ("UNION BANK OF INDIA", ["UNION BANK OF INDIA", "UNION BANK"]),
        ("CENTRAL BANK OF INDIA", ["CENTRAL BANK OF INDIA", "CENTRAL BANK"]),
        ("BANK OF INDIA", ["BANK OF INDIA", "BOI"]),
        ("INDIAN BANK", ["INDIAN BANK"]),
        ("IDBI BANK", ["IDBI BANK", "IDBI"]),
        ("YES BANK", ["YES BANK"]),
        ("FEDERAL BANK", ["FEDERAL BANK"]),
        ("UCO BANK", ["UCO BANK", "UCO"]),
        ("KARUR VYSYA BANK", ["KARUR VYSYA"]),
    ]

    for bank_name, patterns in banks:
        for pattern in patterns:
            if pattern in raw:
                result["bank_name"] = bank_name.title()
                break
        if result["bank_name"]:
            break

    # =====================================================
    # 4. Branch — skip ombudsman / institutional noise lines
    # =====================================================
    if label_value_map and not result["branch"]:
        if 'BRANCH ADDRESS' in label_value_map:
            branch = label_value_map['BRANCH ADDRESS']
            if not re.search(r'^\d{10,}$', branch) and not _is_branch_noise(branch):
                result["branch"] = branch.title()

    # IOB-specific
    if not result["branch"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'BRANCH\s*ADDRESS', line, re.I):
                branch_parts = []
                for j in range(1, 4):
                    if i + j < len(lines):
                        next_line = lines[i + j].strip()
                        if any(x in next_line.upper() for x in ["ADDRESS OF CUSTOMER", "S/O", "CUSTOMER DETAILS"]):
                            break
                        if next_line.startswith(':'):
                            next_line = next_line[1:].strip()
                        if re.search(r'^\d{10,}$', next_line) or _is_branch_noise(next_line):
                            continue
                        if len(next_line) > 2 and not re.search(r'^\d+$', next_line):
                            branch_parts.append(next_line)
                if branch_parts:
                    result["branch"] = branch_parts[0].title()
                    break

    # SBI-specific
    if not result["branch"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        m = re.search(r'(ACB|BRANCH:)\s*([A-Z\s]+)', raw)
        if m:
            result["branch"] = m.group(2).strip().title()
        if not result["branch"]:
            m = re.search(r'AT\s*&\s*PO\s*:\s*([A-Z\s]+)', raw)
            if m:
                result["branch"] = m.group(1).strip().title()

    # "NAME AND ADDRESS OF BRANCH:" -> first non-noise line after it
    if not result["branch"]:
        for i, line in enumerate(lines):
            if re.search(r'NAME\s*AND\s*ADDRESS\s*OF\s*BRANCH', line, re.I):
                for j in range(1, 6):
                    if i + j < len(lines):
                        candidate = lines[i + j].strip()
                        if _is_branch_noise(candidate):
                            continue
                        if re.search(r'(IFSC|MICR|TEL|EMAIL|SWIFT|ACCOUNT\s*NO|PRODUCT)', candidate, re.I):
                            break
                        if len(candidate) > 2 and not re.search(r'^\d+$', candidate):
                            result["branch"] = candidate.title()
                            break
                if result["branch"]:
                    break

    # Generic BRANCH: label fallback — strip trailing "Code: XXXX" suffix
    if not result["branch"]:
        m = re.search(r'BRANCH\s*[:\-]\s*([A-Z][A-Z\s]+?)(?:\s+CODE\b|\s*$)', raw)
        if m:
            candidate = m.group(1).strip().title()
            if not _is_branch_noise(candidate):
                result["branch"] = candidate

    # =====================================================
    # 5. CIF / Customer ID  — also handles "Customer 1D" OCR typo
    # =====================================================
    if label_value_map:
        if 'CUSTOMER ID' in label_value_map:
            result["cif_number"] = label_value_map['CUSTOMER ID']
            result["customer_id"] = label_value_map['CUSTOMER ID']

    # IOB
    if not result["cif_number"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'CUSTOMER\s*(?:ID|1D)', line, re.I):
                m = re.search(r'CUSTOMER\s*(?:ID|1D)\s*[:\-]?\s*(\d{6,20})', line, re.I)
                if m:
                    result["cif_number"] = m.group(1)
                    result["customer_id"] = m.group(1)
                    break
                if i + 1 < len(lines):
                    m = re.search(r':\s*(\d{6,20})', lines[i + 1])
                    if not m:
                        m = re.search(r'\d{6,20}', lines[i + 1])
                    if m:
                        result["cif_number"] = m.group(1) if ':' in lines[i + 1] else m.group(0)
                        result["customer_id"] = result["cif_number"]
                        break

    # SBI
    if not result["cif_number"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        for i, line in enumerate(lines):
            if "MOP" in line.upper() and "SINGLE" in line.upper():
                for j in range(1, 4):
                    if i + j < len(lines):
                        m = re.search(r'^\d{10,15}$', lines[i + j].strip())
                        if m and not result["cif_number"]:
                            result["cif_number"] = m.group(0)
                            result["customer_id"] = m.group(0)
                            break

    # General (handles "Customer 1D" OCR typo)
    if not result["cif_number"]:
        m = re.search(r'CUSTOMER\s*(?:ID|1D)\s*[:\-]?\s*(\d{6,20})', raw, re.I)
        if m:
            result["cif_number"] = m.group(1)
            result["customer_id"] = m.group(1)

    if not result["cif_number"]:
        for i, line in enumerate(lines):
            if re.search(r'(CIF|CUSTOMER\s*(?:ID|1D)).*NUMBER', line, re.I):
                m = re.search(r'\d{10,15}', line)
                if m:
                    result["cif_number"] = m.group(0)
                    result["customer_id"] = m.group(0)
                    break
                if i + 1 < len(lines):
                    m = re.search(r'\d{10,15}', lines[i + 1])
                    if m:
                        result["cif_number"] = m.group(0)
                        result["customer_id"] = m.group(0)
                        break

    if not result["cif_number"]:
        for i, line in enumerate(lines):
            if line.strip() in ["CIF NUMBER", "CIF NUMBER:", "CUSTOMER ID", "CUSTOMER ID:"]:
                if i + 1 < len(lines):
                    m = re.search(r'\d{10,15}', lines[i + 1])
                    if m:
                        result["cif_number"] = m.group(0)
                        result["customer_id"] = m.group(0)
                        break

    # =====================================================
    # 6. Account Number
    # =====================================================
    if label_value_map and not result["account_number"]:
        if 'ACCOUNT NO' in label_value_map:
            m = re.search(r'\d{10,18}', label_value_map['ACCOUNT NO'])
            if m:
                result["account_number"] = m.group(0)

    if not result["account_number"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'ACCOUNT\s*NO', line, re.I):
                m = re.search(r'ACCOUNT\s*NO\s*[:\-]\s*(\d{10,18})', line, re.I)
                if m:
                    result["account_number"] = m.group(1)
                    break
                if i + 1 < len(lines):
                    m = re.search(r':\s*(\d{10,18})', lines[i + 1])
                    if not m:
                        m = re.search(r'\d{10,18}', lines[i + 1])
                    if m:
                        result["account_number"] = m.group(1) if ':' in lines[i + 1] else m.group(0)
                        break

    if not result["account_number"]:
        for i, line in enumerate(lines):
            if re.search(r'ACCOUNT\s*NO\.?[:\-]?\s*$', line, re.I):
                # Label-only line: scan ahead, skipping interleaved label lines
                # e.g. SBI layout has "A/c Opening Dt: 08/11" between label and value
                for j in range(1, 6):
                    if i + j >= len(lines):
                        break
                    candidate = lines[i + j].strip()
                    # Skip lines that look like other labels (contain letter+colon)
                    if re.search(r'[A-Za-z].*:', candidate):
                        continue
                    m = re.search(r'\b(\d{10,18})\b', candidate)
                    if m:
                        # Reject if context contains NOM (Nom Reg No)
                        ctx = " ".join(lines[max(0, i+j-1):i+j+2])
                        if not re.search(r'\bNOM\b', ctx, re.I):
                            result["account_number"] = m.group(1)
                            break
                if result["account_number"]:
                    break
            elif re.search(r'ACCOUNT\s*NO\.?[:\-]?', line, re.I):
                # Inline: "Account No.: 42423676588"
                parts = re.split(r'[:\-]', line)
                if len(parts) > 1:
                    m = re.search(r'\d{10,18}', parts[-1])
                    if m:
                        result["account_number"] = m.group(0)
                        break
                m = re.search(r'\d{10,18}', line)
                if m:
                    result["account_number"] = m.group(0)
                    break

    if not result["account_number"]:
        acc_patterns = [
            r'ACCOUNT\s*(NO|NUMBER)\s*[:\-]?\s*(\d{9,18})',
            r'A\/C\s*NO\s*[:\-]?\s*(\d{9,18})',
            r'ACCOUNT\s*#\s*(\d{9,18})',
            r'ACC(?:OUNT)?\s*NO\.?\s*[:\-]?\s*(\d{9,18})',
        ]
        for pat in acc_patterns:
            m = re.search(pat, raw)
            if m:
                result["account_number"] = m.group(m.lastindex)
                break

    if not result["account_number"]:
        for i, line in enumerate(lines):
            if "ACCOUNT" in line and i + 1 < len(lines):
                m = re.search(r'\d{9,18}', lines[i + 1])
                if m:
                    result["account_number"] = m.group(0)
                    break

    if not result["account_number"]:
        for i, line in enumerate(lines):
            if re.search(r'(A\/C|ACCOUNT).*NO', line, re.I):
                for j in range(1, 3):
                    if i + j < len(lines):
                        candidate = lines[i + j].replace(":", "").strip()
                        m = re.search(r'\d{9,18}', candidate)
                        if m:
                            result["account_number"] = m.group(0)
                            break
                if result["account_number"]:
                    break

    # =====================================================
    # 7. Account Holder Name — SMART EXTRACTOR
    # =====================================================

    # PRIORITY 1: Structured label-value map
    if label_value_map and not result["account_holder_name"]:
        if 'ACCOUNT HOLDER NAME' in label_value_map:
            name = _clean_name(label_value_map['ACCOUNT HOLDER NAME'])
            if not re.search(r'^\d+$', name) and len(name) > 2:
                result["account_holder_name"] = name.title()

    # PRIORITY 2: spaCy NER + anchor regex + heuristic (same as cheque parser)
    # Validate the result through _clean_name + _is_valid_name before storing,
    # so garbage like "Name: Mr. Gaddam" doesn't block later bank-specific priorities.
    if not result["account_holder_name"]:
        _ner_name = extract_customer_name(texts, raw)
        if _ner_name:
            _ner_cleaned = _clean_name(_ner_name)
            if _is_valid_name(_ner_cleaned):
                result["account_holder_name"] = _ner_cleaned.title()
            # else: leave as None so Priority 3/4/5 can still fire

    # PRIORITY 3: IOB label extraction
    if not result["account_holder_name"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'ACCOUNT\s*HOLDER\s*NAME', line, re.I):
                m = re.search(r'ACCOUNT\s*HOLDER\s*NAME\s*:\s*(.+)', line, re.I)
                if m:
                    name = _clean_name(m.group(1).strip())
                    if len(name) > 2 and not re.search(r'^\d+$', name):
                        result["account_holder_name"] = name.title()
                        break
                if i + 1 < len(lines):
                    next_line = lines[i + 1].strip()
                    name = _clean_name(next_line.split(':')[-1].strip() if ':' in next_line else next_line)
                    if len(name) > 2 and not re.search(r'^\d+$', name):
                        result["account_holder_name"] = name.title()
                        break

    # PRIORITY 4: SBI label extraction — handles multi-line name split by OCR
    # e.g. "Name: Mr. Gaddam" on one line, "Shivaraju" skipped over "IFSC:" line
    if not result["account_holder_name"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        for i, line in enumerate(lines):
            if re.search(r'^NAME\s*[:\-]', line, re.I):
                m = re.search(r'NAME\s*[:\-]\s*(.+)', line, re.I)
                if m:
                    name_part = _clean_name(m.group(1).strip())
                    if len(name_part) > 1:
                        # Scan ahead up to 4 lines for a surname continuation
                        # Skip lines that contain a colon (they are other labels)
                        for j in range(1, 5):
                            if i + j >= len(lines):
                                break
                            nxt = lines[i + j].strip()
                            if ':' in nxt:
                                continue  # skip label lines like "IFSC: ..."
                            if re.fullmatch(r'[A-Z][A-Z\s\.]+', nxt) and len(nxt) > 2:
                                name_part = (name_part + " " + nxt).strip()
                                break
                        if len(name_part) > 3 and not re.search(r'\d', name_part):
                            result["account_holder_name"] = name_part.title()
                            break
            if re.search(r'S/D/H/O', line, re.I) and i > 0:
                prev = _clean_name(lines[i - 1].strip())
                if len(prev) > 3 and not re.search(r'\d', prev):
                    if not any(x in prev.upper() for x in ["BANK", "STATEMENT", "ADDRESS", "BRANCH", "MICR", "IFSC"]):
                        result["account_holder_name"] = prev.title()
                        break

    # PRIORITY 5: NAME(S) label -> next line (Canara Bank style)
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):
            if re.fullmatch(r'NAME\(?S?\)?', line.strip(), re.I):
                if i + 1 < len(lines):
                    candidate = lines[i + 1].strip()
                    name = _clean_name(candidate)
                    if len(name) > 2 and not re.search(r'\d', name):
                        result["account_holder_name"] = name.title()
                        break

    # PRIORITY 6: General top-of-doc all-caps name line
    if not result["account_holder_name"]:
        for line in lines[:12]:
            if re.fullmatch(r'[A-Z][A-Z\s\.]{5,}', line):
                if not any(x in line for x in [
                    "BANK", "STATEMENT", "ADDRESS",
                    "BRANCH", "IFSC", "MICR", "TIPS", "SECURE"
                ]):
                    result["account_holder_name"] = line.title()
                    break

    # PRIORITY 7: Label-based name fix (last resort)
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):
            if re.search(r'(ACCOUNT\s*HOLDER|NAME)\s*[:\-]?', line, re.I):
                parts = re.split(r':', line)
                if len(parts) > 1 and parts[1].strip():
                    _p7 = _clean_name(parts[1].strip())
                    if _is_valid_name(_p7):
                        result["account_holder_name"] = _p7.title()
                        break
                if i + 1 < len(lines):
                    name = _clean_name(lines[i + 1].strip())
                    if _is_valid_name(name):
                        result["account_holder_name"] = name.title()
                        break

    # =====================================================
    # NAME SANITIZER — runs after all priorities
    # Cleans any label prefix / salutation that slipped through
    # e.g. extract_customer_name returning "Name: Mr. Gaddam"
    # =====================================================
    if result["account_holder_name"]:
        cleaned = _clean_name(result["account_holder_name"])
        if _is_valid_name(cleaned):
            result["account_holder_name"] = cleaned.title()
        else:
            # The value is garbage even after cleaning — wipe it
            result["account_holder_name"] = None

    # =====================================================
    # 8. Email — prefer customer email, reject bank domain emails
    # =====================================================
    if label_value_map and not result["email"]:
        if 'EMAIL ID' in label_value_map:
            val = label_value_map['EMAIL ID'].lower().strip()
            if val and not _BANK_EMAIL_RE.search(val):
                m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', val)
                if m:
                    result["email"] = m.group(0)

    if not result["email"]:
        # Look for EMAIL label line -> value on same or next line
        for i, line in enumerate(lines):
            if re.search(r'^EMAIL[\s\.\-:]*(?:ID)?[\s:]*$', line, re.I):
                if i + 1 < len(lines):
                    candidate = lines[i + 1].strip().lower()
                    if '@' in candidate and not _BANK_EMAIL_RE.search(candidate):
                        m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', candidate)
                        if m:
                            result["email"] = m.group(0)
                            break
            else:
                m_line = re.search(r'EMAIL[\s\.\-:]*(?:ID)?[\s:]+(.+)', line, re.I)
                if m_line:
                    candidate = m_line.group(1).strip().lower()
                    if '@' in candidate and not _BANK_EMAIL_RE.search(candidate):
                        m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', candidate)
                        if m:
                            result["email"] = m.group(0)
                            break

    # Last resort: any non-bank email in doc
    if not result["email"]:
        all_emails = re.findall(r'[\w\.-]+@[\w\.-]+\.\w+', raw.lower())
        for e in all_emails:
            if not _BANK_EMAIL_RE.search(e) and not e.startswith(('http', 'www')):
                result["email"] = e
                break

    # =====================================================
    # 9. Mobile — strip country code prefix 91 if present
    # =====================================================
    if label_value_map and not result["mobile"]:
        if 'CONTACT NO' in label_value_map:
            m = re.search(r'[6-9]\d{9}', label_value_map['CONTACT NO'])
            if m:
                result["mobile"] = m.group(0)

    if not result["mobile"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'CONTACT\s*NO', line, re.I):
                m = re.search(r'[6-9]\d{9}', line)
                if m:
                    result["mobile"] = m.group(0)
                    break
                if i + 1 < len(lines):
                    m = re.search(r'[6-9]\d{9}', lines[i + 1])
                    if m:
                        result["mobile"] = m.group(0)
                        break

    # General: MOBILE label (handles "Mobile:916200808857" -> strips 91 prefix)
    if not result["mobile"]:
        for i, line in enumerate(lines):
            if re.search(r'\bMOBILE\b', line, re.I):
                m = re.search(r'(?:91)?([6-9]\d{9})', line)
                if m:
                    result["mobile"] = m.group(1)
                    break
                if i + 1 < len(lines):
                    m = re.search(r'(?:91)?([6-9]\d{9})', lines[i + 1])
                    if m:
                        result["mobile"] = m.group(1)
                        break

    # Final fallback
    if not result["mobile"]:
        m = re.search(r'(?:91)?([6-9]\d{9})\b', raw)
        if m:
            result["mobile"] = m.group(1)

    # =====================================================
    # 10. MICR
    # =====================================================
    m = re.search(r'MICR\s*(?:CODE)?\s*[:\-]?\s*(\d{9})', raw)
    if m:
        result["micr"] = m.group(1)

    # =====================================================
    # 11. Address — only capture customer address, skip branch/ombudsman block
    # =====================================================
    if label_value_map and not result["address"]:
        if 'ADDRESS OF CUSTOMER' in label_value_map:
            address = label_value_map['ADDRESS OF CUSTOMER']
            if not re.search(r'^\d{10,}$', address) and not _is_branch_noise(address):
                result["address"] = address.title()

    # IOB
    if not result["address"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'ADDRESS\s*OF\s*CUSTOMER', line, re.I):
                addr_parts = []
                for j in range(1, 5):
                    if i + j < len(lines):
                        next_line = lines[i + j].strip()
                        if any(x in next_line.upper() for x in ["PHONE", "EMAIL", "MICR", "IFSC", "BRANCH CODE", "CUSTOMER"]):
                            break
                        if next_line.startswith(':'):
                            next_line = next_line[1:].strip()
                        if re.search(r'^\d{10,}$', next_line):
                            continue
                        if len(next_line) > 2:
                            addr_parts.append(next_line)
                if addr_parts:
                    result["address"] = " ".join(addr_parts).title()
                    break

    # SBI
    if not result["address"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        for i, line in enumerate(lines):
            if re.search(r'S/O:', line, re.I):
                parts = re.split(r'S/O:', line, flags=re.I)
                if len(parts) > 1:
                    addr_parts = [parts[1].strip()]
                    for j in range(1, 4):
                        if i + j < len(lines):
                            next_line = lines[i + j].strip()
                            if any(x in next_line.upper() for x in ["PHONE", "EMAIL", "MICR", "IFSC", "DATE"]):
                                break
                            if re.search(r'(WARD|DIST|BLOCK|VILLAGE|TOWN)', next_line, re.I):
                                addr_parts.append(next_line)
                    if addr_parts:
                        result["address"] = " ".join(addr_parts).title()
                        break

    # General: "Aderos" / "Address" anchor -> capture lines until stop keyword
    if not result["address"]:
        for i, line in enumerate(lines):
            if any(re.search(pat, line, re.I) for pat in _CUSTOMER_ADDR_ANCHORS):
                addr_parts = []
                for j in range(1, 6):
                    if i + j >= len(lines):
                        break
                    next_line = lines[i + j].strip()
                    # Strip leading colon artifact from OCR split (": S/O Gaddam...")
                    next_line = re.sub(r'^[:\s]+', '', next_line).strip()
                    if any(kw in next_line.upper() for kw in _CUSTOMER_ADDR_STOP):
                        break
                    if _is_branch_noise(next_line):
                        break
                    if len(next_line) > 2:
                        addr_parts.append(next_line)
                if addr_parts:
                    result["address"] = " ".join(addr_parts).title()
                    break

    # =====================================================
    # 12. PAN Number
    # Handles: PAN No: ABCDE1234F  |  Customer's PAN: (next line)  |  PANNO:ABCDE1234F
    # =====================================================
    _PAN_RE = r'[A-Z]{5}\d{4}[A-Z]'
    # Priority 1: explicit PAN label with value inline
    m = re.search(r'\b(?:CUSTOMER\'?S?\s*)?PAN\s*(?:NO|NUMBER|NO\.?)?\s*[:\-]\s*(' + _PAN_RE + r')\b', raw)
    if m:
        result["pan_number"] = m.group(1)
    # Priority 2: PAN label on own line, value on next line
    if not result["pan_number"]:
        for i, line in enumerate(lines):
            if re.search(r'(?:CUSTOMER\'?S?\s*)?PAN\s*(?:NO|NUMBER)?\.?\s*[:\-]?\s*$', line, re.I):
                if i + 1 < len(lines):
                    m = re.search(_PAN_RE, lines[i + 1])
                    if m:
                        result["pan_number"] = m.group(0)
                        break
    # Priority 3: standalone PAN pattern anywhere
    if not result["pan_number"]:
        m = re.search(r'\b(' + _PAN_RE + r')\b', raw)
        if m:
            result["pan_number"] = m.group(1)

    # =====================================================
    # 13. KYC Identifier
    # =====================================================
    m = re.search(r'KYC\s*(?:IDENTIFIER|IDENTIFER|ID|NO\.?)?\s*[:\-]?\s*(\d{10,20})', raw, re.I)
    if m:
        result["kyc_identifier"] = m.group(1)

    # =====================================================
    # 14. Date of Birth
    # Handles: DOB/DOR:02-APR-1993  DOB:02-APR-1993  DOB:02-04-1993
    #          DATE OF BIRTH:02-APR-1993  DOB:1993-04-02 (ISO)
    # =====================================================
    _DOB_PATTERNS = [
        # named month  e.g. 02-APR-1993 or 02/APR/1993
        r'(?:DOB|DATE\s*OF\s*BIRTH)\s*(?:/\s*DOR)?\s*[:\-]?\s*(\d{2}[\-/][A-Z]{3}[\-/]\d{4})',
        # numeric DD-MM-YYYY or DD/MM/YYYY
        r'(?:DOB|DATE\s*OF\s*BIRTH)\s*(?:/\s*DOR)?\s*[:\-]?\s*(\d{2}[\-/]\d{2}[\-/]\d{4})',
        # ISO YYYY-MM-DD
        r'(?:DOB|DATE\s*OF\s*BIRTH)\s*(?:/\s*DOR)?\s*[:\-]?\s*(\d{4}[\-/]\d{2}[\-/]\d{2})',
    ]
    for _pat in _DOB_PATTERNS:
        m = re.search(_pat, raw, re.I)
        if m:
            result["dob"] = m.group(1).replace("/", "-")
            break

    # =====================================================
    # 15. Occupation
    # =====================================================
    for i, line in enumerate(lines):
        if re.search(r'(OCCUPATION|CASSPATION|PROFESSION)\s*[:\-]?', line, re.I):
            m = re.search(r'(?:OCCUPATION|CASSPATION|PROFESSION)\s*[:\-]?\s*(.+)', line, re.I)
            if m and len(m.group(1).strip()) > 1:
                result["occupation"] = m.group(1).strip().title()
                break
            if i + 1 < len(lines):
                candidate = lines[i + 1].strip()
                if len(candidate) > 1 and not re.search(r'^\d+$', candidate):
                    result["occupation"] = candidate.title()
                    break

    # =====================================================
    # 16. Product Name & Code
    # =====================================================
    m = re.search(r'PRODUCT\s*(?:CI\s*)?NAME\s*[:\-]?\s*(.+)', raw, re.I)
    if m:
        result["product_name"] = m.group(1).strip().title()

    m = re.search(r'PRODUCT\s*(?:CI\s*)?CODE\s*[:\-]?\s*(\w+)', raw, re.I)
    if m:
        result["product_code"] = m.group(1).strip()

    # =====================================================
    # 17. Account Opened Date
    # Handles: "AC Opened On: 20-APR-2022"  and  "A/c Opening Dt: 08/11" (SBI short format)
    # =====================================================
    m = re.search(
        r'(?:AC|A/C|ACCOUNT)\s*OPEN(?:ED|ING)?\s*(?:ON|DATE|DON|OON|DT)?\s*[:\-]?\s*'
        r'(\d{2}[\-/][A-Z]{3}[\-/]\d{4}|\d{2}[\-/]\d{2}[\-/]\d{4}|\d{2}[\-/]\d{2})',
        raw, re.I
    )
    if m:
        result["account_opened_date"] = m.group(1).replace("/", "-")

    # =====================================================
    # 18. Mode of Operation
    # Also handles SBI "MOP: SINGLE" abbreviation
    # =====================================================
    m = re.search(r'(?:MODE\s*OF\s*OP(?:ERATION|EMATION)?|\bMOP)\s*[:\-]\s*(.+)', raw, re.I)
    if m:
        val = re.split(r'\s{2,}|\n', m.group(1).strip())[0].strip()
        if val:
            result["mode_of_operation"] = val.title()

    # =====================================================
    # 19. Passbook Issue Date
    # Handles: "PB Issue Date: 31-MAY-2025"  and  "Date of Issue: O8/11/" (SBI, OCR O->0)
    # =====================================================
    m = re.search(
        r'PB\s*ISSUE\s*DATE\s*[:\-]?\s*'
        r'(\d{2}[\-/][A-Z]{3}[\-/]\d{4}|\d{2}[\-/]\d{2}[\-/]\d{4})',
        raw, re.I
    )
    if m:
        result["passbook_issue_date"] = m.group(1).replace("/", "-")
    if not result["passbook_issue_date"]:
        # SBI "Date of Issue: O8/11/" — fix OCR O->0 before parsing
        for line in lines:
            if re.search(r'DATE\s*OF\s*ISSUE', line, re.I):
                fixed_line = re.sub(r'\bO(\d)', r'0\1', line)  # O8 -> 08
                m = re.search(
                    r'DATE\s*OF\s*ISSUE\s*[:\-]?\s*'
                    r'(\d{2}[/\-]\d{2}(?:[/\-]\d{2,4})?|\d{2}[/\-][A-Z]{3}[/\-]\d{4})',
                    fixed_line, re.I
                )
                if m:
                    result["passbook_issue_date"] = m.group(1).replace("/", "-")
                break

    # =====================================================
    # 20. Nominee
    # =====================================================
    m = re.search(r'NOMIN(?:EE|CE|ICE)\s*(?:REG|REGISTERED)?\s*[:\-]?\s*([YN](?:ES|O)?)\b', raw, re.I)
    if m:
        val = m.group(1).upper()
        result["nominee_registered"] = True if val.startswith('Y') else False

    m = re.search(r'NOMIN(?:EE|CE|ICE)\s*NAME\s*[:\-]?\s*(.+)', raw, re.I)
    if m:
        name = m.group(1).strip()
        if len(name) > 1 and not re.search(r'^\d+$', name):
            result["nominee_name"] = name.title()

    # =====================================================
    # 21. PIN / ZIP Code
    # Also handles "Post Code: 854108" (SBI format).
    # Rejects short Post Code values like "50" (not a valid 6-digit Indian PIN).
    # =====================================================
    m = re.search(r'PIN\s*(?:/\s*ZIP)?\s*(?:NUMBER|NO\.?|CODE)?\s*[:\-]?\s*(\d{6})\b', raw, re.I)
    if m:
        result["pin_code"] = m.group(1)
    # "Post Code: 854108" — only accept if exactly 6 digits
    if not result["pin_code"]:
        m = re.search(r'POST\s*CODE\s*[:\-]?\s*(\d{6})\b', raw, re.I)
        if m:
            result["pin_code"] = m.group(1)
    # General fallback: any 6-digit number near PIN keyword
    if not result["pin_code"]:
        for line in lines:
            if re.search(r'\bPIN\b', line, re.I):
                m = re.search(r'\b(\d{6})\b', line)
                if m:
                    result["pin_code"] = m.group(1)
                    break

    # =====================================================
    # DYNAMIC ACCOUNT NUMBER FALLBACK
    # =====================================================
    if not result["account_number"]:
        print("WARNING: Entering dynamic account number fallback...")
        candidates = []

        for i, line in enumerate(lines):
            for m in re.finditer(r'\b\d{10,18}\b', line):
                num = m.group(0)

                if num.startswith("0000"):
                    continue
                if result.get("cif_number") and num == result["cif_number"]:
                    continue

                score = 0
                context = line.upper()
                window = " ".join(lines[max(0, i - 2):min(len(lines), i + 3)]).upper()

                if any(k in context for k in ["ACCOUNT", "A/C", "AC NO"]):
                    score += 8
                if "ACCOUNT" in window and "NO" in window:
                    score += 5
                if "NAME" in window:
                    score += 1

                penalty_terms = ["NOM REG", "NOM", "MICR", "IFSC", "PIN", "OTP",
                                  "HELPLINE", "AADHAAR", "PAN", "DOB",
                                  "DATE", "PHONE", "CIF", "CUSTOMER ID",
                                  "OPENING", "REG NO", "CODE", "POST CODE"]
                for term in penalty_terms:
                    if term in window:
                        score -= 10
                        break

                if 11 <= len(num) <= 14:
                    score += 3
                elif len(num) == 10:
                    score += 1

                candidates.append((num, score))

        if candidates:
            candidates.sort(key=lambda x: x[1], reverse=True)
            best_num, best_score = candidates[0]
            if best_score > 0:
                result["account_number"] = best_num

    # =====================================================
    # RAZORPAY IFSC ENRICHMENT
    # Fetches full branch details using the extracted IFSC code.
    # If the API call fails (timeout, bad IFSC), branch_details stays null.
    # =====================================================
    if result["ifsc"]:
        print(f"Fetching branch details for IFSC: {result['ifsc']}")
        branch_data = fetch_branch_details(result["ifsc"])
        if branch_data:
            result["branch_details"] = branch_data

            # Upgrade bank_name from API if OCR didn't find it
            if not result["bank_name"] and branch_data.get("bank_name"):
                result["bank_name"] = branch_data["bank_name"]
                print(f"bank_name enriched from Razorpay: {result['bank_name']}")

            # Upgrade branch from API if OCR didn't find it
            if not result["branch"] and branch_data.get("branch_name"):
                result["branch"] = branch_data["branch_name"]
                print(f"branch enriched from Razorpay: {result['branch']}")
        else:
            print(f"WARNING: Razorpay returned no data for IFSC: {result['ifsc']}")

    return result
