"""
Lava Mobile Purchase Invoice Parser  (v2 — Handwriting-Optimised)
=================================================================
Handles handwritten + printed retail invoices from mobile shops.

Key v2 improvements over v1:
  - Image preprocessing: CLAHE contrast + sharpening for faded handwriting
  - Smart rotation: auto-tries 0°/90°/180°/270° if OCR output is poor
  - Robust customer extraction: handles CUSTOMER'S NAME, embedded phones
  - IMEI recovery: joins spaced digits near IMEI label
  - Pricing cross-validation: back-calculates missing fields
  - More invoice-number patterns: Book No, Sl. No, composite LT/23-24

Supported document types: Tax Invoice, Retail Invoice, Cash Memo, Bill
Supported formats: JPG/PNG images (scanned/photographed), PDF
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from app.ocr_engine import extract_text_enhanced as _ocr_extract


# ═════════════════════════════════════════════════════════════════════════════
#  1.  SMART OCR  (delegates to shared extract_text_enhanced in ocr_engine.py)
# ═════════════════════════════════════════════════════════════════════════════


# ═════════════════════════════════════════════════════════════════════════════
#  2.  LOW-LEVEL HELPERS
# ═════════════════════════════════════════════════════════════════════════════

def _clean(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v)).strip() if v else ""


def _to_float(v: Any) -> Optional[float]:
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


def _correct_gstin(val: str) -> str:
    if not val:
        return ""
    val = val.upper().strip().replace(" ", "")
    if len(val) < 15:
        return val
    chars = list(val)
    digit_pos = {0, 1, 6, 7, 8, 9, 12}
    for i in range(min(15, len(chars))):
        if i in digit_pos:
            if chars[i] == 'O':
                chars[i] = '0'
            if chars[i] in ('I', 'L', 'l'):
                chars[i] = '1'
    return "".join(chars)


_GSTIN_RE = re.compile(
    r"\b([0-9OIL]{2}[A-Z]{5}[0-9OIL]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b"
)


def _find_all_gstins(text: str) -> List[str]:
    raw = _GSTIN_RE.findall(text.upper().replace(" ", ""))
    return [_correct_gstin(g) for g in raw]


# ═════════════════════════════════════════════════════════════════════════════
#  3.  DOCUMENT META  (type, number, date)
# ═════════════════════════════════════════════════════════════════════════════

def _document_type(text: str) -> str:
    up = text.upper()
    top = up[:400]
    if "TAX INVOICE" in top or "TAXINVOICE" in top.replace(" ", ""):
        return "Tax Invoice"
    if "RETAIL INVOICE" in top or "RETAILINVOICE" in top.replace(" ", ""):
        return "Retail Invoice"
    if "CASH MEMO" in up:
        return "Cash Memo"
    if "CASH BILL" in up:
        return "Cash Bill"
    if "INVOICE" in up:
        return "Invoice"
    return "Bill"


def _invoice_number(lines: List[str], text: str) -> Optional[str]:
    # Only search top portion (header area) to avoid product serial nos
    top = text.upper()[:600]

    for pat in [
        r"INVOICE\s*NO\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{1,20})",
        r"INV\.?\s*NO\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{1,20})",
        r"BILL\s*NO\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{1,20})",
        r"BOOK\s*NO\.?\s*[:\-]?\s*([A-Z0-9]{2,10})",
        # "No. LT/23-24  3102"
        r"NO\.?\s*(?:LT|SB|INV)[/\-][0-9A-Z/\-]{3,12}\s+(\d{2,6})",
        # "No. A002106"
        r"\bNO\.?\s*[:\-]?\s*([A-Z]{1,3}\d{4,8})\b",
        # "Sl. No." / "SI. No." / "S. No." — in header
        r"S[LI]\.?\s*NO\.?\s*[:\-]?\s*(\d{2,6}[A-Z]?)\b",
        r"\bS\.?\s*NO\.?\s*[:\-]?\s*(\d{2,6}[A-Z]?)\b",
        # Plain number after "No."
        r"\bNO\.?\s*[:\-]?\s*(\d{3,6})\b",
    ]:
        m = re.search(pat, top)
        if m:
            cand = m.group(1).strip().rstrip(".")
            if cand and cand not in ("", "DATE", "NULL", "NO") \
                    and not re.match(r"^(2024|2025|2026)$", cand) \
                    and not re.match(r"^\d{15}$", cand):
                return cand
    return None


def _invoice_date(text: str) -> Optional[str]:
    up = text.upper()
    for pat in [
        r"INVOICE\s*DATE\s*[:\-.]?\s*(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4})",
        r"\bDATE\s*[:\-.]?\s*(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4})",
        r"\bDATED?\s*[:\-.]?\s*(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4})",
        r"\bDT\.?\s*[:\-.]?\s*(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4})",
        # "Dana" / "Data" — OCR misreads of "Date"
        r"\bDANA?\s*[:\-.]?\s*(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4})",
    ]:
        m = re.search(pat, up)
        if m:
            return m.group(1)
    m = re.search(r"\b(\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4})\b", up)
    return m.group(1) if m else None


# ═════════════════════════════════════════════════════════════════════════════
#  4.  SELLER EXTRACTION
# ═════════════════════════════════════════════════════════════════════════════

_SHOP_KEYWORDS = (
    "MOBILE", "TELECOM", "ELECTRONICS", "COMMUNICATION", "ENTERPRISES",
    "TRADERS", "STORE", "SHOPS", "GALLERY", "CENTER", "CENTRE", "AGENCY",
    "DISTRIBUTOR", "DEALER", "SALES", "SERVICES", "RELIFE", "SAGAR",
)

_SKIP_LINE_RE = re.compile(
    r"^(TAX\s*INVOICE|CASH\s*MEMO|RETAIL\s*INVOICE|INVOICE|GSTIN|GST\s*NO|PAN\s*NO|"
    r"EMAIL|PROP\b|DATE|BILL\s*NO|ITEM|DEALS?\s*IN|"
    r"BRAND|MODEL|IMEI|SERIAL|BATTERY|CHARGER|SL\.|S\.\s*NO|HSN|"
    r"SAMSUNG|VIVO|OPPO|REALME|MI\b|NOKIA|ONEPLUS|BAJAJ|USHA|KENSTAR|LG\b|"
    r"APPLE|\u00a9)",
    re.IGNORECASE,
)


def _extract_seller(lines: List[str], text: str) -> Dict[str, Any]:
    upper_lines = [l.upper() for l in lines]
    all_gstins = _find_all_gstins(text)

    gstin = all_gstins[0] if all_gstins else None
    pan: Optional[str] = None

    m_pan = re.search(
        r"\bPAN\s*(?:NO\.?\s*|:\s*)?:?\s*([A-Z]{5}\d{4}[A-Z])\b",
        text.upper().replace(" ", ""),
    )
    if m_pan:
        pan = m_pan.group(1)
    elif gstin and len(gstin) >= 12:
        pan = gstin[2:12]

    email = _first(r"([\w.\-]+@[\w.\-]+\.\w+)", text)

    # Seller phones — ALL 10-digit mobiles in the top 10 lines
    top_text = "\n".join(lines[:10])
    seller_phones = re.findall(r"\b([6-9]\d{9})\b", top_text)
    phone = seller_phones[0] if seller_phones else None

    # Seller name — look for lines with shop-indicator keywords
    name: Optional[str] = None
    name_idx = -1
    for idx, uline in enumerate(upper_lines[:10]):
        if _SKIP_LINE_RE.match(uline):
            continue
        if len(uline.strip()) < 4:
            continue
        if any(kw in uline for kw in _SHOP_KEYWORDS):
            raw = lines[idx]
            # strip trailing phone / "Mob:" from name line
            raw = re.sub(
                r"\s*(?:M(?:OB)?\.?\s*[-:.]?\s*\d{10}|PHONE\s*[-:.]?\s*\d+).*$",
                "", raw, flags=re.IGNORECASE
            ).strip()
            # strip leading GST / "For:"
            raw = re.sub(r"^(?:FOR\s*[:.]?\s*|M/S\s+)", "", raw, flags=re.IGNORECASE)
            name = _clean(raw).title()
            name_idx = idx
            break

    # Fallback: "For: <shop name>" in footer
    if not name:
        m_for = re.search(
            r"\bFOR\s*[:\.]?\s*([A-Z][A-Z\s&]+(?:MOBILE|TELECOM|ELECTRONICS|GALLERY))",
            text.upper(),
        )
        if m_for:
            name = m_for.group(1).strip().title()

    # Fallback: first non-label line
    if not name:
        for idx, uline in enumerate(upper_lines[:6]):
            if _SKIP_LINE_RE.match(uline):
                continue
            if re.match(r"^[A-Z]", uline) and len(uline.strip()) >= 5:
                name = _clean(lines[idx]).title()
                name_idx = idx
                break

    # Address: 1-3 lines after seller name that look like addresses
    addr_parts: List[str] = []
    if name_idx >= 0:
        for line in lines[name_idx + 1: name_idx + 5]:
            u = line.upper().strip()
            if _SKIP_LINE_RE.match(u):
                break
            if re.match(r"^(GSTIN|GST|PAN|INVOICE|DATE|NAME|TO\b|EMAIL|PHONE|BUYER)", u):
                break
            if len(u) > 3:
                addr_parts.append(_clean(line).title())
            if len(addr_parts) >= 2:
                break

    return {
        "name": name,
        "address": ", ".join(addr_parts) if addr_parts else None,
        "phone": phone,
        "gstin": gstin,
        "pan": pan,
        "email": email,
    }


# ═════════════════════════════════════════════════════════════════════════════
#  5.  CUSTOMER EXTRACTION
# ═════════════════════════════════════════════════════════════════════════════

_BIZ_WORDS = (
    "MOBILE", "TELECOM", "ELECTRONICS", "PVT", "PRIVATE", "LIMITED",
    "INDUSTRIES", "ENTERPRISES", "TRADERS", "DISTRIBUTOR", "LTD", "LLC",
    "SERVICES", "SALES", "SOLUTIONS", "GALLERY", "COMMUNICATION",
    "SAGAR", "RELIFE",
)


def _looks_like_person(name: str) -> bool:
    n = name.upper().replace(" ", "")
    for bw in _BIZ_WORDS:
        if bw.replace(" ", "") in n:
            return False
    if len(name) < 2 or len(name) > 60:
        return False
    if sum(c.isdigit() for c in name) > 3:
        return False
    return True


def _clean_customer_name(raw: str) -> str:
    """Strip phone numbers, labels, and noise from a raw name capture."""
    # Strip phone in parentheses: "Munaki Devi (6200778422)"
    raw = re.sub(r"\s*\(\d{10,}\)", "", raw)
    # Strip trailing  Mob./Phone/Contact + number
    raw = re.split(
        r"\b(MOB\b|MOBILE|PHONE|CONTACT|ADDRESS|GSTIN|GST|DATE|CITY|PINCODE|ADD\b)",
        raw
    )[0]
    # Strip stray digits at end
    raw = re.sub(r"\s*\d{5,}$", "", raw)
    # Strip dots, dashes, colons, leading "Ms/Mr/Mrs"
    raw = raw.strip(".,;:- \t")
    return raw


def _extract_customer(lines: List[str], text: str) -> Dict[str, Any]:
    upper = text.upper()
    upper_lines = [l.upper().strip() for l in lines]

    name: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    gstin: Optional[str] = None

    # ── Name — capture full line after label, then clean ─────────────────────
    name_patterns = [
        # "Customer's Name........Munaki Devi (6200...)"
        r"CUSTOMER'?S?\s*NAME\s*[.:\-]{0,15}\s*(.+?)$",
        # "Name......Saroj Devi"
        r"\bNAME\s*[.:\-]{0,15}\s*(.+?)$",
        # "Buyer......Khushboo Devi Mob.: 9504..."
        r"\bBUYER\s*[.:\-]{0,15}\s*(.+?)$",
        # "To, SHIV KUMAR"  /  "To SHIV KUMAR"
        r"\bTO\s*[,:\-]?\s+([A-Z][A-Z\s]{2,40}?)$",
        # "Purchaser:"
        r"\bPURCHASER\s*[.:\-]{0,10}\s*(.+?)$",
    ]

    for pat in name_patterns:
        m = re.search(pat, upper, re.MULTILINE)
        if m:
            raw = _clean_customer_name(m.group(1))
            if _looks_like_person(raw):
                name = raw.title()
                break

    # Look-ahead fallback: label on its own line, value on the next
    if not name:
        for i, uline in enumerate(upper_lines):
            stripped = uline.rstrip(".:- ")
            if re.match(r"^(CUSTOMER'?S?\s*NAME|NAME|BUYER|TO)\s*$", stripped):
                for j in range(i + 1, min(i + 4, len(lines))):
                    cand = lines[j].strip()
                    if not cand:
                        continue
                    if re.match(r"^(ADDRESS|MOB|PHONE|GSTIN|DATE|HSN|MODEL|IMEI)", cand.upper()):
                        break
                    cleaned = _clean_customer_name(cand.upper())
                    if _looks_like_person(cleaned):
                        name = cleaned.title()
                        break
                if name:
                    break

    # ── Customer Phone ───────────────────────────────────────────────────────
    # Priority 1: explicit label
    for pat in [
        r"CUSTOMER\s*MOBILE\s*(?:NO\.?)?\s*[.:\-]+\s*(\d{10})",
        r"CONTACT\s*NO\.?\s*[.:\-]+\s*(\d{10})",
        r"CUSTOMER\s*(?:MOB|PHONE)\s*[.:\-]+\s*(\d{10})",
    ]:
        m = re.search(pat, upper)
        if m:
            phone = m.group(1)
            break

    # Priority 2: phone embedded in name/buyer line
    if not phone:
        for pat in [
            r"(?:NAME|BUYER|CUSTOMER)\s*.*?(\b[6-9]\d{9})\b",
        ]:
            m = re.search(pat, upper)
            if m:
                phone = m.group(1)
                break

    # Priority 3: phone near "Mob.:" in the customer region
    if not phone:
        m = re.search(r"\bMOB\.?\s*[:\-.]?\s*([6-9]\d{9})", upper)
        if m:
            phone = m.group(1)

    # Priority 4: non-seller phone (skip phones in the top 5 lines)
    if not phone:
        seller_region = "\n".join(lines[:5])
        seller_phones = set(re.findall(r"\b([6-9]\d{9})\b", seller_region))
        all_phones = re.findall(r"\b([6-9]\d{9})\b", text)
        for p in all_phones:
            if p not in seller_phones:
                phone = p
                break

    # ── Address ──────────────────────────────────────────────────────────────
    m_addr = re.search(r"ADDRESS\s*[.:\-]{0,15}\s*(.+?)$", upper, re.MULTILINE)
    if m_addr:
        addr_raw = m_addr.group(1).strip()
        # Strip phone noise from address
        addr_raw = re.sub(r"\s*\(\d{10}\)", "", addr_raw)
        if len(addr_raw) > 3:
            address = addr_raw.title()

    if not address:
        for i, uline in enumerate(upper_lines):
            if re.match(r"^ADDRESS\b", uline):
                rest = re.sub(r"^ADDRESS\s*[.:\-]+\s*", "", lines[i]).strip()
                if len(rest) > 3:
                    address = rest.title()
                elif i + 1 < len(lines):
                    address = lines[i + 1].strip().title()
                break

    # ── GSTIN (customer) ─────────────────────────────────────────────────────
    all_gstins = _find_all_gstins(text)
    if len(all_gstins) >= 2:
        gstin = all_gstins[1]

    return {
        "name": name,
        "address": address,
        "phone": phone,
        "gstin": gstin,
    }


# ═════════════════════════════════════════════════════════════════════════════
#  6.  PRODUCT EXTRACTION  (brand, model, color, RAM/storage, HSN)
# ═════════════════════════════════════════════════════════════════════════════

def _extract_brand(text: str) -> str:
    up = text.upper()
    if "LAVA" in up:
        return "Lava"
    m = re.search(
        r"\bBRAND\s*[.:\-]?\s*([A-Z][A-Z\s]{2,20}?)(?:\n|MODEL|IMEI|$)", up
    )
    if m:
        brand = re.split(r"\b(MODEL|IMEI|SERIAL|COLOUR|COLOR)\b", m.group(1))[0].strip()
        return brand.title()
    # Check common mobile brand names
    for b in ("SAMSUNG", "OPPO", "VIVO", "REALME", "XIAOMI", "REDMI",
              "MOTOROLA", "NOKIA", "IQOO", "POCO", "ONEPLUS", "APPLE"):
        if b in up:
            return b.title()
    return "Lava"


def _extract_model(text: str) -> Optional[str]:
    up = text.upper()

    # ── Step 1: Explicit label ────────────────────────────────────────────────
    label_patterns = [
        # "Model No. BLAZE DUO 2 5G"  or  "MODEL NO. LAVA Blaze3 Sa(6/128)"
        r"(?:MODEL\s*NO\.?|MODEL\s*NUMBER|MODEL)\s*[.:\-]?\s*(?:LAVA\s*)?([A-Z0-9][A-Z0-9\s\(\)/\-\.]{2,45})",
        # "DisplayName LAVA BLAZE X 6/128 TITANIUM GR"
        r"DISPLAYNAME\s*[.:\-]?\s*(?:LAVA\s+)?([A-Z0-9][A-Z0-9\s\(\)/\-\.]{2,45})",
        # "Mobile Company: Lava ..... Model: Yuva (52)"
        r"MOBILE\s*COMPANY\s*[.:\-]{0,10}\s*LAVA\s*[.:\-]{0,20}\s*MODEL\s*[.:\-]?\s*([A-Z0-9][A-Z0-9\s\(\)/\-\.]{2,30})",
    ]
    for pat in label_patterns:
        m = re.search(pat, up)
        if m:
            raw = m.group(1)
            raw = re.split(
                r"\b(IMEI|BATTERY|CHARGER|COLOUR|COLOR|QTY|RATE|AMOUNT|"
                r"S\.?N|HSN|HEADPHONE|MODE\b|BRAND|\d{15})\b",
                raw,
            )[0]
            raw = raw.strip(".,: -")
            raw = re.sub(r"\s{2,}", " ", raw).strip()
            if 2 <= len(raw) <= 50:
                return raw.title()

    # ── Step 2: Lava model-series keyword scan ────────────────────────────────
    # Covers: Blaze (all variants), Yuva, Shark, Agni, O2, BE
    series_patterns = [
        # BLAZE with all known sub-models
        r"BLAZE\s*(?:CURVE|ANGEL\s*(?:TITANIUM|PRO)?|AMOLED\s*\d?|"
        r"DUO\s*2?\s*5?G?|X\s*(?:5G|PRO)?|PRO\s*(?:5G|GOLD)?|"
        r"NXT|3\s*(?:5G|SA)?|2\s*5G|5G|[A-Z0-9]+)?"
        r"(?:\s*\(?\d+[/+]\d+\)?)?"
        r"(?:\s*(?:TITANIUM|BLACK|BLUE|GREEN|RED|GOLD|GR)\b)?",
        # YUVA
        r"YUVA\s*(?:5[26]|2|3|PRO|[A-Z0-9]+)?(?:\s*\(?\d+[/+]\d+\)?)?",
        # SHARK
        r"SHARK\s*(?:56|SG|[0-9]+)?(?:\s*\(?\d+[/+]\d+\)?)?",
        # AGNI
        r"AGNI\s*(?:2|3|5G|[A-Z0-9]+)?",
        # O2 / BE
        r"O2\s*(?:PLUS|PRO)?",
        r"BE\s*\d+",
        # Prodigal / ProGold  (OCR variants)
        r"(?:PRODIGAL|PROGOLD)\s*(?:TITANIUM)?",
    ]
    for pat in series_patterns:
        m = re.search(pat, up)
        if m:
            model = re.sub(r"\s{2,}", " ", m.group(0)).strip()
            if len(model) >= 4:
                return model.title()

    # ── Step 3: "LAVA <model>" ────────────────────────────────────────────────
    m = re.search(r"\bLAVA\b\s+([A-Z][A-Z0-9\s\(\)/\-\.]{2,35})", up)
    if m:
        raw = m.group(1)
        raw = re.split(r"\b(IMEI|BATTERY|CHARGER|COLOUR|QTY|HSN|BATT|CHARGE)\b", raw)[0]
        raw = raw.strip(".,:- ")
        if 3 <= len(raw) <= 50:
            return raw.title()

    # ── Step 4: "DESCRIPTION OF GOODS" section ────────────────────────────────
    m = re.search(r"DESCRIPTION\s*(?:OF\s*GOODS?)?\s*[.:\-]?\s*(.+?)$", up, re.MULTILINE)
    if m:
        raw = m.group(1).strip()
        if re.search(r"LAVA|BLAZE|YUVA|SHARK|AGNI", raw):
            raw = re.sub(r"^LAVA\s*", "", raw)
            raw = re.split(r"\b(IMEI|QTY|HSN|RATE|AMOUNT)\b", raw)[0].strip(".,: -")
            if 3 <= len(raw) <= 50:
                return raw.title()

    return None


def _extract_color(text: str) -> Optional[str]:
    up = text.upper()
    m = re.search(
        r"COLOU?R\s*[.:\-]?\s*([A-Z][A-Z\s]{1,20}?)(?:\n|IMEI|MODEL|BRAND|QTY|$)",
        up,
    )
    if m:
        color = m.group(1).strip(".,:- ")
        if 2 <= len(color) <= 25:
            return color.title()

    _COLORS = [
        "TITANIUM GR", "TITANIUM GREEN", "TITANIUM",
        "BLACK", "BLUE", "GREEN", "RED", "GOLD", "WHITE",
        "SILVER", "PURPLE", "CYAN", "ORANGE", "GREY", "GRAY", "BRONZE",
    ]
    for c in _COLORS:
        if re.search(r"\b" + c + r"\b", up):
            return c.title()
    return None


def _extract_ram_storage(text: str) -> Optional[str]:
    # (6/128)  or  6/128  or  4+64  or  6GB/128GB
    m = re.search(r"\(?\s*(\d{1,2})\s*[/+]\s*(\d{2,3})\s*(?:GB)?\s*\)?", text.upper())
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    return None


def _extract_hsn(text: str) -> Optional[str]:
    up = text.upper()
    m = re.search(r"HSN\s*(?:CODE|SAC|NO\.?)?\s*[.:\-]?\s*(\d{4,8})", up)
    if m:
        return m.group(1)
    for h in re.findall(r"\b(\d{8})\b", up):
        if not h.startswith(("2024", "2025", "2026", "3515", "3554", "3559")):
            return h
    return None


# ═════════════════════════════════════════════════════════════════════════════
#  7.  DEVICE IDENTIFIERS  (IMEI, serial, battery, charger)
# ═════════════════════════════════════════════════════════════════════════════

def _extract_imeis(lines: List[str], text: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Extract up to two IMEI numbers (15 digits).
    Strategy:
      1. Labelled IMEI with exact 15 digits
      2. Labelled IMEI — join ALL digits on the line (handles spaced "355 491 48...")
      3. Fallback: any 15-digit number in text
    """
    up = text.upper()

    imei1: Optional[str] = None
    imei2: Optional[str] = None

    # ── Labelled exact match ──────────────────────────────────────────────────
    for pat in [
        r"IMEI\s*(?:\(M\)|NO\.?\s*1|1|NO\.?)\s*[.:\-]?\s*(\d{15})",
        r"IMEI\s*[.:\-]?\s*(\d{15})",
        r"I\.?M\.?E\.?I\.?\s*[.:\-]?\s*(\d{15})",
    ]:
        m = re.search(pat, up)
        if m:
            imei1 = m.group(1)
            break

    for pat in [
        r"IMEI\s*(?:\(S\)|NO\.?\s*2|2)\s*[.:\-]?\s*(\d{15})",
    ]:
        m = re.search(pat, up)
        if m:
            imei2 = m.group(1)
            break

    # ── Digit-join on IMEI lines (handles handwriting space artifacts) ────────
    if not imei1:
        for line in lines:
            uline = line.upper()
            if "IMEI" in uline or "I.M.E.I" in uline:
                digits = re.sub(r"[^0-9]", "", line)
                if len(digits) >= 30:
                    # two IMEIs on one line
                    if not imei1:
                        imei1 = digits[:15]
                    if not imei2 and len(digits) >= 30:
                        imei2 = digits[15:30]
                elif len(digits) >= 15:
                    if not imei1:
                        imei1 = digits[:15]

    # For IMEI2: check lines with "IMEI" + "2" or "IMEI NO.2"
    if not imei2:
        for line in lines:
            uline = line.upper()
            if re.search(r"IMEI\s*(?:\(S\)|NO\.?\s*2|2)", uline):
                digits = re.sub(r"[^0-9]", "", line)
                if len(digits) >= 15:
                    cand = digits[:15]
                    if cand != imei1:
                        imei2 = cand

    # ── Fallback: all 15-digit numbers ────────────────────────────────────────
    all_15 = re.findall(r"\b(\d{15})\b", text)
    if not imei1 and all_15:
        imei1 = all_15[0]
    if not imei2 and len(all_15) >= 2:
        for c in all_15[1:]:
            if c != imei1:
                imei2 = c
                break

    return imei1, imei2


