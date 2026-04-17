import re
import requests
from typing import Dict, Optional
from app.pdf_utils import extract_pdf_text_lines
from app.name_extractor import extract_customer_name


# ─────────────────────────────────────────────────────────────────────────────
# Razorpay IFSC API
# ─────────────────────────────────────────────────────────────────────────────

RAZORPAY_IFSC_URL = "https://ifsc.razorpay.com/"

_RAZORPAY_MAX_RETRIES = 2


def fetch_branch_details(ifsc: str) -> Optional[Dict]:
    if not ifsc or len(ifsc) != 11:
        return None
    # FIX #8: Retry on timeout (up to _RAZORPAY_MAX_RETRIES attempts)
    for attempt in range(1, _RAZORPAY_MAX_RETRIES + 1):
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
            print(f"WARNING: Razorpay IFSC API timed out for {ifsc} (attempt {attempt}/{_RAZORPAY_MAX_RETRIES})")
            if attempt == _RAZORPAY_MAX_RETRIES:
                return None
        except Exception as e:
            print(f"WARNING: Razorpay IFSC API error for {ifsc}: {e}")
            return None
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

_BRANCH_NOISE = [
    "OMBUDSMAN", "BANKING OMBUDSMAN", "RESERVE BANK", "CRPC",
    "CENTRALIZED RECEIPT", "PROCESSING CENTRE", "TOLL FREE",
    "COMPLAINT", "PORTAL", "SWIFT", "FOREIGN EXCHANGE",
]

_CUSTOMER_ADDR_ANCHORS = [
    r'ADDRESS\s*[:\-]?\s*$',
    r'ADEROS',
    r'ADDRESS\s*OF\s*(CUSTOMER|ACCOUNT\s*HOLDER)',
    r'PERMANENT\s*ADDRESS',
    r'RESIDENTIAL\s*ADDRESS',
]

_CUSTOMER_ADDR_STOP = [
    "CUSTOMER ID", "CUSTOMER 1D", "DOB", "DOR", "AC OPENED",
    "ACCOUNT OPENED", "MODE OF OPERATION", "MOBILE", "EMAIL",
    "PAN", "KYC", "NOMINEE", "PIN/ZIP", "PRODUCT",
]

_BANK_EMAIL_RE = re.compile(
    r'@(ocanara|canara|sbi|pnb|hdfcbank|icicibank|axisbank|'
    r'unionbankofindia|canarabank|indianbank|iob|bankofindia)',
    re.I
)

# Matches a KO Name label-only line: "KO Name:" / "KO NAME:" / "KO Name" with no trailing value
_KO_NAME_LABEL_RE = re.compile(r'^\s*KO\s*NAME\s*[:\-]?\s*$', re.I)

# FIX #1: Relation labels whose values must never become account_holder_name
_RELATION_LABEL_RE = re.compile(
    r'(?:FATHER|MOTHER|GUARDIAN|HUSBAND|SPOUSE|S/O|D/O|W/O|C/O)\s*(?:NAME)?\s*[:\-]',
    re.I
)

# FIX #2: Header enquiry/helpline numbers to strip before mobile fallback
_ENQUIRY_NUMBER_RE = re.compile(
    r'(?:ENQUIRY|HELPLINE|TOLL[\s\-]*FREE|BALANCE|ENQUIRYNO|ENQUIRY\s*NO)[^\n]*?(\d{10,11})',
    re.I
)


def _is_branch_noise(text: str) -> bool:
    return any(kw in text.upper() for kw in _BRANCH_NOISE)


def _clean_name(name: str) -> str:
    """Strip label prefixes AND salutations from a name string."""
    name = re.sub(
        r'^(?:ACCOUNT\s*HOLDER(?:\s*NAME)?|A/C\s*HOLDER(?:\s*NAME)?|'
        r'HOLDER(?:\s*NAME)?|NAME)\s*[:\-]\s*',
        '', name.strip(), flags=re.I
    )
    name = re.sub(r'\b(MR|MRS|MS|DR|SHRI|SMT|MD)\.?\s*', '', name, flags=re.I)
    return name.strip()


