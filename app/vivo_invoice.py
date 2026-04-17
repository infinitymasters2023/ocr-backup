import os
import re
import logging

import cv2
import numpy as np
import pdfplumber
from paddleocr import PaddleOCR


# -----------------------
# INIT OCR ENGINE (singleton)
# -----------------------
logging.getLogger("ppocr").setLevel(logging.ERROR)

_ocr_engine = PaddleOCR(lang="en")


# -----------------------
# NORMALIZE
# -----------------------
def normalize_ocr_text(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"\(CID:\d+\)", "", text)        # strip OCR noise tags like (CID:13)
    text = re.sub(r"[|₹€©]", " ", text)
    text = re.sub(r"[ ]{2,}", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    text = text.replace(",", "")
    return text.upper().strip()


# -----------------------
# IMAGE PREPROCESS
# -----------------------
def preprocess_image(image_path: str) -> str:
    img  = cv2.imread(image_path)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    gray = cv2.convertScaleAbs(gray, alpha=1.5, beta=10)
    gray = cv2.fastNlMeansDenoising(gray)

    thresh = cv2.adaptiveThreshold(
        gray, 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        11, 2,
    )

    temp_path = image_path + "_processed.jpg"
    cv2.imwrite(temp_path, thresh)
    return temp_path


# -----------------------
# OCR IMAGE
# -----------------------
def ocr_image(image_path: str) -> str:
    processed = preprocess_image(image_path)

    try:
        lines = []

        result = _ocr_engine.ocr(processed)
        for page in result:
            if not page:
                continue
            for line in page:
                text = line[1][0]
                if text.strip():
                    lines.append(text.strip())

        result2 = _ocr_engine.ocr(image_path)
        for page in result2:
            if not page:
                continue
            for line in page:
                text = line[1][0]
                if text.strip():
                    lines.append(text.strip())

        return "\n".join(list(set(lines)))

    finally:
        if os.path.exists(processed):
            os.remove(processed)


# -----------------------
# OCR PDF
# -----------------------
def ocr_pdf(pdf_path: str) -> str:
    text_lines = []

    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):

            text = page.extract_text()
            if text and len(text.strip()) > 50:
                text_lines.append(text)
                continue

            img    = page.to_image(resolution=300)
            img_np = np.array(img.original)

            temp_path = f"temp_page_{i}.jpg"
            cv2.imwrite(temp_path, img_np)

            ocr_text = ocr_image(temp_path)
            text_lines.append(ocr_text)

            os.remove(temp_path)

    return "\n".join(text_lines)


# -----------------------
# MAIN OCR FUNCTION
# -----------------------
def extract_text(file_path: str) -> str:
    if file_path.lower().endswith(".pdf"):
        text = ocr_pdf(file_path)
    else:
        text = ocr_image(file_path)

    if not text.strip():
        raise Exception("Empty OCR output")

    return normalize_ocr_text(text)


def extract_invoice_header(text: str) -> dict:
    # ── Normalise ─────────────────────────────────────────────────────────────
    # Keep one version without commas (for matching) and work in UPPER.
    clean = re.sub(r"\n+", "\n", text.replace("\r", "").replace(",", "").upper())
    lines = clean.split("\n")

    # ── Helpers ───────────────────────────────────────────────────────────────
    def safe(pattern, src=None, flags=0):
        m = re.search(pattern, src or clean, flags)
        return m.group(1).strip() if m else None

    DATE_A   = r"\d{1,2}[-/][A-Z]{3,9}[-/]\d{2,4}"
    DATE_N   = r"\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"
    DATE_ANY = rf"(?:{DATE_A}|{DATE_N})"

    # ── IRN ───────────────────────────────────────────────────────────────────
    # IRN = 64-char hex; PDF often splits it across lines with a hyphen.
    def get_irn():
        m = re.search(r"IRN\s*[:\-]?\s*([A-F0-9a-f]{64})", clean, re.IGNORECASE)
        if m:
            return m.group(1).upper()
        for i, line in enumerate(lines):
            if re.match(r"^IRN\b", line, re.IGNORECASE):
                combined = ""
                for j in range(i, min(i + 3, len(lines))):
                    combined += re.sub(r"[^A-Fa-f0-9]", "", lines[j])
                    if len(combined) >= 64:
                        break
                if combined:
                    return combined[:64].upper() if len(combined) >= 64 else combined.upper()
        m = re.search(r"\b([A-F0-9a-f]{64})\b", clean, re.IGNORECASE)
        if m:
            return m.group(1).upper()
        return None

    # ── Ack No / Ack Date ─────────────────────────────────────────────────────
    def get_ack_no():
        return (
            safe(r"ACK(?:NOWLEDGEMENT)?\s*NO\.?\s*[:\-+\.]*\s*(\d{10,})")
            or safe(r"ACK\s*NO\.?\s*[:\-+\.]*\s*(\d{10,})")
        )

    def get_ack_date():
        for pat in [
            rf"ACK(?:NOWLEDGEMENT)?\s*DATE\s*[:\-]?\s*({DATE_A})",
            rf"ACK\s*DATE\s*[:\-]?\s*({DATE_A})",
            rf"ACK(?:NOWLEDGEMENT)?\s*DATE\s*[:\-]?\s*({DATE_N})",
            rf"ACK\s*DATE\s*[:\-]?\s*([\d\-A-Z]{{5,}})",
        ]:
            v = safe(pat)
            if v:
                return v
        return None





    def get_invoice_number():
        BLACKLIST = re.compile(
             r"FLOOR|ROAD|EMAIL|GSTIN|STATE|CIN|PLACE|CONSIGNEE|BUYER|E-WAY|EWAY|BILL",
            re.IGNORECASE,
        )

        # Pass 1: "Invoice No. AMCPL/25-26/1485" or "H/25-26/B2B/2697" inline
        m = re.search(
            r"INVOICE\s*NO\.?\s*[:\-]?\s*([A-Z]{1,}[A-Z0-9\/\-]{3,})",
            clean,
            re.IGNORECASE,
        )
        if m:
            val = m.group(1).strip()
            if not BLACKLIST.search(val):
                val = re.split(
                   r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
                   val,
                    flags=re.IGNORECASE,
                )[0].strip()
                if len(val) >= 3:
                    return val

        # Pass 2: scan each line — find label line, then look for value on same or next line
        for i, line in enumerate(lines):
            if re.search(r"\bINVOICE\s*NO\b", line, re.IGNORECASE):
                # Inline value — allow single-letter prefix (e.g. H/25-26/B2B/2697)
                m = re.search(
                    r"INVOICE\s*NO\.?\s*[:\-]?\s*([A-Z]{1,}[A-Z0-9\/\-]{2,})",
                    line,
                    re.IGNORECASE,
                )
                if m:
                    val = re.split(
                         r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
                        m.group(1),
                        flags=re.IGNORECASE,
                    )[0].strip()
                    if val and not BLACKLIST.search(val):
                        return val
                # Next-line value — allow single-letter prefix (e.g. H/25-26/B2B/2697)
                for j in range(i + 1, min(i + 3, len(lines))):
                    nxt = lines[j]
                    m = re.search(r"([A-Z]{1,}[0-9\/\-]{2,}[A-Z0-9\/\-]*)", nxt, re.IGNORECASE)
                    if m:
                        val = re.split(
                            r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
                            m.group(1),
                            flags=re.IGNORECASE,
                        )[0].strip()
                        if val and not BLACKLIST.search(val) and len(val) >= 5:
                            return val
                break
        return None

    def get_invoice_date():
        # Glued pattern: "Dated19-Jan-26" or "Dated 19-Jan-26"
        for pat in [
            rf"DATED\s*({DATE_A})",
            rf"DATED\s*({DATE_N})",
            rf"INVOICE\s*DATE\s*[:\-]?\s*({DATE_A})",
            rf"INVOICE\s*DATE\s*[:\-]?\s*({DATE_N})",
        ]:
            v = safe(pat)
            if v:
                return v

        # Value-row approach: the invoice number and date are on the SAME line.
        # Find the line that contains the invoice number value and extract the date from it.
        inv_no = get_invoice_number()
        if inv_no:
            for line in lines:
                if inv_no in line:
                    # Remove the invoice number itself, then find a date
                    remainder = line.replace(inv_no, " ").strip()
                    m = re.search(rf"({DATE_A})", remainder, re.IGNORECASE)
                    if m:
                        return m.group(1)
                    m = re.search(rf"({DATE_N})", remainder, re.IGNORECASE)
                    if m:
                        return m.group(1)

        # Standalone "Dated" label on its own line → next line has date
        for i, line in enumerate(lines):
            if re.match(r"^DATED$", line.strip(), re.IGNORECASE):
                if i + 1 < len(lines):
                    m = re.search(rf"({DATE_ANY})", lines[i + 1], re.IGNORECASE)
                    if m:
                        return m.group(1)

        # Fallback: "Dated" appears as a column header; its value is on the
        # same line as the invoice number value (right-column layout).
        # Scan all lines for a bare date that follows a line containing the invoice no.
        inv_no = get_invoice_number()
        if inv_no:
            for i, line in enumerate(lines):
                if inv_no in line:
                    # Check same line for a date after the invoice number
                    remainder = line[line.index(inv_no) + len(inv_no):]
                    m = re.search(rf"({DATE_ANY})", remainder, re.IGNORECASE)
                    if m:
                        return m.group(1)
                    # Check immediately adjacent lines (invoice no & date may be
                    # on consecutive lines in two-column OCR output)
                    for delta in range(1, 4):
                        if i + delta < len(lines):
                            m = re.search(rf"({DATE_ANY})", lines[i + delta], re.IGNORECASE)
                            if m:
                                return m.group(1)
                    break

        return None

    def get_seller():
        NAME_PAT = re.compile(
            r"([A-Z][A-Z &\.]{5,}"
            r"(?:PVT\.?\s*LTD|LLP|MOTORS|WORKS|GARAGE|AUTO"
            r"|ENTERPRISES|SOLUTIONS|ASSURANCE|MOBILE\s*CARE))",
            re.IGNORECASE,
        )

        # Right-col labels that may appear on the same line as left-col content
        RIGHT_STRIP = re.compile(
            r"\s*(?:INVOICE\s*NO|INVOICE\s*DATE|DATED|DELIVERY\s*NOTE"
            r"|MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO"
            r"|BUYER[\'S\s]*ORDER|DISPATCH\s*DOC|DISPATCHED|DESTINATION"
            r"|TERMS\s*OF\s*DELIVERY|OTHER\s*REFERENCES).*$",
            re.IGNORECASE,
        )

        STOP_PAT = re.compile(
            r"GSTIN|CIN|STATE\s*NAME|E[-\s]?MAIL|PHONE|CONSIGNEE|BUYER\b"
            r"|INVOICE\s*NO|DISPATCH|DELIVERY\s*NOTE|ACK\b|IRN\b",
            re.IGNORECASE,
        )

        # Find seller name (first company-like name in doc)
        name = None
        m = NAME_PAT.search(clean)
        if m:
            name = m.group(1).strip()

        # Seller-specific GSTIN/state/CIN/email: first occurrence in doc
        gstin = safe(r"GSTIN\/UIN\s*[:\-]?\s*([A-Z0-9]{15})")

        raw_state  = safe(r"STATE\s*NAME\s*[:\-]?\s*([A-Z]+(?:\s[A-Z]+)?)")
        state      = (
            re.sub(r"\s*CODE\s*$", "", raw_state, flags=re.IGNORECASE).strip()
            if raw_state
            else None
        )
        state_code = safe(r"CODE\s*[:\-]?\s*(\d{2})\b")
        cin        = safe(r"CIN\s*[:\-]?\s*([A-Z0-9]{21})")
        email      = safe(r"E[-\s]?MAIL\s*[:\-]?\s*([A-Z0-9@._\-]+)")
        phone      = safe(r"(?:PHONE|PH|MOB|MOBILE|TEL)\s*[:\-]?\s*([\d\s\-+()]{7,15})")

        # Address lines: between seller name line and first stop-keyword line
        address_lines = []
        if name:
            capture = False
            for line in lines:
                if name.upper() in line.upper() and not capture:
                    capture = True
                    continue
                if capture:
                    if STOP_PAT.search(line):
                        break
                    # Strip right-column content that bled onto this line
                    stripped = RIGHT_STRIP.sub("", line).strip()
                    # Also strip invoice-number values and date values that
                    # bleed in when OCR collapses two columns without labels
                    stripped = re.sub(
                        r"\b[A-Z]{1,4}[\/\-]\d{2,4}[\/\-][A-Z0-9\/\-]{3,}\b", "", stripped
                    ).strip()
                    stripped = re.sub(
                        r"\b\d{1,2}[-/][A-Z]{3,9}[-/]\d{2,4}\b"
                        r"|\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b",
                        "", stripped, flags=re.IGNORECASE
                    ).strip()
                    stripped = re.sub(r"\s{2,}", " ", stripped).strip()
                    if stripped:
                        address_lines.append(stripped)

        return {
            "name":      name,
            "address":   " ".join(address_lines) if address_lines else None,
            "gstin":     gstin,
            "state":     state,
            "stateCode": state_code,
            "cin":       cin,
            "email":     email,
            "phone":     phone,
        }

    def get_party_block(label_patterns):
        RIGHT_STRIP = re.compile(
            r"\s*(?:INVOICE\s*NO|INVOICE\s*DATE|DATED|DELIVERY\s*NOTE"
            r"|MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO"
            r"|BUYER[\'S\s]*ORDER|DISPATCH\s*DOC\s*NO|DISPATCHED\s*THROUGH"
            r"|DESTINATION|TERMS\s*OF\s*DELIVERY|OTHER\s*REFERENCES"
            r"|[0-9]{8,}\s*(?:DISPATCHED|DELIVERY|DESTINATION)"
            r"|\b\d{8,}\b.*$).*$",
            re.IGNORECASE,
        )

        SECTION_STOP = re.compile(
            r"^(CONSIGNEE|BUYER|BILL\s*TO|SHIP\s*TO|PLACE\s*OF\s*SUPPLY"
            r"|TERMS\s*OF\s*DELIVERY|SL[\.\s]*NO|SL\s+DESCRIPTION|S\.?\s*NO"
            r"|DESCRIPTION\s*OF|INVOICE\s*NO|ACK\b|IRN\b|HSN)",
            re.IGNORECASE,
        )

        for i, line in enumerate(lines):
            for pat in label_patterns:
                if re.search(pat, line, re.IGNORECASE):
                    name       = None
                    addr_parts = []
                    gstin      = None
                    state      = None
                    state_code = None

                    for j in range(i + 1, min(i + 14, len(lines))):
                        l = lines[j]

                        # GSTIN line
                        if re.search(r"GSTIN|UIN", l, re.IGNORECASE):
                            gm = re.search(r"([A-Z0-9]{15})", l)
                            if gm:
                                gstin = gm.group(1)
                            continue

                        # State / Code line
                        if re.search(r"STATE\s*NAME", l, re.IGNORECASE):
                            sm = re.search(
                                r"STATE\s*NAME\s*[:\-]?\s*([A-Z]+(?:\s[A-Z]+)?)",
                                l,
                                re.IGNORECASE,
                            )
                            if sm:
                                state = re.sub(
                                    r"\s*CODE\s*$", "", sm.group(1), flags=re.IGNORECASE
                                ).strip().upper()
                            cm = re.search(r"CODE\s*[:\-]?\s*(\d{2})\b", l)
                            if cm:
                                state_code = cm.group(1)
                            continue

                        # Stop at a new section
                        if SECTION_STOP.match(l.strip()):
                            break

                        # Strip right-column bleeding before using as address
                        stripped = RIGHT_STRIP.sub("", l).strip()
                        if stripped:
                            if not name:
                                name = stripped
                            else:
                                addr_parts.append(stripped)

                    if name or gstin:
                        return {
                            "name":      name,
                            "address":   " ".join(addr_parts) if addr_parts else None,
                            "gstin":     gstin,
                            "state":     state,
                            "stateCode": state_code,
                        }
        return {}

    # ── Place of Supply ───────────────────────────────────────────────────────
    place_of_supply = None
    m_pos = re.search(r"PLACE\s*OF\s*SUPPLY\s*[:\-]?\s*([A-Z]+)", clean, re.IGNORECASE)
    if m_pos:
        place_of_supply = m_pos.group(1).strip()

    # ── Reverse Charge ────────────────────────────────────────────────────────
    reverse_charge = safe(r"REVERSE\s*CHARGE\s*[:\-]?\s*(YES|NO|Y|N)")

    RC_LABELS = re.compile(
        r"(?:INVOICE\s*NO\.?|DATED|DELIVERY\s*NOTE(?:\s*DATE)?|"
        r"MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO\.?\s*(?:&|AND)?\s*DATE\.?|"
        r"OTHER\s*REFERENCES?|BUYER[\'S\s]*ORDER\s*NO\.?|"
        r"DISPATCH\s*DOC\s*NO\.?|DISPATCHED?\s*THROUGH|DESTINATION|"
        r"TERMS\s*OF\s*DELIVERY)",
        re.IGNORECASE,
    )

    def right_col_val(label_re, value_re=r"([A-Z0-9][A-Z0-9\/\-\.]{1,})"):
        """
        Find a right-column value for the given label.
        Returns None when the field is blank (label exists but no value).
        """
        for i, line in enumerate(lines):
            if not re.search(label_re, line, re.IGNORECASE):
                continue

            # --- Try to extract value INLINE after the label ---
            after = re.split(label_re, line, maxsplit=1, flags=re.IGNORECASE)
            if len(after) > 1:
                remainder = after[-1].strip()
                remainder = re.sub(r"^[:\-\.\s]+", "", remainder)
                remainder = RC_LABELS.split(remainder)[0].strip()
                if remainder:
                    m = re.match(r"^" + value_re, remainder, re.IGNORECASE)
                    if m and m.group(1).strip():
                        return m.group(1).strip()

            # --- Try value on the NEXT line ---
            if i + 1 < len(lines):
                nxt = lines[i + 1].strip()
                if RC_LABELS.match(nxt):
                    continue
                if re.search(
                    r"FLOOR|BUILDING|BRANCH|COMPLEX|ROAD|DELHI|PATNA|MUMBAI",
                    nxt,
                    re.IGNORECASE,
                ):
                    continue
                # Accept digits-only value
                m = re.match(r"^(\d{5,})\b", nxt)
                if m:
                    return m.group(1)
                # Accept invoice-style alphanumeric
                m = re.match(r"^([A-Z]{2,}[0-9\/\-]{2,}[A-Z0-9\/\-]*)", nxt, re.IGNORECASE)
                if m:
                    val = RC_LABELS.split(m.group(1))[0].strip()
                    if val:
                        return val
            break
        return None

    def get_dispatch_doc_no():
        v = right_col_val(r"DISPATCH\s*DOC\s*NO\.?", r"(\d{5,})")
        if v:
            return v
        # Direct scan: look for the number on the line after the label
        for i, line in enumerate(lines):
            if re.search(r"DISPATCH\s*DOC\s*NO", line, re.IGNORECASE):
                for j in range(i + 1, min(i + 3, len(lines))):
                    m = re.match(r"^(\d{5,})", lines[j].strip())
                    if m:
                        return m.group(1)
                # Also check if number is glued: "867792074308630Dispatched"
                m = re.search(r"(\d{8,})", line)
                if m:
                    return m.group(1)
        # Final fallback: any very long number near dispatch keywords
        m = re.search(r"DISPATCH[^\n]*?(\d{10,})", clean, re.IGNORECASE)
        if m:
            return m.group(1)
        # Standalone long number line between dispatch labels
        for i, line in enumerate(lines):
            if re.search(r"DISPATCH\s*DOC\s*NO", line, re.IGNORECASE):
                if i + 1 < len(lines):
                    m = re.match(r"^(\d{8,})", lines[i + 1])
                    if m:
                        return m.group(1)
        return None

    delivery_note      = right_col_val(r"DELIVERY\s*NOTE(?!\s*DATE)")
    mode_of_payment    = right_col_val(r"MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT", r"([A-Z][A-Z\s\/]+[A-Z])")
    reference_no_date  = right_col_val(r"REFERENCE\s*NO\.?\s*(?:&|AND)?\s*DATE\.?", r"([A-Z0-9][A-Z0-9\/\-\s\.]*[A-Z0-9])")
    buyer_order_no     = right_col_val(r"BUYER[\'S\s]*ORDER\s*NO\.?")
    dispatch_doc_no    = get_dispatch_doc_no()
    dispatched_through = right_col_val(r"DISPATCHED?\s*THROUGH", r"([A-Z][A-Z\s]+[A-Z])")
    destination        = right_col_val(r"\bDESTINATION\b", r"([A-Z][A-Z\s]+[A-Z])")
    terms_of_delivery  = right_col_val(r"TERMS\s*OF\s*DELIVERY", r"([A-Z\s\/]+[A-Z])")

    RC_KEYWORD = re.compile(
        r"^(DATED|MODE|OTHER|DESTINATION|DELIVERY|REFERENCE|DISPATCH)$",
        re.IGNORECASE,
    )

    def clean_rc(val):
        if val is None:
            return None
        if RC_KEYWORD.match(val.strip()):
            return None
        return val

    delivery_note      = clean_rc(delivery_note)
    mode_of_payment    = clean_rc(mode_of_payment)
    reference_no_date  = clean_rc(reference_no_date)
    buyer_order_no     = clean_rc(buyer_order_no)
    dispatched_through = clean_rc(dispatched_through)
    destination        = clean_rc(destination)
    terms_of_delivery  = clean_rc(terms_of_delivery)

    return {
        # ── e-Invoice ─────────────────────────────────────────────────────────
        "irn":     get_irn(),
        "ackNo":   get_ack_no(),
        "ackDate": get_ack_date(),

        # ── Invoice identity ──────────────────────────────────────────────────
        "invoiceNumber": get_invoice_number(),
        "invoiceDate":   get_invoice_date(),

        # ── Delivery / dispatch ───────────────────────────────────────────────
        "deliveryNote":       delivery_note,
        "modeOfPayment":      mode_of_payment,
        "referenceNoAndDate": reference_no_date,
        "buyerOrderNo":       buyer_order_no,
        "dispatchDocNo":      dispatch_doc_no,
        "dispatchedThrough":  dispatched_through,
        "destination":        destination,
        "termsOfDelivery":    terms_of_delivery,

        # ── Supply ────────────────────────────────────────────────────────────
        "placeOfSupply": place_of_supply,
        "reverseCharge": reverse_charge,

        # ── Parties ───────────────────────────────────────────────────────────
        "seller":    get_seller(),
        "consignee": get_party_block([
            r"CONSIGNEE\s*\(SHIP\s*TO\)",
            r"CONSIGNEE",
            r"SHIP\s*TO",
        ]),
        "buyer":     get_party_block([
            r"BUYER\s*\(BILL\s*TO\)",
            r"BUYER",
            r"BILL\s*TO",
        ]),
    }


