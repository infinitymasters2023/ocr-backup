"""
Improved Cheque Parser with OCR Error Handling + Smart Name Extraction

Extracts:
- Bank Name
- IFSC Code  (handles: IFSC, IFS, IFC label variants + OCR corruption)
- Account Number
- Branch
- MICR Code
- Cheque Number
- Account Holder Name
- Branch Details via Razorpay IFSC API
"""

import re
import requests
from typing import Dict, List, Optional, Tuple
from app.name_extractor import extract_customer_name


# ─────────────────────────────────────────────────────────────────────────────
# Razorpay IFSC API
# ─────────────────────────────────────────────────────────────────────────────

RAZORPAY_IFSC_URL = "https://ifsc.razorpay.com/"


def fetch_branch_details(ifsc: str) -> Optional[Dict]:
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
            print(f"⚠️  Razorpay IFSC API returned {response.status_code} for {ifsc}")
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
        print(f"⚠️  Razorpay IFSC API timed out for {ifsc}")
        return None
    except Exception as e:
        print(f"⚠️  Razorpay IFSC API error for {ifsc}: {e}")
        return None


# ─────────────────────────────────────────────────────────────────────────────
# OCR normalisation
# ─────────────────────────────────────────────────────────────────────────────

def normalize_ocr_errors(text: str) -> str:
    if not text:
        return text
    text = re.sub(r'([A-Z]{4})O(\d{6})', r'\g<1>0\2', text)
    text = re.sub(r'([A-Z]{4})o(\d{6})', r'\g<1>0\2', text)
    return text


# ─────────────────────────────────────────────────────────────────────────────
# Bank name map
# ─────────────────────────────────────────────────────────────────────────────

_BANK_MAP = {
    "IDFB": "IDFC FIRST Bank",     "IDFC": "IDFC FIRST Bank",
    "IDIB": "Indian Bank",          "IBKL": "IDBI Bank",
    "SBIN": "State Bank of India",  "PUNB": "Punjab National Bank",
    "ICIC": "ICICI Bank",           "HDFC": "HDFC Bank",
    "BARB": "Bank of Baroda",       "BKID": "Bank of India",
    "CBIN": "Central Bank of India","UTIB": "Axis Bank",
    "KKBK": "Kotak Mahindra Bank",  "UBIN": "Union Bank of India",
    "CNRB": "Canara Bank",          "YESB": "Yes Bank",
    "INDB": "IndusInd Bank",        "FDRL": "Federal Bank",
    "IOBA": "Indian Overseas Bank", "ALLA": "Allahabad Bank",
    "VIJB": "Vijaya Bank",          "CORP": "Corporation Bank",
    "MAHB": "Bank of Maharashtra",  "KVBL": "Karur Vysya Bank",
    "SIBL": "South Indian Bank",    "DCBL": "DCB Bank",
    "RBIS": "RBL Bank",             "NKGS": "NKGSB Bank",
    "SRCB": "Saraswat Bank",        "TJSB": "TJSB Bank",
    "APGB": "Andhra Pradesh Grameena Vikas Bank",
    "ANDB": "Andhra Bank",          "PSIB": "Punjab & Sind Bank",
    "UCBA": "UCO Bank",             "ORBC": "Oriental Bank of Commerce",
    "SYNB": "Syndicate Bank",       "DENA": "Dena Bank",
}

_BANK_TEXT_KEYS = [
    ("IDFC FIRST",      "IDFC FIRST Bank"),
    ("HDFC BANK",       "HDFC Bank"),
    ("ICICI BANK",      "ICICI Bank"),
    ("STATE BANK",      "State Bank of India"),
    ("AXIS BANK",       "Axis Bank"),
    ("KOTAK",           "Kotak Mahindra Bank"),
    ("YES BANK",        "Yes Bank"),
    ("CANARA",          "Canara Bank"),
    ("UNION BANK",      "Union Bank of India"),
    ("BANK OF BARODA",  "Bank of Baroda"),
    ("PUNJAB NATIONAL", "Punjab National Bank"),
    ("CENTRAL BANK",    "Central Bank of India"),
    ("BANK OF INDIA",   "Bank of India"),
    ("INDIAN BANK",     "Indian Bank"),
    ("IDBI",            "IDBI Bank"),
    ("FEDERAL BANK",    "Federal Bank"),
    ("INDUSIND",        "IndusInd Bank"),
    ("SYNDICATE BANK",  "Syndicate Bank"),
    ("DENA BANK",       "Dena Bank"),
]