def _extract_serial_no(text: str) -> Optional[str]:
    up = text.upper()
    for pat in [
        r"S\.?R\.?\s*NO\.?\s*[.:\-]?\s*([A-Z0-9]{5,25})",
        r"SERIAL\s*NO\.?\s*[.:\-]?\s*([A-Z0-9]{5,25})",
    ]:
        m = re.search(pat, up)
        if m:
            cand = m.group(1).strip()
            if re.search(r"\d", cand) and cand not in ("NO",):
                return cand
    return None


def _extract_battery_no(text: str) -> Optional[str]:
    up = text.upper()
    m = re.search(r"BATT(?:ERY)?\s*NO\.?\s*[.:\-]?\s*([A-Z0-9]{2,25})", up)
    if m and m.group(1).strip() not in ("NO", "N", ""):
        return m.group(1).strip()
    return None


def _extract_charger_no(text: str) -> Optional[str]:
    up = text.upper()
    for pat in [
        r"CHARGER\s*NO\.?\s*[.:\-]?\s*([A-Z0-9/]{2,25})",
        r"CHARG(?:ER)?\s*NO\.?\s*[.:\-]?\s*([A-Z0-9/]{2,25})",
    ]:
        m = re.search(pat, up)
        if m and m.group(1).strip() not in ("NO", "N", ""):
            return m.group(1).strip()
    return None