# -----------------------
# HELPERS
# -----------------------
def is_service_charge_line(line: str) -> bool:
    return bool(
        re.search(r"SERVICE\s+CHARGE", line, re.IGNORECASE)
        and re.search(r"\b\d{6}\b", line)
        and re.search(r"\d+\.\d{2}", line)
    )


def normalize_part_code_ocr(code: str) -> str:
    if re.match(r"^51\d{4,8}$", code):
        return "54" + code[2:]
    return code


def normalize_amount(raw: str) -> float:
    if re.match(r"^\d+\.\d{2}$", raw):
        return float(raw)

    if re.match(r"^\d+\.\d{3,}$", raw):
        parts   = raw.split(".")
        decimal = parts.pop()
        integer = "".join(parts)
        return float(f"{integer}.{decimal[-2:]}")

    try:
        return float(raw)
    except Exception:
        return 0.0


def fix_broken_amount(value: float, description: str) -> float:
    if not value or value != value:
        return value
    if value >= 100:
        return value
    if 0 < value < 100 and "SERVICE CHARGE" not in description.upper():
        return round(value * 100000) / 100
    return value


# -----------------------
# EXTRACT INVOICE ITEMS
# ✅ NOS unit support — architecture unchanged
# -----------------------
UNIT_PATTERN = r"PCS|SET|NOS"


def extract_invoice_items(text: str) -> list:
    items = []

    lines = [
        l.strip()
        for l in text.replace("\r", "").replace("|", " ").replace(",", "").split("\n")
        if l.strip()
    ]

    buffer        = []
    sl_no         = 0
    in_item_table = False

    def is_table_header(line):
        return re.search(r"HSN[/\s-]*SAC", line, re.IGNORECASE) and (
            re.search(r"QTY|QUANT|QNT|QUANTITY", line, re.IGNORECASE)
            or re.search(r"AMOUNT|RATE", line, re.IGNORECASE)
        )

    def is_pricing_line(line):
        return (
            re.search(rf"\b\d+\.?\d*\s*({UNIT_PATTERN})\b", line, re.IGNORECASE)
            and (
                re.search(r"\d+\.\d{2}", line)
                or re.search(r"\d{3,}\.\d+", line)
            )
        )

    i = 0
    while i < len(lines):
        raw_line = lines[i]

        line = re.sub(rf"(\d)({UNIT_PATTERN})", r"\1 \2", raw_line, flags=re.IGNORECASE)
        line = re.sub(r"\(CID:\d+\)", "", line)   # strip OCR noise tags like (CID:13)
        line = re.sub(r"[()]", "", line)

        # 1️⃣ Detect table start
        if not in_item_table:
            if is_table_header(line):
                in_item_table = True
                buffer        = []
            else:
                if (
                    re.search(r"\b\d{4,8}\b", line)
                    and re.search(rf"\b\d+\.?\d*\s*({UNIT_PATTERN})\b", line, re.IGNORECASE)
                    and re.search(r"\d+\.\d{2}", line)
                ):
                    in_item_table = True
                    buffer        = []
            i += 1
            continue

        # 2️⃣ Service charge line
        if is_service_charge_line(line):
            sl_no    += 1
            hsn_match = re.search(r"\b\d{6}\b", line)
            amt_match = re.search(r"\d+\.\d{2}", line)

            if hsn_match and amt_match:
                amount = float(amt_match.group(0))
                items.append({
                    "slNo":        sl_no,
                    "description": "SERVICE CHARGE",
                    "partCode":    None,
                    "hsnSac":      hsn_match.group(0),
                    "quantity":    1,
                    "unit":        "PCS",
                    "rate":        amount,
                    "amount":      amount,
                    "imei":        None,
                })
            i += 1
            continue

        # ⛔ Stop conditions
        if (
            re.match(r"^IGST\b",                line, re.IGNORECASE)
            or re.match(r"^TOTAL\b",             line, re.IGNORECASE)
            or re.match(r"^AMOUNT\s+CHARGEABLE", line, re.IGNORECASE)
        ):
            break

        # 3️⃣ Description buffer
        if not is_pricing_line(line):
            if (
                not re.search(r"NO[\W]*\s*GOODS",        line, re.IGNORECASE)
                and not re.search(r"^GOODS\s+AND\s+SERVICES$", line, re.IGNORECASE)
                and not re.search(r"HSN[/\s-]*SAC",      line, re.IGNORECASE)
                and not re.search(r"^SL[\.\s]*NO\b",     line, re.IGNORECASE)
                and not re.search(r"^INVOICE\s*NO\.?$",  line, re.IGNORECASE)
                and not re.search(r"^DATED$",             line, re.IGNORECASE)
            ):
                buffer.append(line)
            i += 1
            continue

        # 4️⃣ Extract pricing — 3-path matching to handle Part No. column
        hsn_sac = quantity = unit = rate = amount = inline_part = None

        # Path A: HSN + PartNo + qty + unit  (invoice has a Part No. column)
        # e.g. "85177990  5437781  1.00 PCS  2966.10  PCS  2966.10"
        m = re.search(
            rf"(\d{{4,8}})\s+(\d{{4,10}})\s+(\d+\.?\d*)\s+({UNIT_PATTERN})\b",
            line, re.IGNORECASE,
        )
        if m:
            hsn_sac     = m.group(1)
            inline_part = m.group(2)          # Part No. from dedicated column
            quantity    = float(m.group(3))
            unit        = m.group(4).upper()
            rest        = line[m.end():]
            _amts       = re.findall(r"\d+\.\d{2}", rest)
            if len(_amts) >= 2:
                rate   = fix_broken_amount(normalize_amount(_amts[0]), " ".join(buffer))
                amount = fix_broken_amount(normalize_amount(_amts[1]), " ".join(buffer))
            elif len(_amts) == 1:
                rate = amount = fix_broken_amount(normalize_amount(_amts[0]), " ".join(buffer))

        # Path B: HSN + qty + unit + unit + amount  (two UNIT tokens)
        if not hsn_sac:
            m = re.search(
                rf"(\d{{4,8}})\s+(\d+\.?\d*)\s*({UNIT_PATTERN}).*?([\d.]+).*?({UNIT_PATTERN}).*?([\d.]+)",
                line, re.IGNORECASE,
            )
            if m:
                hsn_sac  = m.group(1)
                quantity = float(m.group(2))
                unit     = m.group(3).upper()
                rate     = fix_broken_amount(normalize_amount(m.group(4)), " ".join(buffer))
                amount   = fix_broken_amount(normalize_amount(m.group(6)), " ".join(buffer))

        # Path C: HSN + qty + unit + rate + amount  (short fallback)
        if not hsn_sac:
            m = re.search(
                rf"(\d{{4,8}})\s+(\d+\.?\d*)\s*({UNIT_PATTERN}).*?([\d.]+)\s+([\d.]+)",
                line, re.IGNORECASE,
            )
            if m:
                hsn_sac  = m.group(1)
                quantity = float(m.group(2))
                unit     = m.group(3).upper()
                rate     = fix_broken_amount(normalize_amount(m.group(4)), " ".join(buffer))
                amount   = fix_broken_amount(normalize_amount(m.group(5)), " ".join(buffer))

        if not hsn_sac or not amount:
            print("❌ ITEM DROPPED:", line)
            buffer = []
            i     += 1
            continue

        sl_no += 1

        line_description = re.sub(r"^\d+\s*\|?\s*", "", line)
        line_description = re.sub(r"\b\d{4,8}\b.*$", "", line_description).strip()

        # ✅ Unified description extraction — handles 3 OCR layouts:
        #   1. Single-line: entire description on same line as HSN/pricing
        #   2. Multi-line:  description split across lines BEFORE pricing line
        #   3. Partial:     some desc lines before + tail fragment on pricing line
        #
        # Clean sl-number prefix from buffer lines
        clean_buf = []
        for b in buffer:
            b = re.sub(r"^\d+\s*\|?\s*", "", b).strip()
            if b:
                clean_buf.append(b)

        # Discard line_description if it is only quantity/unit noise
        ld = line_description.strip()
        if re.match(rf"^[\d\s\.]*({UNIT_PATTERN})?[\d\s\.]*$", ld, re.IGNORECASE):
            ld = ""

        if clean_buf and ld:
            description = " ".join(clean_buf) + " " + ld   # Partial
        elif clean_buf:
            description = " ".join(clean_buf)               # Multi-line
        else:
            description = ld or line_description.strip()    # Single-line

        # Final safety
        if not description:
            description = line_description.strip()

        # Rate fallback
        if not rate:
            rate = amount

        # ✅ Clear buffer AFTER using it
        buffer = []

        # Part code detection
        # Priority 1: inline_part captured from dedicated Part No. column (Path A)
        # Priority 2: scan inline numbers on the pricing line
        # Priority 3: next line is a standalone part number
        candidate_part = inline_part  # already set by Path A, else None

        if not candidate_part:
            inline_parts = re.findall(r"\b\d{6,10}\b", line)
            for p in inline_parts:
                if p != hsn_sac:
                    candidate_part = p
                    break

        if not candidate_part:
            for j in range(1, 4):
                if i + j >= len(lines):
                    break
                next_line = lines[i + j]
                m = re.match(r"^\d{6,10}$", next_line)
                if m and m.group(0) != hsn_sac:
                    candidate_part = m.group(0)
                    i += j
                    break

        part_code = normalize_part_code_ocr(candidate_part) if candidate_part else None

        items.append({
            "slNo":        sl_no,
            "description": description,
            "partCode":    part_code,
            "hsnSac":      hsn_sac,
            "quantity":    quantity,
            "unit":        unit,
            "rate":        rate,
            "amount":      amount,
            "imei":        None,
        })

        i += 1

        # ✅ Collect description continuation lines AND IMEI that appear AFTER
        # the pricing line (e.g. "X200 FE Blue PD2465CF" / "(SH)" / "869540077640758").
        # Stop at the next pricing line, stop keyword, or section boundary.
        cont_parts = []
        while i < len(lines):
            nxt = lines[i]
            nxt_clean = re.sub(r"\(CID:\d+\)", "", nxt).strip()
            nxt_clean = re.sub(r"[()]", "", nxt_clean).strip()

            # Stop conditions
            if re.match(r"^(IGST|TOTAL|AMOUNT\s+CHARGEABLE|LABOUR|OUTPUT|REMARKS|DECLARATION)", nxt_clean, re.IGNORECASE):
                break
            if is_pricing_line(nxt_clean):
                break
            if re.match(r"^\d{4,8}$", nxt_clean):     # standalone HSN
                break

            # ── IMEI detection (15-digit bare OR labeled "IMEI:...") ──────
            # Must check BEFORE the letter-check so bare numeric IMEI isn't skipped
            imei_m = re.search(r"IMEI\s*[:\-]?\s*(\d{15})", nxt_clean, re.IGNORECASE)
            if imei_m:
                items[-1]["imei"] = imei_m.group(1)
                i += 1
                continue
            if re.match(r"^\d{15}$", nxt_clean):
                items[-1]["imei"] = nxt_clean
                i += 1
                continue

            # Accept if it looks like product text (letters, model numbers)
            if nxt_clean and re.search(r"[A-Z]{2,}", nxt_clean, re.IGNORECASE):
                # Reject header/label lines
                if not re.search(
                    r"NO[\W]*\s*GOODS|^GOODS\s+AND\s+SERVICES$|^HSN|^SL[\.\s]*NO\b"
                    r"|^INVOICE\s*NO|^DATED$|GSTIN|STATE\s*NAME",
                    nxt_clean, re.IGNORECASE
                ):
                    cont_parts.append(nxt_clean)
                    i += 1
                    continue
            break

        if cont_parts:
            items[-1]["description"] = items[-1]["description"] + " " + " ".join(cont_parts)

    return items


# -----------------------
# INVOICE TOTALS
# ✅ Added NOS to grand total unit pattern
# -----------------------
def extract_invoice_totals(text: str) -> dict:
    clean = text.replace(",", "").upper()

    grand_total_match = re.search(
        rf"TOTAL\s+\d+\.?\d*\s*({UNIT_PATTERN})\s+ *(\d+\.\d{{2}})", clean
    )
    grand_total = float(grand_total_match.group(2)) if grand_total_match else None

    # Fallback: last bold-looking total line
    if not grand_total:
        m = re.search(r"TOTAL\b[^\n]*?(\d+\.\d{2})\s*$", clean, re.MULTILINE)
        if m:
            grand_total = float(m.group(1))

    tax_match  = re.search(r"IGST\s+(\d+\.\d{2})", clean)
    tax_amount = float(tax_match.group(1)) if tax_match else None

    sub_total_match = re.search(r"TOTAL\s+(\d+\.\d{2})\s+18%", clean)
    sub_total       = float(sub_total_match.group(1)) if sub_total_match else None

    # Amount in words — first "INR ... Only" = grand total in words
    # Tax amount in words — second "INR ... Only" = tax in words
    all_inr             = re.findall(r"INR\s+[A-Z\s]+?\s+ONLY", clean)
    amount_in_words     = all_inr[0].strip() if len(all_inr) >= 1 else None
    tax_amount_in_words = all_inr[1].strip() if len(all_inr) >= 2 else None

    return {
        "subTotal":         sub_total,
        "taxAmount":        tax_amount,
        "grandTotal":       grand_total,
        "amountInWords":    amount_in_words,
        "taxAmountInWords": tax_amount_in_words,
    }