def _is_valid_name(name: str) -> bool:
    """Return True if the string looks like a real full name."""
    if not name or len(name) < 3:
        return False
    if re.search(r'[:\-]', name):
        return False
    if re.search(r'\b[A-Z]/[A-Z](/[A-Z])*\b', name):
        return False
    if re.search(r'^\d+$', name):
        return False
    # KO = Kiosk Operator prefix — blocked at validation layer
    if re.search(r'^(?:NAME|HOLDER|ACCOUNT|BRANCH|BANK|IFSC|MICR|STATEMENT|KO)\b', name, re.I):
        return False
    words = name.split()
    if len(words) == 1 and len(name) <= 12:
        return False
    return True


def _collect_ko_names(lines: list) -> set:
    """
    Scan lines for KO Name label and collect the operator name(s) to suppress.

    SBI Kiosk OCR puts label and value on SEPARATE lines:
        Line N:   "KO NAME:"        ← label-only line
        Line N+1: "UPENDRA SINGH"   ← value on next line

    Also handles inline: "KO Name: UPENDRA SINGH"

    Returns a set of upper-cased names that must never be stored as account holder.
    """
    ko_names = set()
    for i, line in enumerate(lines):
        # FIX #9: lines are already uppercased; re.I is redundant but harmless
        if _KO_NAME_LABEL_RE.match(line):
            if i + 1 < len(lines):
                val = lines[i + 1].strip()
                if val and not re.search(r'^\d+$', val):
                    ko_names.add(val)
        else:
            m = re.search(r'KO\s*NAME\s*[:\-]\s*(.+)', line)
            if m:
                val = m.group(1).strip()
                if val:
                    ko_names.add(val)
    return ko_names


# FIX #1: Collect relation names (father, mother, guardian, etc.) to suppress
def _collect_relation_names(lines: list) -> set:
    """
    Scan lines for Father/Mother/Guardian/Husband/Spouse/S.O/D.O/W.O labels
    and collect the associated name values to suppress from account_holder_name.

    Handles both inline ("Father Name: ARUN JHA") and split-line formats.

    Returns a set of upper-cased names that must never be stored as account holder.
    """
    relation_names = set()
    for i, line in enumerate(lines):
        if _RELATION_LABEL_RE.search(line):
            # Try inline value first: "Father Name: ARUN JHA"
            m = re.search(r'[:\-]\s*(.+)', line)
            if m and m.group(1).strip():
                val = m.group(1).strip()
                if not re.search(r'^\d+$', val) and len(val) > 1:
                    relation_names.add(val.upper())
            else:
                # Split-line: value is on the next line
                if i + 1 < len(lines):
                    val = lines[i + 1].strip()
                    if val and not re.search(r'^\d+$', val) and len(val) > 1:
                        relation_names.add(val.upper())
    return relation_names


def _extract_label_value(lines: list, line_idx: int) -> Optional[str]:
    """
    Given a label-only line index, return the value from the next non-empty line
    that isn't itself a label. Returns None if no valid value is found.
    """
    if line_idx + 1 >= len(lines):
        return None
    next_line = lines[line_idx + 1].strip()
    # Skip if next line is also a label (ends with ':') or is empty
    if not next_line or next_line.endswith(':'):
        return None
    return next_line


# ─────────────────────────────────────────────────────────────────────────────
# SBI Kiosk name label patterns (OCR-tolerant)
# ─────────────────────────────────────────────────────────────────────────────

_KIOSK_FIRST_LABEL_RE  = re.compile(r'^\s*FIRST\s*\w*\s*[:\-]?\s*$', re.I)
_KIOSK_MIDDLE_LABEL_RE = re.compile(r'^\s*MIDD\w*\s*\w*\s*[:\-]?\s*$', re.I)
_KIOSK_LAST_LABEL_RE   = re.compile(r'^\s*LAST\s*\w*\s*[:\-]?\s*$', re.I)

_KIOSK_FIRST_INLINE_RE  = re.compile(r'\bFIRST\s*\w+\s*[:\-]\s*(.+)', re.I)
_KIOSK_MIDDLE_INLINE_RE = re.compile(r'\bMIDD\w+\s*\w*\s*[:\-]\s*(.+)', re.I)
_KIOSK_LAST_INLINE_RE   = re.compile(r'\bLAST\s*\w+\s*[:\-]\s*(.+)', re.I)


