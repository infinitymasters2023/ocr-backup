"""
Panasonic Repair Estimate / Quotation / Estimation Parser
Handles: PDF digital text, scanned PDFs, and images.

Extracted fields:
  - document_type, document_number, service_request_id, date
  - service_center (name, address, phone, gstin, pan)
  - customer (name, address, phone)
  - product (brand, type, model_number, serial_number)
  - items [ {sno, part_code, hsn_sac, description, qty, unit_price, tax_rate, tax_amount, total_amount} ]
  - totals (parts_total, labour, transport, sub_total, gst_rate_percent, total_gst, igst, cgst, sgst, grand_total, amount_in_words)
  - bank_details (bank_name, account_no, ifsc_code, pan)
"""

import re
from typing import Any, Dict, List, Optional

def _ocr_extract(file_path) -> str:
    from app.ocr_engine import extract_text
    path_str = str(file_path)
    if path_str.lower().endswith(".pdf"):
        # FASTEST NATIVE PDF EXTRACTION
        try:
            import fitz
            doc = fitz.open(path_str)
            text_lines = []
            for page in doc:
                blocks = page.get_text("blocks")
                blocks = [b for b in blocks if b[6] == 0]
                blocks.sort(key=lambda b: (round(b[1] / 10), b[0]))
                for b in blocks:
                    t = b[4].strip()
                    if t:
                        text_lines.append(t)
            doc.close()
            if text_lines:
                return "\n".join(text_lines)
        except Exception as e:
            print(f"fitz block extract failed: {e}")
            pass
    return extract_text(file_path, force_deskew=False)

# ─────────────────────────────────────────────────────────────────────────────
#  UTILITIES
# ─────────────────────────────────────────────────────────────────────────────

def _clean(v) -> str:
    return re.sub(r"\s+", " ", str(v)).strip() if v else ""


def _amt(v) -> Optional[float]:
    if v is None:
        return None
    s = re.sub(r"[^\d.]", "", str(v).replace(",", ""))
    try:
        return float(s) if s else None
    except ValueError:
        return None


def _first(pattern: str, text: str, flags: int = re.IGNORECASE) -> Optional[str]:
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None


def _gstin_after_label_from_text(txt: str) -> Optional[str]:
    """
    First GSTIN after a 'GSTIN' label. OCR often drops a digit (14 chars) or glues
    'PH:' into the token — try 15/14 chars with word boundary or (?=PH:) before a
    greedy 15-char match on compact text (which can steal 'P' from 'PH:').
    """
    u = txt.upper()
    compact = re.sub(r"\s+", "", u)
    for pat, hay in (
        (r"GSTIN\s*[:\s]*([0-9A-Z]{15})\b", u),
        (r"GSTIN\s*[:\s]*([0-9A-Z]{14})\b", u),
        (r"GSTIN\s*[:\s]*([0-9A-Z]{15})(?=PH:)", compact),
        (r"GSTIN\s*[:\s]*([0-9A-Z]{14})(?=PH:)", compact),
        (r"GSTIN\s*[:\s]*([0-9A-Z]{15})", compact),
    ):
        m = re.search(pat, hay)
        if m:
            return m.group(1)
    return None