# -----------------------
# HSN TAX TABLE
# ✅ Captures HSN, Taxable Value, Rate%, IGST Amount, Total Tax Amount
# -----------------------
def extract_hsn_tax_table(text: str) -> list:
    rows  = []
    clean = re.sub(r"\n+", "\n", text.replace(",", "").replace("\r", "").upper())

    # Standard: 85177990  4661.02  18%  838.98  [total tax col]
    pattern_full = re.compile(
        r"(\d{4,8})\s+(\d+\.\d{2})\s+(\d{1,2}%?)\s+(\d+\.\d{2})\s+(\d+\.\d{2})"
    )
    for m in pattern_full.finditer(clean):
        rows.append({
            "hsnSac":         m.group(1),
            "taxableValue":   float(m.group(2)),
            "taxRate":        int(m.group(3).replace("%", "")),
            "igstAmount":     float(m.group(4)),
            "totalTaxAmount": float(m.group(5)),
        })

    # Fallback: 85177990  4661.02  18%  838.98  (no separate total col)
    if not rows:
        pattern_short = re.compile(r"(\d{4,8})\s+(\d+\.\d{2})\s+(18%?)\s+(\d+\.\d{2})")
        for m in pattern_short.finditer(clean):
            rows.append({
                "hsnSac":         m.group(1),
                "taxableValue":   float(m.group(2)),
                "taxRate":        18,
                "igstAmount":     float(m.group(4)),
                "totalTaxAmount": float(m.group(4)),
            })

    return rows


def extract_invoice_footer(text: str) -> dict:
    clean    = re.sub(r"\n+", "\n", text.replace("\r", "").upper())
    clean    = re.sub(r"\(CID:\d+\)", "", clean)   # strip OCR noise tags
    clean_nc = clean.replace(",", "")
    lines_raw = clean.split("\n")

    def safe(pattern, src=None):
        m = re.search(pattern, src or clean_nc)
        return m.group(1).strip() if m else None

    # ── PAN ───────────────────────────────────────────────────────────────────
    pan = (
        safe(r"COMPANY[\'S\s]*PAN\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])")
        or safe(r"\bPAN\b\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])")
    )

    # ── Bank details — extract from single line each ───────────────────────
    def line_val(label_re, val_re=r"(.+)$"):
        """Find label in a line; return the value on the same line only."""
        for line in lines_raw:
            m = re.search(label_re + r"\s*[:\-]?\s*" + val_re, line, re.IGNORECASE)
            if m:
                val = m.group(1).strip().rstrip(".")
                return val if val else None
        return None

    account_holder = line_val(
        r"A[/\s]*C\s*HOLDER[\'S\s]*NAME",
        r"([A-Z][A-Z\s&\.]{4,}(?:PVT\.?\s*LTD|LLP|MOTORS|WORKS|GARAGE|ENTERPRISES|SOLUTIONS|MOBILE\s*CARE|AFFRICATE[A-Z\s]*))",
    ) or line_val(r"ACCOUNT\s*HOLDER[\'S\s]*NAME", r"([A-Z][A-Z\s&\.]{4,})")

    bank_name = line_val(
        r"BANK\s*NAME",
        r"([A-Z][A-Z\s&\.]{2,}(?:BANK|FINANCIAL|FINSERV|BANK[A-Z\s]*))",
    ) or line_val(r"\bBANK\b", r"([A-Z][A-Z\s]+(?:BANK|FINANCIAL))")

    account_no = (
        safe(r"A[/\s]*C\s*NO\.?\s*[:\-]?\s*(\d{9,18})")
        or safe(r"ACCOUNT\s*(?:NUMBER|NO)\.?\s*[:\-]?\s*(\d{9,18})")
    )

    # IFSC: standard format is 4 alpha + 0 + 6 alphanumeric  e.g. HDFC0000186
    ifsc_code = (
        safe(
            r"(?:BRANCH\s*(?:&|AND)?\s*)?IFS[C]?\s*CODE\s*[:\-]?\s*(?:[A-Z0-9\s\(\)&]+&\s*)?([A-Z]{4}0[A-Z0-9]{6})",
            clean_nc,
        )
        or safe(r"\b([A-Z]{4}0[A-Z0-9]{6})\b", clean_nc)
    )

    branch = line_val(
        r"BRANCH\s*(?:&|AND)?\s*IFS[C]?\s*CODE",
        r"([A-Z0-9\s\(\)]+?)(?:\s*&\s*[A-Z]{4}0[A-Z0-9]{6}|$)",
    )

    # ── Remarks — collect ALL lines after label until a stop section ─────
    remarks = None
    for i, line in enumerate(lines_raw):
        # Label-only line: "Remarks:" with nothing after
        if re.match(r"^REMARKS?\s*[:\-]?\s*$", line.strip(), re.IGNORECASE):
            remark_lines = []
            for j in range(i + 1, len(lines_raw)):
                val = lines_raw[j].strip()
                if not val:
                    continue
                if re.search(r"COMPANY|PAN\b|BANK|DECLARATION|AUTHORIS", val, re.IGNORECASE):
                    break
                remark_lines.append(val)
            if remark_lines:
                remarks = " | ".join(remark_lines)
            break
        # Inline value: "Remarks: MWINKL..."
        m = re.match(r"^REMARKS?\s*[:\-]?\s*(.+)$", line.strip(), re.IGNORECASE)
        if m:
            remark_lines = [m.group(1).strip()]
            for j in range(i + 1, len(lines_raw)):
                val = lines_raw[j].strip()
                if not val:
                    continue
                if re.search(r"COMPANY|PAN\b|BANK|DECLARATION|AUTHORIS", val, re.IGNORECASE):
                    break
                remark_lines.append(val)
            remarks = " | ".join(remark_lines)
            break
            
    # ── Declaration — first sentence only (cap at 150 chars) ──────────────
    declaration = None
    for i, line in enumerate(lines_raw):
        if re.search(r"\bDECLARATION\b", line, re.IGNORECASE):
            m = re.search(r"DECLARATION\s*[:\-]?\s*(.{10,})", line, re.IGNORECASE)
            if m:
                declaration = m.group(1).strip()[:150]
            elif i + 1 < len(lines_raw):
                declaration = lines_raw[i + 1].strip()[:150]
            break

    return {
        "pan": pan,
        "bankDetails": {
            "accountHolder": account_holder,
            "bankName":      bank_name,
            "accountNo":     account_no,
            "ifscCode":      ifsc_code,
            "branch":        branch,
        },
        "remarks":     remarks,
        "declaration": declaration,
    }


# -----------------------
# MULTILINE ITEM FALLBACK
# ✅ NOS support — architecture unchanged
# -----------------------
def extract_items_multiline(text: str) -> list:
    items = []
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    sl_no = 0

    for i in range(len(lines)):
        line = lines[i]

        if re.match(r"^\d{6,8}$", line):
            hsn         = line
            description = lines[i - 1] if i > 0 else "UNKNOWN"
            qty         = 1
            rate        = None
            amount      = None

            for j in range(i, min(i + 6, len(lines))):
                l = lines[j]

                if re.search(rf"\b({UNIT_PATTERN})\b", l, re.IGNORECASE):
                    m = re.search(r"(\d+\.?\d*)", l)
                    if m:
                        qty = float(m.group(1))

                nums = re.findall(r"\d+\.\d{2}", l)
                if nums:
                    if not rate:
                        rate = float(nums[0])
                    elif not amount:
                        amount = float(nums[-1])

            if amount:
                sl_no += 1
                items.append({
                    "slNo":        sl_no,
                    "description": description,
                    "hsnSac":      hsn,
                    "quantity":    qty,
                    "unit":        "NOS",
                    "rate":        rate,
                    "amount":      amount,
                    "partCode":    None,
                    "imei":        None,
                })

    return items


# -----------------------
# QR CODE DECODER
# Decodes the GST e-Invoice QR (signed JWT / JSON payload)
# PDF path  → rendered at 300 DPI via pypdfium2 (recommended, works reliably)
# Image path → tried directly; requires min 300 DPI capture to succeed
# -----------------------
def _try_decode_qr_image(gray: np.ndarray, qr_det) -> str | None:
    """
    Try to decode a QR code from a grayscale numpy image.
    Attempts: raw gray, QR-region crop (top-right), Otsu binary on both.
    Returns raw string data if decoded, else None.
    """
    h, w = gray.shape

    candidates = [
        ("full_gray",   gray),
        # GST e-Invoice QR is always in the top-right corner
        ("qr_region",   gray[:int(h * 0.4), int(w * 0.5):]),
    ]
    # Add Otsu-binarised versions of each
    for name, region in list(candidates):
        _, th = cv2.threshold(region, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        candidates.append((name + "_thresh", th))

    for _, candidate in candidates:
        data, _, _ = qr_det.detectAndDecode(candidate)
        if data:
            return data

    return None


def _parse_qr_data(raw: str) -> dict:
    """
    Parse the raw QR string.
    GST e-Invoice QR = JWT (header.payload.signature).
    Payload is base64url-encoded JSON with invoice fields.
    If the decoded payload contains a nested 'data' key that is itself a
    JSON string, it is parsed and merged into the top-level dict.
    """
    import base64, json

    parts = raw.split(".")
    if len(parts) == 3:
        try:
            padded  = parts[1] + "=" * (4 - len(parts[1]) % 4)
            decoded = base64.urlsafe_b64decode(padded)
            result  = json.loads(decoded)

            # ── Unwrap nested "data" JSON string ─────────────────────────
            if isinstance(result.get("data"), str):
                try:
                    nested = json.loads(result["data"])
                    if isinstance(nested, dict):
                        result.pop("data")
                        result.update(nested)
                except (json.JSONDecodeError, ValueError):
                    pass

            return result
        except Exception:
            pass
    try:
        return json.loads(raw)
    except Exception:
        return {"raw": raw}

def decode_invoice_qr(file_path: str) -> dict | None:
    
    try:
        import pypdfium2 as pdfium

        qr_det = cv2.QRCodeDetector()

        if file_path.lower().endswith(".pdf"):
            # ── PDF path: render each page at 300 DPI ────────────────────
            doc = pdfium.PdfDocument(file_path)

            for page_idx in range(min(len(doc), 2)):
                page   = doc[page_idx]
                scale  = 300 / 72           # 300 DPI (PDF native unit = 72 pt)
                bitmap = page.render(scale=scale, rotation=0)
                pil_img = bitmap.to_pil()
                img_np  = np.array(pil_img)

                # Convert to BGR/gray for OpenCV
                if img_np.ndim == 3 and img_np.shape[2] == 4:
                    img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGBA2BGR)
                else:
                    img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)

                gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
                raw  = _try_decode_qr_image(gray, qr_det)
                if raw:
                    doc.close()
                    return _parse_qr_data(raw)

            doc.close()
            return None

        else:
            # ── Image path: use directly (must be high-res) ───────────────
            img = cv2.imread(file_path)
            if img is None:
                return None
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            raw  = _try_decode_qr_image(gray, qr_det)
            return _parse_qr_data(raw) if raw else None

    except Exception:
        return None


# -----------------------
# MAIN INVOICE PARSER
# ✅ Now includes footer (PAN, bank) and QR data in output
# -----------------------
def parse_invoice_dynamic(file_path: str):
    try:
        raw_text = extract_text(file_path)

        if not raw_text:
            return {"detected": False, "reason": "Empty OCR"}

        if "INVOICE" not in raw_text:
            return {"detected": False, "reason": "Not an invoice"}

        header = extract_invoice_header(raw_text)
        items = extract_invoice_items(raw_text)
        totals = extract_invoice_totals(raw_text)
        tax = extract_hsn_tax_table(raw_text)
        footer = extract_invoice_footer(raw_text)

        # ── IMEI from remarks → assign to first item without IMEI ────────────────

        remarks_text = footer.get("remarks") or ""
        imei_in_remarks = re.search(r"\b(\d{15})\b", remarks_text)

        if imei_in_remarks:
            imei_val = imei_in_remarks.group(1)
            for item in items:
                if not item.get("imei"):
                    item["imei"] = imei_val
                    break
            # Remove IMEI entry from remarks so it's not duplicated
            footer["remarks"] = re.sub(r"\s*\|?\s*IMEI\s*[:\-]?\s*\d{15}", "", remarks_text).strip(" |").strip()

        # ── IMEI from raw text → final fallback if still no IMEI on any item ─────
        if not any(item.get("imei") for item in items):
            imei_in_text = re.search(r"IMEI\s*[:\-]?\s*(\d{15})", raw_text, re.IGNORECASE)
            if imei_in_text:
                for item in items:
                    if not item.get("imei"):
                        item["imei"] = imei_in_text.group(1)
                        break
              # Remove IMEI entry from remarks so it's not duplicated
            footer["remarks"] = re.sub(r"\s*\|?\s*IMEI\s*[:\-]?\s*\d{15}", "", remarks_text).strip(" |").strip()       
        qr_data = decode_invoice_qr(file_path)

        # Fallback to multiline parser
        if not items:
            items = extract_items_multiline(raw_text)

        if not items:
            return {
                "detected": False,
                "reason": "No items detected",
                "rawPreview": raw_text[:500],
            }

        # Grand total fallback
        grand_total = totals.get("grandTotal")

        if not grand_total:
            item_sum = sum([i.get("amount", 0) or 0 for i in items])
            tax_amount = totals.get("taxAmount") or 0
            grand_total = round(item_sum + tax_amount, 2)

        return {
            "detected": True,

            # ── e-Invoice ─────────────────────────────────────────────────────
            "irn": header.get("irn"),
            "ackNo": header.get("ackNo"),
            "ackDate": header.get("ackDate"),

            # ── Invoice identity ──────────────────────────────────────────────
            "invoiceNumber": header.get("invoiceNumber"),
            "invoiceDate": header.get("invoiceDate"),

            # ── Delivery / dispatch ───────────────────────────────────────────
            "deliveryNote": header.get("deliveryNote"),
            "modeOfPayment": header.get("modeOfPayment"),
            "referenceNoAndDate": header.get("referenceNoAndDate"),
            "buyerOrderNo": header.get("buyerOrderNo"),
            "dispatchDocNo": header.get("dispatchDocNo"),
            "dispatchedThrough": header.get("dispatchedThrough"),
            "destination": header.get("destination"),
            "termsOfDelivery": header.get("termsOfDelivery"),

            # ── Supply ────────────────────────────────────────────────────────
            "placeOfSupply": header.get("placeOfSupply"),
            "reverseCharge": header.get("reverseCharge"),

            # ── Parties ───────────────────────────────────────────────────────
            "seller": header.get("seller"),
            "consignee": header.get("consignee"),
            "buyer": header.get("buyer"),

            # ── Line items ────────────────────────────────────────────────────
            "items": items,

            # ── Totals ────────────────────────────────────────────────────────
            "subTotal": totals.get("subTotal"),
            "taxAmount": totals.get("taxAmount"),
            "grandTotal": grand_total,
            "amountInWords": totals.get("amountInWords"),
            "taxAmountInWords": totals.get("taxAmountInWords"),

            # ── HSN tax table ─────────────────────────────────────────────────
            "taxTable": tax,

            # ── Footer ────────────────────────────────────────────────────────
            "pan": footer.get("pan"),
            "bankDetails": footer.get("bankDetails"),
            "remarks": footer.get("remarks"),
            "declaration": footer.get("declaration"),

            # ── QR code (e-Invoice signed payload) ────────────────────────────
            "qrData": qr_data,
        }

    except Exception as e:
        return {
            "detected": False,
            "error": str(e),
        }

# import os
# import re
# import logging

# import cv2
# import numpy as np
# import pdfplumber
# from paddleocr import PaddleOCR


# # -----------------------
# # SUPPORTED FORMATS
# # -----------------------
# IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp"}
# PDF_EXTENSIONS   = {".pdf"}


# # -----------------------
# # INIT OCR ENGINE (singleton)
# # -----------------------
# logging.getLogger("ppocr").setLevel(logging.ERROR)
# _ocr_engine = PaddleOCR(lang="en")


# # -----------------------
# # NORMALIZE
# # -----------------------
# def normalize_ocr_text(text: str) -> str:
#     text = text.replace("\r", "")
#     text = re.sub(r"\(CID:\d+\)", "", text)
#     text = re.sub(r"[|₹€©]", " ", text)
#     text = re.sub(r"[ ]{2,}", " ", text)
#     text = re.sub(r"\n{2,}", "\n", text)
#     text = text.replace(",", "")
#     return text.upper().strip()


# # -----------------------
# # IMAGE PREPROCESS
# # Generates multiple preprocessed variants and picks the best one for OCR.
# # Real-world WhatsApp photos need softer treatment than clean portal screenshots.
# # -----------------------
# def _best_preprocess_variant(img: np.ndarray) -> np.ndarray:
#     """
#     Try several preprocessing strategies and return the variant that produces
#     the clearest text (estimated by Laplacian variance = sharpness score).
#     Strategies:
#       1. Light contrast boost only            → good for clean portal screenshots
#       2. CLAHE equalisation + mild denoise    → good for slightly dark photos
#       3. Otsu threshold on CLAHE              → good for high-contrast prints
#       4. Adaptive threshold on denoised       → original strategy (kept as fallback)
#     """
#     gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

#     # Strategy 1 – gentle contrast boost
#     s1 = cv2.convertScaleAbs(gray, alpha=1.3, beta=15)

#     # Strategy 2 – CLAHE + mild denoise
#     clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
#     s2 = cv2.fastNlMeansDenoising(clahe.apply(gray), h=10)

#     # Strategy 3 – Otsu on CLAHE
#     _, s3 = cv2.threshold(clahe.apply(gray), 0, 255,
#                           cv2.THRESH_BINARY + cv2.THRESH_OTSU)

#     # Strategy 4 – adaptive threshold (original)
#     boosted = cv2.convertScaleAbs(gray, alpha=1.5, beta=10)
#     denoised = cv2.fastNlMeansDenoising(boosted)
#     s4 = cv2.adaptiveThreshold(denoised, 255,
#                                 cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
#                                 cv2.THRESH_BINARY, 11, 2)