def _extract_kiosk_name_parts(lines: list) -> tuple:
    """
    Scan all lines for SBI Kiosk FirstName / MiddleName / LastName labels.
    Returns: (first, middle, last) — any may be None if not found.
    """
    first = middle = last = None

    for i, line in enumerate(lines):
        if _KIOSK_FIRST_LABEL_RE.match(line):
            val = _extract_label_value(lines, i)
            if val:
                first = val
        else:
            m = _KIOSK_FIRST_INLINE_RE.search(line)
            if m and m.group(1).strip():
                first = m.group(1).strip()

        if _KIOSK_MIDDLE_LABEL_RE.match(line):
            val = _extract_label_value(lines, i)
            if val:
                middle = val
        else:
            m = _KIOSK_MIDDLE_INLINE_RE.search(line)
            if m and m.group(1).strip():
                middle = m.group(1).strip()

        if _KIOSK_LAST_LABEL_RE.match(line):
            val = _extract_label_value(lines, i)
            if val:
                last = val
        else:
            m = _KIOSK_LAST_INLINE_RE.search(line)
            if m and m.group(1).strip():
                last = m.group(1).strip()

    return first, middle, last


# FIX #3: Bidirectional IFSC character normalization
def _normalize_ifsc_candidates(raw: str) -> str:
    """
    Normalize common OCR substitutions in IFSC codes:
      - Position 5 (zero): letter O → digit 0  (already existed)
      - Positions 1-4 (alpha): digit 0 → letter O, digit 1 → letter I/L
      - 'TFSC' → 'IFSC' label fix (already existed)
    """
    # Fix 'O' read as '0' in position 5 (the mandatory zero position)
    normalized = re.sub(r'\b([A-Z]{4})O([A-Z0-9]{6})\b', r'\g<1>0\g<2>', raw)
    # Fix digit '0' misread as letter 'O' in alpha prefix (positions 1-4)
    normalized = re.sub(
        r'\b([A-Z]{0,3})0([A-Z]{1,3})(0[A-Z0-9]{6})\b',
        lambda m: m.group(1) + 'O' + m.group(2) + m.group(3),
        normalized
    )
    # Fix label garble
    normalized = re.sub(r'\bTFSC\b', 'IFSC', normalized)
    return normalized


# ─────────────────────────────────────────────────────────────────────────────
# Structured document detection
# FIX #6: Broaden is_structured detection beyond "CUSTOMER DETAILS" phrase
# ─────────────────────────────────────────────────────────────────────────────
_STRUCTURED_SIGNALS = [
    "CUSTOMER DETAILS",
    "ACCOUNT HOLDER NAME",
    "IFS CODE",
    "BRANCH ADDRESS",
    "ADDRESS OF CUSTOMER",
]

def _detect_structured(lines: list) -> bool:
    """Return True if the document appears to use a structured label-value format."""
    hits = sum(1 for line in lines if any(sig in line for sig in _STRUCTURED_SIGNALS))
    return hits >= 2


# ─────────────────────────────────────────────────────────────────────────────
# Main parser
# ─────────────────────────────────────────────────────────────────────────────