# ═════════════════════════════════════════════════════════════════════════════
#  8.  PRICING EXTRACTION  (with cross-validation)
# ═════════════════════════════════════════════════════════════════════════════

def _extract_pricing(text: str) -> Dict[str, Any]:
    up = text.upper()

    def _find(*patterns) -> Optional[float]:
        for pat in patterns:
            m = re.search(pat, up, re.MULTILINE | re.IGNORECASE)
            if m:
                val = _to_float(m.group(1))
                if val and val > 0:
                    return val
        return None

    # ── Grand Total ───────────────────────────────────────────────────────────
    grand_total = _find(
        r"G\.?\s*TOTAL\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"GRAND\s*TOTAL\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"G\.?\s*AMOUNT\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*INVOICE\s*VALUE\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*WITH\s*GST\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"NET\s*TOTAL\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*AMOUNT\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"NET\s*AMOUNT\s*[.:\-]?\s*([\d,]+\.?\d*)",
    )

    if not grand_total:
        m = re.search(r"\bTOTAL\s*[.:\-]?\s*([\d,]{4,}\.?\d*)\b", up)
        if m:
            grand_total = _to_float(m.group(1))

    # ── Unit Price / Rate ─────────────────────────────────────────────────────
    unit_price = _find(
        r"RATE\s*[.:\-]?\s*(?:RS\.?\s*)?([\d,]+\.?\d*)",
        r"UNIT\s*PRICE\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"MRP\s*[.:\-]?\s*([\d,]+\.?\d*)",
    )

    # ── Taxable Amount ────────────────────────────────────────────────────────
    taxable_amount = _find(
        r"TAXABLE\s*(?:AMOUNT|VALUE)\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"BASIC\s*AMOUNT\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"TOTAL\s*AMOUNT\s*BEFOR\S*\s*TAX\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"AMOUNT\s*BEFORE\s*TAX\s*[.:\-]?\s*([\d,]+\.?\d*)",
        r"ADD\s*[/.]?\s*TAXABLE\s*VALUE\s*[.:\-]?\s*([\d,]+\.?\d*)",
    )

    # ── CGST ──────────────────────────────────────────────────────────────────
    cgst_rate_s = _first(r"CGST\s*@?\s*(\d+(?:\.\d+)?)\s*%", up)
    cgst_rate = float(cgst_rate_s) if cgst_rate_s else None
    cgst_amount = _find(
        r"CGST\s*(?:PAYBLE|PAYABLE)?\s*[.:\-]?\s*([\d,]+\.\d{2})",
        r"CGST\s*@?\s*[\d.]+\s*%\s*([\d,]+\.\d{2})",
        r"CGST\s+AMT\.?\s*([\d,]+\.\d{2})",
    )

    # ── SGST ──────────────────────────────────────────────────────────────────
    sgst_rate_s = _first(r"SGST\s*@?\s*(\d+(?:\.\d+)?)\s*%", up)
    sgst_rate = float(sgst_rate_s) if sgst_rate_s else None
    sgst_amount = _find(
        r"SGST\s*(?:PAYBLE|PAYABLE)?\s*[.:\-]?\s*([\d,]+\.\d{2})",
        r"SGST\s*@?\s*[\d.]+\s*%\s*([\d,]+\.\d{2})",
        r"SGST\s+AMT\.?\s*([\d,]+\.\d{2})",
    )

    # ── IGST ──────────────────────────────────────────────────────────────────
    igst_rate_s = _first(r"I\.?GST\s*@?\s*(\d+(?:\.\d+)?)\s*%", up)
    igst_rate = float(igst_rate_s) if igst_rate_s else None
    igst_amount = _find(
        r"I\.?GST\s*(?:PAYBLE|PAYABLE)?\s*[.:\-]?\s*([\d,]+\.\d{2})",
        r"I\.?GST\s*@?\s*[\d.]+\s*%\s*([\d,]+\.\d{2})",
    )

    # ── Cross-validation: back-calculate missing fields ───────────────────────
    total_tax = (cgst_amount or 0) + (sgst_amount or 0) + (igst_amount or 0)

    if not taxable_amount and grand_total and total_tax > 0:
        taxable_amount = round(grand_total - total_tax, 2)

    if not grand_total and taxable_amount and total_tax > 0:
        grand_total = round(taxable_amount + total_tax, 2)

    # If only AMOUNT column is present (no TOTAL), treat it as grand total
    if not grand_total:
        m = re.search(r"\bAMOUNT\s*(?:\(RS\.?\))?\s*[.:\-]?\s*([\d,]{4,}\.?\d*)", up)
        if m:
            grand_total = _to_float(m.group(1))

    # ── Quantity ──────────────────────────────────────────────────────────────
    qty = 1
    m_qty = re.search(r"\bQ(?:NT|TY)\.?\s*[.:\-]?\s*0*(\d{1,3})\b", up)
    if m_qty:
        qty = int(m_qty.group(1))

    # ── Amount in Words ───────────────────────────────────────────────────────
    amount_in_words: Optional[str] = None
    _WORD_KW = re.compile(
        r"\b(THOUSAND|LAKH|HUNDRED|ONLY|RUPEES)\b", re.IGNORECASE
    )
    _BAD_PREFIX = re.compile(
        r"^(NOTE|GOODS|WARRANTY|TERMS|CONDITION|THE\s|PLEASE|SERVICE|"
        r"DISPUTES|N\.?B\.?|LATEST|PRINT|\d+\.\s)",
        re.IGNORECASE,
    )

    # First try labelled: "Rs. (in words):" / "Rupees (in Word):"
    m_riw = re.search(
        r"(?:RUPEES?\s*\(?IN\s*WORD\w*\)?|RS\.?\s*\(?IN\s*WORD\w*\)?|"
        r"TOTAL\s*INVOICE\s*VALUE\s*\(?IN\s*WORD\w*\)?|AMOUNT\s*(?:CHARGE\w*)?\s*\(?IN\s*WORD\w*\)?)"
        r"\s*[:\-.]?\s*(.+?)$",
        text, re.MULTILINE | re.IGNORECASE,
    )
    if m_riw:
        candidate = m_riw.group(1).strip()
        if len(candidate) > 8:
            amount_in_words = candidate

    if not amount_in_words:
        for line in text.splitlines():
            stripped = line.strip()
            if _WORD_KW.search(stripped) and not _BAD_PREFIX.match(stripped):
                if 10 < len(stripped) < 150:
                    amount_in_words = stripped
                    break

    # ── Payment Mode ─────────────────────────────────────────────────────────
    payment_mode: Optional[str] = None
    for mode in ("CASH", "CARD", "FINANCE", "UPI", "CHEQUE", "NEFT", "RTGS", "ONLINE"):
        if re.search(r"\b" + mode + r"\b", up):
            payment_mode = mode.title()
            break

    return {
        "quantity": qty,
        "unit_price": unit_price,
        "taxable_amount": taxable_amount,
        "cgst_rate": cgst_rate,
        "cgst_amount": cgst_amount,
        "sgst_rate": sgst_rate,
        "sgst_amount": sgst_amount,
        "igst_rate": igst_rate,
        "igst_amount": igst_amount,
        "total_amount": grand_total,
        "amount_in_words": amount_in_words,
        "payment_mode": payment_mode,
    }