#     # Pick variant with highest Laplacian variance (= sharpest text edges)
#     best = max([s1, s2, s3, s4],
#                key=lambda v: cv2.Laplacian(v, cv2.CV_64F).var())
#     return best


# def preprocess_image(image_path: str) -> str:
#     img = cv2.imread(image_path)
#     if img is None:
#         try:
#             from PIL import Image as _PIL
#             pil = _PIL.open(image_path).convert("RGB")
#             img = cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)
#         except Exception as e:
#             raise ValueError(f"Cannot read image '{image_path}'. Detail: {e}")

#     # Upscale small images so OCR has enough resolution
#     h, w = img.shape[:2]
#     if max(h, w) < 1500:
#         scale = 1500 / max(h, w)
#         img = cv2.resize(img, (int(w * scale), int(h * scale)),
#                          interpolation=cv2.INTER_CUBIC)

#     best = _best_preprocess_variant(img)
#     temp = image_path + "_processed.jpg"
#     cv2.imwrite(temp, best)
#     return temp


# def _load_image_bgr(image_path: str) -> np.ndarray:
#     img = cv2.imread(image_path)
#     if img is not None:
#         return img
#     try:
#         from PIL import Image as _PIL
#         pil = _PIL.open(image_path).convert("RGB")
#         return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)
#     except Exception as e:
#         raise ValueError(f"Cannot read image '{image_path}'. Detail: {e}")


# # -----------------------
# # OCR IMAGE  (order-preserving dedup, 3 passes)
# # Pass 1: best preprocessed variant  (sharpest text strategy)
# # Pass 2: raw original               (catches text that preprocessing kills)
# # Pass 3: high-res upscale           (catches small/compressed images)
# # -----------------------
# def ocr_image(image_path: str) -> str:
#     processed = preprocess_image(image_path)

#     # Build a 2× upscaled raw variant for pass 3
#     upscaled_path = image_path + "_up2x.jpg"
#     try:
#         img_raw = _load_image_bgr(image_path)
#         h, w = img_raw.shape[:2]
#         if max(h, w) < 2000:
#             up = cv2.resize(img_raw, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC)
#             cv2.imwrite(upscaled_path, up)
#         else:
#             # Already high-res — no need to upscale
#             cv2.imwrite(upscaled_path, img_raw)
#     except Exception:
#         upscaled_path = image_path   # fallback to raw

#     try:
#         seen, order = {}, []

#         def _add(result):
#             for page in (result or []):
#                 if not page:
#                     continue
#                 for ln in page:
#                     t = (ln[1][0] or "").strip()
#                     if not t:
#                         continue
#                     k = re.sub(r"\s+", " ", t.upper())
#                     if k not in seen:
#                         seen[k] = t
#                         order.append(k)

#         _add(_ocr_engine.ocr(processed))      # pass 1 – preprocessed
#         _add(_ocr_engine.ocr(image_path))     # pass 2 – raw
#         _add(_ocr_engine.ocr(upscaled_path))  # pass 3 – upscaled
#         return "\n".join(seen[k] for k in order)
#     finally:
#         for p in [processed, upscaled_path]:
#             if p != image_path and os.path.exists(p):
#                 try:
#                     os.remove(p)
#                 except Exception:
#                     pass


# # -----------------------
# # OCR PDF
# # -----------------------
# def ocr_pdf(pdf_path: str) -> str:
#     parts = []
#     with pdfplumber.open(pdf_path) as pdf:
#         for i, page in enumerate(pdf.pages):
#             text = page.extract_text()
#             if text and len(text.strip()) > 50:
#                 parts.append(text)
#                 continue
#             img_np = np.array(page.to_image(resolution=300).original)
#             tmp = f"temp_page_{i}.jpg"
#             cv2.imwrite(tmp, img_np)
#             parts.append(ocr_image(tmp))
#             os.remove(tmp)
#     return "\n".join(parts)


# # -----------------------
# # EXTRACT TEXT
# # -----------------------
# def extract_text(file_path: str) -> str:
#     ext = os.path.splitext(file_path)[1].lower()
#     if ext in PDF_EXTENSIONS:
#         text = ocr_pdf(file_path)
#     elif ext in IMAGE_EXTENSIONS:
#         text = ocr_image(file_path)
#     else:
#         supported = ", ".join(sorted(PDF_EXTENSIONS | IMAGE_EXTENSIONS))
#         raise ValueError(f"Unsupported format '{ext}'. Supported: {supported}")
#     if not text.strip():
#         raise Exception(f"Empty OCR output for: {file_path}")
#     return normalize_ocr_text(text)


# # -----------------------
# # INVOICE DETECTION  (broadened for real-world photos)
# # -----------------------
# def is_invoice_text(text: str) -> bool:
#     """
#     Returns True if the OCR text looks like an invoice.
#     Handles standard GST, Vivo portal, service/repair invoices,
#     and low-quality WhatsApp photos where OCR may only catch a few words.
#     """
#     for pat in [
#         r"\bTAX\s+INVOICE\b", r"\bINVOICE\b", r"\bINVOICE\s+SERIAL\b",
#         r"\bGSTIN\b", r"\bHSN\b", r"\bSAC\b", r"\bIGST\b", r"\bCGST\b",
#         # Extra signals for Vivo portal / repair shop photos
#         r"\bVIVO\b",
#         r"\bREPAIR\s+WORK\s+ORDER\b",
#         r"\bMATERIAL\s+CODE\b",
#         r"\bPAYMENT\s+TRANSACTION\b",
#         r"\bINVOICE\s+SERIAL\b",
#         r"\bPLACE\s+OF\s+SUPPLY\b",
#         r"\bREVERSE\s+CHARGE\b",
#         r"\bUQC\b",
#         r"\bIMEI\b",
#         r"\d{15}",            # 15-digit IMEI number
#         r"\b\d{6,8}\b.*?\bpcs\b",  # HSN + pcs unit
#     ]:
#         if re.search(pat, text, re.IGNORECASE):
#             return True
#     return False


# # =========================================================================
# # HEADER
# # =========================================================================

# def extract_invoice_header(text: str) -> dict:
#     clean = re.sub(r"\n+", "\n", text.replace("\r", "").replace(",", "").upper())
#     lines = clean.split("\n")

#     def safe(pattern, src=None, flags=0):
#         m = re.search(pattern, src or clean, flags)
#         return m.group(1).strip() if m else None

#     DATE_A   = r"\d{1,2}[-/][A-Z]{3,9}[-/]\d{2,4}"
#     DATE_N   = r"\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"
#     DATE_ANY = rf"(?:{DATE_A}|{DATE_N})"

#     def get_irn():
#         m = re.search(r"IRN\s*[:\-]?\s*([A-F0-9a-f]{64})", clean, re.IGNORECASE)
#         if m:
#             return m.group(1).upper()
#         for i, line in enumerate(lines):
#             if re.match(r"^IRN\b", line, re.IGNORECASE):
#                 combined = ""
#                 for j in range(i, min(i + 3, len(lines))):
#                     combined += re.sub(r"[^A-Fa-f0-9]", "", lines[j])
#                     if len(combined) >= 64:
#                         break
#                 if combined:
#                     return combined[:64].upper() if len(combined) >= 64 else combined.upper()
#         m = re.search(r"\b([A-F0-9a-f]{64})\b", clean, re.IGNORECASE)
#         return m.group(1).upper() if m else None

#     def get_ack_no():
#         return (safe(r"ACK(?:NOWLEDGEMENT)?\s*NO\.?\s*[:\-+\.]*\s*(\d{10,})")
#                 or safe(r"ACK\s*NO\.?\s*[:\-+\.]*\s*(\d{10,})"))

#     def get_ack_date():
#         for pat in [
#             rf"ACK(?:NOWLEDGEMENT)?\s*DATE\s*[:\-]?\s*({DATE_A})",
#             rf"ACK\s*DATE\s*[:\-]?\s*({DATE_A})",
#             rf"ACK(?:NOWLEDGEMENT)?\s*DATE\s*[:\-]?\s*({DATE_N})",
#             rf"ACK\s*DATE\s*[:\-]?\s*([\d\-A-Z]{{5,}})",
#         ]:
#             v = safe(pat)
#             if v:
#                 return v
#         return None

#     def get_invoice_number():
#         BLACKLIST = re.compile(
#             r"FLOOR|ROAD|EMAIL|GSTIN|STATE|CIN|PLACE|CONSIGNEE|BUYER|E-WAY|EWAY|BILL",
#             re.IGNORECASE)
#         # Vivo portal: "Invoice serial number: BR016012600211"
#         for pat in [
#             r"INVOICE\s+SERIAL\s+(?:NUMBER|NO)\.?\s*[:\-]?\s*([A-Z0-9]{6,})",
#             r"SERIAL\s+(?:NUMBER|NO)\.?\s*[:\-]?\s*([A-Z0-9]{6,})",
#         ]:
#             m = re.search(pat, clean, re.IGNORECASE)
#             if m:
#                 val = m.group(1).strip()
#                 if not BLACKLIST.search(val) and len(val) >= 5:
#                     return val
#         # Standard
#         m = re.search(r"INVOICE\s*NO\.?\s*[:\-]?\s*([A-Z]{1,}[A-Z0-9\/\-]{3,})",
#                       clean, re.IGNORECASE)
#         if m:
#             val = m.group(1).strip()
#             if not BLACKLIST.search(val):
#                 val = re.split(
#                     r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
#                     val, flags=re.IGNORECASE)[0].strip()
#                 if len(val) >= 3:
#                     return val
#         for i, line in enumerate(lines):
#             if re.search(r"\bINVOICE\s*(?:SERIAL\s*)?NO\b", line, re.IGNORECASE):
#                 m = re.search(
#                     r"INVOICE\s*(?:SERIAL\s*)?NO\.?\s*[:\-]?\s*([A-Z0-9]{5,}[A-Z0-9\/\-]*)",
#                     line, re.IGNORECASE)
#                 if m:
#                     val = re.split(
#                         r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
#                         m.group(1), flags=re.IGNORECASE)[0].strip()
#                     if val and not BLACKLIST.search(val):
#                         return val
#                 for j in range(i + 1, min(i + 3, len(lines))):
#                     m = re.search(r"([A-Z]{1,}[0-9\/\-]{2,}[A-Z0-9\/\-]*)", lines[j], re.IGNORECASE)
#                     if m:
#                         val = re.split(
#                             r"(?:DELIVERY|DATED|MODE|REFERENCE|DISPATCH|OTHER|E-WAY|EWAY|BILL)",
#                             m.group(1), flags=re.IGNORECASE)[0].strip()
#                         if val and not BLACKLIST.search(val) and len(val) >= 5:
#                             return val
#                 break
#         return None

#     def get_invoice_date():
#         # Vivo: "Invoice date: 06:01 PM 27-01-2026"
#         m = re.search(
#             r"INVOICE\s+DATE\s*[:\-]?\s*(?:\d{1,2}:\d{2}\s*(?:AM|PM)\s*)?(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})",
#             clean, re.IGNORECASE)
#         if m:
#             return m.group(1)
#         m = re.search(
#             rf"PAYMENT\s+DATE\s*[&\s]*TIME\s*[:\-]?\s*(?:\d{{1,2}}:\d{{2}}\s*(?:AM|PM)\s*)?({DATE_N})",
#             clean, re.IGNORECASE)
#         if m:
#             return m.group(1)
#         for pat in [
#             rf"DATED\s*({DATE_A})", rf"DATED\s*({DATE_N})",
#             rf"INVOICE\s*DATE\s*[:\-]?\s*({DATE_A})",
#             rf"INVOICE\s*DATE\s*[:\-]?\s*({DATE_N})",
#         ]:
#             v = safe(pat)
#             if v:
#                 return v
#         inv_no = get_invoice_number()
#         if inv_no:
#             for line in lines:
#                 if inv_no in line:
#                     remainder = line.replace(inv_no, " ").strip()
#                     for dpat in [DATE_A, DATE_N]:
#                         m = re.search(rf"({dpat})", remainder, re.IGNORECASE)
#                         if m:
#                             return m.group(1)
#         for i, line in enumerate(lines):
#             if re.match(r"^DATED$", line.strip(), re.IGNORECASE):
#                 if i + 1 < len(lines):
#                     m = re.search(rf"({DATE_ANY})", lines[i + 1], re.IGNORECASE)
#                     if m:
#                         return m.group(1)
#         return None

#     def get_seller():
#         NAME_PAT = re.compile(
#             r"([A-Z][A-Z &\.]{5,}(?:PVT\.?\s*LTD|LLP|MOTORS|WORKS|GARAGE|AUTO"
#             r"|ENTERPRISES|SOLUTIONS|ASSURANCE|MOBILE\s*CARE))", re.IGNORECASE)
#         RIGHT_STRIP = re.compile(
#             r"\s*(?:INVOICE\s*NO|INVOICE\s*DATE|DATED|DELIVERY\s*NOTE"
#             r"|MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO"
#             r"|BUYER[\'S\s]*ORDER|DISPATCH\s*DOC|DISPATCHED|DESTINATION"
#             r"|TERMS\s*OF\s*DELIVERY|OTHER\s*REFERENCES).*$", re.IGNORECASE)
#         STOP_PAT = re.compile(
#             r"GSTIN|CIN|STATE\s*NAME|E[-\s]?MAIL|PHONE|CONSIGNEE|BUYER\b"
#             r"|INVOICE\s*NO|DISPATCH|DELIVERY\s*NOTE|ACK\b|IRN\b"
#             r"|PAYMENT\s+TRANSACTION|PAYMENT\s+AMOUNT|ORDER\s+TYPE", re.IGNORECASE)
#         name = None
#         m = NAME_PAT.search(clean)
#         if m:
#             name = m.group(1).strip()
#         gstin = (safe(r"GSTIN\s+NUMBER\s*[:\-]?\s*([A-Z0-9]{15})")
#                  or safe(r"GSTIN\/UIN\s*[:\-]?\s*([A-Z0-9]{15})")
#                  or safe(r"GSTIN\s*[:\-]?\s*([A-Z0-9]{15})"))
#         raw_state  = safe(r"STATE\s*NAME\s*[:\-]?\s*([A-Z]+(?:\s[A-Z]+)?)")
#         state      = re.sub(r"\s*CODE\s*$", "", raw_state, flags=re.IGNORECASE).strip() if raw_state else None
#         state_code = safe(r"CODE\s*[:\-]?\s*(\d{2})\b")
#         cin        = safe(r"CIN\s*[:\-]?\s*([A-Z0-9]{21})")
#         email      = safe(r"E[-\s]?MAIL\s*(?:ADDRESS\s*)?[:\-]?\s*([A-Z0-9@._\-]+)")
#         phone      = safe(r"(?:PHONE|PH|MOB|MOBILE|TEL)\s*[:\-]?\s*([\d\s\-+()]{7,15})")
#         address_lines = []
#         if name:
#             capture = False
#             for line in lines:
#                 if name.upper() in line.upper() and not capture:
#                     capture = True
#                     continue
#                 if capture:
#                     if STOP_PAT.search(line):
#                         break
#                     stripped = RIGHT_STRIP.sub("", line).strip()
#                     stripped = re.sub(r"\b[A-Z]{1,4}[\/\-]\d{2,4}[\/\-][A-Z0-9\/\-]{3,}\b", "", stripped).strip()
#                     stripped = re.sub(
#                         r"\b\d{1,2}[-/][A-Z]{3,9}[-/]\d{2,4}\b|\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b",
#                         "", stripped, flags=re.IGNORECASE).strip()
#                     stripped = re.sub(r"\s{2,}", " ", stripped).strip()
#                     if stripped:
#                         address_lines.append(stripped)
#         return {
#             "name": name, "address": " ".join(address_lines) if address_lines else None,
#             "gstin": gstin, "state": state, "stateCode": state_code,
#             "cin": cin, "email": email, "phone": phone,
#         }

#     def get_party_block(label_patterns):
#         RIGHT_STRIP = re.compile(
#             r"\s*(?:INVOICE\s*NO|INVOICE\s*DATE|DATED|DELIVERY\s*NOTE"
#             r"|MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO"
#             r"|BUYER[\'S\s]*ORDER|DISPATCH\s*DOC\s*NO|DISPATCHED\s*THROUGH"
#             r"|DESTINATION|TERMS\s*OF\s*DELIVERY|OTHER\s*REFERENCES"
#             r"|[0-9]{8,}\s*(?:DISPATCHED|DELIVERY|DESTINATION)|\b\d{8,}\b.*$).*$",
#             re.IGNORECASE)
#         SECTION_STOP = re.compile(
#             r"^(CONSIGNEE|BUYER|BILL\s*TO|SHIP\s*TO|PLACE\s*OF\s*SUPPLY"
#             r"|TERMS\s*OF\s*DELIVERY|SL[\.\s]*NO|SL\s+DESCRIPTION|S\.?\s*NO"
#             r"|DESCRIPTION\s*OF|INVOICE\s*NO|ACK\b|IRN\b|HSN"
#             r"|REPAIR\s+WORK|MATERIAL\s+CODE|S\/N)", re.IGNORECASE)
#         for i, line in enumerate(lines):
#             for pat in label_patterns:
#                 if re.search(pat, line, re.IGNORECASE):
#                     name, addr_parts, gstin, state, state_code = None, [], None, None, None
#                     for j in range(i + 1, min(i + 14, len(lines))):
#                         l = lines[j]
#                         if re.search(r"GSTIN|UIN", l, re.IGNORECASE):
#                             gm = re.search(r"([A-Z0-9]{15})", l)
#                             if gm:
#                                 gstin = gm.group(1)
#                             continue
#                         if re.search(r"STATE\s*(?:NAME|CODE)?", l, re.IGNORECASE):
#                             sm = re.search(r"STATE\s*(?:NAME\s*)?[:\-]?\s*([A-Z]+(?:\s[A-Z]+)?)", l, re.IGNORECASE)
#                             if sm:
#                                 state = re.sub(r"\s*CODE\s*$", "", sm.group(1), flags=re.IGNORECASE).strip().upper()
#                             cm = re.search(r"(?:STATE\s*)?CODE\s*[:\-]?\s*(\d{2})\b", l)
#                             if cm:
#                                 state_code = cm.group(1)
#                             continue
#                         if SECTION_STOP.match(l.strip()):
#                             break
#                         stripped = RIGHT_STRIP.sub("", l).strip()
#                         if re.match(r"^(NAME|ADDRESS|STATE|STATE\s*CODE)\s*:?\s*$", stripped, re.IGNORECASE):
#                             continue
#                         lv = re.match(r"^(?:NAME|ADDRESS|STATE(?:\s*CODE)?)\s*[:\-]\s*(.+)$", stripped, re.IGNORECASE)
#                         if lv:
#                             val = lv.group(1).strip()
#                             if val:
#                                 if not name:
#                                     name = val
#                                 else:
#                                     addr_parts.append(val)
#                             continue
#                         if stripped:
#                             if not name:
#                                 name = stripped
#                             else:
#                                 addr_parts.append(stripped)
#                     if name or gstin:
#                         return {
#                             "name": name,
#                             "address": " ".join(addr_parts) if addr_parts else None,
#                             "gstin": gstin, "state": state, "stateCode": state_code,
#                         }
#         return {}