# ─────────────────────────────────────────────────────────────────────────────
# Noise-line detector  (used in backward window distance compression)
# ─────────────────────────────────────────────────────────────────────────────

def _is_noise_line(line: str) -> bool:
    """
    Returns True for watermark fragments / OCR garbage that should NOT
    count as real distance steps in the backward window search.
    """
    s = line.strip()
    if not s or len(s) <= 3:
        return True
    noise_pattern = re.compile(
        r'^('
        r'BANK\s*OF(\s*BARODA(\s*BANK(\s*OF(\s*B[A-Z]*)?)?)?)?'
        r'|OF(\s*BARODA(\s*BANK(\s*OF(\s*B[A-Z]*)?)?)?)?'
        r'|BARODA(\s*BANK(\s*OF(\s*B[A-Z]*)?)?)?'
        r'|[A-Z]{1,4}\s*OF\s*[A-Z]{0,6}'
        r'|[A-Z]{2,6}BANK[A-Z\s]*'
        r'|[A-Z]{1,5}ODA[A-Z\s]*'
        r'|[A-Z]{1,3}'
        r')$',
        re.IGNORECASE
    )
    return bool(noise_pattern.match(s))


# ─────────────────────────────────────────────────────────────────────────────
# IFSC helpers
# ─────────────────────────────────────────────────────────────────────────────

def _repair_ifsc_prefix(code: str) -> str:
    """Normalise position 4 to '0' and fix OCR digit↔letter in prefix."""
    code   = code[:4] + '0' + code[5:]
    prefix = code[:4]
    prefix = prefix.replace('8', 'B')
    prefix = prefix.replace('1', 'I')
    prefix = prefix.replace('5', 'S')
    prefix = prefix.replace('0', 'O')
    prefix = prefix.replace('6', 'G')
    return prefix + code[4:]


def _ifsc_candidates_from_blob(blob: str) -> List[str]:
    """Drop one char at a time from an over-length blob to find valid IFSCs."""
    seen, candidates = set(), []
    for drop_pos in range(len(blob)):
        candidate = blob[:drop_pos] + blob[drop_pos + 1:]
        if len(candidate) != 11:
            continue
        if not re.match(r'^[A-Z]{4}[O0][A-Z0-9]{6}$', candidate):
            continue
        repaired = _repair_ifsc_prefix(candidate)
        if repaired not in seen:
            seen.add(repaired)
            candidates.append(repaired)
    return candidates


def extract_ifsc(text: str) -> Optional[str]:
    """
    Extract IFSC from OCR text.

    Handles label variants: IFSC, IFS, IFC (common OCR drops of one letter).
    No mandatory space between label and code — handles "IFSCode:UBIN0570834".

    Pass 1 — clean standard IFSC anywhere in text
    Pass 2 — O/0 confusion at position 4
    Pass 3 — label-anchored exact 11-char  (IFS/IFC/IFSC + any separator)
    Pass 4 — label-anchored over-length blob (OCR inserted extra char)
    """
    if not text:
        return None

    normalized = normalize_ocr_errors(text)
    upper      = normalized.upper()

    # ── Pass 1: clean standard IFSC anywhere ─────────────────────────────────
    match = re.search(r'\b[A-Z]{4}0[A-Z0-9]{6}\b', upper)
    if match:
        return match.group(0)

    # ── Pass 2: O/0 confusion at position 4 ──────────────────────────────────
    match = re.search(r'\b([A-Z]{4})[O0]([A-Z0-9]{6})\b', upper)
    if match:
        return f"{match.group(1)}0{match.group(2)}"

    # ── Pass 3: label-anchored, exact 11-char blob ────────────────────────────
    # Anchor covers: IFSC, IFS, IFC  (any 2-4 char starting with IF)
    # No mandatory space — colon, dot, space, nothing all accepted.
    # e.g. "IFS Code:UBIN0570834", "IFSCode:UBIN0814032", "IFC Code UBIN0814032"
    label_match = re.search(
        r'\bIF[SC]{1,2}[^\n]{0,12}?([A-Z]{4}[O0][A-Z0-9]{6})\b',
        upper
    )
    if label_match:
        return _repair_ifsc_prefix(label_match.group(1))

    # ── Pass 4: label-anchored, over-length blob (12-13 chars) ───────────────
    label_match_long = re.search(
        r'\bIF[SC]{1,2}[^\n]{0,12}?([A-Z]{4}[O0][A-Z0-9]{7,8})\b',
        upper
    )
    if label_match_long:
        candidates = _ifsc_candidates_from_blob(label_match_long.group(1))
        if candidates:
            known = [c for c in candidates if c[:4] in _BANK_MAP]
            return known[0] if known else candidates[0]

    return None