def _nullify_blanks(obj):
    """Recursively convert empty strings to null for stable API schema."""
    if isinstance(obj, dict):
        return {k: _nullify_blanks(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_nullify_blanks(v) for v in obj]
    if isinstance(obj, str):
        return obj if obj.strip() else None
    return obj


def _build_designated_columns_repair(parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    service_center = parsed.get("service_center") or {}
    customer = parsed.get("customer") or {}
    product = parsed.get("product") or {}
    totals = parsed.get("totals") or {}
    bank = parsed.get("bank_details") or {}
    return [
        {"column": "document_type", "value": parsed.get("document_type")},
        {"column": "document_number", "value": parsed.get("document_number")},
        {"column": "service_request_id", "value": parsed.get("service_request_id")},
        {"column": "date", "value": parsed.get("date")},
        {"column": "service_center_name", "value": service_center.get("name")},
        {"column": "service_center_address", "value": service_center.get("address")},
        {"column": "service_center_phone", "value": service_center.get("phone")},
        {"column": "service_center_gstin", "value": service_center.get("gstin")},
        {"column": "service_center_pan", "value": service_center.get("pan")},
        {"column": "customer_name", "value": customer.get("name")},
        {"column": "customer_phone", "value": customer.get("phone")},
        {"column": "customer_address", "value": customer.get("address")},
        {"column": "product_brand", "value": product.get("brand")},
        {"column": "product_type", "value": product.get("type")},
        {"column": "model_number", "value": product.get("model_number")},
        {"column": "serial_number", "value": product.get("serial_number")},
        {"column": "parts_total", "value": totals.get("parts_total")},
        {"column": "labour_charges", "value": totals.get("labour_charges")},
        {"column": "service_charge", "value": totals.get("service_charge")},
        {"column": "transportation_charges", "value": totals.get("transportation_charges")},
        {"column": "sub_total", "value": totals.get("sub_total")},
        {"column": "gst_rate_percent", "value": totals.get("gst_rate_percent")},
        {"column": "total_gst", "value": totals.get("total_gst")},
        {"column": "igst", "value": totals.get("igst")},
        {"column": "cgst", "value": totals.get("cgst")},
        {"column": "sgst", "value": totals.get("sgst")},
        {"column": "grand_total", "value": totals.get("grand_total")},
        {"column": "amount_in_words", "value": totals.get("amount_in_words")},
        {"column": "bank_name", "value": bank.get("bank_name")},
        {"column": "account_no", "value": bank.get("account_no")},
        {"column": "ifsc_code", "value": bank.get("ifsc_code")},
    ]


# ─────────────────────────────────────────────────────────────────────────────
#  DATE
# ─────────────────────────────────────────────────────────────────────────────

def _extract_date(text: str) -> Optional[str]:
    upper = text.upper()
    # DD-MM-YYYY / DD/MM/YYYY / DD.MM.YYYY (zero-pad day/month when same separator)
    m = re.search(r"\b(\d{1,2})([/\-.])(\d{1,2})\2(\d{4})\b", upper)
    if m:
        day, sep, mon, year = int(m.group(1)), m.group(2), int(m.group(3)), m.group(4)
        return f"{day:02d}{sep}{mon:02d}{sep}{year}"
    # Fallback: loose match
    m = re.search(r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})\b", upper)
    if m:
        return m.group(1)
    # DD-MONTH-YYYY  (e.g. 21-JUNE-2025)
    m = re.search(r"\b(\d{1,2}[-\s][A-Z]{3,9}[-\s]\d{4})\b", upper)
    if m:
        return m.group(1)
    # DD-MONTH-YY  (e.g. 17-NOV-23)
    m = re.search(r"\b(\d{1,2}[-\s][A-Z]{3,9}[-\s]\d{2})\b", upper)
    if m:
        raw = m.group(1)
        # Best-effort normalize to 20YY for recent documents.
        parts = re.split(r"[-\s]+", raw)
        if len(parts) == 3:
            day, mon, yy = parts
            yy = yy.strip()
            if len(yy) == 2:
                year_full = "20" + yy if yy <= "49" else "19" + yy
                # Return in the original separator style (mostly '-' or spaces)
                sep = "-" if "-" in raw else " "
                return f"{int(day):02d}{sep}{mon}{sep}{year_full}"
        return raw
    # DD/MM/YY
    m = re.search(r"\b(\d{2}/\d{2}/\d{2})\b", upper)
    if m:
        return m.group(1)
    return None


# ─────────────────────────────────────────────────────────────────────────────
#  SERVICE REQUEST ID
# ─────────────────────────────────────────────────────────────────────────────

def _extract_service_request_id(text: str) -> Optional[str]:
    upper = text.upper()

    # Standard Panasonic ID: R followed by 14-16 digits
    m = re.search(r"\b(R\d{14,16})\b", upper)
    if m:
        return m.group(1)

    # CCS prefix
    m = re.search(r"\b(CCS\d{8,})\b", upper)
    if m:
        return m.group(1)

    # Job Reservation No (Universal Electronics / Sony ASC format)
    m = re.search(r"JOB\s*RESERVATION\s*NO\.?\s*[:\-]?\s*([0-9A-Z]{10,25})\b", upper)
    if m:
        return m.group(1)

    # Job No: JE0319115
    m = re.search(r"\bJOB\s*NO\.?\s*[:\-]?\s*([A-Z]{1,3}\d{5,15})\b", upper)
    if m:
        cand = m.group(1)
        if not re.match(r"^[6-9]\d{9}$", cand):
            return cand

    # "service request id XXXXX" — grab the token
    m = re.search(r"SERVICE\s+REQUEST(?:\s+ID)?\s+([A-Z0-9]{4,25})\b", upper)
    if m:
        cand = m.group(1)
        if cand not in ("DATED", "IN", "FOR", "DATE", "OF"):
            return cand

    # Sub line with dash: "... – R16012626462346"
    m = re.search(r"[–\-]\s*(R\d{10,})\b", upper)
    if m:
        return m.group(1)

    return None


# ─────────────────────────────────────────────────────────────────────────────
#  DOCUMENT NUMBER
# ─────────────────────────────────────────────────────────────────────────────

def _extract_document_number(text: str) -> Optional[str]:
    upper = text.upper()
    for pat in [
        r"QUOTATION\s*NO\.?\s*[:\-]?\s*(\d+)",
        r"INVOICE\s*NO\.?\s*[:\-]?\s*([A-Z0-9\-/]+)",
        # Allow OCR typos: TICKEC, TICKEI etc. for TICKET
        r"TICKE[TC]\s*NO\.?\s*[:\-]?\s*([A-Z0-9\-/']+)",
        # Job No with letter prefix (e.g. JE0319115) — prefer over bare long numbers
        r"\bJOB\s*NO\.?\s*[:\-]?\s*([A-Z]{1,3}\d{5,15})\b",
        r"NO\s*[:\-]\s*([A-Z0-9]{6,20})",   # "No: CCS2511124465"
    ]:
        m = re.search(pat, upper)
        if m:
            cand = m.group(1).strip().strip("'\".,")  # Remove trailing OCR artifacts
            # Exclude phone numbers (10-digit starting with 6-9)
            if re.match(r"^[6-9]\d{9}$", cand):
                continue
            # Exclude pure-numeric 15+ digit strings (those are reservation/tracking numbers)
            if re.match(r"^\d{15,}$", cand):
                continue
            if cand not in ("DATE", "NULL", "NA"):
                return cand
    return None


# ─────────────────────────────────────────────────────────────────────────────
#  PRODUCT MODEL & SERIAL
# ─────────────────────────────────────────────────────────────────────────────

def _extract_model(text: str) -> Optional[str]:
    upper = text.upper()

    # TH- prefix TV models: TH-32JS660, TH32MS680DX; OCR may break as "TH-\n32HS450DX"
    m = re.search(r"\b(TH[-\s]*\d{2,3}[A-Z]{1,3}\d{2,4}[A-Z]{0,5})\b", upper)
    if m:
        return re.sub(r"\s", "", m.group(1))

    # CS- / CU- Panasonic AC/split unit models: CS-LU18YKY, CU-LU18YKY
    m = re.search(r"\b(C[SU][-\s]?[A-Z]{1,3}\d{2,3}[A-Z]{2,6}\d*)\b", upper)
    if m:
        return re.sub(r"\s", "", m.group(1))

    # KD- Sony TV models: KD-43X70L, KD-55X80L etc.
    m = re.search(r"\b(KD[-\s]?\d{2,3}[A-Z]\d{2,3}[A-Z]{0,3}[A-Z0-9]{0,3})\b", upper)
    if m:
        return re.sub(r"\s", "", m.group(1))

    # XR- Sony BRAVIA models: XR-55A80K etc.
    m = re.search(r"\b(XR[-\s]?\d{2,3}[A-Z]\d{2,3}[A-Z0-9]{0,5})\b", upper)
    if m:
        return re.sub(r"\s", "", m.group(1))

    # Washing machine: NA-106MB3L01
    m = re.search(r"\b(NA[-\s]?\d{3}[A-Z]{2}\d[A-Z0-9]{2,})\b", upper)
    if m:
        return re.sub(r"\s", "", m.group(1))

    # Generic MODEL NO / NUMBER label (also handles "Model Number TH-43MX740DX")
    m = re.search(r"MODEL(?:\s*(?:NO\.?|NUMBER))?\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-]{4,20})\b", upper)
    if m:
        cand = m.group(1).strip().rstrip("-")
        if cand not in ("NO", "NUMBER", "DETAILS", "BEARING", "TH", "BEARING"):
            return cand

    return None


def _extract_serial(text: str) -> Optional[str]:
    upper = text.upper()

    # On same line: "Serial No: 23BPSHEJAK20786" or "SL NO 238PTTEJMK08779"
    for pat in [
        r"(?:S\.?\s*NO\.?|SERIAL\s*NO\.?|SL\.?\s*NO\.?|S/N)\s*[:\-.]?\s*([A-Z0-9]{6,20})",
        r"SERIAL\s+NUMBER\s*[:\-.]?\s*([A-Z0-9]{6,20})",
        # Dotted pattern in Panasonic letters: "... 226PLCCUSU00560....."
        r"\.\.\.\s*([A-Z0-9]{12,18})\s*\.*\.\.",
    ]:
        m = re.search(pat, upper)
        if m:
            cand = m.group(1)
            # Must contain at least one digit — real serials always have numbers
            if not re.search(r"\d", cand):
                continue
            # Must not look like a date (2-digit/2-digit/4-digit)
            if not re.match(r"^\d{1,2}[-/]\d{1,2}[-/]\d{4}$", cand):
                return cand

    # Next-line serial: "Serial no:\n[possibly other text]\nSERIAL_VALUE"
    lines_u = upper.splitlines()
    for i, line in enumerate(lines_u):
        if re.search(r"SERIAL\s*NO\.?\s*[:\-.]?\s*$", line.strip()):
            # Serial label is at end of line — value must be on a subsequent line
            for j in range(i + 1, min(i + 5, len(lines_u))):
                nxt = lines_u[j].strip()
                if not nxt:
                    continue
                # Strip date patterns from line to find isolated serials
                nxt_stripped = re.sub(r"\b\d{1,2}[-/]\d{1,2}[-/]\d{4}\b", "", nxt)
                nxt_stripped = re.sub(r"\bDATE\s*[:\-]?\s*", "", nxt_stripped, flags=re.IGNORECASE)
                nxt_stripped = re.sub(r"\bCOUNTRY\b|\bPURCHASE\b", "", nxt_stripped, flags=re.IGNORECASE)
                # Find 6-15 char alphanumeric tokens
                tokens = re.findall(r"\b([A-Z0-9]{6,15})\b", nxt_stripped)
                for tok in tokens:
                    # Skip years, phone numbers, date fragments
                    if re.match(r"^20\d{2}$", tok):
                        continue
                    if re.match(r"^[6-9]\d{9}$", tok):
                        continue
                    return tok
            break

    # Between-dates pattern: "Date: DD-MM-YYYY SERIAL Date: DD-MM-YYYY"
    # Useful for two-column PDF merging (Universal Electronics format)
    m = re.search(
        r"DATE\s*[:\-]?\s*\d{1,2}[-/.]\d{1,2}[-/.]\d{4}\s+([A-Z0-9]{5,15})\b",
        upper
    )
    if m:
        cand = m.group(1)
        cu = cand.upper()
        # Do not treat letterhead tokens (e.g. "ESTIMATION/QUOTATION" line) as serial
        if cu in {
            "ESTIMATION", "ESTIMATE", "QUOTATION", "LETTER", "GIVEN", "COPY",
            "ORIGINAL", "APPROX", "APPROXIMATE",
        }:
            pass
        elif not re.search(r"\d", cand):
            pass
        elif not re.match(r"^[6-9]\d{9}$", cand) and not re.match(r"^20\d{2}$", cand):
            return cand

    return None


def _extract_brand(text: str) -> str:
    upper = text.upper()
    # Explicit "Brand: SONY" / "Brand: PANASONIC" label
    m = re.search(r"\bBRAND\s*[:\-]?\s*(SONY|PANASONIC|LG|SAMSUNG|WHIRLPOOL|GODREJ|VIDEOCON)\b", upper)
    if m:
        return m.group(1).title()
    # Fallback: presence in top 300 chars
    top = upper[:300]
    if "PANASONIC" in top:
        return "Panasonic"
    if "SONY" in top:
        return "Sony"
    return "Panasonic"


def _extract_product_type(text: str) -> str:
    upper = text.upper()
    if re.search(r"WASHING\s*MACHINE|\bWM\b", upper):
        return "Washing Machine"
    if re.search(r"\bA\.?C\b|AIR\s*CONDITIONER|AIRCON|<AIRCON>|SPLIT\s*UNIT|AIR\s*CON\b", upper):
        return "Air Conditioner"
    if re.search(r"\bLED\b|\bLCD\b|\bOLED\b|\bTV\b|TELEVISION", upper):
        return "LED TV"
    if re.search(r"REFRIGERATOR|FRIDGE", upper):
        return "Refrigerator"
    # Model-based detection: CS-/CU- are AC models
    if re.search(r"\bC[SU]-[A-Z]", upper):
        return "Air Conditioner"
    return "Consumer Electronics"


# ─────────────────────────────────────────────────────────────────────────────
#  CUSTOMER
# ─────────────────────────────────────────────────────────────────────────────

def _extract_customer(text: str) -> Optional[str]:
    upper = text.upper().replace("\r", "")
    lines = [l.strip() for l in upper.splitlines() if l.strip()]

    SKIP = {"GSTIN", "GSTN", "GST", "PHONE", "MOBILE", "PH", "MOB",
            "ADDRESS", "FLAT", "DOOR", "PLOT", "ROAD", "NAGAR", "LANE",
            "NEAR", "DEAR", "SIR", "MADAM", "SUB", "SUBJECT"}

    # If phone exists, customer name is usually near it.
    phone_line_idxs = [
        i for i, l in enumerate(lines[:80])
        if re.search(r"\b[6-9]\d{9}\b", l)
    ]

    # 1. After standalone "To" or "To,"
    for i, line in enumerate(lines):
        if re.match(r"^TO[,:\s]*$", line):
            for j in range(i + 1, min(i + 5, len(lines))):
                cand = lines[j]
                # "To,\nM/s.Infinity..." — extract name before the doc number
                # strip trailing "No:XXX" or "Date:XXX" embedded in the name line
                cand = re.split(r"\s+(?:NO[:\s]|NO\.?\s*:|DATE[:\s]|GSTIN[:\s])", cand)[0].strip()
                # Remove M/s. prefix for cleaner output
                cand = re.sub(r"^M/S\.?\s*", "", cand, flags=re.IGNORECASE).strip()
                # Strip trailing punctuation (commas from OCR)
                cand = cand.strip(".,;:")
                # Skip if it has digit at start or contains skip words
                if re.match(r"^\d", cand):
                    continue
                if any(s in cand.upper().split() for s in SKIP):
                    continue
                if re.search(r"\d{10}|GSTIN|GST|PIN\s*\d", cand):
                    continue
                if 3 <= len(cand) <= 80:
                    return cand.title()

    # 1c. Service-estimate letter: name line(s) after Ref/Dated, before address / Sub / Dear
    sub_or_dear = next(
        (
            i
            for i, l in enumerate(lines[:30])
            if re.match(r"^(SUB\s*:|DEAR\b)", l.strip(), re.IGNORECASE)
        ),
        None,
    )
    if sub_or_dear is not None:
        for j in range(sub_or_dear - 1, -1, -1):
            cand = lines[j].strip()
            if not cand:
                continue
            if re.search(r"REF\.?\s*NO|^\s*DATED\b|DATE\s*[:\-]\s*[\d./-]", cand, re.IGNORECASE):
                continue
            if re.search(
                r"HOUSE|FLAT|PLOT|MUKUND|VIHAR|DELHI|NAGAR|ROAD|STREET|PART\s+\d|NO\.?\s*\d{2,}|PIN\s*\d|1100\d{2}",
                cand,
                re.IGNORECASE,
            ):
                continue
            if re.search(r"\d{10}|\d{5,}", cand):
                continue
            if any(s in cand.upper().split() for s in SKIP):
                continue
            # Avoid assigning service center as customer name on service-estimate letters
            # (common OCR order: phone → service centre name → rest of letter).
            if re.search(r"AUTHORI[ZS]ED", cand, re.IGNORECASE) and (
                re.search(r"CEN(TRE|TER)", cand, re.IGNORECASE) or "SERVICE" in cand.upper()
            ):
                continue
            words = cand.replace(".", " ").split()
            if 2 <= len(words) <= 8 and all(
                re.match(r"^[A-Z][A-Z\.\'-]{0,24}$", w, re.IGNORECASE) for w in words
            ):
                if 4 <= len(cand) <= 75:
                    return cand.title()

    # 2. "SHIP TO" block — second column of Bill To / Ship To layout
    _BIZ_WORDS = {"SOLUTIONS", "ENTERPRISES", "ELECTRONICS", "AGENCIES", "PVT", "LTD",
                  "LIMITED", "CORPORATION", "SYSTEMS", "SERVICES", "INDUSTRIES"}
    for i, line in enumerate(lines):
        if re.search(r"\bSHIP\s*TO\b", line):
            for j in range(i + 1, min(i + 6, len(lines))):
                cand = lines[j].split(",")[0].strip()
                cand = re.sub(r"^M/S\.?\s*", "", cand, flags=re.IGNORECASE).strip()
                if re.match(r"^\d", cand):
                    continue
                if re.search(r"\d{10}|GSTIN|GST", cand):
                    continue
                # Skip address lines
                if re.search(r"D\.NO|NO\.\d|\d[/\-]\d|FLOOR|STREET|ROAD|NAGAR|OPP\.|BEHIND|NEAR", cand.upper()):
                    continue
                # Skip business/company names
                if any(w in cand.upper().split() for w in _BIZ_WORDS):
                    continue
                if 3 <= len(cand) <= 70:
                    return cand.title()

    # 3. "CUSTOMER NAME: XXX" or "CUSTOMER NAME = XXX" (Panasonic AC format uses =)
    # Also handle OCR separators like unicode dash/box characters after label.
    m = re.search(r"CUSTOMER\s*NAME\s*[:\-=]?\s*([A-Z][A-Z\s\.]*)", upper)
    if m:
        name = m.group(1).strip()
        # Split at known label/stop words
        name = re.split(
            r"\b(PRODUCT|MODEL|TICKET|MOBILE|PHONE|SL|ADDRESS|WARRANTY|CCD|CID|ID)\b",
            name
        )[0].strip()
        # If name is a placeholder/code (empty, too short, or looks like "CCD"/"ID")
        if len(name) < 3 or re.match(r"^(CCD|CID|ID|NA|NULL)$", name.upper()):
                # Look at next lines for the actual name
                for i, line in enumerate(lines):
                    if re.search(r"CUSTOMER\s*NAME\s*[:\-]", line):
                        for j in range(i + 1, min(i + 6, len(lines))):
                            cand = lines[j].strip()
                            if not cand:
                                continue
                            # Skip label-like lines (CCD ID, WARRANTY CATEGORY: etc.)
                            if re.search(r"\bCCD\b|\bCID\b|\bWARRANTY\b", cand):
                                continue
                            if re.search(r"ADDRESS|GSTIN|PHONE|DATE|OUT OF|REPEAT|PLACE OF", cand):
                                continue
                            # Strip "// alternate_name" suffix
                            cand = re.split(r"\s*//\s*|\s*&&\s*", cand)[0].strip()
                            # Remove standalone digit sequences (CCD IDs etc.)
                            cand = re.sub(r"\b\d{4,}\b", "", cand).strip()
                            # Skip if still looks like a label (ends with colon)
                            if cand.endswith(":"):
                                continue
                            if len(cand) >= 3:
                                return cand.title()
                        break
        elif 3 <= len(name) <= 80:
            return name.title()

    # 3b. Line-based fallback for OCR-noisy separators:
    # "CUSTOMER NAME � KURBAN ALI"
    for line in lines[:30]:
        if "CUSTOMER" in line and "NAME" in line:
            tail = re.split(r"CUSTOMER\s*NAME", line, flags=re.IGNORECASE)
            if len(tail) < 2:
                continue
            cand = tail[1].strip()
            cand = re.sub(r"^[^A-Z0-9]+", "", cand)  # remove symbols like �, -, :
            cand = re.split(r"\b(CONTACT|PHONE|MOBILE|ADD|ADDRESS|GST|PIN|MODEL|SERIAL)\b", cand)[0].strip()
            cand = cand.strip(".,;:- ")
            if 3 <= len(cand) <= 80 and not re.search(r"\d{6,}", cand):
                # If phone was found, accept only when close to the phone line.
                if phone_line_idxs:
                    # This is a line-based fallback; index in `lines` matches `enumerate` index here.
                    if not any(abs(i - pidx) <= 3 for pidx in phone_line_idxs):
                        continue
                return cand.title()

    # 4. "Mr./Mrs./Ms./M/s. NAME" — look in first 20 lines
    for line in lines[:20]:
        m = re.match(r"^(MR\.?|MRS\.?|MS\.?|M/S\.?)\s+([A-Z][A-Z\s\.]{2,60})", line)
        if m:
            name = (m.group(1) + " " + m.group(2)).strip().strip(".,;:")
            name = re.split(r"\b(HOUSE|ROAD|NAGAR|NEAR|LANE|BLOCK|PIN|PHONE|GST|MOBILE)\b", name)[0].strip()
            if len(name) >= 5:
                return name.title()

    # 5. Service-estimate letters: recipient captured after DEAR (OCR may read DEAR as OEAR)
    # Example OCR: "Oear: ATHULYA HI ("
    dear_line = None
    for i, ln in enumerate(lines[:40]):
        if re.match(r"^(DEAR|OEAR)\b", ln.strip(), re.IGNORECASE):
            dear_line = ln.strip()
            break
    if dear_line:
        m = re.search(r"^(?:DEAR|OEAR)\s*[:\-]?\s*(.+)$", dear_line, re.IGNORECASE)
        if m:
            cand = m.group(1).strip()
            cand = re.split(r"\(|\.", cand)[0].strip()
            cand = re.sub(r"\s{2,}", " ", cand)
            # Remove trailing location tokens if OCR merged extra lines
            cand = re.split(r"\b(PALAYAM|POST|TRIVANDRUM|TRIVANORUM)\b", cand, flags=re.IGNORECASE)[0].strip()
            if cand and 3 <= len(cand) <= 80 and not re.search(r"\bGSTIN|GST|PHONE|MOBILE|PIN\b", cand, re.IGNORECASE):
                return cand.title()

    return None


def _extract_customer_address(text: str) -> Optional[str]:
    upper = text.upper().replace("\r", "")
    lines = [l.strip() for l in upper.splitlines() if l.strip()]
    has_to_block = any(re.match(r"^TO[,:\s]*$", lines[k]) for k in range(min(12, len(lines))))
    dear_m = re.search(r"(?:^|\n)\s*DEAR\b", upper)
    dear_cut = dear_m.start() if dear_m else len(upper)
    dear_idx = next((i for i, l in enumerate(lines) if re.match(r"^(DEAR|SUB\s*:)", l)), None)

    def _looks_like_tax_label(s: str) -> bool:
        u = s.upper()
        # Address candidate me agar tax labels aa jaye to reject karein.
        return any(k in u for k in ["CGST", "SGST", "IGST", "UTGST", "GSTN", "GST :"])

    # Service-estimate letters: recipient address is often printed just after
    # DEAR/OEAR line (e.g. "OEAR: ATHULYA HI (" then next lines address).
    # Restrict this fallback to service-estimate documents only; otherwise it
    # can incorrectly trigger on quotation PDFs ("Dear Sir").
    is_service_estimate_doc = bool(
        re.search(r"\\b(?:COVT|COST|WARRANTY|OUT OF WARRANTY)\\b", upper, re.IGNORECASE)
    )
    if is_service_estimate_doc:
        for i, ln in enumerate(lines[:60]):
            if re.match(r"^(DEAR|OEAR)\\b", ln.strip(), re.IGNORECASE):
                addr_lines: List[str] = []
                # Collect only 1-2 lines after DEAR to avoid main-body leakage
                for j in range(i + 1, min(i + 3, len(lines))):
                    cand_line = lines[j]
                    if re.search(
                        r"(?:THIS\\s*1\\s+WITH\\s+REGARD|THIS\\s*1\\b|MODEL\\s*:|PURCHASED\\s+ON|WE\\s+WOULD|CONSIDERING\\s+YOUR|ASSURING\\s+YOU|REGARCS|NAME\\s+OF\\s+ASC|SUB\\s*:|COMPTAM|TRIS|REFERENCE|IN\\s+RESPONSE|PLEASE|ESTIMATION|QUOTATION|S\\.?NO|\\$\\.?NO)",
                        cand_line,
                        re.IGNORECASE,
                    ):
                        break
                    # Hard stop: main body starts with "This"
                    if re.match(r"^THIS\\b", cand_line, re.IGNORECASE):
                        break
                    if _looks_like_tax_label(cand_line):
                        break
                    # Don't treat phone/identifiers as address lines
                    if re.search(
                        r"\\b(GSTIN|GST|PHONE|MOBILE|PH\\+|IFSC|IFS\\s*CODE|ACCOUNT\\s*NO)\\b",
                        cand_line,
                        re.IGNORECASE,
                    ):
                        continue
                    addr_lines.append(cand_line)
                if addr_lines:
                    cleaned: List[str] = []
                    for a in addr_lines[:4]:
                        a2 = re.sub(r"\\b(MOB|MOBILE|PHONE|CONTACT)\\b.*$", "", a, flags=re.IGNORECASE).strip()
                        if a2:
                            cleaned.append(a2)
                    if cleaned:
                        return "\\n".join(x.title() for x in cleaned)
                break

    # Pattern 1: "To,\n<name>\n<address lines...>"
    for i, line in enumerate(lines):
        if re.match(r"^TO[,:\s]*$", line):
            addr_lines = []
            # Skip first line (name), collect address lines
            max_j = min(i + 7, len(lines))
            if dear_idx is not None and dear_idx > i:
                max_j = min(max_j, dear_idx)
            for j in range(i + 2, max_j):
                cand = lines[j]
                # Stop only on real section breaks — not "C/o..., Date:11-09-2025" (DATE mid-line)
                if re.match(r"^(DEAR|SUB\s*:)", cand):
                    break
                if re.match(r"^SUBJECT\b", cand):
                    break
                if re.match(r"^(QUOTATION|ESTIMATION|ESTIMATE)\s*$", cand):
                    break
                if re.match(r"^DATE\s*:", cand):
                    break
                # Stop when we reach bank / company/footer sections (these often
                # get OCR-glued into the customer address in photo scans).
                if re.search(r"\b(BANK\s+DETAILS|BANK\s+OF|A/?C\s*NO|ACCOUNT\s*NO|IFSC|IFS\s*CODE|MICR|BRANCH)\b", cand):
                    break
                if re.search(r"\b(WITH\s+REGARDS|WITH\s+REGARD|REGARDS|PANASONIC|SERVICE\s+CEN(TRE|TER)|AUTHORI[ZS]ED)\b", cand):
                    break
                if re.search(r"\bGSTIN\s*:", cand):
                    break
                if re.search(r"\b[6-9]\d{9}\b", cand):   # Indian mobile — not Brand ID digit runs
                    break
                if len(cand) > 3:
                    cand = re.sub(r",?\s*DATE\s*:\s*[\d./-]+\s*$", "", cand).strip(" ,;")
                    cand = re.sub(
                        r"\s*,?\s*BRAND\s+ID\s*:?\s*[A-Z0-9]+\s*$",
                        "",
                        cand,
                        flags=re.IGNORECASE,
                    ).strip(" ,;")
                    if len(cand) > 3:
                        addr_lines.append(cand)
            if addr_lines:
                # Final cleanup: remove any trailing phone-like fragments if OCR glues them.
                cleaned = []
                for a in addr_lines[:4]:
                    if re.search(r"(?:MOB|MOBILE|PHONE|CONTACT|CELL)\b", a):
                        continue
                    if re.search(r"\b[6-9]\d{9}\b", a):
                        continue
                    cleaned.append(a)
                if cleaned:
                    return "\n".join(l.title() for l in cleaned)
                return None

    # Pattern 2: "ADDRESS : <inline address>" — Panasonic AC format
    # "Address of the C1/1265 STREET NO 26 KHAJURI KHAS DELHI..."
    m = re.search(
        r"ADDRESS\s*(?:OF\s*THE\s*)?\s*[:\-=]?\s*(.{10,120}?)(?:\s+SERVICE\s*REQUEST|\s+SUB\s*:|\s+DEAR|\n|$)",
        upper
    )
    if m:
        if not (has_to_block and m.start() >= dear_cut):
            addr = m.group(1).strip().strip(".,;")
            # Strip trailing phone numbers
            addr = re.sub(r"\s*\d{10}\s*$", "", addr).strip()
            if len(addr) > 5 and not _looks_like_tax_label(addr) and addr not in {":", "-", ""}:
                return addr.title()

    # Pattern 2b: "ADD- MAHESHTALA ...", "ADD : ...", "ADD. ..."
    m = re.search(
        r"\bADD(?:RESS)?\s*[:\-=.]?\s*(.{8,140}?)(?:\s+SUB\s*:|\s+DEAR|"
        r"\s+THIS\s+HAS\s+REFERENCE|\s+SERVICE\s*REQUEST|\n|$)",
        upper
    )
    if m:
        if not (has_to_block and m.start() >= dear_cut):
            addr = m.group(1).strip().strip(".,;")
            addr = re.sub(r"\s*(?:CONTACT|MOBILE|PHONE)\s*NO?.*$", "", addr).strip()
            if len(addr) > 5 and not _looks_like_tax_label(addr) and addr not in {":", "-", ""}:
                return addr.title()

    # Pattern 3: "ADDRESS :\n<lines>" block
    for i, line in enumerate(lines):
        if re.match(r"^ADDRESS\s*[:\-]?\s*$", line):
            addr_lines = []
            for j in range(i + 1, min(i + 5, len(lines))):
                cand = lines[j]
                if re.search(r"DEAR|SUB[: ]|MOBILE|PHONE|\d{10}|GSTIN|MODEL|SERIAL", cand):
                    break
                # Tax/footer labels should not be treated as address content.
                if re.search(r"\b(?:CGST|SGST|IGST|UTGST)\b", cand):
                    break
                if len(cand) > 3:
                    addr_lines.append(cand)
            if addr_lines:
                return "\n".join(l.title() for l in addr_lines[:4])

    return None


def _extract_customer_phone(text: str) -> Optional[str]:
    """
    Prefer numbers labeled Mob/Mobile/Contact in the To/customer block. Letterhead lines
    (GSTIN … PH:) must not win via the first bare 10-digit match before the customer section.
    """
    upper = text.upper()
    lines = [l.strip() for l in upper.splitlines() if l.strip()]
    dear_idx = next(
        (i for i, ln in enumerate(lines) if re.match(r"^(DEAR|SUB\s*:)", ln)),
        None,
    )
    to_idx = next(
        (i for i, ln in enumerate(lines) if re.match(r"^TO[,:\s]*$", ln)),
        None,
    )
    has_to = to_idx is not None

    mob_label = re.compile(
        r"(?:MOB(?:ILE)?|CONTACT\s*(?:NO\.?)?|CELL)\s*[:\-.]?\s*([6-9]\d{9})",
        re.IGNORECASE,
    )

    def _first_labeled(block: str) -> Optional[str]:
        m = mob_label.search(block)
        return m.group(1) if m else None

    def _first_bare_mobile(block: str) -> Optional[str]:
        phones = re.findall(r"\b([6-9]\d{9})\b", block)
        return phones[0] if phones else None

    # 1) To … Dear block — customer name/address/Mob (avoids header PH: on GSTIN line)
    if has_to and dear_idx is not None and to_idx is not None and dear_idx > to_idx + 1:
        customer_block = "\n".join(lines[to_idx + 1 : dear_idx])
        p = _first_labeled(customer_block)
        if p:
            return p
        p = _first_bare_mobile(customer_block)
        if p:
            return p

    # 2) Before Dear / full doc — skip GSTIN letterhead lines so PH: there is ignored
    if dear_idx is not None:
        pre_dear_lines = [
            ln for ln in lines[:dear_idx] if "GSTIN" not in ln
        ]
        scope = "\n".join(pre_dear_lines) if pre_dear_lines else "\n".join(lines[:dear_idx])
    else:
        scope = upper

    p = _first_labeled(scope)
    if p:
        return p
    return _first_bare_mobile(scope)


# ─────────────────────────────────────────────────────────────────────────────
#  SERVICE CENTER
# ─────────────────────────────────────────────────────────────────────────────

_SC_KEYWORDS = [
    "SOLUTIONS", "ENTERPRISES", "ELECTRONICS", "SERVICES", "SERVICE",
    "CENTRE", "CENTER", "SYSTEMS", "AGENCIES", "AGENCY", "VISION",
    "CARE", "IGNITE", "OCEAN", "SASANK", "COOLING",
]

def _extract_service_center(text: str) -> Dict[str, Any]:
    upper = text.upper().replace("\r", "")
    lines = [l.strip() for l in upper.splitlines() if l.strip()]

    name = None

    # Known customer-company words to skip (avoid confusing customer for service center)
    _CUSTOMER_WORDS = {"INFINITY", "ASSURANCE", "INSURANCE", "SOLUTIONS PVT", "PRIVATE LIMITED"}

    def _is_customer_company(n: str) -> bool:
        return any(w in n.upper() for w in _CUSTOMER_WORDS)

    # 1. "For [NAME]" or "M/s.[NAME]" — scan ALL matches, pick the service center one
    # NOTE: use [A-Z \.&] (no \s) so the pattern stays on one line and doesn't span newlines
    for pat in [
        r"FOR\s+([A-Z][A-Z \.&]{3,60}(?:SOLUTIONS|ENTERPRISES|ELECTRONICS|SERVICES|CENTRE|CENTER|SYSTEMS|AGENCIES))\b",
        r"M/S\.?\s*([A-Z][A-Z \.&]{3,60}(?:SOLUTIONS|ENTERPRISES|ELECTRONICS|SERVICES|SYSTEMS|CENTRE|CENTER|AGENCIES|CARE))\b",
        # "FOR APRON SERVICES (PANASONIC SERVICE CENTER)" — capture just the name before parenthetical
        r"FOR\s+([A-Z][A-Z \.&]{3,50}?)\s*(?:\(|$)",
    ]:
        for m in re.finditer(pat, upper):
            cand = m.group(1).strip()
            # Strip trailing noise (SERVICE CENTER subtitle in parens already excluded by pattern)
            cand = re.sub(r"\s*\(.*\)\s*$", "", cand).strip()
            if not _is_customer_company(cand) and len(cand) >= 4:
                name = cand.title()
                break
        if name:
            break

    # 1b. Estimate letterhead: trade name on line above "(PANASONIC ... SERVICE CENTER)"
    if not name:
        for i, line in enumerate(lines[:10]):
            ul = line.upper()
            if "PANASONIC" in ul and "SERVICE" in ul and (
                "AUTHORISED" in ul or "AUTHORIZED" in ul or "AUTHORISE" in ul
            ):
                if i > 0:
                    prev = lines[i - 1].strip()
                    if (
                        2 <= len(prev) <= 70
                        and not re.match(r"^(REF|DATE|DATED)\b", prev, re.IGNORECASE)
                        and "(" not in prev
                    ):
                        name = re.sub(r"\s+", " ", prev).strip().title()
                break

    def _is_body_service_noise(ln: str) -> bool:
        u = ln.upper()
        # "Sub: Your service request id ..." matches keyword SERVICE — reject
        if re.search(r"^SUB\s*:|SERVICE\s+REQUEST|REQUEST\s+ID|REFERENCE\s+TO", u):
            return True
        if "SERVICE REQUEST" in u and "SUB" in u:
            return True
        return False

    # 2. Collect top-area keyword lines (handles multi-line names like "Ocean Electronics\nAuthorized Service")
    if not name:
        kw_lines = [
            (i, l)
            for i, l in enumerate(lines[:12])
            if any(k in l for k in _SC_KEYWORDS)
            and "PANASONIC" not in l
            and "CUSTOMER" not in l
            and not _is_body_service_noise(l)
        ]
        if len(kw_lines) >= 2:
            i0, l0 = kw_lines[0]
            i1, l1 = kw_lines[1]
            # If first line already has a complete company keyword (ELECTRONICS/SERVICES/CENTER),
            # use it alone — the next line is likely just a subtitle (e.g. "Sony Authorized Service Centre")
            if any(k in l0 for k in ["ELECTRONICS", "SERVICES", "CENTER", "CENTRE", "ENTERPRISES", "AGENCIES"]):
                clean = re.sub(r"[^A-Z\s\.&]", "", l0).strip()
                clean = re.sub(r"\s{2,}", " ", clean)
                if len(clean) >= 4:
                    name = clean.title()
            # Adjacent lines that together form the name (e.g. "V.M.G." + "SERVICES")
            elif i1 == i0 + 1:
                combined = l0 + " " + l1
                clean = re.sub(r"[^A-Z\s\.&]", "", combined).strip()
                clean = re.sub(r"\s{2,}", " ", clean)
                if len(clean) >= 4:
                    name = clean.title()
        if not name and len(kw_lines) >= 1:
            _, l = kw_lines[0]
            clean = re.sub(r"[^A-Z\s\.&]", "", l).strip()
            if len(clean) >= 4:
                name = clean.title()

    # Strip header noise such as trailing "DATE-13/05/2024"
    if name:
        name = re.sub(r"\s+DATE\s*[-:]\s*\d{1,2}[/-]\d{1,2}[/-]\d{2,4}.*$", "", name, flags=re.IGNORECASE).strip()
        name = re.sub(r"\s+DATE\s*$", "", name, flags=re.IGNORECASE).strip()

    # 3. GSTIN — quotations: customer GSTIN appears under To,; seller GSTIN sits before Bank Details
    one_line = re.sub(r"[\r\n]+", " ", upper)
    gstin = _first(
        r"GSTIN\s*[:\s]*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\s+BANK",
        one_line,
    )
    if not gstin:
        gstin = _first(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", upper)
    if not gstin:
        gstin = _first(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", upper.replace(" ", ""))

    # 3b. OCR fuzzy: allow 'O' in digit positions (e.g. "...PGO326..." where O->0)
    if not gstin:
        gstin_fuzzy = _first(
            r"\b([0-9O]{2}[A-Z]{5}[0-9O]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b",
            upper.replace(" ", ""),
        )
        if gstin_fuzzy and len(gstin_fuzzy) == 15:
            # Normalize common OCR digit confusions only in digit slots.
            # GSTIN indices (0-based): 0-1 state digits, 7-10 PAN digits, 12 entity digit
            cand = list(gstin_fuzzy)
            digit_slots = [0, 1, 7, 8, 9, 10, 12]
            for di in digit_slots:
                if cand[di] == "O":
                    cand[di] = "0"
                elif cand[di] == "I":
                    cand[di] = "1"
            cand_str = "".join(cand)
            if re.match(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", cand_str):
                gstin = cand_str

    # 4. PAN
    pan = _first(r"PAN\s*(?:NO\.?)?\s*[:\-]?\s*([A-Z]{5}[0-9]{4}[A-Z])", upper.replace(" ", ""))

    # 4b. Derive PAN from GSTIN if PAN label is missing
    # GSTIN format: <2-digit state><10-char PAN><1 digit entity type><Z><1 checksum>
    if not pan and gstin and len(gstin) == 15:
        gstin_compact = gstin.replace(" ", "").upper()
        if len(gstin_compact) == 15:
            derived = gstin_compact[2:12]
            if re.match(r"^[A-Z]{5}[0-9]{4}[A-Z]$", derived):
                pan = derived

    # 5. Phone — top 20 lines + "CELL XXXXXXXXXX" / "PH: XXXXXXXXXX" patterns
    top_text = "\n".join(lines[:20])
    # "CELL 8148952152" or "PH: 9505276168" or "Mobile: 9032485597"
    phone_m = re.search(
        r"(?:CELL|PH\.?|PHONE|MOBILE|MOB\.?)\s*[:\-.]?\s*([6-9][0-9]{9})",
        upper
    )
    phone = phone_m.group(1) if phone_m else None
    if not phone:
        phones = re.findall(r"\b([6-9][0-9]{9})\b", top_text)
        if not phones:
            phones = re.findall(r"\b([0-9]{10})\b", top_text)
        phone = phones[0] if phones else None
    # Landline fallback: OCR often keeps STD phone like "0471-2332833"
    if not phone:
        lm = re.search(r"\b0\d{2,3}[-\s]?\d{6,8}\b", upper)
        if lm:
            phone = lm.group(0).replace(" ", "")

    # 6. Address — top lines with street/city keywords; skip To/customer block on quotations
    body_start_idx = None
    for si, sl in enumerate(lines):
        if re.match(r"^(DEAR|SUB\s*:)", sl):
            body_start_idx = si
            break
    to_idx = next(
        (k for k in range(min(8, len(lines))) if re.match(r"^TO[,:\s]*$", lines[k])),
        None,
    )
    has_to_block = to_idx is not None

    addr_lines = []
    for li, l in enumerate(lines[:15]):
        # If it's a quotation with a customer 'To ... Dear' block, skip only the
        # customer address region (between TO line and DEAR), but keep the
        # service center header/address that appears above TO.
        if (
            has_to_block
            and body_start_idx is not None
            and to_idx is not None
            and li > to_idx
            and li < body_start_idx
        ):
            continue
        if (
            re.search(
                r"(?:ROAD|STREET|NAGAR|FLOOR|COLONY|COMPLEX|SHOP|PLOT|SECTOR|MANGO|ELURU|VIJAYAWADA|MADURAI|KOCHI|JAMSHEDPUR|DELHI|HYDERABAD|BANGALORE|VISAKHAPATNAM|VISHAKHAPATNAM|MURALI|ELAMAKARA|GOVERNORP|KATTAYIL|PALAYAM|VIKASBHAVAN|POST|TRIVANDRUM)",
                l,
            )
            and re.search(r"\d", l)
        ):
            addr_lines.append(l.title())
        if len(addr_lines) >= 2:
            break

    if not addr_lines and "QUOTATION" in upper:
        fa = re.search(
            r"ADDRESS\s*:\s*(.+?)(?:\s*,\s*PHONE|\s+PHONE|BANK\s+DETAILS|\bIFSC\b)",
            upper,
            re.IGNORECASE,
        )
        if fa:
            tail = fa.group(1).strip().strip(",; ")
            if len(tail) > 8 and not _is_customer_company(re.sub(r"[^A-Z\s]", " ", tail).strip()):
                addr_lines.append(tail.title())

    # 7. Phone on quotations is often footer "Ph+91..." after Yours truly
    if not phone and "QUOTATION" in upper:
        compact = re.sub(r"\s+", "", upper)
        pm = re.search(r"PH\+91([6-9]\d{9})", compact, re.IGNORECASE)
        if not pm:
            pm = re.search(r"PHONE\+91([6-9]\d{9})", compact, re.IGNORECASE)
        if not pm:
            pm = re.search(
                r"(?:PHONE|MOBILE|CELL)\s*[:\s]\+?91[-\s]?([6-9]\d{9})",
                upper,
            )
        if pm:
            phone = pm.group(1)

    return {
        "name": name,
        "address": "\n".join(addr_lines) if addr_lines else None,
        "phone": phone,
        "gstin": gstin,
        "pan": pan,
    }


# ─────────────────────────────────────────────────────────────────────────────
#  ITEMS TABLE
# ─────────────────────────────────────────────────────────────────────────────

_PART_KEYWORDS = [
    "PANEL", "PCB", "PWB", "BOARD", "DRUM", "BEARING", "MOTOR", "DISPLAY",
    "SCREEN", "SPEAKER", "CAMERA", "GLASS", "CABLE", "FILTER",
    "COMPRESSOR", "COIL", "FAN", "PUMP", "SWITCH", "REMOTE",
    "SERVICE CHARGE", "SERVICE CHARGES", "SERVICE CHAGRE", "LABOUR", "LABOR",
    "TRANSPORT", "TRANSPORTATION", "OPEN CELL", "MAIN PCB",
    "ASSEMBLY", "ASSEMPLY", "MODULE", "SPARE", "UP & DOWN",
    "MAIN BOARD", "POWER BOARD", "T-CON", "BACKLIGHT", "WIFI",
    "SERVICE FEE", "HOME SERVICE", "TRAVEL ALLOWANCE", "ALLOWANCE",
    "MOUNTED PWB", "FEE",
    # AC-specific parts
    "GAS CHARGING", "GAS FILLING", "EVAPORATOR", "EVAPORATER", "EVAP",
    "FIN & TUBE", "CONDENSER", "CAPACITOR", "THERMOSTAT", "DRAIN",
    "PCB MAIN", "OUTDOOR UNIT", "INDOOR UNIT", "REFRIGERANT",
    "REFLECTED SHEET",
]

# Phrases that indicate body-text (not table rows) — skip these
_BODY_TEXT_PHRASES = [
    "YOU ARE REQUESTED", "PLEASE BE INFORMED", "THIS HAS REFERENCE",
    "IN RESPONSE TO", "IN CASE YOU", "THANKING YOU", "YOURS FAITHFULLY",
    "YOURS TRULY", "WE DECLARE", "GOODS ONCE SOLD", "THE ABOVE ESTIMATE",
    "WOULD NEED TO DEPOSIT", "CARRY OUT THE REPAIRS", "ACTUAL COST",
    "COMPLETION OF THE REPAIRS", "DEFECTIVE AND NEED", "ESTIMATE GIVEN",
    "SPARE PARTS ARE CHARGED", "SUBJECT TO CHANGE", "CURRENT PRICES",
    "INFORM YOU FOR FURTHER", "COMPLETE THE JOB", "INCASE AFTER REPLACEMENT",
    "NOTE: INCASE", "NOTE: THE", "REITERATING OUR", "HOPE THE QUOTE",
    "WILL BE ACCEPTED", "KIND CONSIDERATION", "PLEASE FIND",
    "THANKING AND ASSURING", "THANKING YOU AND ASSURING",
]

_SKIP_PATTERNS = [
    r"^DESCRIPTION\b", r"^PART\s*(NO|DESC|CODE)", r"^S\.?\s*NO\b",
    r"^QUOTATION\b", r"^ESTIMATION\b", r"^DEAR\b",
    r"^TOTAL\b", r"^PARTS\s*TOTAL", r"^GRAND\s*TOTAL",
    r"^AMOUNT\b", r"^RUPEES\b", r"^NOTE\b", r"^THANK",
    r"^YOURS\b", r"^FAITHFUL", r"^AUTHORIS", r"^SIGNATURE\b",
    r"^DATE\s*[:\-]?", r"^SHIPPED\s*TO\b", r"^PARTY'?S\s*NAME\b",
    r"^PRODUCT\s*:?", r"^MODEL\s*:?", r"^SERIAL\s*:?", r"^D\.?\s*O\.?\s*P\s*:?",
    r"^JOB\s*NO\s*:?", r"^JOB\s*:?",
    r"^SERVICE\s*MANAGER", r"^FOR\s+[A-Z]", r"^BANK\b",
    r"^GSTIN\b", r"^DECLARATION\b", r"^IMPORTANT\b",
    r"^SUBJECT\b", r"^SUB[:\s]", r"^ITEM\b", r"^HSN\b",
    r"^SNO\b", r"^UNIT\b", r"^PRICE\b", r"^TAX\b", r"^QTY\b",
    r"^LABOUR\s*CHARGES\b", r"^PARTS\s*TOTAL\b",
    # Tax rows — these go to totals, not items
    r"^CGST\b", r"^SGST\b", r"^IGST\b", r"^UTGST\b", r"^CESS\b",
    r"^CGST\s*@", r"^SGST\s*@", r"^IGST\s*@", r"^UTGST\s*@",
    r"CGST\s*SERVICE", r"TOTAL\s*BILL\s*WITH",
    # Discount/adjustment rows
    r"^ROUND\s*OFF\b", r"^DISCOUNT\b",
    # Fee table header (Sony estimate format)
    r"^FEE\s*TYPE\b",
    # Summary lines (Sony estimate format)
    r"^ESTIMATE\s*VALUE\b", r"^TOTAL\s*SPARE\s*PARTS",
    r"^SUB\s*TOTAL\b", r"^NET\s*AMOUNT\b", r"^PAYABLE\b",
    r"^DISCOUNT[-\s]SPARE", r"^DISCOUNT\s*(TRANSPORTATION|TRAVEL|HOME|LABOR|DA)",
    r"^CESS\s*ON\s*GST",
    # Metadata / signatures
    r"^PREPARED\s*BY\b", r"^VERIFIED\s*BY\b", r"^SC\s*NAME\b",
    r"^REGD\s*OFF\b", r"^CIN\s*:", r"^FAX\b",
    r"^PREVIOUS\s*JOB", r"^ATTENDED\s*BY", r"^ACCESSORY",
    r"^CUSTOMER\s*COMPLAINT", r"^PLACE\s*OF\s*SUPPLY",
]


def _should_skip_line(line: str) -> bool:
    ul = line.upper()
    # Quotation line-items: model + serial on one row — not footer PRODUCT/MODEL block
    if ul.startswith("MODEL") and "SERIAL" in ul and "NO" in ul:
        return False
    for pat in _SKIP_PATTERNS:
        if re.match(pat, line, re.IGNORECASE):
            return True
    # Body text phrases
    if any(phrase in line.upper() for phrase in _BODY_TEXT_PHRASES):
        return True
    # Very long lines without numbers = prose/body text
    if len(line) > 100 and not re.search(r"\d{3,}", line):
        return True
    # PDF ligature codes like (cid:415) = body text from scanned PDF
    if "(CID:" in line.upper():
        return True
    return False


def _amounts_from_line(line: str) -> List[float]:
    """Extract all numeric amounts (1+ decimal places) from a single line.
    Also handles Indian '/-' suffix amounts like 25,080/- → 25080.0
    """
    results = []
    # Normalise /- suffix to .00 so it's treated as a decimal amount
    normalised = re.sub(r"([\d,]+)/-", lambda m: m.group(1) + ".00", line)
    for a in re.findall(r"(?<!\d)(\d{1,8}[.,]\d{1,4})(?!\d)", normalised):
        try:
            val = float(a.replace(",", ""))
            if val > 0:
                results.append(val)
        except ValueError:
            pass
    return results


def _int_amounts_from_line(line: str) -> List[float]:
    """Extract integer amounts >= 100 from a single line, excluding HSN/SAC codes.
    Also normalises '/-' suffix amounts (25,080/-) before scanning.
    """
    # Normalise /- suffix: "25,080/-" → "25080" so it's captured as integer
    normalised = re.sub(r"([\d,]+)/-", lambda m: m.group(1).replace(",", ""), line)
    results: List[float] = []
    for a in re.findall(r"\b(\d{3,7})\b", normalised):
        val = float(a)
        if val < 100:
            continue
        # Exclude HSN codes (6-8 digit starting with 85 or 99 — common categories)
        if re.match(r"^(85|99)\d{4,6}$", a):
            continue
        results.append(val)
    if results:
        return results

    # Fallback for OCR concatenation: "128870000008400" → extract substrings.
    for a in re.findall(r"\d{3,7}", normalised):
        val = float(a)
        if val < 100:
            continue
        if re.match(r"^(85|99)\d{4,6}$", a):
            continue
        # If OCR produces too-large fragments, ignore.
        if val > 5000000:
            continue
        results.append(val)

    return results


def _is_net_value_column_header_line(line: str) -> bool:
    """
    PDF quotations often use a row like 'SAC Qty Net Value' — contains NET VALUE
    but must not end the parts table (that would yield zero line items).
    """
    u = line.upper()
    if not re.search(r"\bNET\s+VALUE\b", u):
        return False
    if re.search(r"\d{4,}\.\d{2}", line):
        return False
    hdr = (
        "SAC", "HSN", "QTY", "RATE", "PRICE", "AMOUNT", "UNIT", "CODE",
        "INVOICE", "DESCRIPTION", "TAX",
    )
    hits = sum(1 for t in hdr if re.search(rf"\b{t}\b", u))
    return hits >= 2


def _hard_clean_item_desc(seg: str, pc: Optional[str], hsn: Optional[str]) -> str:
    """Main item row: strip part/HSN codes and invoice amount columns."""
    desc = seg.strip()
    desc = re.sub(r"^(\d{1,2})[\s\.\-]+", "", desc)
    if pc:
        desc = desc.replace(pc, " ")
    if hsn:
        desc = desc.replace(hsn, " ")
    desc = re.sub(r"(?<!\d)\d{1,8}[.,]\d{1,4}(?!\d)", "", desc)
    desc = re.sub(r"\b\d{1,2}%\b|\bIGST\b|\bCGST\b|\bSGST\b|\bUTGST\b|\bGST\b", "", desc, flags=re.I)
    desc = re.sub(r"\bNO\.?\b|\bNOS\b|\bUNIT\b|\bPCS\b|\bQTY\b|\bEA\b", "", desc, flags=re.I)
    desc = re.sub(r"\b\d{1,5}\b", "", desc)
    desc = re.sub(r"[/\-]{2,}", "", desc)
    desc = re.sub(r"%+", "", desc)
    desc = re.sub(r"\s{2,}", " ", desc).strip().strip("., -")
    return desc


def _soft_clean_item_desc_continuation(seg: str) -> str:
    """
    Rows between title and amount line (HSN-only, MODEL/SERIAL, size like 43\" TV).
    Do not strip digits inside model codes (TH-43MX750DX).
    """
    s = seg.strip()
    s = re.sub(r"^(\d{1,2})[\s\.\-]+", "", s)
    s = re.sub(r"\b(85[0-9]{4,6}|99[0-9]{4,6})\b", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,.;:-")
    if re.fullmatch(r"[\d\s]+", s or ""):
        return ""
    return s


def _extract_items(text: str) -> List[Dict[str, Any]]:
    upper = text.upper().replace("\r", "")

    # Pre-join hyphen-split lines: "FIN & TUBE EVAPORATER-\nCOMPLETE" → one line
    # A line ending with '-' that is NOT a known amount line gets merged with next line
    raw_lines = upper.splitlines()
    joined_lines = []
    i = 0
    while i < len(raw_lines):
        cur = raw_lines[i].strip()
        # If line ends with '-' and next line looks like a continuation (not a number/amount)
        if (cur.endswith("-") and i + 1 < len(raw_lines)):
            nxt = raw_lines[i + 1].strip()
            if nxt and not re.match(r"^\d[\d,\.]*$", nxt) and not re.match(r"^\d{1,2}\s", nxt):
                joined_lines.append(cur + nxt)
                i += 2
                continue
        joined_lines.append(cur)
        i += 1

    lines = [l for l in joined_lines if l]

    # Some photos/pdfs OCR me multiple table rows ek hi line me merge ho jaate
    # hain (e.g. "DUSPLAY PCB ... 775 ... SERVICE CHARGE ... 500 ...").
    # Panasonic repair estimate ke liye, `SERVICE CHARGE` around splitting
    # improves per-item amount extraction.
    split_lines: List[str] = []
    for l in lines:
        u = l.upper()
        if "SERVICE CHARGE" in u and ("PCB" in u or "PWB" in u or "DISPLAY" in u or "DUSPLAY" in u):
            m = re.search(r"(?is)(.*?)(SERVICE\s*CHARGE)(.*)", l)
            if m:
                before = m.group(1).strip()
                after = (m.group(2) + m.group(3)).strip()
                if before:
                    split_lines.append(before)
                if after:
                    split_lines.append(after)
                continue
        split_lines.append(l)
    lines = [s for s in split_lines if s]

    # ── Find table start (after header row) ──────────────────────────────────
    table_start = 0
    for i, line in enumerate(lines):
        if re.search(
            r"PART\s*(?:DESCRIPTION|NO|CODE)|"
            # Common header OCR: "PART NAME", "PART NAME Qty"
            r"PART\s*NAME(?:\s+QTY)?|"
            r"DESCRIPTION\s+(?:OF\s+)?(?:GOODS|PARTS|ITEM)|"
            r"S\.?\s*NO\s+(?:DESC|PART|HSN)|"
            r"SNO.*DESC|"
            r"S\.?\s*NO.*ITEM|"
            r"ITEM\s*(?:NAME|DESCRIPTION)|"
            r"DESCRIPTION\s*OF\s*GOODS|"
            # OCR-noisy header: "... DESCRIPTION ... PRICE ... (PRICE+TAX)"
            r"PRICE\s*.*TAX|TAX\s*.*PRICE|"
            r"(?:ESIPTION|ESTIPTION|DESCRIPTION).{0,25}PRICE|"
            r"HSN\s*/\s*DESCRIPTION",
            line
        ):
            table_start = i + 1
            break

    # ── Find table end (at first total/summary line or body-text boundary) ────────────
    table_end = len(lines)
    for i in range(table_start, len(lines)):
        if _is_net_value_column_header_line(lines[i]):
            continue
        liu = lines[i].upper()
        # Same as _should_skip_line: quotation rows embed MODEL + SERIAL before amounts
        if liu.startswith("MODEL") and "SERIAL" in liu and "NO" in liu:
            continue
        if re.search(
            r"(?:^|\b)(?:PARTS\s+TOTAL|TOTAL\s+AMOUNT|GRAND\s+TOTAL|"
            r"TOTAL\s+VALUE|TOTAL\s+INVOICE|TOTAL\s+BILL|NET\s+AMOUNT|PAYABLE|"
            # Panasonic repair estimate: stop before taxes/product footer
            r"NET\s+VALUE(?:\s+BEFORE\s+GST)?|"
            r"ROUND\s*OFF|"
            r"PRODUCT\s*:|MODEL\s*:|SERIAL\s*:|JOB\s*NO\s*:?"
            r"|D\.?\s*O\.?\s*P\s*:?"
            r"ESTIMATE\s+VALUE|ESTIMATION\s+VALUE|TOTAL\s+COST|BILL\s+AMOUNT|"
            r"AMOUNT\s+IN\s+WORDS|AMOUNT\s+IN\s+WORD|"
            r"^TOTAL\s*[\d:₹])",
            lines[i]
        ):
            table_end = i
            break

    search_lines = lines[table_start:table_end]

    items = []
    idx = 0

    while idx < len(search_lines):
        line = search_lines[idx]

        if _should_skip_line(line):
            idx += 1
            continue

        starts_with_num = bool(re.match(r"^(\d{1,2})[\s\.\-]", line))
        has_keyword = any(kw in line for kw in _PART_KEYWORDS)
        has_hsn = bool(re.search(r"\b(85[0-9]{4,6}|99[0-9]{4,6})\b", line))
        has_int_substring = bool(re.search(r"\d{3,7}", line))
        has_decimal_amount = bool(re.search(r"\b\d+\.\d{1,3}\b", line))
        is_service_row = bool(re.search(r"\b(LABOUR|LABOR|SERVICE\s*CHARGE|TRANSPORT)\b", line))

        # Some formats don't OCR well for table headers/sno,
        # but still include the HSN/SAC code on the item row.
        if not (starts_with_num or has_keyword or has_hsn or has_decimal_amount or has_int_substring):
            idx += 1
            continue
        # Skip very short lines (OCR artifacts like "ASSY", "NOS" on their own)
        if len(line) < 6:
            idx += 1
            continue

        # ── Part code & HSN detected early (needed for amount extraction) ────────
        part_code_early: Optional[str] = None
        hsn_code_early: Optional[str] = None
        # Priority 1: dash-based part codes (M8-32D6130-LPFY001, N012301-009571-001)
        pc_m_early = re.search(r"\b([A-Z][0-9A-Z]{1,}(?:-[A-Z0-9]{2,}){1,5})\b", line)
        if not pc_m_early:
            # Priority 2: no-dash part codes with 5+ alphanumeric chars (A5058884A)
            pc_m_early = re.search(r"\b([A-Z][0-9A-Z]{4,15})\b", line)
        if pc_m_early:
            cand = pc_m_early.group(1)
            if re.search(r"\d", cand) and re.search(r"[A-Z]", cand):
                part_code_early = cand
        hsn_m_early = re.search(r"\b(85[0-9]{4,6}|99[0-9]{4,6})\b", line)
        if hsn_m_early:
            hsn_code_early = hsn_m_early.group(1)

        # Strip part_code and HSN from the line so their digits don't fake amounts
        line_clean = line
        if part_code_early:
            line_clean = line_clean.replace(part_code_early, " ")
        if hsn_code_early:
            line_clean = line_clean.replace(hsn_code_early, " ")

        # Strip percentage patterns (e.g. "9.00%" → "") so tax rates aren't picked up as amounts
        line_for_amounts = re.sub(r"\b\d{1,3}\.\d{1,2}%", "", line_clean)
        line_for_amounts = re.sub(r"\b\d{1,2}%", "", line_for_amounts)

        # ── Amount extraction strategy ────────────────────────────────────────
        # Priority 1: amounts on THIS line (single-line format)
        dec = _amounts_from_line(line_for_amounts)
        ints = _int_amounts_from_line(line_for_amounts)

        total_amount: Optional[float] = None
        unit_price: Optional[float] = None
        tax_amount: Optional[float] = None
        tax_rate: Optional[float] = None
        # If total_amount is collected from lookahead lines, skip those consumed
        # lines so multi-line rows don't become multiple fake items.
        advance_idx: Optional[int] = None

        # FOC rows should stay zero and must NOT borrow amounts from lookahead lines
        if "FOC" in line_for_amounts:
            total_amount = 0.0
            unit_price = 0.0
            tax_amount = 0.0

        # Detect if the line has ANY decimal amounts at all (including 0.00)
        # This prevents 0-amount lines from bleeding into lookahead and stealing
        # amounts from adjacent items (critical for "Transportation Charge 0.00 9.00%..." format)
        line_has_any_decimal = bool(re.search(r"\b\d+\.\d+\b", line_for_amounts))

        if total_amount is None and dec:
            # Positive decimal amounts on same line — use them
            total_amount = dec[-1]
            if len(dec) >= 4 and abs(dec[0] - dec[1]) < 0.02:
                # "net net igst total" (quotation PDF)
                unit_price = dec[0]
                tax_amount = dec[2]
            elif len(dec) >= 3:
                unit_price = dec[0]
                tax_amount = dec[-2]
            elif len(dec) == 2:
                unit_price = dec[0]
        elif total_amount is None and line_has_any_decimal:
            # Line has decimal amounts but all are 0 — skip this item (e.g. "Transport 0.00")
            idx += 1
            continue
        elif total_amount is None and ints and not part_code_early:
            # Integer amounts only when no part-code (avoids part-code digit false matches)
            total_amount = ints[-1]
            if len(ints) >= 2:
                unit_price = ints[0]
        elif total_amount is None:
            # Priority 2: amounts on subsequent lines (Panasonic letter / multi-line format)
            # KEY RULE: stop when we hit a line that has a KEYWORD but NO amounts
            # (= next item's description line).  Collect all amounts up to that point.
            lookahead: List[float] = []
            lookahead_consumed_until: Optional[int] = None
            # Use only the invoice amount row for net/tax/total — not a mix of earlier lines
            invoice_row_decimals: Optional[List[float]] = None
            for j in range(idx + 1, min(idx + 8, len(search_lines))):
                nxt = search_lines[j]
                if _should_skip_line(nxt):
                    break
                # Row marker line (e.g. "2" before next item) often appears between
                # multi-line item blocks; stop if we've already collected amounts.
                if lookahead and re.match(r"^\d{1,2}\s*$", nxt.strip()):
                    break
                # Hard stop: footer/metadata lines sometimes contain date-years
                # (e.g. "D.O.P: 24/02/2024") which should not be treated as amounts
                # for the previous item.
                nxt_u = nxt.upper()
                hard = re.search(
                    r"^(?:PRODUCT\s*:|MODEL\s*:|SERIAL\s*:|D\.?\s*O\.?\s*P\s*:|JOB\s*NO\s*:?|NET\s+VALUE\b|ROUND\s*OFF\b|TOTAL\b)",
                    nxt,
                    flags=re.IGNORECASE,
                )
                if hard and not (nxt_u.startswith("MODEL") and "SERIAL" in nxt_u and "NO" in nxt_u):
                    break
                nxt_clean = nxt
                if part_code_early:
                    nxt_clean = nxt_clean.replace(part_code_early, " ")
                # Strip percentage patterns in lookahead lines too
                nxt_for_amounts = re.sub(r"\b\d{1,3}\.\d{1,2}%", "", nxt_clean)
                nxt_for_amounts = re.sub(r"\b\d{1,2}%", "", nxt_for_amounts)
                nxt_dec = _amounts_from_line(nxt_for_amounts)
                nxt_int = _int_amounts_from_line(nxt_for_amounts)
                nxt_has_kw = any(k in nxt for k in _PART_KEYWORDS)
                nxt_has_any_dec = bool(re.search(r"\b\d+\.\d+\b", nxt_for_amounts))
                nxt_has_pos_amt = bool(nxt_dec or nxt_int)
                # Stop if next line has keyword but no positive amounts (next item description)
                if nxt_has_kw and not nxt_has_pos_amt and len(nxt) >= 6:
                    break
                # Stop at 0-amount lines (prevents bleeding across fee rows)
                if nxt_has_any_dec and not nxt_has_pos_amt:
                    break
                lookahead.extend(nxt_dec if nxt_dec else nxt_int)
                if nxt_dec or nxt_int:
                    lookahead_consumed_until = j
                # Quotation / tax invoice row: all amounts on one line (don't blend with junk earlier)
                if len(nxt_dec) >= 3:
                    invoice_row_decimals = list(nxt_dec)
                    break

            if invoice_row_decimals:
                drow = invoice_row_decimals
                total_amount = drow[-1]
                if len(drow) >= 4 and abs(drow[0] - drow[1]) < 0.02:
                    unit_price = drow[0]
                    tax_amount = drow[2]
                elif len(drow) >= 4:
                    unit_price = drow[0]
                    tax_amount = drow[-2]
                elif len(drow) == 3:
                    unit_price = drow[0]
                    tax_amount = drow[1]
                elif len(drow) == 2:
                    unit_price = drow[0]
                if lookahead_consumed_until is not None:
                    advance_idx = lookahead_consumed_until + 1
            elif lookahead:
                total_amount = lookahead[-1]
                if len(lookahead) >= 2:
                    unit_price = lookahead[0]
                if lookahead_consumed_until is not None:
                    advance_idx = lookahead_consumed_until + 1

        if total_amount is None:
            idx += 1
            continue

        # Line index where rupee amounts were read (multi-line quotation rows)
        amount_line_idx = idx
        if advance_idx is not None:
            amount_line_idx = advance_idx - 1

        # ── Tax rate ──────────────────────────────────────────────────────────
        tax_ctx = " ".join(
            search_lines[idx : min(amount_line_idx + 1, len(search_lines))]
        )
        tax_m = re.search(r"\b(5|12|18|28)(?:\s*%|\s*(?:IGST|CGST|SGST|GST))", tax_ctx)
        if not tax_m:
            tax_m = re.search(r"\b(?:IGST|CGST|SGST|UTGST)\s*(5|12|18|28)\b", tax_ctx, re.I)
        if tax_m:
            tax_rate = float(tax_m.group(1))

        # ── Part code & HSN (reuse early-detected values) ────────────────────
        part_code: Optional[str] = part_code_early
        hsn_code: Optional[str] = hsn_code_early

        # Look-back: if part code not on this line, check 1-2 previous lines
        # (Sony format splits "A5058884A" onto its own line before "MOUNTED PWB")
        if not part_code and idx > 0:
            for look_back in range(1, min(3, idx + 1)):
                prev = search_lines[idx - look_back]
                # Prev line must look like a standalone code/stub (short, no keyword)
                if len(prev) > 40 or any(kw in prev for kw in _PART_KEYWORDS):
                    break
                pb_pc = re.search(r"\b([A-Z][0-9A-Z]{1,}(?:-[A-Z0-9]{2,}){1,5})\b", prev)
                if not pb_pc:
                    
                    pb_pc = re.search(r"\b([A-Z][0-9A-Z]{4,15})\b", prev)
                if pb_pc:
                    cand = pb_pc.group(1)
                    if re.search(r"\d", cand) and re.search(r"[A-Z]", cand):
                        part_code = cand
                        break

        # Look-ahead for HSN if not found on current line
        if not hsn_code:
            for look_ahead in range(1, min(4, len(search_lines) - idx)):
                nxt_hsn = search_lines[idx + look_ahead]
                hsn_match = re.search(r"\b(85[0-9]{4,6}|99[0-9]{4,6})\b", nxt_hsn)
                if hsn_match:
                    hsn_code = hsn_match.group(1)
                    break
                if any(kw in nxt_hsn for kw in _PART_KEYWORDS):
                    break

        # Never assign spare-part code to service/labour/transport rows
        if is_service_row:
            part_code = None

        # ── Description: all text rows for this line item (not merged with other SKUs) ──
        desc_chunks: List[str] = []
        if amount_line_idx > idx:
            first_d = _hard_clean_item_desc(search_lines[idx], part_code, hsn_code)
            if first_d:
                desc_chunks.append(first_d)
            for li in range(idx + 1, amount_line_idx):
                raw_li = search_lines[li]
                cont = _soft_clean_item_desc_continuation(raw_li)
                if cont:
                    desc_chunks.append(cont)
                else:
                    hm = re.search(r"\b(85[0-9]{4,6}|99[0-9]{4,6})\b", raw_li)
                    if hm:
                        desc_chunks.append(f"HSN/SAC {hm.group(1)}")
        else:
            one = _hard_clean_item_desc(line, part_code, hsn_code)
            if one:
                desc_chunks.append(one)

        desc = re.sub(r"\s{2,}", " ", " ".join(desc_chunks)).strip()

        if not desc or len(desc) < 3:
            idx += 1
            continue

        # ── Quantity ──────────────────────────────────────────────────────────
        qty = None
        qty_block = " ".join(
            search_lines[idx : min(amount_line_idx + 1, len(search_lines))]
        )
        qty_m = re.search(r"\b(\d+)\s*(?:NOS?|UNITS?|PCS|QTY|EA)\b", qty_block)
        if qty_m:
            qty = int(qty_m.group(1))
        else:
            # Fallback for table layouts where OCR doesn't reliably keep the
            # explicit "QTY" token but still prints the quantity as a small
            # integer in the row.
            #
            # We avoid treating the S.No or big money values as quantity by
            # using the "small ints (<= 99)" heuristic and taking the first
            # small int after the leading S.No (if present).
            # Prefer quantity immediately before a money-like token.
            m1 = re.search(r"\b(\d{1,3})\s+(?=\d{1,3}(?:,\d{3})*\/-)", qty_block)
            m2 = None
            if not m1:
                m2 = re.search(r"\b(\d{1,3})\s+(?=\d{1,3}(?:,\d{3})*\.\d{2})", qty_block)
            if m1:
                qty = int(m1.group(1))
            elif m2:
                qty = int(m2.group(1))
            else:
                # Last-resort: take small integers (<= 99) but avoid picking
                # split parts of money amounts like "20,070" (captures 20 and 070).
                nums = re.findall(r"\b\d{1,3}\b|\b\d{1,3}(?:,\d{3})+\b", qty_block)
                small = []
                for n in nums:
                    if "," in n:
                        continue
                    v = int(n)
                    if 0 < v <= 99:
                        small.append(v)
                sno_m = re.match(r"^\s*(\d{1,2})[\s\.\-]", line)
                if sno_m and small and small[0] == int(sno_m.group(1)):
                    small = small[1:]
                if small:
                    qty = small[0]

        items.append({
            "sno": len(items) + 1,
            "part_code": part_code,
            "hsn_sac": hsn_code,
            # Keep OCR casing (avoid .title() mangling model codes like TH-43MX750DX)
            "description": desc,
            # Each merged text row for this line item (UI / debugging — grows with more lines)
            "description_lines": list(desc_chunks),
            "quantity": qty,
            "unit_price": unit_price,
            "tax_rate": tax_rate,
            "tax_amount": tax_amount,
            "total_amount": total_amount,
        })
        idx = advance_idx if advance_idx is not None else (idx + 1)

    return items


# ─────────────────────────────────────────────────────────────────────────────
#  TOTALS
# ─────────────────────────────────────────────────────────────────────────────

def _extract_totals(text: str) -> Dict[str, Any]:
    # Normalise /- suffix before all amount searches: "28,260/-" → "28260.00"
    text = re.sub(r"([\d,]+)/-", lambda m: m.group(1).replace(",", "") + ".00", text)
    # OCR sometimes keeps "364/" without "-"; treat it as integer rupees.
    text = re.sub(r"([\d,]+)/(?=\s|[^\d])", lambda m: m.group(1).replace(",", "") + ".00", text)
    upper = text.upper()

    def find_amt(*patterns, flags=re.IGNORECASE | re.MULTILINE):
        for pat in patterns:
            m = re.search(pat, upper, flags)
            if m:
                val = _amt(m.group(1))
                if val and val > 0:
                    return val
        return None

    def find_last_amt(*patterns, flags=re.IGNORECASE | re.MULTILINE):
        last = None
        for pat in patterns:
            for m in re.finditer(pat, upper, flags):
                val = _amt(m.group(1))
                if val and val > 0:
                    last = val
        return last

    parts_total = find_amt(
        r"PARTS\s*TOTAL\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"PARTS\s*SUB\s*TOTAL\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*SPARE\s*PARTS\s*CHARGES?\s*[:\-]?\s*([\d,]+\.?\d*)",
    )
    labour = find_amt(
        r"LABOUR\s*CHARGES?\s+\d+\s+\d+\s+([\d,]+\.\d{2})",  # 1000 180 1180.00 -> 1180.00
        r"LABOUR\s*CHARGES?\s*(?:WITH\s*SERVICE\s*TAX)?\s*[:\-]?\s*([\d,]+\.\d{2})",
    )
    transport = find_amt(
        # Require the amount to be a decimal (not a quantity like "1")
        r"TRANSPORT(?:ATION)?\s*CHARGE[S]?\s*[:\-]?\s*([\d,]+\.\d{2})",
        r"TRANSPORT(?:ATION)?\s*CHARGE[S]?\s+\d*\s*([\d,]+\.\d{2})",
        r"UP\s*(?:&|AND)\s*DOWN[^\n]*([\d,]+\.\d{2})",
        # "Transportation 450.00" without CHARGE word (PDF3 format)
        r"^TRANSPORTATION\s+([\d,]+\.\d{2})",
        r"\bTRANSPORTATION\b[^A-Z\n]*([\d,]+\.\d{2})",
        # Integer-style rows: "Transportation charge 500 90 590" -> capture 590
        r"TRANSPORT(?:ATION)?\s*CHARGE[S]?\s+\d+\s+\d+\s+([\d,]+\.?\d*)",
        # Generic transportation row where "CHARGE" may appear on next line
        r"TRANSPORT(?:ATION)?[^\n]*\b\d+\s+\d+\s+([\d,]+\.?\d*)",
    )
    sub_total = find_amt(
        r"SUB\s*TOTAL\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"NET\s*VALUE\s*[:\-]?\s*([\d,]+\.?\d*)",
    )

    # Letter-style unified GST: "GST 18% 1314" / "GST @ 18% 1314" (OCR often misses IGST prefix)
    gst_rate_percent: Optional[int] = None
    total_gst_unified: Optional[float] = None
    gst_um = re.search(
        r"GST\s*(?:@\s*)?(\d{1,2})\s*%\s*([\d,]+\.?\d*)",
        upper,
        re.IGNORECASE,
    )
    if gst_um:
        try:
            gst_rate_percent = int(gst_um.group(1))
            total_gst_unified = _amt(gst_um.group(2))
        except (ValueError, TypeError):
            pass
    # OCR often puts the tax amount on the next line after "GST 18%"
    if gst_rate_percent is None or total_gst_unified is None:
        gst_head = re.search(r"\bGST\s*(?:@\s*)?(\d{1,2})\s*%", upper, re.IGNORECASE)
        if gst_head:
            try:
                rate = int(gst_head.group(1))
            except (ValueError, TypeError):
                rate = None
            if rate is not None:
                window = upper[gst_head.end() : gst_head.end() + 120]
                pt_guess = float(parts_total) if isinstance(parts_total, (int, float)) else None
                # First plausible rupee amount after the % (skip years, parts_total echo)
                for m_amt in re.finditer(r"\b([\d,]{3,6})\.?\d{0,2}\b", window):
                    val = _amt(m_amt.group(1))
                    if not val or not (50 <= val <= 500000):
                        continue
                    if 2000 <= val <= 2035:
                        continue
                    if pt_guess and abs(val - pt_guess) < 1.0:
                        continue
                    gst_rate_percent = gst_rate_percent or rate
                    total_gst_unified = total_gst_unified or val
                    break

    # For tax amounts: prefer patterns that capture the actual amount (with decimal),
    # not the tax rate (e.g. 18 from "IGST 18 2166.10")
    igst = find_amt(
        r"IGST\s+\d{1,2}\s+([\d,]+\.\d{2})",       # "IGST 18 2166.10" → 2166.10
        r"IGST\s*[:\-]\s*([\d,]+\.\d{2})",          # "IGST: 2166.10"
        r"IGST\s*(?:@\s*\d+\s*%)?\s*[:\-]?\s*([\d,]+\.?\d*)",
    )
    cgst = find_amt(
        r"CGST\s+\d{1,2}\s+([\d,]+\.\d{2})",
        r"CGST\s*[:\-]\s*([\d,]+\.\d{2})",
        r"CGST\s*(?:@\s*\d+\s*%)?\s*[:\-]?\s*([\d,]+\.?\d*)",
    )
    sgst = find_amt(
        r"SGST\s+\d{1,2}\s+([\d,]+\.\d{2})",
        r"SGST\s*[:\-]\s*([\d,]+\.\d{2})",
        r"SGST\s*(?:@\s*\d+\s*%)?\s*[:\-]?\s*([\d,]+\.?\d*)",
    )

    # If document only has "GST 18% <amt>" and no IGST/CGST/SGST rows, expose tax as IGST for callers.
    if igst is None and cgst is None and sgst is None and total_gst_unified:
        igst = total_gst_unified

    # Service charge: require decimal point to avoid matching partial number fragments
    service_charge = find_amt(
        r"SERVICE\s*CHARGE[S]?\s+\d*\s+([\d,]+\.\d{2})",  # "SERVICE CHARGE 1 590.00"
        r"SERVICE\s*CHARGE[S]?\s*[:\-]\s*([\d,]+\.\d{2})",
    )

    # Grand total: prefer the last matching footer token (some OCRs repeat
    # "TOTAL" near the table header, and the real grand total is at the end).
    grand_total = find_last_amt(
        r"GRAND\s*TOTAL\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"NET\s*(?:AMOUNT|VALUE|PAYABLE)\s*[:\-]?\s*([\d,]+\.?\d*)",
        # Estimate letters: "TOTAL WITH TAX 8614" / "TOTAL WITH TAX\n8614"
        r"TOTAL\s*WITH\s*TAX\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*INVOICE\s*AMOUNT[^A-Z]*([\d,]+\.?\d*)",
        r"TOTAL\s*BILL\s*WITH\s*TAX\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*AMOUNT\s*(?:TO\s*BE\s*PAID)?\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*COST\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"BALANCE\s*TO\s*BE\s*PAID\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*VALUE\s*(?:RS\.?)?\s*[:\-]?\s*([\d,]+\.?\d*)",
        # Sony Estimate: "Estimate Value\n8311.0" or "Estimate Value 8311.0"
        r"ESTIMATE\s*VALUE\s*\n?\s*([\d,]+\.?\d*)",
        # "Total Amount-: [words on same line]\n 13440" — amount on NEXT line
        r"TOTAL\s*AMOUNT[^\n]*\n\s*([\d,]+\.?\d*)",
        # Plain "TOTAL\n13440"
        r"^TOTAL\s*\n\s*([\d,]+\.?\d*)",
        # "TOTAL 13440" — not "PARTS TOTAL" / "SUB TOTAL" (those are sub-lines, not grand total)
        r"(?<!PARTS\s)(?<!SUB\s)\bTOTAL\b\s+([\d,]{4,}\.?\d{0,2})\b",
        # Estimate letter: "Total (Approximately) 8614" / "TOTAL APPROXIMATELY 8614"
        r"TOTAL\s*\(?\s*APPROXIMATELY\s*\)?\s*[:\-]?\s*([\d,]+\.?\d*)",
        r"APPROXIMATELY\s*[:\-]?\s*([\d,]{4,}\.?\d{0,2})\b",
    )

    # Extra fallback: estimate letters often include only a single cost figure
    # like "... total estimated covt for repair ... $364/ ...".
    if grand_total is None:
        m_cost = re.search(
            r"(?:COVT|COST|REPAIR|TOTAL\s+ESTIMATED)[^$]{0,120}\$\s*([\d,]+)\b",
            upper,
            re.IGNORECASE,
        )
        if m_cost:
            grand_total = _amt(m_cost.group(1))
        else:
            # Generic: first '$' amount.
            m_dollar = re.search(r"\$\s*([\d,]+)\b", upper)
            if m_dollar:
                grand_total = _amt(m_dollar.group(1))

    # Fallback 1: largest decimal amount > 500
    if not grand_total:
        all_dec = [
            float(a.replace(",", ""))
            for a in re.findall(r"[\d,]+\.\d{2}", text)
            if float(a.replace(",", "")) > 500
        ]
        if all_dec:
            grand_total = max(all_dec)

    # Fallback 2: standalone integers on their own lines — prefer the largest plausible
    # footer amount so we do not pick "7300" (parts) when "8614" (with tax) appears later.
    if not grand_total:
        cands: list[float] = []
        for line in text.splitlines():
            s = line.strip().replace(",", "")
            if re.match(r"^\d{4,7}$", s):
                val = float(s)
                if 1000 < val < 1000000:
                    cands.append(val)
        if cands:
            grand_total = max(cands)

    # Amount in words (prefer explicit "rupees" / "only" lines)
    amount_in_words = None
    for line in text.splitlines():
        u = line.upper().strip()
        if "RUPEES" in u or "RS" in u:
            if "ONLY" in u or any(w in u for w in ["THOUSAND", "LAKH", "HUNDRED"]):
                if 8 < len(u) < 220 and not re.match(
                    r"^(?:NOTE|PLEASE|YOU ARE|IN CASE|IMPORTANT|THANKING|THIS HAS)", u
                ):
                    amount_in_words = line.strip()
                    break
    if not amount_in_words:
        for line in text.splitlines():
            u = line.upper().strip()
            if any(w in u for w in ["THOUSAND", "LAKH", "HUNDRED", "ONLY"]):
                if 8 < len(u) < 200 and not re.match(
                    r"^(?:NOTE|PLEASE|YOU ARE|IN CASE|IMPORTANT|THANKING|THIS HAS)", u
                ):
                    amount_in_words = line.strip()
                    break

    # Cross-check: if we have sub_total and taxes, derive a grand total candidate.
    # This prevents cases where "TOTAL" matched the wrong summary number.
    try:
        sub_val = sub_total if isinstance(sub_total, (int, float)) else None
        cg = cgst if isinstance(cgst, (int, float)) else 0.0
        sg = sgst if isinstance(sgst, (int, float)) else 0.0
        ig = igst if isinstance(igst, (int, float)) else 0.0
        if sub_val and sub_val > 0:
            derived_gt = float(sub_val) + float(cg) + float(sg) + float(ig)
            if derived_gt > 0:
                if (grand_total is None) or abs(float(grand_total) - derived_gt) > max(5.0, derived_gt * 0.05):
                    grand_total = derived_gt
    except Exception:
        pass

    # Estimate letters: OCR often leaves grand_total equal to parts_total while "GST 18% <amt>" is present.
    # Recompute grand_total = taxable base + all tax components when current total clearly excludes tax.
    try:
        cg = float(cgst or 0)
        sg = float(sgst or 0)
        ig = float(igst or 0)
        tax_sum = cg + sg + ig
        pt = float(parts_total) if isinstance(parts_total, (int, float)) else 0.0
        base_for_gt: Optional[float] = None
        if isinstance(sub_total, (int, float)) and sub_total > 0:
            base_for_gt = float(sub_total)
        elif pt > 0:
            base_for_gt = pt + float(labour or 0) + float(service_charge or 0) + float(transport or 0)
        if base_for_gt and tax_sum > 0:
            expected_gt = base_for_gt + tax_sum
            gt_val = float(grand_total) if isinstance(grand_total, (int, float)) else None
            if gt_val is None or abs(gt_val - pt) < 1.0 or abs(gt_val - base_for_gt) < 0.01:
                if expected_gt > (gt_val or 0) + 0.5:
                    grand_total = expected_gt
    except Exception:
        pass

    return {
        "parts_total": parts_total,
        "labour_charges": labour,
        "service_charge": service_charge,
        "transportation_charges": transport,
        "sub_total": sub_total,
        "gst_rate_percent": gst_rate_percent,
        "total_gst": total_gst_unified,
        "igst": igst,
        "cgst": cgst,
        "sgst": sgst,
        "grand_total": grand_total,
        "amount_in_words": amount_in_words,
    }


# ─────────────────────────────────────────────────────────────────────────────
#  BANK DETAILS
# ─────────────────────────────────────────────────────────────────────────────

def _extract_bank_details(text: str) -> Dict[str, Any]:
    upper = text.upper()

    def _is_landmark_bank_of_baroda(name: str) -> bool:
        u = re.sub(r"\s+", " ", name.upper()).strip()
        if "AXIS" in u or "HDFC" in u or "ICICI" in u or "SBI " in u or "STATE BANK" in u:
            return False
        return bool(re.search(r"BANK\s+OF\s+BARODA|\bBARODA\b", u))

    bank_name = None

    # Quotation footer: "Bank Details: Axis Bank Ltd." (not address "Backside Bank of Baroda")
    m_bd = re.search(
        r"BANK\s*DETAILS?\s*[:\-=]\s*([A-Z0-9][A-Z0-9\s.&'\-]{2,80}?)"
        r"(?=\s*(?:\n|$|A/?C\.?\s*NO|ACC(?:OUNT)?\s*NO|IFSC|IFS\b|MICR|BRANCH|RAMNAGAR))",
        upper,
        re.IGNORECASE | re.MULTILINE,
    )
    if m_bd:
        cand = m_bd.group(1).strip().strip(".,;- ")
        if cand and not _is_landmark_bank_of_baroda(cand):
            bank_name = cand

    if not bank_name:
        bank_name = _first(
            r"BANK\s*NAME\s*[:\-=]\s*([A-Z][A-Z0-9\s.&'\-]{2,70}?)(?:\n|,|A/?C|IFSC|IFS|BRANCH|$)",
            upper,
        )
        if bank_name and _is_landmark_bank_of_baroda(bank_name):
            bank_name = None

    if not bank_name:
        bank_name = _first(
            r"BANK\s*[:\-=]\s*([A-Z][A-Z0-9\s.&'\-]{2,70}?)(?:\n|,|A/?C|IFSC|IFS|BRANCH|$)",
            upper,
        )
        if bank_name and _is_landmark_bank_of_baroda(bank_name):
            bank_name = None

    # Account number
    account_no = _first(
        r"(?:A/C\.?\s*NO\.?|ACCOUNT\s*(?:NO\.?|NUMBER)|A/C\.?)\s*[:\-.]?\s*([0-9]{8,18})",
        upper,
    )
    if not account_no:
        account_no = _first(r"A/C\.?\s*NO\.?\s*:?\s*([0-9]{8,18})", upper)

    # IFSC — many quotations print "IFS CODE:" (OCR drops F); allow spaces inside code
    ifsc = None
    for pat in [
        r"IFSC\s*(?:CODE)?\s*[:\-]?\s*([A-Z]{4}\s*0\s*[A-Z0-9]{6})\b",
        r"IFS\s*CODE\s*[:\-]?\s*([A-Z]{4}\s*0\s*[A-Z0-9]{6})\b",
        r"IFSC\s*[:\-]?\s*([A-Z]{4}\s*0\s*[A-Z0-9]{6})\b",
    ]:
        ifsc = _first(pat, upper)
        if ifsc:
            ifsc = re.sub(r"\s+", "", ifsc).upper()
            break
    if not ifsc:
        ifsc = _first(
            r"IFSC\s*(?:CODE)?\s*[:\-]?\s*([A-Z]{4}0[A-Z0-9]{6})",
            upper.replace(" ", ""),
        )
    if not ifsc:
        ifsc = _first(
            r"IFS\s*CODE\s*[:\-]?\s*([A-Z]{4}0[A-Z0-9]{6})",
            upper.replace(" ", ""),
        )

    pan = _first(
        r"PAN\s*(?:NO\.?)?\s*[:\-]?\s*([A-Z]{5}[0-9]{4}[A-Z])",
        upper.replace(" ", ""),
    )

    return {
        "bank_name": bank_name.title() if bank_name else None,
        "account_no": account_no,
        "ifsc_code": ifsc,
        "pan": pan,
    }


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN PARSER
# ─────────────────────────────────────────────────────────────────────────────

def parse_panasonic_repair_estimate(file_path: str) -> Dict[str, Any]:
    """
    Parse a Panasonic repair estimate/quotation from PDF or image.
    Returns a structured dict with all available fields.
    """
    # OCR entry: sometimes Windows long-path / WhatsApp images can fail on
    # `os.path.exists()` checks inside `ocr_engine.extract_text`.
    # Fallback: open via PIL and pass PIL.Image directly into OCR.
    try:
        raw_text = _ocr_extract(file_path)
    except ValueError:
        from PIL import Image

        def _open_image_for_ocr(p: str):
            # For Windows long paths, `os.path.exists()` / normal open can fail
            # even when the file is readable. Always try the \\?\ prefix variant.
            candidates = [p]
            if not p.startswith("\\\\?\\"):
                candidates.insert(0, "\\\\?\\" + p)
            last_err = None
            for cand in candidates:
                try:
                    img = Image.open(cand)
                    img.load()
                    return img
                except Exception as e:
                    last_err = e
            raise last_err or ValueError("Unable to open image for OCR")

        pil_img = _open_image_for_ocr(file_path)
        raw_text = _ocr_extract(pil_img)
    if not raw_text or not raw_text.strip():
        return _nullify_blanks({"detected": False, "reason": "Empty OCR output"})

    upper_text = raw_text.upper()

    # Document type
    if "QUOTATION" in upper_text:
        doc_type = "Quotation"
    elif "ESTIMATION" in upper_text:
        doc_type = "Estimation"
    elif "ESTIMATE" in upper_text:
        doc_type = "Repair Estimate"
    else:
        doc_type = "Repair Document"

    brand = _extract_brand(raw_text)
    model = _extract_model(raw_text)
    serial = _extract_serial(raw_text)

    # Collect all GSTINs to exclude from serial matching
    all_gstins = set(re.findall(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", upper_text))

    def _token_looks_like_gstin(tok: str) -> bool:
        u = tok.replace(" ", "").upper()
        return bool(re.match(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", u))

    # If serial not found via label, try known serial patterns (14-15 alphanumeric)
    if not serial:
        known_serials = re.findall(r"\b([0-9]{2}[A-Z]{2,6}[A-Z0-9]{6,12})\b", upper_text)
        for s in known_serials:
            if s in all_gstins:
                continue
            if _token_looks_like_gstin(s):
                continue
            if model and model.upper() in s:
                continue
            if len(s) in (14, 15):
                serial = s
                break

    # If "serial" is actually the GSTIN after the header line (short quotations often have no real serial).
    if serial:
        g_hdr_val = _gstin_after_label_from_text(raw_text)
        s_cmp = serial.replace(" ", "").upper()
        if g_hdr_val and s_cmp in (g_hdr_val, g_hdr_val + "P"):
            serial = None

    items = _extract_items(raw_text)
    # If OCR produced obvious junk rows (e.g. manager/phone lines) instead of
    # parts/fee table rows, keep only rows that contain known part/fee keywords.
    # Only apply this filter when at least one valid-looking row exists; otherwise
    # don't delete everything for partially read documents.
    has_valid_item = False
    for it in items:
        desc_u = (it.get("description") or "").upper()
        if any(kw.upper() in desc_u for kw in _PART_KEYWORDS):
            has_valid_item = True
            break
    if has_valid_item:
        items = [
            it
            for it in items
            if any(kw.upper() in (it.get("description") or "").upper() for kw in _PART_KEYWORDS)
        ]
    totals = _extract_totals(raw_text)
    bank = _extract_bank_details(raw_text)
    service_center = _extract_service_center(raw_text)
    g_labeled = _gstin_after_label_from_text(raw_text)
    if g_labeled:
        service_center = {**service_center, "gstin": g_labeled}
    elif not (service_center.get("gstin")):
        gm = re.search(
            r"\bGSTIN\s*[:\s]*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b",
            upper_text.replace(" ", ""),
        )
        if not gm:
            gm = re.search(
                r"\bGSTIN\s*[:\s]*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b",
                upper_text,
            )
        if gm:
            service_center = {**service_center, "gstin": gm.group(1)}
    customer_name = _extract_customer(raw_text)
    customer_address = _extract_customer_address(raw_text)
    customer_phone = _extract_customer_phone(raw_text)

    # If OCR couldn't read the parts/fee table, we may still have some junk
    # items produced from narrative lines. When grand_total exists but no
    # item looks like a real parts/fee row, clear items to keep output clean.
    if totals.get("grand_total") is not None and items:
        part_like = [
            it
            for it in items
            if any(kw.upper() in (it.get("description") or "").upper() for kw in _PART_KEYWORDS)
        ]
        if not part_like:
            items = []

    # If OCR table parsing failed completely but we still got grand_total,
    # synthesize the 3 typical quotation rows from numeric candidates.
    # (Layout: PANEL amount + Service Charges amount + Transport Charges amount)
    if (
        not items
        and totals.get("grand_total") is not None
        and totals.get("parts_total") is None
        and totals.get("service_charge") is None
        and totals.get("transportation_charges") is None
    ):
        # Normalize /- suffix: 20070/- → 20070.00
        tnorm = re.sub(
            r"([\d,]+)/-",
            lambda m: m.group(1).replace(",", "") + ".00",
            raw_text,
        )
        # Extract money-like decimals.
        cands: list[float] = []
        for m in re.finditer(r"\b([\d,]+)\.(\d{2})\b", tnorm):
            val = _amt(m.group(0))
            if isinstance(val, (int, float)) and val > 0:
                cands.append(float(val))
        # Deduplicate and filter by plausible range.
        gt = float(totals.get("grand_total") or 0)
        uniq = sorted({round(x, 2) for x in cands if x > 0 and x < gt + 1})
        uniq = [x for x in uniq if abs(x - gt) > 0.5 and x > 300]
        if len(uniq) >= 3:
            parts_total = max(uniq)
            rem = [x for x in uniq if x != parts_total]
            rem_sorted = sorted(rem)
            service_charge = rem_sorted[0]
            transportation_charges = rem_sorted[-1]
            if abs((parts_total + service_charge + transportation_charges) - gt) <= max(50.0, gt * 0.02):
                totals["parts_total"] = parts_total
                totals["service_charge"] = service_charge
                totals["transportation_charges"] = transportation_charges
                totals["labour_charges"] = service_charge
                items = [
                    {
                        "sno": 1,
                        "part_code": None,
                        "hsn_sac": None,
                        "description": "PANEL",
                        "description_lines": ["PANEL"],
                        "quantity": 1,
                        "unit_price": parts_total,
                        "tax_rate": None,
                        "tax_amount": None,
                        "total_amount": parts_total,
                    },
                    {
                        "sno": 2,
                        "part_code": None,
                        "hsn_sac": None,
                        "description": "SERVICE CHARGES",
                        "description_lines": ["SERVICE CHARGES"],
                        "quantity": 1,
                        "unit_price": service_charge,
                        "tax_rate": None,
                        "tax_amount": None,
                        "total_amount": service_charge,
                    },
                    {
                        "sno": 3,
                        "part_code": None,
                        "hsn_sac": None,
                        "description": "TRANSPORT CHARGES",
                        "description_lines": ["TRANSPORT CHARGES"],
                        "quantity": 1,
                        "unit_price": transportation_charges,
                        "tax_rate": None,
                        "tax_amount": None,
                        "total_amount": transportation_charges,
                    },
                ]

    # Fallback: if items table couldn't be parsed but parts_total is available,
    # return a single synthetic part line so UI doesn't show empty items.
    if not items and totals.get("parts_total") is not None:
        pt = totals.get("parts_total")
        items = [
            {
                "sno": 1,
                "part_code": None,
                "hsn_sac": None,
                "description": "PARTS",
                "quantity": 1,
                "unit_price": None,
                "tax_rate": None,
                "tax_amount": None,
                "total_amount": pt,
            }
        ]

    # Backfill totals from parsed items when explicit totals table is noisy/missing
    if not totals.get("transportation_charges"):
        for it in items:
            desc_u = (it.get("description") or "").upper()
            if not re.search(r"\bTRANSPORT(?:ATION)?\s*CHARGES?\b", desc_u):
                continue
            ta = it.get("total_amount")
            if isinstance(ta, (int, float)) and ta > 0 and ta < 1000000:
                totals["transportation_charges"] = ta
                break

    if not totals.get("service_charge"):
        for it in items:
            desc_u = (it.get("description") or "").upper()
            if not re.search(
                r"\bSERVICE\s*CHARGES?\b|\bLABOUR\s*CHARGES?\b|\bLABOR\s*CHARGES?\b",
                desc_u,
            ):
                continue
            ta = it.get("total_amount")
            if isinstance(ta, (int, float)) and ta > 0 and ta < 1000000:
                totals["service_charge"] = ta
                break

    if totals.get("parts_total") is None:
        # Only sum items that look like actual spare parts.
        # This prevents noisy OCR digits (date/phone/etc) from becoming huge parts_total.
        part_only_keywords = [
            kw
            for kw in _PART_KEYWORDS
            if not re.search(
                r"\b(SERVICE|LABOUR|LABOR|TRANSPORT)\b", kw, flags=re.IGNORECASE
            )
        ]

        part_sum: float = 0.0
        part_found = False
        for it in items:
            ta = it.get("total_amount")
            if ta is None or not isinstance(ta, (int, float)):
                continue
            desc_u = (it.get("description") or "").upper()
            if any(k in desc_u for k in ["SERVICE", "LABOUR", "LABOR", "TRANSPORT"]):
                continue
            if part_only_keywords and not any(kw.upper() in desc_u for kw in part_only_keywords):
                continue
            if ta <= 0 or ta >= 1000000:
                continue
            part_sum += float(ta)
            part_found = True
        if part_found and part_sum > 0:
            totals["parts_total"] = part_sum

    if totals.get("labour_charges") is None and totals.get("service_charge") is not None:
        totals["labour_charges"] = totals.get("service_charge")

    # Final fallback: if grand_total is missing, derive it from parsed item totals.
    # This helps when summary/footer keywords are noisy or OCR misses "TOTAL" labels.
    try:
        gt = totals.get("grand_total")
        if gt is None or (isinstance(gt, (int, float)) and gt == 0):
            # Avoid hallucinating totals from OCR noise rows (e.g. manager text,
            # phone lines) when the actual parts/fee table couldn't be read.
            item_amounts = []
            for it in items:
                ta = it.get("total_amount")
                if ta is None or not isinstance(ta, (int, float)):
                    continue
                if ta <= 0 or ta >= 10000000:
                    continue
                desc_u = (it.get("description") or "").upper()
                if not desc_u:
                    continue
                if not any(kw.upper() in desc_u for kw in _PART_KEYWORDS):
                    continue
                item_amounts.append(ta)
            if item_amounts:
                totals["grand_total"] = sum(item_amounts)
        else:
            # Never replace a tax-inclusive footer total with a lower sum of line items.
            pt = totals.get("parts_total")
            tax_sum = sum(
                float(x or 0)
                for x in (
                    totals.get("igst"),
                    totals.get("cgst"),
                    totals.get("sgst"),
                )
            )
            if (
                isinstance(gt, (int, float))
                and isinstance(pt, (int, float))
                and tax_sum > 0
                and abs(float(gt) - float(pt)) < 1.0
            ):
                totals["grand_total"] = float(pt) + tax_sum
    except Exception:
        pass

    # If we couldn't read a valid parts/fee table (no keyword-like rows),
    # don't expose OCR-noise rows as "items".
    if not has_valid_item and totals.get("grand_total") is None:
        items = []

    result = {
        "detected": True,
        "brand": brand,
        "document_type": doc_type,
        "document_number": _extract_document_number(raw_text),
        "service_request_id": _extract_service_request_id(raw_text),
        "date": _extract_date(raw_text),
        "service_center": service_center,
        "customer": {
            "name": customer_name,
            "address": customer_address,
            "phone": customer_phone,
        },
        "product": {
            "brand": brand,
            "type": _extract_product_type(raw_text),
            "model_number": model,
            "serial_number": serial,
        },
        "items": items,
        "totals": totals,
        "bank_details": bank,
    }
    result["designated_columns"] = _build_designated_columns_repair(result)
    return _nullify_blanks(result)
#example