#     # Place of supply
#     place_of_supply = None
#     for pos_pat in [
#         r"PLACE\s*OF\s*SUPPLY\s*[:\-]?\s*([A-Z]+(?:\s[A-Z]+)?)",
#         r"PLACE\s+OF\s+SUPPLY\s*[:\-]?\s*([A-Z]+)",
#     ]:
#         m = re.search(pos_pat, clean, re.IGNORECASE)
#         if m:
#             place_of_supply = m.group(1).strip()
#             break

#     reverse_charge = (safe(r"REVERSE\s*CHARGE\s*(?:TAXABLE\s*)?[:\-]?\s*(YES|NO|Y|N)")
#                       or safe(r"REVERSE\s*CHARGE\s*[:\-]?\s*(YES|NO|Y|N)"))

#     # Right-column standard fields
#     RC_LABELS = re.compile(
#         r"(?:INVOICE\s*NO\.?|DATED|DELIVERY\s*NOTE(?:\s*DATE)?|"
#         r"MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT|REFERENCE\s*NO\.?\s*(?:&|AND)?\s*DATE\.?|"
#         r"OTHER\s*REFERENCES?|BUYER[\'S\s]*ORDER\s*NO\.?|"
#         r"DISPATCH\s*DOC\s*NO\.?|DISPATCHED?\s*THROUGH|DESTINATION|TERMS\s*OF\s*DELIVERY)",
#         re.IGNORECASE)

#     def right_col_val(label_re, value_re=r"([A-Z0-9][A-Z0-9\/\-\.]{1,})"):
#         for i, line in enumerate(lines):
#             if not re.search(label_re, line, re.IGNORECASE):
#                 continue
#             after = re.split(label_re, line, maxsplit=1, flags=re.IGNORECASE)
#             if len(after) > 1:
#                 remainder = re.sub(r"^[:\-\.\s]+", "", after[-1].strip())
#                 remainder = RC_LABELS.split(remainder)[0].strip()
#                 if remainder:
#                     m = re.match(r"^" + value_re, remainder, re.IGNORECASE)
#                     if m and m.group(1).strip():
#                         return m.group(1).strip()
#             if i + 1 < len(lines):
#                 nxt = lines[i + 1].strip()
#                 if RC_LABELS.match(nxt):
#                     continue
#                 if re.search(r"FLOOR|BUILDING|BRANCH|COMPLEX|ROAD|DELHI|PATNA|MUMBAI", nxt, re.IGNORECASE):
#                     continue
#                 m = re.match(r"^(\d{5,})\b", nxt)
#                 if m:
#                     return m.group(1)
#                 m = re.match(r"^([A-Z]{2,}[0-9\/\-]{2,}[A-Z0-9\/\-]*)", nxt, re.IGNORECASE)
#                 if m:
#                     val = RC_LABELS.split(m.group(1))[0].strip()
#                     if val:
#                         return val
#             break
#         return None

#     def get_dispatch_doc_no():
#         v = right_col_val(r"DISPATCH\s*DOC\s*NO\.?", r"(\d{5,})")
#         if v:
#             return v
#         for i, line in enumerate(lines):
#             if re.search(r"DISPATCH\s*DOC\s*NO", line, re.IGNORECASE):
#                 for j in range(i + 1, min(i + 3, len(lines))):
#                     m = re.match(r"^(\d{5,})", lines[j].strip())
#                     if m:
#                         return m.group(1)
#                 m = re.search(r"(\d{8,})", line)
#                 if m:
#                     return m.group(1)
#         m = re.search(r"DISPATCH[^\n]*?(\d{10,})", clean, re.IGNORECASE)
#         return m.group(1) if m else None

#     delivery_note      = right_col_val(r"DELIVERY\s*NOTE(?!\s*DATE)")
#     mode_of_payment    = right_col_val(r"MODE[\/\s]*(?:TERMS\s*OF\s*)?PAYMENT", r"([A-Z][A-Z\s\/]+[A-Z])")
#     reference_no_date  = right_col_val(r"REFERENCE\s*NO\.?\s*(?:&|AND)?\s*DATE\.?", r"([A-Z0-9][A-Z0-9\/\-\s\.]*[A-Z0-9])")
#     buyer_order_no     = right_col_val(r"BUYER[\'S\s]*ORDER\s*NO\.?")
#     dispatch_doc_no    = get_dispatch_doc_no()
#     dispatched_through = right_col_val(r"DISPATCHED?\s*THROUGH", r"([A-Z][A-Z\s]+[A-Z])")
#     destination        = right_col_val(r"\bDESTINATION\b", r"([A-Z][A-Z\s]+[A-Z])")
#     terms_of_delivery  = right_col_val(r"TERMS\s*OF\s*DELIVERY", r"([A-Z\s\/]+[A-Z])")

#     # Vivo extras
#     payment_method      = safe(r"PAYMENT\s+METHOD\s*[:\-]?\s*([A-Z][A-Z\s]+[A-Z])")
#     transportation_mode = safe(r"TRANSPORTATION\s+MODE\s*[:\-]?\s*(.+?)(?:\n|$)")
#     if payment_method and not mode_of_payment:
#         mode_of_payment = payment_method

#     RC_KEYWORD = re.compile(r"^(DATED|MODE|OTHER|DESTINATION|DELIVERY|REFERENCE|DISPATCH)$", re.IGNORECASE)

#     def clean_rc(val):
#         return None if (val is None or RC_KEYWORD.match(val.strip())) else val

#     delivery_note      = clean_rc(delivery_note)
#     mode_of_payment    = clean_rc(mode_of_payment)
#     reference_no_date  = clean_rc(reference_no_date)
#     buyer_order_no     = clean_rc(buyer_order_no)
#     dispatched_through = clean_rc(dispatched_through)
#     destination        = clean_rc(destination)
#     terms_of_delivery  = clean_rc(terms_of_delivery)

#     repair_work_order = safe(r"REPAIR\s+WORK\s+ORDER\s+(?:NO\.?\s*[:\-]?\s*)?([A-Z0-9]+)")
#     model             = safe(r"MODEL\s*[:\-]?\s*([A-Z0-9\s]+?)(?:\s+IMEI|\s+PAYMENT|\n|$)")
#     header_imei       = safe(r"IMEI\s*[:\-]?\s*(\d{15})")

#     return {
#         "irn": get_irn(), "ackNo": get_ack_no(), "ackDate": get_ack_date(),
#         "invoiceNumber": get_invoice_number(), "invoiceDate": get_invoice_date(),
#         "deliveryNote": delivery_note, "modeOfPayment": mode_of_payment,
#         "referenceNoAndDate": reference_no_date, "buyerOrderNo": buyer_order_no,
#         "dispatchDocNo": dispatch_doc_no, "dispatchedThrough": dispatched_through,
#         "destination": destination, "termsOfDelivery": terms_of_delivery,
#         "placeOfSupply": place_of_supply, "reverseCharge": reverse_charge,
#         "seller": get_seller(),
#         "consignee": get_party_block([
#             r"DETAILS\s+OF\s+CONSIGNEE", r"CONSIGNEE\s*\(SHIP\s*TO\)",
#             r"CONSIGNEE", r"SHIP\s*TO", r"SHIPPED?\s*TO",
#         ]),
#         "buyer": get_party_block([
#             r"DETAILS\s+OF\s+(?:THE\s+)?PAYEE", r"BILLED?\s*TO",
#             r"BUYER\s*\(BILL\s*TO\)", r"BUYER", r"BILL\s*TO",
#         ]),
#         "repairWorkOrder": repair_work_order,
#         "model": model,
#         "headerImei": header_imei,
#         "transportationMode": transportation_mode,
#     }


# # =========================================================================
# # HELPERS
# # =========================================================================

# def is_service_charge_line(line: str) -> bool:
#     return bool(
#         re.search(r"SERVICE\s+CHARGE", line, re.IGNORECASE)
#         and re.search(r"\b\d{6}\b", line)
#         and re.search(r"\d+\.\d{2}", line))


# def normalize_part_code_ocr(code: str) -> str:
#     return ("54" + code[2:]) if re.match(r"^51\d{4,8}$", code) else code


# def normalize_amount(raw: str) -> float:
#     if re.match(r"^\d+\.\d{2}$", raw):
#         return float(raw)
#     if re.match(r"^\d+\.\d{3,}$", raw):
#         parts = raw.split(".")
#         dec   = parts.pop()
#         return float(f"{''.join(parts)}.{dec[-2:]}")
#     try:
#         return float(raw)
#     except Exception:
#         return 0.0


# def fix_broken_amount(value: float, description: str) -> float:
#     if not value or value != value:
#         return value
#     if value >= 100:
#         return value
#     if 0 < value < 100 and "SERVICE CHARGE" not in description.upper():
#         return round(value * 100000) / 100
#     return value


# # =========================================================================
# # ITEM EXTRACTION
# # =========================================================================

# UNIT_PATTERN = r"PCS|SET|NOS"


# def _parse_vivo_items(lines: list) -> list:
#     """
#     Parse Vivo portal invoice items.
#     Columns: S/N | Material code | Description | HSN | Qty | UQC | Unit price | Discount | Total | CGST%|amt | SGST%|amt | IGST%
#     """
#     items, sl_no, in_table, buf = [], 0, False, []

#     def is_vivo_header(line):
#         return (re.search(r"MATERIAL\s+CODE", line, re.IGNORECASE)
#                 or (re.search(r"\bUQC\b", line, re.IGNORECASE) and re.search(r"HSN", line, re.IGNORECASE))
#                 or re.search(r"S/N\s+MATERIAL", line, re.IGNORECASE))

#     def is_vivo_data_row(line):
#         return bool(re.match(r"^\d{1,2}\s+\d{6,8}\s+", line))

#     i = 0
#     while i < len(lines):
#         cl = re.sub(r"\(CID:\d+\)", "", lines[i]).strip()
#         if not in_table:
#             if is_vivo_header(cl):
#                 in_table, buf = True, []
#             i += 1
#             continue
#         if re.match(r"^(TOTAL\b|INVOICE\s+AMOUNT|AMOUNT\s+CHARGEABLE)", cl, re.IGNORECASE):
#             break
#         if not is_vivo_data_row(cl):
#             if cl and not re.search(
#                     r"^(CGST|SGST|IGST|TAX\s+RATE|DISCOUNT|UNIT\s+PRICE|TOTAL\s+PRICE)", cl, re.IGNORECASE):
#                 buf.append(cl)
#             i += 1
#             continue

#         m_head = re.match(r"^(\d{1,2})\s+(\d{6,8})\s+", cl)
#         if not m_head:
#             buf, i = [], i + 1
#             continue

#         part_code = m_head.group(2)
#         rest      = cl[m_head.end():]

#         m_hsn = re.search(rf"(\d{{4,8}})\s+(\d+\.?\d*)\s*({UNIT_PATTERN}|pcs)\b", rest, re.IGNORECASE)
#         if not m_hsn:
#             buf, i = [], i + 1
#             continue

#         hsn_sac  = m_hsn.group(1)
#         quantity = float(m_hsn.group(2))
#         unit     = m_hsn.group(3).upper()

#         desc_raw = rest[:m_hsn.start()].strip()
#         if buf:
#             desc_raw = " ".join(buf) + " " + desc_raw
#         buf = []
#         description = re.sub(r"\s{2,}", " ", desc_raw).strip()

#         after  = rest[m_hsn.end():].strip()
#         amts   = re.findall(r"\d+\.\d{2}", after)
#         unit_p = float(amts[0]) if len(amts) >= 1 else 0.0
#         disc   = float(amts[1]) if len(amts) >= 2 else 0.0
#         total  = float(amts[2]) if len(amts) >= 3 else unit_p

#         sl_no += 1
#         items.append({
#             "slNo": sl_no, "description": description,
#             "partCode": normalize_part_code_ocr(part_code),
#             "hsnSac": hsn_sac, "quantity": quantity, "unit": unit,
#             "rate": unit_p, "discount": disc, "amount": total, "imei": None,
#         })
#         i += 1

#     return items


# def _parse_standard_items(lines: list) -> list:
#     items, buffer, sl_no, in_item_table = [], [], 0, False

#     def is_table_header(line):
#         return (re.search(r"HSN[/\s-]*SAC", line, re.IGNORECASE)
#                 and (re.search(r"QTY|QUANT|QNT|QUANTITY", line, re.IGNORECASE)
#                      or re.search(r"AMOUNT|RATE", line, re.IGNORECASE)))

#     def is_pricing_line(line):
#         return (re.search(rf"\b\d+\.?\d*\s*({UNIT_PATTERN})\b", line, re.IGNORECASE)
#                 and (re.search(r"\d+\.\d{2}", line) or re.search(r"\d{3,}\.\d+", line)))

#     i = 0
#     while i < len(lines):
#         raw_line = lines[i]
#         line = re.sub(rf"(\d)({UNIT_PATTERN})", r"\1 \2", raw_line, flags=re.IGNORECASE)
#         line = re.sub(r"\(CID:\d+\)", "", line)
#         line = re.sub(r"[()]", "", line)

#         if not in_item_table:
#             if is_table_header(line):
#                 in_item_table, buffer = True, []
#             elif (re.search(r"\b\d{4,8}\b", line)
#                   and re.search(rf"\b\d+\.?\d*\s*({UNIT_PATTERN})\b", line, re.IGNORECASE)
#                   and re.search(r"\d+\.\d{2}", line)):
#                 in_item_table, buffer = True, []
#             i += 1
#             continue

#         if is_service_charge_line(line):
#             sl_no += 1
#             hm = re.search(r"\b\d{6}\b", line)
#             am = re.search(r"\d+\.\d{2}", line)
#             if hm and am:
#                 amt = float(am.group(0))
#                 items.append({"slNo": sl_no, "description": "SERVICE CHARGE",
#                                "partCode": None, "hsnSac": hm.group(0),
#                                "quantity": 1, "unit": "PCS",
#                                "rate": amt, "amount": amt, "imei": None})
#             i += 1
#             continue

#         if (re.match(r"^IGST\b", line, re.IGNORECASE)
#                 or re.match(r"^TOTAL\b", line, re.IGNORECASE)
#                 or re.match(r"^AMOUNT\s+CHARGEABLE", line, re.IGNORECASE)):
#             break

#         if not is_pricing_line(line):
#             if (not re.search(r"NO[\W]*\s*GOODS", line, re.IGNORECASE)
#                     and not re.search(r"^GOODS\s+AND\s+SERVICES$", line, re.IGNORECASE)
#                     and not re.search(r"HSN[/\s-]*SAC", line, re.IGNORECASE)
#                     and not re.search(r"^SL[\.\s]*NO\b", line, re.IGNORECASE)
#                     and not re.search(r"^INVOICE\s*NO\.?$", line, re.IGNORECASE)
#                     and not re.search(r"^DATED$", line, re.IGNORECASE)):
#                 buffer.append(line)
#             i += 1
#             continue

#         hsn_sac = quantity = unit = rate = amount = inline_part = None

#         m = re.search(rf"(\d{{4,8}})\s+(\d{{4,10}})\s+(\d+\.?\d*)\s+({UNIT_PATTERN})\b", line, re.IGNORECASE)
#         if m:
#             hsn_sac, inline_part = m.group(1), m.group(2)
#             quantity, unit = float(m.group(3)), m.group(4).upper()
#             _amts = re.findall(r"\d+\.\d{2}", line[m.end():])
#             if len(_amts) >= 2:
#                 rate   = fix_broken_amount(normalize_amount(_amts[0]), " ".join(buffer))
#                 amount = fix_broken_amount(normalize_amount(_amts[1]), " ".join(buffer))
#             elif _amts:
#                 rate = amount = fix_broken_amount(normalize_amount(_amts[0]), " ".join(buffer))

#         if not hsn_sac:
#             m = re.search(
#                 rf"(\d{{4,8}})\s+(\d+\.?\d*)\s*({UNIT_PATTERN}).*?([\d.]+).*?({UNIT_PATTERN}).*?([\d.]+)",
#                 line, re.IGNORECASE)
#             if m:
#                 hsn_sac, quantity, unit = m.group(1), float(m.group(2)), m.group(3).upper()
#                 rate   = fix_broken_amount(normalize_amount(m.group(4)), " ".join(buffer))
#                 amount = fix_broken_amount(normalize_amount(m.group(6)), " ".join(buffer))

#         if not hsn_sac:
#             m = re.search(
#                 rf"(\d{{4,8}})\s+(\d+\.?\d*)\s*({UNIT_PATTERN}).*?([\d.]+)\s+([\d.]+)",
#                 line, re.IGNORECASE)
#             if m:
#                 hsn_sac, quantity, unit = m.group(1), float(m.group(2)), m.group(3).upper()
#                 rate   = fix_broken_amount(normalize_amount(m.group(4)), " ".join(buffer))
#                 amount = fix_broken_amount(normalize_amount(m.group(5)), " ".join(buffer))