def extract_ifsc_alternates(text: str) -> List[str]:
    """All valid IFSC candidates from over-length blob — for Razorpay retry."""
    if not text:
        return []
    upper = normalize_ocr_errors(text).upper()
    label_match = re.search(
        r'\bIF[SC]{1,2}[^\n]{0,12}?([A-Z]{4}[O0][A-Z0-9]{7,8})\b',
        upper
    )
    if not label_match:
        return []
    candidates = _ifsc_candidates_from_blob(label_match.group(1))
    candidates.sort(key=lambda c: (0 if c[:4] in _BANK_MAP else 1))
    return candidates


# ─────────────────────────────────────────────────────────────────────────────
# Account number extractor
# ─────────────────────────────────────────────────────────────────────────────

# def extract_account_number(text: str) -> Optional[str]:
#     if not text:
#         return None

#     raw   = text.upper()
#     lines = [l.strip() for l in raw.split("\n") if l.strip()]

#     # ── Build exclusion sets ──────────────────────────────────────────────────

#     prefix_numbers = set()
#     for i, line in enumerate(lines):
#         if 'PREFIX' in line:
#             prefix_numbers.update(re.findall(r'\b\d{6,18}\b', line))
#         if line.strip() == 'PREFIX:' and i + 1 < len(lines):
#             prefix_numbers.update(re.findall(r'\b\d{6,18}\b', lines[i + 1]))

#     ifsc_adjacent = set()
#     for line in lines:
#         m = re.search(r'[A-Z]{4}0([A-Z0-9]{6})', line)
#         if m:
#             ifsc_adjacent.add(m.group(1))

#     micr_line_numbers = set()
#     for line in lines:
#         stripped = line.strip()
#         if stripped.startswith('"') or stripped.startswith("'"):
#             micr_line_numbers.update(re.findall(r'\b\d{6,18}\b', stripped))
#         if re.match(r'^[\"\']?\d{18,22}$', stripped.replace(' ', '')):
#             micr_line_numbers.update(re.findall(r'\b\d{6,18}\b', stripped))

#     # Numbers that are purely cheque numbers (exactly 6-8 digits on a line
#     # that also contains or follows a "Cheque No" label) — exclude these
#     # so they don't pollute account number candidates.
#     cheque_numbers = set()
#     for i, line in enumerate(lines):
#         if re.search(r'CHEQUE\s*N[O0]', line, re.IGNORECASE):
#             nums = re.findall(r'\b\d{6,8}\b', line)
#             cheque_numbers.update(nums)
#             if i + 1 < len(lines):
#                 nums = re.findall(r'\b\d{6,8}\b', lines[i + 1])
#                 cheque_numbers.update(nums)

#     # ── Pass 1: clean anchor patterns (label + number on same line) ──────────
#     anchor_patterns = [
#         r'A\s*[\/\\|-]?\s*C\s*\.?\s*NO?\.?\s*[:\s]*(\d{9,18})',
#         r'ACCOUNT\s*NO?\.?\s*[:\s]*(\d{9,18})',
#         r'A\/C\s*NO?\.?\s*[:\s]*(\d{9,18})',
#         r'ACC\s*NO?\.?\s*[:\s]*(\d{9,18})',
#         r'ACCT\s*\.?\s*[:\s]*(\d{9,18})',
#         r'KHATA\s*(?:SAN?\.?|NO?\.?)?\s*[:\s]*(\d{9,18})',
#     ]
#     for pattern in anchor_patterns:
#         match = re.search(pattern, raw, re.IGNORECASE)
#         if match:
#             candidate = match.group(1)
#             if candidate not in cheque_numbers:
#                 return candidate

#     # ── Pass 2: fuzzy label — "Vc No", "Ae No", "Ac N0" etc. ─────────────────
#     fuzzy_label = re.search(
#         r'\b[A-Z0-9]{1,3}\s*[\/\\]?\s*N[O0o]\b[\s:]*(\d{9,18})',
#         raw
#     )
#     if fuzzy_label:
#         candidate = fuzzy_label.group(1)
#         if candidate not in cheque_numbers:
#             return candidate