# ═════════════════════════════════════════════════════════════════════════════
#  9.  MAIN ENTRY POINT
# ═════════════════════════════════════════════════════════════════════════════

def parse_lava_invoice(file_path: str) -> Dict[str, Any]:
    """
    Parse a Lava mobile purchase invoice (handwritten or printed).

    Flow:
      1. Enhance image (CLAHE + sharpen) for handwriting
      2. Run OCR — auto-rotate if the first pass is poor
      3. Extract every field with multi-pattern regex
      4. Cross-validate pricing (taxable + tax = total)
    """
    raw_text: str = _ocr_extract(file_path)

    if not raw_text or not raw_text.strip():
        return {
            "detected": False,
            "reason": "OCR returned empty text — check image quality.",
        }

    lines = [l.strip() for l in raw_text.splitlines() if l.strip()]

    up = raw_text.upper()
    detected = bool(
        "IMEI" in up
        or "MODEL" in up
        or re.search(r"\b\d{15}\b", up)
        or "MOBILE" in up
        or "INVOICE" in up
    )

    brand         = _extract_brand(raw_text)
    imei1, imei2  = _extract_imeis(lines, raw_text)
    model         = _extract_model(raw_text)
    color         = _extract_color(raw_text)
    ram_storage   = _extract_ram_storage(raw_text)
    hsn_code      = _extract_hsn(raw_text)
    seller        = _extract_seller(lines, raw_text)
    customer      = _extract_customer(lines, raw_text)
    pricing       = _extract_pricing(raw_text)

    return {
        "detected": detected,
        "brand": brand,
        "document_type": _document_type(raw_text),
        "invoice_number": _invoice_number(lines, raw_text),
        "invoice_date": _invoice_date(raw_text),
        "seller": seller,
        "customer": customer,
        "product": {
            "brand": brand,
            "model": model,
            "color": color,
            "ram_storage": ram_storage,
            "hsn_code": hsn_code,
        },
        "device": {
            "imei1": imei1,
            "imei2": imei2,
            "serial_no": _extract_serial_no(raw_text),
            "battery_no": _extract_battery_no(raw_text),
            "charger_no": _extract_charger_no(raw_text),
        },
        "pricing": pricing,
        "raw_preview": raw_text[:800],
    }