#         if not hsn_sac or not amount:
#             print("❌ ITEM DROPPED:", line)
#             buffer, i = [], i + 1
#             continue

#         sl_no += 1
#         ld = re.sub(r"^\d+\s*\|?\s*", "", line)
#         ld = re.sub(r"\b\d{4,8}\b.*$", "", ld).strip()
#         clean_buf = [re.sub(r"^\d+\s*\|?\s*", "", b).strip() for b in buffer if re.sub(r"^\d+\s*\|?\s*", "", b).strip()]
#         if re.match(rf"^[\d\s\.]*({UNIT_PATTERN})?[\d\s\.]*$", ld, re.IGNORECASE):
#             ld = ""
#         description = (" ".join(clean_buf) + " " + ld).strip() if (clean_buf and ld) else \
#                       " ".join(clean_buf) if clean_buf else ld or ld
#         if not description:
#             description = ld
#         if not rate:
#             rate = amount
#         buffer = []

#         candidate_part = inline_part
#         if not candidate_part:
#             for p in re.findall(r"\b\d{6,10}\b", line):
#                 if p != hsn_sac:
#                     candidate_part = p
#                     break
#         if not candidate_part:
#             for j in range(1, 4):
#                 if i + j >= len(lines):
#                     break
#                 m = re.match(r"^\d{6,10}$", lines[i + j])
#                 if m and m.group(0) != hsn_sac:
#                     candidate_part = m.group(0)
#                     i += j
#                     break

#         items.append({
#             "slNo": sl_no, "description": description,
#             "partCode": normalize_part_code_ocr(candidate_part) if candidate_part else None,
#             "hsnSac": hsn_sac, "quantity": quantity, "unit": unit,
#             "rate": rate, "amount": amount, "imei": None,
#         })
#         i += 1

#         cont_parts = []
#         while i < len(lines):
#             nc = re.sub(r"\(CID:\d+\)", "", lines[i]).strip()
#             nc = re.sub(r"[()]", "", nc).strip()
#             if re.match(r"^(IGST|TOTAL|AMOUNT\s+CHARGEABLE|LABOUR|OUTPUT|REMARKS|DECLARATION)", nc, re.IGNORECASE):
#                 break
#             if is_pricing_line(nc) or re.match(r"^\d{4,8}$", nc):
#                 break
#             imei_m = re.search(r"IMEI\s*[:\-]?\s*(\d{15})", nc, re.IGNORECASE)
#             if imei_m:
#                 items[-1]["imei"] = imei_m.group(1)
#                 i += 1
#                 continue
#             if re.match(r"^\d{15}$", nc):
#                 items[-1]["imei"] = nc
#                 i += 1
#                 continue
#             if nc and re.search(r"[A-Z]{2,}", nc, re.IGNORECASE):
#                 if not re.search(
#                         r"NO[\W]*\s*GOODS|^GOODS\s+AND\s+SERVICES$|^HSN|^SL[\.\s]*NO\b"
#                         r"|^INVOICE\s*NO|^DATED$|GSTIN|STATE\s*NAME", nc, re.IGNORECASE):
#                     cont_parts.append(nc)
#                     i += 1
#                     continue
#             break
#         if cont_parts:
#             items[-1]["description"] += " " + " ".join(cont_parts)

#     return items


# def extract_invoice_items(text: str) -> list:
#     """Auto-detect layout (Vivo portal vs standard GST) and extract items."""
#     lines = [l.strip() for l in text.replace("\r", "").replace("|", " ").replace(",", "").split("\n") if l.strip()]
#     tu = text.upper()
#     if re.search(r"MATERIAL\s+CODE", tu) or (re.search(r"\bUQC\b", tu) and re.search(r"\bS/N\b", tu)):
#         items = _parse_vivo_items(lines)
#         if items:
#             return items
#     return _parse_standard_items(lines)


# # =========================================================================
# # TOTALS
# # =========================================================================

# def extract_invoice_totals(text: str) -> dict:
#     clean = text.replace(",", "").upper()

#     grand_total_match = re.search(rf"TOTAL\s+\d+\.?\d*\s*({UNIT_PATTERN})\s+ *(\d+\.\d{{2}})", clean)
#     grand_total = float(grand_total_match.group(2)) if grand_total_match else None

#     if not grand_total:
#         for pat in [r"TOTAL\s+INVOICE\s+VALUE\s+(\d+\.\d{2})", r"INVOICE\s+AMOUNT\s+(\d+\.\d{2})"]:
#             m = re.search(pat, clean)
#             if m:
#                 grand_total = float(m.group(1))
#                 break

#     if not grand_total:
#         m = re.search(r"TOTAL\b[^\n]*?(\d+\.\d{2})\s*$", clean, re.MULTILINE)
#         if m:
#             grand_total = float(m.group(1))

#     tax_match  = re.search(r"IGST\s+(\d+\.\d{2})", clean)
#     tax_amount = float(tax_match.group(1)) if tax_match else None
#     if not tax_amount:
#         cgst_m = re.search(r"CGST[^\n]*?(\d+\.\d{2})\s*$", clean, re.MULTILINE)
#         sgst_m = re.search(r"SGST[^\n]*?(\d+\.\d{2})\s*$", clean, re.MULTILINE)
#         if cgst_m and sgst_m:
#             tax_amount = round(float(cgst_m.group(1)) + float(sgst_m.group(1)), 2)

#     sub_total_match = re.search(r"TOTAL\s+(\d+\.\d{2})\s+18%", clean)
#     sub_total = float(sub_total_match.group(1)) if sub_total_match else None
#     if not sub_total:
#         m = re.search(r"^TOTAL\s+(\d{3,}\.\d{2})", clean, re.MULTILINE)
#         if m:
#             sub_total = float(m.group(1))

#     payment_amount = None
#     m = re.search(r"PAYMENT\s+AMOUNT\s*[:\-]?\s*(\d+\.\d{2})", clean)
#     if m:
#         payment_amount = float(m.group(1))

#     discount = None
#     m = re.search(r"DISCOUNT\s*(?:\(.*?\))?\s*[:\-]?\s*(\d+\.\d{2})", clean)
#     if m:
#         discount = float(m.group(1))

#     all_inr             = re.findall(r"INR\s+[A-Z\s]+?\s+ONLY", clean)
#     amount_in_words     = all_inr[0].strip() if len(all_inr) >= 1 else None
#     tax_amount_in_words = all_inr[1].strip() if len(all_inr) >= 2 else None
#     if not amount_in_words:
#         m = re.search(r"TOTAL\s+AMOUNT\s+IN\s+INR\s*[:\-]?\s*(.+?)(?:\n|$)", clean)
#         if m:
#             amount_in_words = m.group(1).strip()

#     return {
#         "subTotal": sub_total, "taxAmount": tax_amount, "grandTotal": grand_total,
#         "paymentAmount": payment_amount, "discount": discount,
#         "amountInWords": amount_in_words, "taxAmountInWords": tax_amount_in_words,
#     }


# # =========================================================================
# # HSN TAX TABLE
# # =========================================================================

# def extract_hsn_tax_table(text: str) -> list:
#     rows  = []
#     clean = re.sub(r"\n+", "\n", text.replace(",", "").replace("\r", "").upper())

#     for m in re.compile(r"(\d{4,8})\s+(\d+\.\d{2})\s+(\d{1,2}%?)\s+(\d+\.\d{2})\s+(\d+\.\d{2})").finditer(clean):
#         rows.append({
#             "hsnSac": m.group(1), "taxableValue": float(m.group(2)),
#             "taxRate": int(m.group(3).replace("%", "")),
#             "igstAmount": float(m.group(4)), "totalTaxAmount": float(m.group(5)),
#         })

#     if not rows:
#         for m in re.compile(r"(\d{4,8})\s+(\d+\.\d{2})\s+(18%?)\s+(\d+\.\d{2})").finditer(clean):
#             rows.append({
#                 "hsnSac": m.group(1), "taxableValue": float(m.group(2)), "taxRate": 18,
#                 "igstAmount": float(m.group(4)), "totalTaxAmount": float(m.group(4)),
#             })

#     return rows


# # =========================================================================
# # FOOTER
# # =========================================================================

# def extract_invoice_footer(text: str) -> dict:
#     clean     = re.sub(r"\(CID:\d+\)", "", re.sub(r"\n+", "\n", text.replace("\r", "").upper()))
#     clean_nc  = clean.replace(",", "")
#     lines_raw = clean.split("\n")

#     def safe(pat, src=None):
#         m = re.search(pat, src or clean_nc)
#         return m.group(1).strip() if m else None

#     def line_val(label_re, val_re=r"(.+)$"):
#         for line in lines_raw:
#             m = re.search(label_re + r"\s*[:\-]?\s*" + val_re, line, re.IGNORECASE)
#             if m:
#                 val = m.group(1).strip().rstrip(".")
#                 return val if val else None
#         return None

#     pan = (safe(r"COMPANY[\'S\s]*PAN\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])")
#            or safe(r"\bPAN\b\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])"))

#     account_holder = (
#         line_val(r"A[/\s]*C\s*HOLDER[\'S\s]*NAME",
#                  r"([A-Z][A-Z\s&\.]{4,}(?:PVT\.?\s*LTD|LLP|MOTORS|WORKS|GARAGE|ENTERPRISES|SOLUTIONS|MOBILE\s*CARE|AFFRICATE[A-Z\s]*))")
#         or line_val(r"ACCOUNT\s*HOLDER[\'S\s]*NAME", r"([A-Z][A-Z\s&\.]{4,})")
#     )
#     bank_name = (
#         line_val(r"BANK\s*NAME", r"([A-Z][A-Z\s&\.]{2,}(?:BANK|FINANCIAL|FINSERV|BANK[A-Z\s]*))")
#         or line_val(r"\bBANK\b", r"([A-Z][A-Z\s]+(?:BANK|FINANCIAL))")
#     )
#     account_no = (safe(r"A[/\s]*C\s*NO\.?\s*[:\-]?\s*(\d{9,18})")
#                   or safe(r"ACCOUNT\s*(?:NUMBER|NO)\.?\s*[:\-]?\s*(\d{9,18})"))
#     ifsc_code  = (
#         safe(r"(?:BRANCH\s*(?:&|AND)?\s*)?IFS[C]?\s*CODE\s*[:\-]?\s*(?:[A-Z0-9\s\(\)&]+&\s*)?([A-Z]{4}0[A-Z0-9]{6})", clean_nc)
#         or safe(r"\b([A-Z]{4}0[A-Z0-9]{6})\b", clean_nc)
#     )
#     branch = line_val(r"BRANCH\s*(?:&|AND)?\s*IFS[C]?\s*CODE",
#                       r"([A-Z0-9\s\(\)]+?)(?:\s*&\s*[A-Z]{4}0[A-Z0-9]{6}|$)")

#     remarks = None
#     for i, line in enumerate(lines_raw):
#         if re.match(r"^REMARKS?\s*[:\-]?\s*$", line.strip(), re.IGNORECASE):
#             rl = []
#             for j in range(i + 1, len(lines_raw)):
#                 v = lines_raw[j].strip()
#                 if not v:
#                     continue
#                 if re.search(r"COMPANY|PAN\b|BANK|DECLARATION|AUTHORIS", v, re.IGNORECASE):
#                     break
#                 rl.append(v)
#             if rl:
#                 remarks = " | ".join(rl)
#             break
#         m = re.match(r"^REMARKS?\s*[:\-]?\s*(.+)$", line.strip(), re.IGNORECASE)
#         if m:
#             rl = [m.group(1).strip()]
#             for j in range(i + 1, len(lines_raw)):
#                 v = lines_raw[j].strip()
#                 if not v:
#                     continue
#                 if re.search(r"COMPANY|PAN\b|BANK|DECLARATION|AUTHORIS", v, re.IGNORECASE):
#                     break
#                 rl.append(v)
#             remarks = " | ".join(rl)
#             break

#     declaration = None
#     for i, line in enumerate(lines_raw):
#         if re.search(r"\bDECLARATION\b", line, re.IGNORECASE):
#             m = re.search(r"DECLARATION\s*[:\-]?\s*(.{10,})", line, re.IGNORECASE)
#             if m:
#                 declaration = m.group(1).strip()[:150]
#             elif i + 1 < len(lines_raw):
#                 declaration = lines_raw[i + 1].strip()[:150]
#             break
#     if not declaration:
#         m = re.search(r"(CERTIF[YI]\s+THAT\s+.{10,}?)(?:\n|$)", clean, re.IGNORECASE)
#         if m:
#             declaration = m.group(1).strip()[:150]

#     return {
#         "pan": pan,
#         "bankDetails": {
#             "accountHolder": account_holder, "bankName": bank_name,
#             "accountNo": account_no, "ifscCode": ifsc_code, "branch": branch,
#         },
#         "remarks": remarks, "declaration": declaration,
#     }


# # =========================================================================
# # MULTILINE FALLBACK
# # =========================================================================

# def extract_items_multiline(text: str) -> list:
#     items, lines, sl_no = [], [l.strip() for l in text.split("\n") if l.strip()], 0
#     for i in range(len(lines)):
#         line = lines[i]
#         if re.match(r"^\d{6,8}$", line):
#             hsn, description, qty, rate, amount = line, lines[i - 1] if i > 0 else "UNKNOWN", 1, None, None
#             for j in range(i, min(i + 6, len(lines))):
#                 l = lines[j]
#                 if re.search(rf"\b({UNIT_PATTERN})\b", l, re.IGNORECASE):
#                     m = re.search(r"(\d+\.?\d*)", l)
#                     if m:
#                         qty = float(m.group(1))
#                 nums = re.findall(r"\d+\.\d{2}", l)
#                 if nums:
#                     if not rate:
#                         rate = float(nums[0])
#                     elif not amount:
#                         amount = float(nums[-1])
#             if amount:
#                 sl_no += 1
#                 items.append({"slNo": sl_no, "description": description, "hsnSac": hsn,
#                                "quantity": qty, "unit": "NOS", "rate": rate,
#                                "amount": amount, "partCode": None, "imei": None})
#     return items


# # =========================================================================
# # QR DECODER
# # =========================================================================

# def _try_decode_qr_image(gray: np.ndarray, qr_det) -> str | None:
#     h, w = gray.shape
#     candidates = [("full", gray), ("qr", gray[:int(h * 0.4), int(w * 0.5):])]
#     for name, region in list(candidates):
#         _, th = cv2.threshold(region, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
#         candidates.append((name + "_t", th))
#     for _, c in candidates:
#         data, _, _ = qr_det.detectAndDecode(c)
#         if data:
#             return data
#     return None


# def _parse_qr_data(raw: str) -> dict:
#     import base64, json
#     parts = raw.split(".")
#     if len(parts) == 3:
#         try:
#             padded  = parts[1] + "=" * (4 - len(parts[1]) % 4)
#             result  = json.loads(base64.urlsafe_b64decode(padded))
#             if isinstance(result.get("data"), str):
#                 try:
#                     nested = json.loads(result["data"])
#                     if isinstance(nested, dict):
#                         result.pop("data")
#                         result.update(nested)
#                 except Exception:
#                     pass
#             return result
#         except Exception:
#             pass
#     try:
#         return json.loads(raw)
#     except Exception:
#         return {"raw": raw}


# def decode_invoice_qr(file_path: str) -> dict | None:
#     try:
#         import pypdfium2 as pdfium
#         qr_det = cv2.QRCodeDetector()
#         ext    = os.path.splitext(file_path)[1].lower()
#         if ext in PDF_EXTENSIONS:
#             doc = pdfium.PdfDocument(file_path)
#             for idx in range(min(len(doc), 2)):
#                 img_np = np.array(doc[idx].render(scale=300 / 72, rotation=0).to_pil())
#                 img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGBA2BGR if img_np.shape[2] == 4 else cv2.COLOR_RGB2BGR)
#                 raw = _try_decode_qr_image(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY), qr_det)
#                 if raw:
#                     doc.close()
#                     return _parse_qr_data(raw)
#             doc.close()
#         elif ext in IMAGE_EXTENSIONS:
#             raw = _try_decode_qr_image(cv2.cvtColor(_load_image_bgr(file_path), cv2.COLOR_BGR2GRAY), qr_det)
#             if raw:
#                 return _parse_qr_data(raw)
#         return None
#     except Exception:
#         return None


# # =========================================================================
# # VIVO PORTAL — DEDICATED FORMAT PARSER
# # Handles crmin.vivo.xyz repair invoices with full CGST+SGST per-line data.
# # Called automatically by parse_invoice_dynamic when the layout is detected.
# # All functions are prefixed _vivo_ to avoid name collisions.
# # =========================================================================

# def _vivo_is_layout(text: str) -> bool:
#     """
#     Return True when the text is a Vivo portal repair invoice.
#     Uses a tiered signal system so real-world photos (WhatsApp, camera)
#     with partial OCR still get detected correctly.

#     Tier-A (strong): any 1 is enough — uniquely identifies Vivo portal
#     Tier-B (weak):   need 2 — common words that together suggest Vivo
#     """
#     tier_a = [
#         r"AFFRICATE\s+MOBILE\s+CARE",   # seller name
#         r"CRMIN\.VIVO\.XYZ",             # portal URL in footer
#         r"INVOICE\s+SERIAL\s+NUMBER",    # Vivo-specific label
#         r"PAYMENT\s+TRANSACTION\s+FLOW", # Vivo-specific label
#         r"HAIJIN\s+TRADE",                # known Vivo dealer
#         r"VCARE@VIVO\.COM",               # Vivo support email
#     ]
#     tier_b = [
#         r"\bVIVO\b",
#         r"REPAIR\s+WORK\s+ORDER",
#         r"MATERIAL\s+CODE",
#         r"\bUQC\b",
#         r"AVAILABILITY\s+DATE",
#         r"TRANSPORTATION\s+MODE",
#         r"THIRD.PARTY\s+INSURANCE",
#         r"PAYMENT\s+TRANSACTION",
#         r"INVOICE\s+SERIAL",
#         r"PLACE\s+OF\s+SUPPLY",
#         r"ONLINE\s+PAYMENT",
#     ]
#     if any(re.search(s, text, re.IGNORECASE) for s in tier_a):
#         return True
#     return sum(1 for s in tier_b if re.search(s, text, re.IGNORECASE)) >= 2