#     # ── Pass 3: label found — forward + backward window ──────────────────────
#     ac_label_pattern = re.compile(
#         r'\b(A\s*[\/\\]?\s*C|ACCOUNT|ACCT|ACC)\b', re.IGNORECASE
#     )
#     for i, line in enumerate(lines):
#         if ac_label_pattern.search(line):

#             # Skip lines that are purely "Cheque No" labels — these appear
#             # between A/c No and the actual account number on Union Bank cheques
#             # and must not be treated as data lines.
#             def _is_cheque_label_line(l: str) -> bool:
#                 return bool(re.search(r'CHEQUE\s*N[O0]', l, re.IGNORECASE))

#             # ── Forward window ────────────────────────────────────────────────
#             forward_window     = lines[i + 1: i + 11]
#             forward_candidates = []
#             for distance, wline in enumerate(forward_window):
#                 if _is_cheque_label_line(wline):
#                     continue    # skip "Cheque No" label lines in the window
#                 nums = re.findall(r'\b\d{9,18}\b', wline)
#                 for n in nums:
#                     if (n not in prefix_numbers
#                             and n not in ifsc_adjacent
#                             and n not in micr_line_numbers
#                             and n not in cheque_numbers):
#                         forward_candidates.append((n, distance))

#             # ── Backward window (noise-compressed) ───────────────────────────
#             raw_backward       = lines[max(0, i - 15): i][::-1]
#             backward_candidates: List[Tuple[str, int]] = []
#             real_distance      = 0

#             for wline in raw_backward:
#                 is_noise = _is_noise_line(wline)
#                 if _is_cheque_label_line(wline):
#                     is_noise = True     # treat cheque label as noise too
#                 nums = re.findall(r'\b\d{9,18}\b', wline)
#                 for n in nums:
#                     if (n not in prefix_numbers
#                             and n not in ifsc_adjacent
#                             and n not in micr_line_numbers
#                             and n not in cheque_numbers):
#                         backward_candidates.append((n, real_distance + 20))
#                 if not is_noise:
#                     real_distance += 1

#             all_candidates = forward_candidates + backward_candidates

#             if all_candidates:
#                 tier1 = [(n, d) for n, d in all_candidates if 11 <= len(n) <= 16]
#                 if tier1:
#                     tier1.sort(key=lambda x: (x[1], -len(x[0])))
#                     closest_dist       = tier1[0][1]
#                     closest_candidates = [n for n, d in tier1 if d == closest_dist]
#                     return max(closest_candidates, key=len)
#                 all_candidates.sort(key=lambda x: (x[1], -len(x[0])))
#                 return all_candidates[0][0]

#     # ── Pass 4: standalone number lines ──────────────────────────────────────
#     standalone = [
#         l for l in lines
#         if re.fullmatch(r'\d{9,18}', l)
#         and l not in prefix_numbers
#         and l not in ifsc_adjacent
#         and l not in micr_line_numbers
#         and l not in cheque_numbers
#     ]
#     if standalone:
#         preferred = [n for n in standalone if 11 <= len(n) <= 16]
#         if preferred:
#             return max(preferred, key=len)
#         return max(standalone, key=len)

#     # ── Pass 5: full-text fallback ────────────────────────────────────────────
#     candidates = re.findall(r'\b\d{9,18}\b', raw)
#     clean      = []
#     for num in candidates:
#         if (num in prefix_numbers or num in ifsc_adjacent
#                 or num in micr_line_numbers or num in cheque_numbers):
#             continue
#         pos     = raw.find(num)
#         context = raw[max(0, pos - 20): min(len(raw), pos + len(num) + 20)]
#         if ':' in context:
#             continue
#         location_keywords = [
#             'JHARKHAND', 'DELHI', 'MUMBAI', 'BANGALORE', 'CHENNAI',
#             'KOLKATA', 'HYDERABAD', 'PUNE', 'AHMEDABAD', 'PIN',
#         ]
#         if any(re.search(rf'{kw}[,\s\-]+\d*{num}', raw) for kw in location_keywords):
#             continue
#         if len(num) <= 6:
#             continue
#         clean.append(num)