def parse_bank_id(ocr_lines=None, file_url=None):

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
    # PRE-SCAN: Collect suppressed names BEFORE any extraction.
    #
    # 1. KO (Kiosk Operator) names — must not become account_holder_name.
    # 2. FIX #1: Relation names (Father/Mother/Guardian etc.) — must not
    #    become account_holder_name (fixes ARUN JHA vs RAKESH RAUSHAN bug).
    # =====================================================
    _ko_names = _collect_ko_names(lines)
    if _ko_names:
        print(f"KO names suppressed from account holder: {_ko_names}")

    _relation_names = _collect_relation_names(lines)   # FIX #1
    if _relation_names:
        print(f"Relation names suppressed from account holder: {_relation_names}")

    def _is_suppressed_name(name: str) -> bool:
        """Return True if this name must never be stored as account_holder_name."""
        upper = name.upper().strip()
        return upper in _ko_names or upper in _relation_names

    # =====================================================
    # PREPROCESSING: Build label-value map for structured docs
    # FIX #6: Use broadened _detect_structured() instead of single-phrase check
    # =====================================================
    label_value_map = {}
    # FIX #6
    is_structured = _detect_structured(lines)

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
                    # FIX #10: Always capture the first value line regardless of
                    # whether value_parts is non-empty, then continue for multi-line.
                    if j == i + 1 and not next_line.startswith(':'):
                        value_parts.append(next_line)
                        j += 1
                        continue
                    if value_parts and not next_line.startswith(':'):
                        if len(next_line) > 5 and not re.search(r'^\d{15,}$', next_line):
                            value_parts.append(next_line)
                            j += 1
                            continue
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
        # FIX #3: Use enhanced bidirectional normalization
        normalized_raw = _normalize_ifsc_candidates(raw)

        if "INDIAN OVERSEAS BANK" in raw or "IOB" in raw:
            for i, line in enumerate(lines):
                if re.search(r'IFS\s*CODE', line, re.I):
                    norm_line = _normalize_ifsc_candidates(line)
                    m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', norm_line)
                    if m:
                        result["ifsc"] = m.group(0)
                        break
                    if i + 1 < len(lines):
                        norm_next = _normalize_ifsc_candidates(lines[i + 1])
                        m = re.search(r'[A-Z]{4}0[A-Z0-9]{6}', norm_next)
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
    # 4. Branch
    # =====================================================
    if label_value_map and not result["branch"]:
        if 'BRANCH ADDRESS' in label_value_map:
            branch = label_value_map['BRANCH ADDRESS']
            if not re.search(r'^\d{10,}$', branch) and not _is_branch_noise(branch):
                result["branch"] = branch.title()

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

    if not result["branch"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        m = re.search(r'(ACB|BRANCH:)\s*([A-Z\s]+)', raw)
        if m:
            result["branch"] = m.group(2).strip().title()
        if not result["branch"]:
            m = re.search(r'AT\s*&\s*PO\s*:\s*([A-Z\s]+)', raw)
            if m:
                result["branch"] = m.group(1).strip().title()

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

    if not result["branch"]:
        m = re.search(r'BRANCH\s*[:\-]\s*([A-Z][A-Z\s]+?)(?:\s+CODE\b|\s*$)', raw)
        if m:
            candidate = m.group(1).strip().title()
            if not _is_branch_noise(candidate):
                result["branch"] = candidate

    # =====================================================
    # 5. CIF / Customer ID
    # =====================================================
    if label_value_map:
        if 'CUSTOMER ID' in label_value_map:
            result["cif_number"] = label_value_map['CUSTOMER ID']
            result["customer_id"] = label_value_map['CUSTOMER ID']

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
                for j in range(1, 6):
                    if i + j >= len(lines):
                        break
                    candidate = lines[i + j].strip()
                    if re.search(r'[A-Za-z].*:', candidate):
                        continue
                    m = re.search(r'\b(\d{10,18})\b', candidate)
                    if m:
                        ctx = " ".join(lines[max(0, i+j-1):i+j+2])
                        if not re.search(r'\bNOM\b', ctx, re.I):
                            result["account_number"] = m.group(1)
                            break
                if result["account_number"]:
                    break
            elif re.search(r'ACCOUNT\s*NO\.?[:\-]?', line, re.I):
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
            if not re.search(r'^\d+$', name) and len(name) > 2 and not _is_suppressed_name(name):
                result["account_holder_name"] = name.title()

    # PRIORITY 1.5: Explicit "CUST NAME" / "CUSTOMER NAME" label (e.g. Union Bank passbooks)
    # FIX #1: This catches "Cust Name: RAKESH RAUSHAN" before NER can grab the father's name
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):
            m = re.search(r'(?:CUST(?:OMER)?\s*NAME)\s*[:\-]\s*(.+)', line, re.I)
            if m:
                name = _clean_name(m.group(1).strip())
                if _is_valid_name(name) and not _is_suppressed_name(name):
                    result["account_holder_name"] = name.title()
                    break
            elif re.search(r'(?:CUST(?:OMER)?\s*NAME)\s*[:\-]?\s*$', line, re.I):
                if i + 1 < len(lines):
                    name = _clean_name(lines[i + 1].strip())
                    if _is_valid_name(name) and not _is_suppressed_name(name):
                        result["account_holder_name"] = name.title()
                        break

    # PRIORITY 2: spaCy NER
    if not result["account_holder_name"]:
        _ner_name = extract_customer_name(texts, raw)
        if _ner_name:
            _ner_cleaned = _clean_name(_ner_name)
            if _is_valid_name(_ner_cleaned) and not _is_suppressed_name(_ner_cleaned):
                result["account_holder_name"] = _ner_cleaned.title()

    # PRIORITY 2.5: SBI Kiosk — assemble name from split First/Middle/Last fields
    if not result["account_holder_name"]:
        kiosk_first, kiosk_middle, kiosk_last = _extract_kiosk_name_parts(lines)
        print(f"Priority 2.5 kiosk parts → first={kiosk_first!r} middle={kiosk_middle!r} last={kiosk_last!r}")

        if kiosk_last:
            parts = [
                p for p in [kiosk_first, kiosk_middle, kiosk_last]
                if p and not re.search(r'^\d+$', p) and p.strip()
            ]
            assembled = " ".join(parts).strip()
            if len(assembled) > 2 and not re.search(r'\d', assembled) and not _is_suppressed_name(assembled):
                result["account_holder_name"] = assembled.title()
                print(f"Priority 2.5: assembled name = '{result['account_holder_name']}'")

    # PRIORITY 3: IOB label extraction
    if not result["account_holder_name"] and ("INDIAN OVERSEAS BANK" in raw or "IOB" in raw):
        for i, line in enumerate(lines):
            if re.search(r'ACCOUNT\s*HOLDER\s*NAME', line, re.I):
                m = re.search(r'ACCOUNT\s*HOLDER\s*NAME\s*:\s*(.+)', line, re.I)
                if m:
                    name = _clean_name(m.group(1).strip())
                    if len(name) > 2 and not re.search(r'^\d+$', name) and not _is_suppressed_name(name):
                        result["account_holder_name"] = name.title()
                        break
                if i + 1 < len(lines):
                    next_line = lines[i + 1].strip()
                    name = _clean_name(next_line.split(':')[-1].strip() if ':' in next_line else next_line)
                    if len(name) > 2 and not re.search(r'^\d+$', name) and not _is_suppressed_name(name):
                        result["account_holder_name"] = name.title()
                        break

    # PRIORITY 4: SBI label extraction
    if not result["account_holder_name"] and ("STATE BANK OF INDIA" in raw or "SBIN" in raw):
        for i, line in enumerate(lines):
            if re.search(r'^NAME\s*[:\-]', line, re.I):
                m = re.search(r'NAME\s*[:\-]\s*(.+)', line, re.I)
                if m:
                    name_part = _clean_name(m.group(1).strip())
                    if len(name_part) > 1:
                        for j in range(1, 5):
                            if i + j >= len(lines):
                                break
                            nxt = lines[i + j].strip()
                            if ':' in nxt:
                                continue
                            if re.fullmatch(r'[A-Z][A-Z\s\.]+', nxt) and len(nxt) > 2:
                                name_part = (name_part + " " + nxt).strip()
                                break
                        if len(name_part) > 3 and not re.search(r'\d', name_part) and not _is_suppressed_name(name_part):
                            result["account_holder_name"] = name_part.title()
                            break
            if re.search(r'S/D/H/O', line, re.I) and i > 0:
                prev = _clean_name(lines[i - 1].strip())
                if len(prev) > 3 and not re.search(r'\d', prev) and not _is_suppressed_name(prev):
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
                    if len(name) > 2 and not re.search(r'\d', name) and not _is_suppressed_name(name):
                        result["account_holder_name"] = name.title()
                        break

    # PRIORITY 6: General top-of-doc all-caps name line
    # FIX #5: Also cross-check against already-extracted bank_name to avoid grabbing it
    if not result["account_holder_name"]:
        _bank_name_upper = (result["bank_name"] or "").upper()
        for line in lines[:12]:
            if re.fullmatch(r'[A-Z][A-Z\s\.]{5,}', line):
                if any(x in line for x in [
                    "BANK", "STATEMENT", "ADDRESS",
                    "BRANCH", "IFSC", "MICR", "TIPS", "SECURE"
                ]):
                    continue
                # FIX #5: Skip if line matches or is contained in the detected bank name
                if _bank_name_upper and (line in _bank_name_upper or _bank_name_upper in line):
                    continue
                if _is_suppressed_name(line):
                    continue
                result["account_holder_name"] = line.title()
                break

    # PRIORITY 7: Label-based name fix (last resort)
    if not result["account_holder_name"]:
        for i, line in enumerate(lines):
            if re.search(r'(ACCOUNT\s*HOLDER|NAME)\s*[:\-]?', line, re.I):
                parts = re.split(r':', line)
                if len(parts) > 1 and parts[1].strip():
                    _p7 = _clean_name(parts[1].strip())
                    if _is_valid_name(_p7) and not _is_suppressed_name(_p7):
                        result["account_holder_name"] = _p7.title()
                        break
                if i + 1 < len(lines):
                    name = _clean_name(lines[i + 1].strip())
                    if _is_valid_name(name) and not _is_suppressed_name(name):
                        result["account_holder_name"] = name.title()
                        break

    # =====================================================
    # NAME SANITIZER — final safety net
    # =====================================================
    if result["account_holder_name"]:
        cleaned = _clean_name(result["account_holder_name"])
        if _is_valid_name(cleaned) and not _is_suppressed_name(cleaned):
            result["account_holder_name"] = cleaned.title()
        else:
            print(f"NAME SANITIZER: Wiped invalid/suppressed name '{result['account_holder_name']}'")
            result["account_holder_name"] = None

    # =====================================================
    # 8. Email
    # =====================================================
    if label_value_map and not result["email"]:
        if 'EMAIL ID' in label_value_map:
            val = label_value_map['EMAIL ID'].lower().strip()
            if val and not _BANK_EMAIL_RE.search(val):
                m = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', val)
                if m:
                    result["email"] = m.group(0)

    if not result["email"]:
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

    if not result["email"]:
        all_emails = re.findall(r'[\w\.-]+@[\w\.-]+\.\w+', raw.lower())
        for e in all_emails:
            if not _BANK_EMAIL_RE.search(e) and not e.startswith(('http', 'www')):
                result["email"] = e
                break

    # =====================================================
    # 9. Mobile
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

    # FIX #2: Strip header enquiry/helpline numbers before blind mobile fallback
    if not result["mobile"]:
        cleaned_raw_for_mobile = _ENQUIRY_NUMBER_RE.sub('', raw)
        m = re.search(r'(?:91)?([6-9]\d{9})\b', cleaned_raw_for_mobile)
        if m:
            result["mobile"] = m.group(1)

    # =====================================================
    # 10. MICR
    # =====================================================
    m = re.search(r'MICR\s*(?:CODE)?\s*[:\-]?\s*(\d{9})', raw)
    if m:
        result["micr"] = m.group(1)

    # =====================================================
    # 11. Address
    # =====================================================
    if label_value_map and not result["address"]:
        if 'ADDRESS OF CUSTOMER' in label_value_map:
            address = label_value_map['ADDRESS OF CUSTOMER']
            if not re.search(r'^\d{10,}$', address) and not _is_branch_noise(address):
                result["address"] = address.title()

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

    if not result["address"]:
        for i, line in enumerate(lines):
            if any(re.search(pat, line, re.I) for pat in _CUSTOMER_ADDR_ANCHORS):
                addr_parts = []
                for j in range(1, 6):
                    if i + j >= len(lines):
                        break
                    next_line = lines[i + j].strip()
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
    # =====================================================
    _PAN_RE = r'[A-Z]{5}\d{4}[A-Z]'
    m = re.search(r'\b(?:CUSTOMER\'?S?\s*)?PAN\s*(?:NO|NUMBER|NO\.?)?\s*[:\-]\s*(' + _PAN_RE + r')\b', raw)
    if m:
        result["pan_number"] = m.group(1)
    if not result["pan_number"]:
        for i, line in enumerate(lines):
            if re.search(r'(?:CUSTOMER\'?S?\s*)?PAN\s*(?:NO|NUMBER)?\.?\s*[:\-]?\s*$', line, re.I):
                if i + 1 < len(lines):
                    m = re.search(_PAN_RE, lines[i + 1])
                    if m:
                        result["pan_number"] = m.group(0)
                        break
    if not result["pan_number"]:
        m = re.search(r'\b(' + _PAN_RE + r')\b', raw)
        if m:
            result["pan_number"] = m.group(1)

    # =====================================================
    # 13. KYC Identifier / Aadhaar
    # FIX #4: Added dedicated Aadhaar pattern (12-digit, space-grouped or solid)
    # =====================================================
    # Try KYC label first
    m = re.search(r'KYC\s*(?:IDENTIFIER|IDENTIFER|ID|NO\.?)?\s*[:\-]?\s*(\d{10,20})', raw, re.I)
    if m:
        result["kyc_identifier"] = m.group(1)

    # FIX #4: Aadhaar label — "Aadhaar No: 6604 8838 4237" or "Aadhaar No: 660488384237"
    if not result["kyc_identifier"]:
        m = re.search(
            r'(?:AADHAAR|AADHAR|ADHAR|ADHAAR)\s*(?:NO|NUMBER|NO\.?)?\s*[:\-]?\s*'
            r'(\d{4}[\s\-]?\d{4}[\s\-]?\d{4})',
            raw, re.I
        )
        if m:
            result["kyc_identifier"] = re.sub(r'[\s\-]', '', m.group(1))

    # =====================================================
    # 14. Date of Birth
    # =====================================================
    _DOB_PATTERNS = [
        r'(?:DOB|DATE\s*OF\s*BIRTH)\s*(?:/\s*DOR)?\s*[:\-]?\s*(\d{2}[\-/][A-Z]{3}[\-/]\d{4})',
        r'(?:DOB|DATE\s*OF\s*BIRTH)\s*(?:/\s*DOR)?\s*[:\-]?\s*(\d{2}[\-/]\d{2}[\-/]\d{4})',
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
    # FIX #7: Replace unrealistic OCR variants DON/OON with D0N (zero) and ON
    # =====================================================
    m = re.search(
        r'(?:AC|A/C|ACCOUNT)\s*OPEN(?:ED|ING)?\s*(?:ON|DATE|D0N|DT)?\s*[:\-]?\s*'
        r'(\d{2}[\-/][A-Z]{3}[\-/]\d{4}|\d{2}[\-/]\d{2}[\-/]\d{4}|\d{2}[\-/]\d{2})',
        raw, re.I
    )
    if m:
        result["account_opened_date"] = m.group(1).replace("/", "-")

    # =====================================================
    # 18. Mode of Operation
    # =====================================================
    m = re.search(r'(?:MODE\s*OF\s*OP(?:ERATION|EMATION)?|\bMOP)\s*[:\-]\s*(.+)', raw, re.I)
    if m:
        val = re.split(r'\s{2,}|\n', m.group(1).strip())[0].strip()
        if val:
            result["mode_of_operation"] = val.title()

    # =====================================================
    # 19. Passbook Issue Date
    # =====================================================
    m = re.search(
        r'PB\s*ISSUE\s*DATE\s*[:\-]?\s*'
        r'(\d{2}[\-/][A-Z]{3}[\-/]\d{4}|\d{2}[\-/]\d{2}[\-/]\d{4})',
        raw, re.I
    )
    if m:
        result["passbook_issue_date"] = m.group(1).replace("/", "-")
    if not result["passbook_issue_date"]:
        for line in lines:
            if re.search(r'DATE\s*OF\s*ISSUE', line, re.I):
                fixed_line = re.sub(r'\bO(\d)', r'0\1', line)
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
    # =====================================================
    m = re.search(r'PIN\s*(?:/\s*ZIP)?\s*(?:NUMBER|NO\.?|CODE)?\s*[:\-]?\s*(\d{6})\b', raw, re.I)
    if m:
        result["pin_code"] = m.group(1)
    if not result["pin_code"]:
        m = re.search(r'POST\s*CODE\s*[:\-]?\s*(\d{6})\b', raw, re.I)
        if m:
            result["pin_code"] = m.group(1)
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
    # =====================================================
    if result["ifsc"]:
        print(f"Fetching branch details for IFSC: {result['ifsc']}")
        branch_data = fetch_branch_details(result["ifsc"])
        if branch_data:
            result["branch_details"] = branch_data
            if not result["bank_name"] and branch_data.get("bank_name"):
                result["bank_name"] = branch_data["bank_name"]
                print(f"bank_name enriched from Razorpay: {result['bank_name']}")
            if not result["branch"] and branch_data.get("branch_name"):
                result["branch"] = branch_data["branch_name"]
                print(f"branch enriched from Razorpay: {result['branch']}")
        else:
            print(f"WARNING: Razorpay returned no data for IFSC: {result['ifsc']}")

    return result