# def _vivo_header_fields(text: str) -> dict:
#     """
#     Extract every key-value field from the Vivo portal header grid:
#       Payment transaction flow / amount / method / Payment Date&Time
#       Order type / Reverse charge taxable / Transportation mode
#       GSTIN number / Availability Date / Place of supply
#       Invoice serial number / Invoice date
#     """
#     def _safe(pat):
#         m = re.search(pat, text, re.IGNORECASE)
#         return m.group(1).strip() if m else None

#     # Invoice date — time-stamp may precede the date
#     inv_date = None
#     for pat in [
#         r"INVOICE\s+DATE\s*[:\-]?\s*(?:\d{1,2}:\d{2}\s*(?:AM|PM)\s*)?(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})",
#         r"INVOICE\s+DATE\s*[:\-]?\s*(\d{1,2}[-/][A-Z]{3,9}[-/]\d{2,4})",
#     ]:
#         m = re.search(pat, text, re.IGNORECASE)
#         if m:
#             inv_date = m.group(1)
#             break

#     # Invoice serial number
#     inv_serial = None
#     for pat in [
#         r"INVOICE\s+SERIAL\s+(?:NUMBER|NO)\.?\s*[:\-]?\s*([A-Z0-9]{6,})",
#         r"SERIAL\s+(?:NUMBER|NO)\.?\s*[:\-]?\s*([A-Z0-9]{6,})",
#     ]:
#         m = re.search(pat, text, re.IGNORECASE)
#         if m:
#             inv_serial = m.group(1).strip()
#             break

#     # Payment Date&Time — keep the full "HH:MM AM DD-MM-YYYY" string
#     pay_dt = _safe(
#         r"PAYMENT\s+DATE\s*[&\s]*TIME\s*[:\-]?\s*"
#         r"(\d{1,2}:\d{2}\s*(?:AM|PM)\s+\d{1,2}[-/]\d{1,2}[-/]\d{2,4})"
#     )

#     return {
#         "invoiceSerialNumber":    inv_serial,
#         "invoiceDate":            inv_date,
#         "paymentDateAndTime":     pay_dt,
#         "paymentAmount":          _safe(r"PAYMENT\s+AMOUNT\s*[:\-]?\s*(\d+\.?\d*)"),
#         "paymentMethod":          _safe(r"PAYMENT\s+METHOD\s*[:\-]?\s*([A-Z][A-Z\s]+?)(?:\s{2,}|\n|$)"),
#         "paymentTransactionFlow": _safe(r"PAYMENT\s+TRANSACTION\s+FLOW\s*[:\-]?\s*([A-Z0-9]+)"),
#         "orderType":              _safe(r"ORDER\s+TYPE\s*[:\-]?\s*([A-Z]+)"),
#         "reverseChargeTaxable":   _safe(r"REVERSE\s+CHARGE\s+TAXABLE\s*[:\-]?\s*(YES|NO|Y|N)"),
#         "gstinNumber":            (
#             _safe(r"GSTIN\s+NUMBER\s*[:\-]?\s*([A-Z0-9]{15})")
#             or _safe(r"GSTIN\s*[:\-]?\s*([A-Z0-9]{15})")
#         ),
#         "availabilityDate":       _safe(
#             r"AVAILABILITY\s+DATE\s*[:\-]?\s*"
#             r"(\d{1,2}:\d{2}\s*(?:AM|PM)\s+\d{1,2}[-/]\d{1,2}[-/]\d{2,4})"
#         ),
#         "transportationMode":     _safe(r"TRANSPORTATION\s+MODE\s*[:\-]?\s*(.+?)(?:\s{2,}|\n|$)"),
#         "placeOfSupply":          _safe(r"PLACE\s+OF\s+SUPPLY\s*[:\-]?\s*([A-Z]+(?:\s[A-Z]+)?)"),
#     }


# def _vivo_work_order_row(text: str) -> dict:
#     """
#     Extract the Repair work order / Model / IMEI / Payment method row.
#     """
#     def _safe(pat):
#         m = re.search(pat, text, re.IGNORECASE)
#         return m.group(1).strip() if m else None

#     model = _safe(r"MODEL\s*[:\-]?\s*([A-Z0-9\s]+?)(?:\s+IMEI|\s+PAYMENT|\n|$)")
#     return {
#         "repairWorkOrderNo": _safe(r"REPAIR\s+WORK\s+ORDER\s+(?:NO\.?\s*[:\-]?\s*)?([A-Z0-9]+)"),
#         "model":             model.strip() if model else None,
#         "imei":              _safe(r"IMEI\s*[:\-]?\s*(\d{15})"),
#         "paymentMethod":     _safe(r"PAYMENT\s+METHOD\s*[:\-]?\s*([A-Z][A-Z\s]+?)(?:\s{2,}|\n|$)"),
#     }


# def _vivo_seller(text: str) -> dict:
#     """Extract the seller (always Affricate Mobile Care) from the header block."""
#     def _safe(pat):
#         m = re.search(pat, text, re.IGNORECASE)
#         return m.group(1).strip() if m else None

#     name_m = re.search(
#         r"(AFFRICATE\s+MOBILE\s+CARE\s+(?:PRIVATE\s+)?(?:LIMITED|LTD\.?))",
#         text, re.IGNORECASE,
#     )
#     # Address: lines between company name line and the first key-value grid label
#     address = None
#     if name_m:
#         addr_m = re.search(
#             r"(?:AFFRICATE\s+MOBILE\s+CARE[^\n]*\n)(.+?)(?:\nPAYMENT\s+TRANSACTION|\nGSTIN\b)",
#             text, re.DOTALL | re.IGNORECASE,
#         )
#         if addr_m:
#             address = re.sub(r"\s+", " ", addr_m.group(1)).strip()

#     return {
#         "name":    name_m.group(1).strip() if name_m else None,
#         "address": address,
#         "gstin":   (
#             _safe(r"GSTIN\s+NUMBER\s*[:\-]?\s*([A-Z0-9]{15})")
#             or _safe(r"GSTIN\s*[:\-]?\s*([A-Z0-9]{15})")
#         ),
#         "email":   _safe(r"E[-\s]?MAIL\s*(?:ADDRESS\s*)?[:\-]?\s*([A-Z0-9@._\-]+)"),
#     }


# def _vivo_party(text: str, label_patterns: list) -> dict:
#     """
#     Extract a buyer / consignee block using the Vivo layout:
#       Details of the payee (Billed to)   /   Details of Consignee (Shipped to)
#         Name:    Savitri Devi
#         Address: Katihar
#         State:   BIHAR
#         State code:
#     """
#     lines = text.split("\n")
#     STOP  = re.compile(
#         r"^(REPAIR\s+WORK|MATERIAL\s+CODE|S/N\b|HSN\b|TOTAL\b"
#         r"|INVOICE\s+AMOUNT|CERTIF|AUTHORIS|AFFRICATE)",
#         re.IGNORECASE,
#     )

#     for i, line in enumerate(lines):
#         for pat in label_patterns:
#             if re.search(pat, line, re.IGNORECASE):
#                 name = address = state = state_code = gstin = None

#                 for j in range(i + 1, min(i + 20, len(lines))):
#                     l = lines[j].strip()
#                     if not l:
#                         continue
#                     if STOP.match(l):
#                         break

#                     for field_re, key in [
#                         (r"^NAME\s*[:\-]\s*(.+)$",            "name"),
#                         (r"^ADDRESS\s*[:\-]\s*(.+)$",          "address"),
#                         (r"^STATE\s*[:\-]\s*(.+)$",            "state"),
#                         (r"^STATE\s*CODE\s*[:\-]?\s*(.*)$",    "state_code"),
#                         (r"^GSTIN\s*[:\-]\s*([A-Z0-9]{15})",   "gstin"),
#                     ]:
#                         fm = re.match(field_re, l, re.IGNORECASE)
#                         if fm:
#                             v = fm.group(1).strip() or None
#                             if key == "name"       and not name:       name       = v
#                             elif key == "address"  and not address:    address    = v
#                             elif key == "state"    and not state:      state      = v
#                             elif key == "state_code":                  state_code = v
#                             elif key == "gstin"    and not gstin:      gstin      = v
#                             break

#                 if name or address:
#                     return {
#                         "name":      name,
#                         "address":   address,
#                         "state":     state,
#                         "stateCode": state_code,
#                         "gstin":     gstin,
#                     }
#     return {}


# def _vivo_items(text: str) -> list:
#     """
#     Parse Vivo portal invoice items with three cascading strategies:

#     Strategy 1 — TABLE SCAN (portal screenshots, clean PDFs)
#       Looks for a table header line then parses structured rows.
#       Each row: [S/N] part_code description HSN qty unit price discount total ...

#     Strategy 2 — FULL-TEXT PATTERN SCAN (WhatsApp photos, tilted/dark images)
#       Scans the entire OCR text for lines that contain a 6-8 digit part code
#       followed by a 4-8 digit HSN and at least one price value.
#       Works even when the table structure is completely lost.

#     Strategy 3 — HSN ANCHOR SCAN (last resort)
#       Finds every known Vivo HSN code in the text and reconstructs items
#       from the surrounding numbers, similar to the Samsung/Oppo approach.
#     """
#     # ── Known Vivo HSN codes → description hints ─────────────────────────────
#     HSN_DESC = {
#         "85177990": "Display Assembly",
#         "85177910": "Display Assembly",
#         "85177980": "Display Assembly",
#         "39269099": "Battery Cover / TPU Cover",
#         "85340000": "Battery",
#         "85258900": "Camera",
#         "85299090": "Back Cover",
#         "48211090": "Sticker",
#         "48211000": "Sticker",
#         "36249900": "Thermal Putty",
#         "36249000": "Thermal Putty",
#         "998716":   "Labour / Service Charge",
#         "998713":   "Service Charge",
#         "998714":   "Service Charge",
#     }

#     raw_lines = [l.strip() for l in text.replace(",", "").split("\n") if l.strip()]
#     items     = []

#     # ═════════════════════════════════════════════════════════════════════════
#     # STRATEGY 1 — table scan
#     # ═════════════════════════════════════════════════════════════════════════
#     def _strat1() -> list:
#         found    = []
#         in_table = False
#         buf      = []
#         sl_no    = 0

#         def _is_header(line):
#             if (re.search(r"MATERIAL\s+CODE", line, re.IGNORECASE)
#                     or (re.search(r"\bUQC\b", line, re.IGNORECASE)
#                         and re.search(r"\bHSN\b", line, re.IGNORECASE))
#                     or re.search(r"S/N\s+MATERIAL", line, re.IGNORECASE)):
#                 return True
#             if (re.search(r"\bS/N\b", line, re.IGNORECASE)
#                     and re.search(r"\bHSN\b", line, re.IGNORECASE)):
#                 return True
#             if (re.search(r"DESCRIPTION", line, re.IGNORECASE)
#                     and re.search(r"\bHSN\b", line, re.IGNORECASE)):
#                 return True
#             return False

#         def _is_data_row(line):
#             if re.match(r"^\d{1,2}\s+\d{6,8}\s+", line):
#                 return True
#             if re.match(r"^\d{6,8}\s+", line):
#                 return True
#             return False

#         def _extract_part_rest(line):
#             m = re.match(r"^\d{1,2}\s+(\d{6,8})\s+(.*)", line)
#             if m:
#                 return m.group(1), m.group(2)
#             m = re.match(r"^(\d{6,8})\s+(.*)", line)
#             if m:
#                 return m.group(1), m.group(2)
#             return None, line

#         i = 0
#         while i < len(raw_lines):
#             cl = re.sub(r"\(CID:\d+\)", "", raw_lines[i]).strip()

#             if not in_table:
#                 if _is_header(cl):
#                     in_table, buf = True, []
#                 i += 1
#                 continue

#             if re.match(
#                 r"^(TOTAL\b|INVOICE\s+AMOUNT|AMOUNT\s+CHARGEABLE|INVOICE\s+VALUE)",
#                 cl, re.IGNORECASE,
#             ):
#                 break

#             if not _is_data_row(cl):
#                 if cl and not re.search(
#                     r"^(CGST|SGST|IGST|TAX\s+RATE|UNIT\s+PRICE|TOTAL\s+PRICE|DISCOUNT\b|UQC\b)",
#                     cl, re.IGNORECASE,
#                 ):
#                     buf.append(cl)
#                 i += 1
#                 continue

#             part_code, rest = _extract_part_rest(cl)
#             if not part_code:
#                 buf, i = [], i + 1
#                 continue

#             # HSN + qty + unit
#             m_hsn = re.search(
#                 r"(\d{4,8})\s+(\d+\.?\d*|Pending)\s*(PCS|NOS|SET|pcs|nos|set)\b",
#                 rest, re.IGNORECASE,
#             )
#             if not m_hsn:
#                 m_hsn = re.search(r"(\d{4,8})\s+(\d+\.?\d*)", rest)
#                 if not m_hsn:
#                     buf, i = [], i + 1
#                     continue
#                 hsn_sac  = m_hsn.group(1)
#                 raw_qty  = m_hsn.group(2)
#                 quantity = 1.0 if raw_qty.lower() == "pending" else float(raw_qty)
#                 unit     = "PCS"
#             else:
#                 hsn_sac  = m_hsn.group(1)
#                 raw_qty  = m_hsn.group(2)
#                 quantity = 1.0 if raw_qty.lower() == "pending" else float(raw_qty)
#                 unit     = re.sub(r"\.", "", m_hsn.group(3)).upper()
#                 if unit not in ("PCS", "NOS", "SET"):
#                     unit = "PCS"

#             desc_raw    = rest[:m_hsn.start()].strip()
#             if buf:
#                 desc_raw = " ".join(buf) + " " + desc_raw
#             buf         = []
#             description = re.sub(r"\s{2,}", " ", desc_raw).strip()
#             if not description:
#                 description = HSN_DESC.get(hsn_sac, hsn_sac)

#             after = rest[m_hsn.end():].strip()
#             amts  = re.findall(r"\d+\.\d{2}", after)
#             rates = re.findall(r"(\d+(?:\.\d+)?)\s*%", after)

#             sl_no += 1
#             found.append({
#                 "slNo":        sl_no,
#                 "partCode":    normalize_part_code_ocr(part_code),
#                 "description": description,
#                 "hsnSac":      hsn_sac,
#                 "quantity":    quantity,
#                 "unit":        unit,
#                 "unitPrice":   float(amts[0]) if len(amts) >= 1 else 0.0,
#                 "discount":    float(amts[1]) if len(amts) >= 2 else 0.0,
#                 "totalPrice":  float(amts[2]) if len(amts) >= 3 else (float(amts[0]) if amts else 0.0),
#                 "cgstRate":    float(rates[0]) if len(rates) >= 1 else None,
#                 "cgstAmount":  float(amts[3]) if len(amts) >= 4 else None,
#                 "sgstRate":    float(rates[2]) if len(rates) >= 3 else None,
#                 "sgstAmount":  float(amts[4]) if len(amts) >= 5 else None,
#                 "igstRate":    float(rates[4]) if len(rates) >= 5 else None,
#                 "imei":        None,
#             })
#             i += 1
#         return found

#     # ═════════════════════════════════════════════════════════════════════════
#     # STRATEGY 2 — full-text pattern scan (for photos where table is lost)
#     # Looks for lines containing: part_code(6-8d) ... HSN(4-8d) ... price
#     # Works even when column alignment is completely gone.
#     # ═════════════════════════════════════════════════════════════════════════
#     def _strat2() -> list:
#         found  = []
#         sl_no  = 0
#         seen   = set()

#         for line in raw_lines:
#             cl = re.sub(r"\(CID:\d+\)", "", line).strip()

#             # Skip obvious non-item lines
#             if re.match(
#                 r"^(TOTAL|INVOICE|AMOUNT|CGST|SGST|IGST|TAX|DISCOUNT|PAYMENT|DETAILS|NAME|ADDRESS|STATE|REPAIR|MODEL|IMEI|PLACE|REVERSE|TRANSPORT|AVAILABILITY|ORDER|CERTIF|AUTHORIS)",
#                 cl, re.IGNORECASE,
#             ):
#                 continue

#             # Must contain at least one 4-8 digit number (potential HSN) and a price
#             if not re.search(r"\d{4,8}", cl):
#                 continue
#             if not re.search(r"\d+\.\d{2}", cl):
#                 continue

#             # Extract part code (6-8 digits at start, with or without S/N prefix)
#             part_m = re.match(r"^(?:\d{1,2}\s+)?(\d{6,8})\s+", cl)
#             if not part_m:
#                 continue
#             part_code = part_m.group(1)
#             if part_code in seen:
#                 continue

#             rest = cl[part_m.end():]

#             # Find HSN — first 4-8 digit group in rest
#             hsn_m = re.search(r"(\d{4,8})", rest)
#             if not hsn_m:
#                 continue
#             hsn_sac = hsn_m.group(1)

#             # Description = text before HSN
#             description = rest[:hsn_m.start()].strip()
#             if not description:
#                 description = HSN_DESC.get(hsn_sac, "")
#             description = re.sub(r"\s{2,}", " ", description).strip()

#             # Qty + unit after HSN
#             after_hsn = rest[hsn_m.end():]
#             qty_m = re.search(
#                 r"(\d+\.?\d*)\s*(PCS|NOS|SET|pcs|nos|set)\b",
#                 after_hsn, re.IGNORECASE,
#             )
#             if qty_m:
#                 raw_qty  = qty_m.group(1)
#                 quantity = 1.0 if raw_qty.lower() == "pending" else float(raw_qty)
#                 unit     = qty_m.group(2).upper()
#                 after_unit = after_hsn[qty_m.end():]
#             else:
#                 # Try bare number as qty
#                 bare_m = re.search(r"^\s*(\d+\.?\d*)", after_hsn)
#                 quantity = float(bare_m.group(1)) if bare_m else 1.0
#                 unit = "PCS"
#                 after_unit = after_hsn[bare_m.end():] if bare_m else after_hsn