#     if not clean:
#         return None
#     preferred = [n for n in clean if 10 <= len(n) <= 16]
#     if preferred:
#         return max(preferred, key=len)
#     return max(clean, key=len)
def extract_account_number(text: str) -> Optional[str]:
    if not text:
        return None

    raw = text.upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    print("\n🔍 ALL LINES:")
    for i, l in enumerate(lines):
        print(f"{i}: {l}")

    # ─────────────────────────────────────────────
    # MICR detection
    # ─────────────────────────────────────────────
    micr_numbers = set()
    bottom_text = " ".join(lines[-3:])
    print("\n🔍 Bottom text (MICR zone):", bottom_text)

    if re.search(r'\d{6}[\s":]+\d{6,9}[\s":]+\d{2,6}', bottom_text):
        found = re.findall(r'\d{6,18}', bottom_text)
        micr_numbers.update(found)
        print("✅ MICR detected:", found)
    else:
        print("❌ MICR NOT detected properly")

    # ─────────────────────────────────────────────
    # Cheque numbers
    # ─────────────────────────────────────────────
    cheque_numbers = set()
    for i, line in enumerate(lines):
        if re.search(r'CHEQUE\s*N[O0]', line):
            nums = re.findall(r'\b\d{6,8}\b', line)
            cheque_numbers.update(nums)
            if i + 1 < len(lines):
                cheque_numbers.update(re.findall(r'\b\d{6,8}\b', lines[i + 1]))

    print("\n🔍 Cheque numbers:", cheque_numbers)

    # ─────────────────────────────────────────────
    # Locate A/c No
    # ─────────────────────────────────────────────
    for i, line in enumerate(lines):
        if re.search(r'(A\s*[/\\]?\s*C|ACCOUNT)', line):

            print(f"\n🎯 Found A/c label at line {i}: {line}")

            # BACKWARD SEARCH (MISSING LOGIC)
            print("\n⬆️ Checking ABOVE lines:")
            for j in range(1, 4):
                if i - j >= 0:
                    nums = re.findall(r'\b\d{9,18}\b', lines[i - j])
                    for n in nums:
                        print(f"Checking ABOVE: {n}")
                        if n not in cheque_numbers and n not in micr_numbers:
                            print(f"✅ SELECTED (BACKWARD): {n}")
                            return n

            # FORWARD SEARCH
            print("\n⬇️ Checking BELOW lines:")
            for j in range(1, 4):
                if i + j < len(lines):
                    nums = re.findall(r'\b\d{9,18}\b', lines[i + j])
                    for n in nums:
                        print(f"Checking BELOW: {n}")

                        if n in cheque_numbers:
                            print("❌ Rejected (Cheque number)")
                            continue

                        if n in micr_numbers:
                            print("❌ Rejected (MICR)")
                            continue

                        print(f"⚠️ SELECTED (FORWARD): {n}")
                        return n

    print("\n❌ No account number found")
    return None
# ─────────────────────────────────────────────────────────────────────────────
# MICR code extractor
# ─────────────────────────────────────────────────────────────────────────────