#             amts  = re.findall(r"\d+\.\d{2}", after_unit)
#             rates = re.findall(r"(\d+(?:\.\d+)?)\s*%", after_unit)

#             seen.add(part_code)
#             sl_no += 1
#             found.append({
#                 "slNo":        sl_no,
#                 "partCode":    normalize_part_code_ocr(part_code),
#                 "description": description,
#                 "hsnSac":      hsn_sac,
#                 "quantity":    quantity,
#                 "unit":        unit,
#                 "unitPrice":   float(amts[0]) if len(amts) >= 1 else 0.0,
#                 "discount":    float(amts[1]) if len(amts) >= 2 else 0.0,
#                 "totalPrice":  float(amts[2]) if len(amts) >= 3 else (float(amts[0]) if amts else 0.0),
#                 "cgstRate":    float(rates[0]) if len(rates) >= 1 else None,
#                 "cgstAmount":  float(amts[3]) if len(amts) >= 4 else None,
#                 "sgstRate":    float(rates[2]) if len(rates) >= 3 else None,
#                 "sgstAmount":  float(amts[4]) if len(amts) >= 5 else None,
#                 "igstRate":    float(rates[4]) if len(rates) >= 5 else None,
#                 "imei":        None,
#             })
#         return found

#     # ═════════════════════════════════════════════════════════════════════════
#     # STRATEGY 3 — HSN anchor scan (last resort, like Samsung/Oppo approach)
#     # Finds every known Vivo HSN anywhere in text and reconstructs item
#     # from surrounding price numbers.
#     # ═════════════════════════════════════════════════════════════════════════
#     def _strat3() -> list:
#         found     = []
#         sl_no     = 0
#         full_text = "\n".join(raw_lines)
#         seen_hsn  = set()

#         # All known HSN patterns for Vivo repair invoices
#         hsn_pattern = re.compile(
#             r"\b(85177990|85177910|85177980|39269099|85340000|85258900"
#             r"|85299090|48211090|48211000|36249900|36249000|998716|998713|998714)\b"
#         )

#         for hsn_m in hsn_pattern.finditer(full_text):
#             hsn = hsn_m.group(1)
#             if hsn in seen_hsn:
#                 continue
#             seen_hsn.add(hsn)

#             # Take a window of text around the HSN
#             start  = max(0, hsn_m.start() - 200)
#             end    = min(len(full_text), hsn_m.end() + 300)
#             window = full_text[start:end].replace(",", "")

#             # Find part code (6-8 digits) in window before HSN
#             before     = full_text[start:hsn_m.start()]
#             part_codes = re.findall(r"\b(\d{6,8})\b", before)
#             part_code  = part_codes[-1] if part_codes else ""

#             # Find qty near HSN
#             after_hsn  = full_text[hsn_m.end():end]
#             qty_m      = re.search(r"(\d+\.?\d*)\s*(?:PCS|NOS|SET|pcs)", after_hsn, re.IGNORECASE)
#             quantity   = float(qty_m.group(1)) if qty_m else 1.0
#             unit       = "PCS"

#             # All prices in window after HSN
#             amts = re.findall(r"\d+\.\d{2}", after_hsn)

#             if not amts:
#                 continue

#             sl_no += 1
#             found.append({
#                 "slNo":        sl_no,
#                 "partCode":    normalize_part_code_ocr(part_code) if part_code else "",
#                 "description": HSN_DESC.get(hsn, hsn),
#                 "hsnSac":      hsn,
#                 "quantity":    quantity,
#                 "unit":        unit,
#                 "unitPrice":   float(amts[0]) if len(amts) >= 1 else 0.0,
#                 "discount":    float(amts[1]) if len(amts) >= 2 else 0.0,
#                 "totalPrice":  float(amts[2]) if len(amts) >= 3 else (float(amts[0]) if amts else 0.0),
#                 "cgstRate":    None,
#                 "cgstAmount":  float(amts[3]) if len(amts) >= 4 else None,
#                 "sgstRate":    None,
#                 "sgstAmount":  float(amts[4]) if len(amts) >= 5 else None,
#                 "igstRate":    None,
#                 "imei":        None,
#             })
#         return found

#     # ── Try strategies in order, return first success ─────────────────────────
#     items = _strat1()
#     if not items:
#         items = _strat2()
#     if not items:
#         items = _strat3()

#     return items


# def _vivo_totals(text: str) -> dict:
#     """
#     Extract totals from the Vivo portal summary grid:
#       Total row  →  taxableSubTotal  |  cgstTotal  |  sgstTotal
#       Invoice amount  /  Total invoice value  →  grandTotal
#       Discount (including consumption tax)
#       Total amount in INR: <words>
#     """
#     def _amt(pat):
#         m = re.search(pat, text, re.IGNORECASE)
#         return float(m.group(1)) if m else None

#     grand_total = (
#         _amt(r"TOTAL\s+INVOICE\s+VALUE\s+(\d+\.\d{2})")
#         or _amt(r"INVOICE\s+AMOUNT\s+(\d+\.\d{2})")
#         or _amt(r"PAYMENT\s+AMOUNT\s*[:\-]?\s*(\d+\.\d{2})")
#     )

#     # "Total" summary row: first number = taxable subtotal;
#     # 2nd and 3rd = CGST total and SGST total
#     sub_total = cgst_total = sgst_total = None
#     for line in text.split("\n"):
#         if re.match(r"^TOTAL\b", line, re.IGNORECASE):
#             nums = re.findall(r"\d+\.\d{2}", line)
#             if nums:
#                 sub_total = float(nums[0])
#             if len(nums) >= 3:
#                 cgst_total = float(nums[1])
#                 sgst_total = float(nums[2])
#             if not grand_total and len(nums) >= 2:
#                 grand_total = float(nums[-1])
#             break

#     tax_amount = round((cgst_total or 0) + (sgst_total or 0), 2) or None

#     # Amount in words
#     amount_in_words = None
#     m = re.search(r"TOTAL\s+AMOUNT\s+IN\s+INR\s*[:\-]?\s*(.+?)(?:\n|$)", text, re.IGNORECASE)
#     if m:
#         amount_in_words = m.group(1).strip()

#     return {
#         "taxableSubTotal": sub_total,
#         "cgstTotal":       cgst_total,
#         "sgstTotal":       sgst_total,
#         "taxAmount":       tax_amount,
#         "grandTotal":      grand_total,
#         "discount":        _amt(r"DISCOUNT\s*(?:\([^)]*\))?\s*[:\-]?\s*(\d+\.\d{2})"),
#         "amountInWords":   amount_in_words,
#     }


# def _parse_vivo_format(file_path: str, raw_text: str) -> dict:
#     """
#     Full parser for the Vivo portal invoice format.
#     Called by parse_invoice_dynamic when _vivo_is_layout() returns True.

#     Returns the same top-level "detected / vivoLayout / ..." structure so
#     the caller can handle both formats uniformly.
#     """
#     hdr        = _vivo_header_fields(raw_text)
#     work_order = _vivo_work_order_row(raw_text)
#     seller     = _vivo_seller(raw_text)
#     buyer      = _vivo_party(raw_text, [
#         r"DETAILS\s+OF\s+(?:THE\s+)?PAYEE",
#         r"BILLED?\s*TO",
#     ])
#     consignee  = _vivo_party(raw_text, [
#         r"DETAILS\s+OF\s+CONSIGNEE",
#         r"SHIPPED?\s*TO",
#         r"SHIP\s+TO",
#     ])
#     items  = _vivo_items(raw_text)
#     totals = _vivo_totals(raw_text)
#     qr     = decode_invoice_qr(file_path)   # reuse shared QR decoder

#     # Propagate device IMEI to every line item
#     device_imei = work_order.get("imei")
#     if device_imei:
#         for item in items:
#             item["imei"] = device_imei

#     # Grand total fallback
#     grand_total = totals.get("grandTotal")
#     if not grand_total and items:
#         grand_total = round(
#             sum(it.get("totalPrice", 0) or 0 for it in items)
#             + (totals.get("taxAmount") or 0), 2,
#         )

#     # Even if items is empty, return detected=True with whatever was found —
#     # the caller (API) can still use header/party/totals data from photos
#     # where the item table was completely unreadable.
#     return {
#         "detected":    True,
#         "vivoLayout":  True,

#         # ── Invoice identity ──────────────────────────────────────────────────
#         "invoiceNumber":          hdr.get("invoiceSerialNumber"),
#         "invoiceDate":            hdr.get("invoiceDate"),
#         "invoiceSerialNumber":    hdr.get("invoiceSerialNumber"),
#         "paymentDateAndTime":     hdr.get("paymentDateAndTime"),

#         # ── Payment / order meta ──────────────────────────────────────────────
#         "paymentAmount":          hdr.get("paymentAmount"),
#         "paymentMethod":          work_order.get("paymentMethod") or hdr.get("paymentMethod"),
#         "paymentTransactionFlow": hdr.get("paymentTransactionFlow"),
#         "orderType":              hdr.get("orderType"),
#         "reverseCharge":          hdr.get("reverseChargeTaxable"),
#         "transportationMode":     hdr.get("transportationMode"),
#         "availabilityDate":       hdr.get("availabilityDate"),
#         "placeOfSupply":          hdr.get("placeOfSupply"),
#         "gstinNumber":            hdr.get("gstinNumber"),

#         # ── Device / repair ───────────────────────────────────────────────────
#         "repairWorkOrder": work_order.get("repairWorkOrderNo"),
#         "model":           work_order.get("model"),
#         "imei":            work_order.get("imei"),

#         # ── Parties ───────────────────────────────────────────────────────────
#         "seller":    seller,
#         "buyer":     buyer,
#         "consignee": consignee,

#         # ── Line items (richer: per-item CGST/SGST/IGST breakdown) ────────────
#         "items": items,

#         # ── Totals ────────────────────────────────────────────────────────────
#         "taxableSubTotal": totals.get("taxableSubTotal"),
#         "cgstTotal":       totals.get("cgstTotal"),
#         "sgstTotal":       totals.get("sgstTotal"),
#         "taxAmount":       totals.get("taxAmount"),
#         "grandTotal":      grand_total,
#         "discount":        totals.get("discount"),
#         "amountInWords":   totals.get("amountInWords"),

#         # ── QR ────────────────────────────────────────────────────────────────
#         "qrData": qr,
#     }
# #====================================format 1====================================
# def parse_affricate_invoice(text: str, file_path: str) -> dict:

#     header = extract_invoice_header(text)

#     if header.get("placeOfSupply"):
#         header["placeOfSupply"] = header["placeOfSupply"].split("\n")[0].strip()

#     if header.get("buyer") and header["buyer"].get("name"):
#         if "EMAIL" in header["buyer"]["name"].upper():
#             header["buyer"]["name"] = None

#     items = extract_invoice_items(text)
#     totals = extract_invoice_totals(text)
#     tax_table = extract_hsn_tax_table(text)
#     footer = extract_invoice_footer(text)

#     if not totals.get("taxAmount") and tax_table:
#         totals["taxAmount"] = round(
#             sum(row.get("igstAmount", 0) for row in tax_table), 2
#         )

#     qr_data = decode_invoice_qr(file_path)

#     # ✅ ONLY return flat data
#     return {
#         "detected": True,
#         **header,
#         "items": items,
#         **totals,
#         "taxTable": tax_table,
#         **footer,
#         "qrData": qr_data
#     }
# #==================================format 2=========================

# def parse_haijin_invoice(text: str, file_path: str) -> dict:

#     header = extract_invoice_header(text)
#     items  = extract_invoice_items(text)
#     totals = extract_invoice_totals(text)
#     tax    = extract_hsn_tax_table(text)
#     footer = extract_invoice_footer(text)

#     # ✅ FIX taxAmount if missing
#     if not totals.get("taxAmount") and tax:
#         totals["taxAmount"] = round(
#             sum(row.get("igstAmount", 0) for row in tax), 2
#         )

#     # ✅ IMEI extraction (important for Haijin)
#     imei_list = re.findall(r"\b\d{15}\b", text)
#     if imei_list:
#         for item in items:
#             if not item.get("imei"):
#                 item["imei"] = imei_list[0]

#     # ✅ QR (optional - usually not present)
#     qr_data = decode_invoice_qr(file_path)

#     return {
#         "detected": True,
#         **header,
#         "items": items,
#         **totals,
#         "taxTable": tax,
#         **footer,
#         "qrData": qr_data
#     }

# # =========================================================================
# # MAIN
# # =========================================================================

# def parse_invoice_dynamic(file_path: str):

#     try:
#         ext = os.path.splitext(file_path)[1].lower()
#         if ext not in PDF_EXTENSIONS and ext not in IMAGE_EXTENSIONS:
#             supported = ", ".join(sorted(PDF_EXTENSIONS | IMAGE_EXTENSIONS))
#             return {"detected": False, "reason": f"Unsupported file type '{ext}'. Supported: {supported}"}

#         raw_text = extract_text(file_path)
#         if not raw_text:
#             return {"detected": False, "reason": "Empty OCR"}

#         # -----------------------
#         # AFFRICATE CHECK ✅
#         # -----------------------
#         header_check = extract_invoice_header(raw_text)
#         seller_name = (header_check.get("seller") or {}).get("name", "")

#         if seller_name and "AFFRICATE MOBILE CARE PVT LTD" in seller_name.upper():
#             return {
#                 "document": "vivo_invoice",
#                 "status": "success",
#                 "format": "1",
#                 "data": parse_affricate_invoice(raw_text, file_path)
#             }
#         # -----------------------
# # HAIJIN CHECK ✅
# # -----------------------
#         if seller_name and "HAIJIN TRADE INDIA PVT LTD" in seller_name.upper():
#             return {
#         "document": "vivo_invoice",
#         "status": "success",
#         "format": "2",
#         "data": parse_haijin_invoice(raw_text, file_path)
#              }
#         # -----------------------
#         # IMAGE FLOW
#         # -----------------------
#         if ext in IMAGE_EXTENSIONS:
#             vivo_result = _parse_vivo_format(file_path, raw_text)
#             if vivo_result.get("detected"):
#                 return vivo_result

#         # -----------------------
#         # VALIDATION
#         # -----------------------
#         if not is_invoice_text(raw_text):
#             return {"detected": False, "reason": "Not an invoice"}

#         header = extract_invoice_header(raw_text)
#         items  = extract_invoice_items(raw_text)
#         totals = extract_invoice_totals(raw_text)
#         tax    = extract_hsn_tax_table(raw_text)
#         footer = extract_invoice_footer(raw_text)

#         # IMEI logic (unchanged)
#         header_imei = header.get("headerImei")
#         if header_imei:
#             for item in items:
#                 if not item.get("imei"):
#                     item["imei"] = header_imei
#                     break

#         remarks_text = footer.get("remarks") or ""

#         imei_rm = re.search(r"\b(\d{15})\b", remarks_text)
#         if imei_rm:
#             for item in items:
#                 if not item.get("imei"):
#                     item["imei"] = imei_rm.group(1)
#                     break
#             footer["remarks"] = re.sub(r"\s*\|?\s*IMEI\s*[:\-]?\s*\d{15}", "", remarks_text).strip(" |").strip()

#         if not any(item.get("imei") for item in items):
#             imei_rt = re.search(r"IMEI\s*[:\-]?\s*(\d{15})", raw_text, re.IGNORECASE)
#             if imei_rt:
#                 for item in items:
#                     if not item.get("imei"):
#                         item["imei"] = imei_rt.group(1)
#                         break
#             footer["remarks"] = re.sub(r"\s*\|?\s*IMEI\s*[:\-]?\s*\d{15}", "", remarks_text).strip(" |").strip()

#         qr_data = decode_invoice_qr(file_path)

#         if not items:
#             items = extract_items_multiline(raw_text)
#         if not items:
#             return {"detected": False, "reason": "No items detected", "rawPreview": raw_text[:500]}

#         grand_total = totals.get("grandTotal")
#         if not grand_total:
#             grand_total = round(
#                 sum(i.get("amount", 0) or 0 for i in items) + (totals.get("taxAmount") or 0), 2)

#         # -----------------------
#         # FINAL RETURN (FORMAT NEW)
#         # -----------------------
#         return {
#             "document": "vivo_invoice",
#             "status": "success",
#             "format": "new",
#             "data": {
#                 "detected": True,
#                 "irn": header.get("irn"), "ackNo": header.get("ackNo"), "ackDate": header.get("ackDate"),
#                 "invoiceNumber": header.get("invoiceNumber"), "invoiceDate": header.get("invoiceDate"),
#                 "deliveryNote": header.get("deliveryNote"), "modeOfPayment": header.get("modeOfPayment"),
#                 "referenceNoAndDate": header.get("referenceNoAndDate"), "buyerOrderNo": header.get("buyerOrderNo"),
#                 "dispatchDocNo": header.get("dispatchDocNo"), "dispatchedThrough": header.get("dispatchedThrough"),
#                 "destination": header.get("destination"), "termsOfDelivery": header.get("termsOfDelivery"),
#                 "placeOfSupply": header.get("placeOfSupply"), "reverseCharge": header.get("reverseCharge"),
#                 "seller": header.get("seller"), "consignee": header.get("consignee"), "buyer": header.get("buyer"),
#                 "repairWorkOrder": header.get("repairWorkOrder"),
#                 "model": header.get("model"),
#                 "transportationMode": header.get("transportationMode"),
#                 "items": items,
#                 "subTotal": totals.get("subTotal"), "taxAmount": totals.get("taxAmount"),
#                 "grandTotal": grand_total, "paymentAmount": totals.get("paymentAmount"),
#                 "discount": totals.get("discount"), "amountInWords": totals.get("amountInWords"),
#                 "taxAmountInWords": totals.get("taxAmountInWords"),
#                 "taxTable": tax,
#                 "pan": footer.get("pan"), "bankDetails": footer.get("bankDetails"),
#                 "remarks": footer.get("remarks"), "declaration": footer.get("declaration"),
#                 "qrData": qr_data,
#             }
#         }

#     except Exception as e:
#         return {"detected": False, "error": str(