def extract_micr_code(lines: List[str], raw_text: str) -> Optional[str]:
    micr_pattern = r'\b(\d{6,11})\s*:\s*(\d{7,11})\b'
    match = re.search(micr_pattern, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"

    if len(lines) >= 3:
        bottom_text = " ".join(lines[-3:])
        match = re.search(micr_pattern, bottom_text)
        if match:
            return f"{match.group(1)}:{match.group(2)}"

    quoted_pattern = r'"(\d+)"\s*[:\s]\s*(\d+)'
    match = re.search(quoted_pattern, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}"

    three_part = r'\b(\d{6})\s*(\d{9})\s*(\d{6,7})\b'
    match = re.search(three_part, raw_text)
    if match:
        return f"{match.group(1)}:{match.group(2)}:{match.group(3)}"

    return None


# ─────────────────────────────────────────────────────────────────────────────
# Cheque number extractor
# ─────────────────────────────────────────────────────────────────────────────

def extract_cheque_number(lines: List[str], raw_text: str) -> Optional[str]:
    """
    Extract 6-digit cheque number.

    Cheque numbers on Indian cheques are always exactly 6 digits.
    A common OCR error is returning 8 digits (e.g. "35016004") when the
    cheque number printed in the "Cheque No." box is actually 6 digits
    ("350160") and "04" is either a page/series suffix or a mis-read.

    All passes enforce 6-digit output via [:6] truncation only when the
    number is 7-8 digits AND starts with a valid-looking cheque sequence.
    """

    def _clean_cheque_num(n: str) -> Optional[str]:
        """
        Return a 6-digit cheque number or None.
        - Exactly 6 digits → return as-is.
        - 7-8 digits → return first 6 (suffix is series/page noise).
        - Anything else → reject.
        """
        if len(n) == 6:
            return n
        if 7 <= len(n) <= 8:
            return n[:6]
        return None

    # ── Pass 0: quote-prefixed MICR line ─────────────────────────────────────
    for line in lines:
        stripped   = line.strip()
        quote_micr = re.match(r'^["\'](\d{6,8})', stripped)
        if quote_micr:
            return _clean_cheque_num(quote_micr.group(1))

    # ── Pass 0b: explicit "Cheque No." label ─────────────────────────────────
    # Handles labelled box: "Cheque No. 02040841" or "Cheque No\n02040841"
    cheque_label_match = re.search(
        r'CHEQUE\s*N[O0]\.?\s*[:\s]*(\d{6,8})',
        raw_text, re.IGNORECASE
    )
    if cheque_label_match:
        result = _clean_cheque_num(cheque_label_match.group(1))
        if result:
            return result

    text_lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
    for i, line in enumerate(text_lines):
        if re.search(r'CHEQUE\s*N[O0]', line, re.IGNORECASE):
            nums = re.findall(r'\b(\d{6,8})\b', line)
            if nums:
                result = _clean_cheque_num(nums[0])
                if result:
                    return result
            if i + 1 < len(text_lines):
                nums = re.findall(r'\b(\d{6,8})\b', text_lines[i + 1])
                if nums:
                    result = _clean_cheque_num(nums[0])
                    if result:
                        return result

    # ── Pass 1: MICR separator pattern ───────────────────────────────────────
    micr_pattern = r'"?(\d{6})\d*"?\s*[:\s]\s*\d{7,11}'
    micr_match   = re.search(micr_pattern, raw_text)
    if micr_match:
        return micr_match.group(1)

    # ── Pass 2: bottom 3 lines, standalone 6-digit number ────────────────────
    if len(lines) >= 3:
        bottom_lines = lines[-3:]
        for line in bottom_lines:
            if ':' in line:
                continue
            matches = re.findall(r'\b(\d{6})\b', line)
            for match in matches:
                pin_keywords = [
                    'PIN', 'JHARKHAND', 'DELHI', 'MUMBAI', 'BANGALORE',
                    'CHENNAI', 'KOLKATA', 'HYDERABAD', 'PUNE', 'MAHARASHTRA',
                    'KARNATAKA', 'TAMIL', 'NADU', 'WEST', 'BENGAL',
                ]
                is_pin = any(
                    re.search(rf'{kw}[,\s\-]+\d*{match}', raw_text, re.IGNORECASE)
                    for kw in pin_keywords
                )
                if not is_pin:
                    return match

    # ── Pass 3: top 5 lines, skip known non-cheque lines ─────────────────────
    for i in range(min(5, len(text_lines))):
        line = text_lines[i]
        skip_keywords = [
            'BRANCH', 'IFSC', 'BANK', 'FLOOR', 'SECTOR', 'ROAD',
            'STREET', 'NAGAR', 'CITY', 'STATE', 'PAYABLE',
            'JHARKHAND', 'MAHARASHTRA', 'KARNATAKA', 'DELHI',
            'MUMBAI', 'BANGALORE', 'CHENNAI', 'KOLKATA', 'HYDERABAD',
        ]
        if any(word in line.upper() for word in skip_keywords):
            continue
        matches = re.findall(r'(?<!\d)(\d{6})(?!\d)', line)
        for match in matches:
            if not re.search(rf'([A-Z]{{4}}0[A-Z0-9]*{match}|PIN)', line, re.IGNORECASE):
                return match

    return None


# ─────────────────────────────────────────────────────────────────────────────
# Branch extractor
# ─────────────────────────────────────────────────────────────────────────────

def extract_branch(raw_text: str) -> Optional[str]:
    """
    Extract branch name from OCR text.

    Quality gates
    ─────────────
    1. Reject results containing known OCR garbage words that appear when
       a partial bank name fragment bleeds into the branch match
       (e.g. "Of Indlia" from "Union Bank of India" being misread).
    2. Reject if >35% of tokens are very short (≤2 chars) — noise fragments.
    """
    # Known garbage fragments that indicate a bad branch match
    _GARBAGE_WORDS = [
        'INDLIA', 'INDLLIA', 'INDIIA', 'NDIA', 'INDI A',  # "India" OCR errors
        'OF INDL', 'OF IND',                                # partial "of India"
    ]

    def _is_garbage_branch(branch: str) -> bool:
        b_upper = branch.upper()
        if any(g in b_upper for g in _GARBAGE_WORDS):
            return True
        tokens       = [t for t in re.split(r'[\s,]+', branch) if t]
        short_tokens = [t for t in tokens if len(t) <= 2]
        if tokens and len(short_tokens) / len(tokens) > 0.35:
            return True
        return False

    branch_pattern1 = re.compile(
        r'([A-Z\s]+)\s+BRANCH[,\s]+([A-Z\s,]+?)(?=\s*[-\d]|\s*IFSC|\s*$)',
        re.IGNORECASE
    )
    match = branch_pattern1.search(raw_text)
    if match:
        branch_name = match.group(1).strip()
        location    = match.group(2).strip()
        branch      = f"{branch_name} Branch, {location}"
        branch      = re.sub(r'\s+', ' ', branch)
        junk = [
            'PLEASE SIGN ABOVE', 'SIGN ABOVE', 'AUTHORISED', 'SIGNATURE',
            'VALID FOR', 'MONTHS ONLY', 'PAYABLE AT ALL', 'DD MM YY',
        ]
        for j in junk:
            if j in branch.upper():
                branch = branch[:branch.upper().index(j)].strip()
        branch = branch.rstrip(',').strip()
        if len(branch) > 5 and not _is_garbage_branch(branch):
            return branch.title()

    location_pattern = re.compile(
        r'([A-Z][A-Z\s]+),\s*([A-Z][A-Z\s]+),\s*([A-Z][A-Z\s]+)\s*[-\s]*\d{6}',
        re.IGNORECASE
    )
    match = location_pattern.search(raw_text)
    if match:
        branch = (
            f"{match.group(1).strip()}, "
            f"{match.group(2).strip()}, "
            f"{match.group(3).strip()}"
        )
        if not _is_garbage_branch(branch):
            return branch.title()

    return None


# ─────────────────────────────────────────────────────────────────────────────
# Bank name resolver
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_bank_name(ifsc: Optional[str], raw_upper: str) -> Optional[str]:
    if ifsc:
        prefix = ifsc[:4]
        if prefix in _BANK_MAP:
            return _BANK_MAP[prefix]
    for key, full_name in _BANK_TEXT_KEYS:
        if key in raw_upper:
            return full_name
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Main parse entry point
# ─────────────────────────────────────────────────────────────────────────────

def parse_cheque(ocr_lines: List[Dict[str, str]]) -> Dict[str, object]:
    texts = [x["text"] for x in ocr_lines if x.get("text")]
    raw   = "\n".join(texts).upper()
    lines = [l.strip() for l in raw.split("\n") if l.strip()]

    result = {
        "bank_name":           None,
        "branch":              None,
        "account_number":      None,
        "ifsc":                None,
        "micr_code":           None,
        "cheque_number":       None,
        "account_holder_name": None,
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
        "raw_text": texts,
    }

    result["ifsc"]                = extract_ifsc(raw)
    result["bank_name"]           = _resolve_bank_name(result["ifsc"], raw)
    result["account_number"]      = extract_account_number(raw)
    result["micr_code"]           = extract_micr_code(lines, raw)
    result["cheque_number"]       = extract_cheque_number(lines, raw)
    result["branch"]              = extract_branch(raw)
    result["account_holder_name"] = extract_customer_name(texts, raw)

    # ── Razorpay IFSC enrichment with alternate retry ─────────────────────────
    branch_data = None
    if result["ifsc"]:
        branch_data = fetch_branch_details(result["ifsc"])
        if not branch_data:
            for alt in extract_ifsc_alternates(raw):
                if alt == result["ifsc"]:
                    continue
                branch_data = fetch_branch_details(alt)
                if branch_data:
                    result["ifsc"] = alt
                    break

    if branch_data:
        result["branch_details"] = branch_data
        if not result["bank_name"] and branch_data.get("bank_name"):
            result["bank_name"] = branch_data["bank_name"]
        if not result["branch"] and branch_data.get("branch_name"):
            result["branch"] = branch_data["branch_name"]

    return result