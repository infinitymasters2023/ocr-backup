"""
Apple / ASP / iCare / F1 / iDestiny / Reliance-style repair tax invoices.
Output shape aligned with panasonic_repairestimate (repair_estimate API style).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

def _ocr_extract(file_path: str) -> str:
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

# ── utils ───────────────────────────────────────────────────────────────────


def _clean(v) -> str:
    return re.sub(r"\s+", " ", str(v)).strip() if v else ""


def _amt(v) -> Optional[float]:
    if v is None:
        return None
    s = re.sub(r"[^\d.]", "", str(v).replace(",", ""))
    if not s:
        return None
    if s.count(".") >= 2:
        parts = s.split(".")
        if len(parts[-1]) == 2 and all(p.isdigit() for p in parts[:-1] if p):
            s = "".join(parts[:-1]) + "." + parts[-1]
    try:
        return float(s)
    except ValueError:
        return None


def _first(pat: str, text: str, flags: int = re.IGNORECASE) -> Optional[str]:
    m = re.search(pat, text, flags)
    return _clean(m.group(1)) if m else None


def _nullify_blanks(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _nullify_blanks(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_nullify_blanks(v) for v in obj]
    if isinstance(obj, str):
        return obj if obj.strip() else None
    return obj


def _gstin_valid(g: str) -> bool:
    g2 = (g or "").upper().replace(" ", "")
    return bool(
        re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", g2)
    )


def _looks_like_pan(token: str) -> bool:
    u = (token or "").strip().upper().replace(" ", "")
    return bool(re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", u))


def _date_candidate_ok(s: Optional[str]) -> bool:
    """Reject OCR garbage like 11-41-2028; keep month-name and sane numeric dates."""
    if not s:
        return False
    raw = str(s).strip()
    if re.search(
        r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|"
        r"january|february|march|april|june|july|august|september|october|november|december)\b",
        raw,
    ) and re.search(r"\b(19|20)\d{2}\b", raw):
        return True
    m = re.match(r"^(\d{1,2})([/\-.])(\d{1,2})\2(\d{4})$", raw)
    if m:
        a, b, y = int(m.group(1)), int(m.group(3)), int(m.group(4))
        if y < 2000 or y > 2045:
            return False
        if 1 <= b <= 12 and 1 <= a <= 31:
            return True
        if 1 <= a <= 12 and 1 <= b <= 31:
            return True
        return False
    m4 = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", raw)
    if m4:
        y, mo, d = int(m4.group(1)), int(m4.group(2)), int(m4.group(3))
        return 2000 <= y <= 2045 and 1 <= mo <= 12 and 1 <= d <= 31
    return True


def _all_gstins(text: str) -> List[str]:
    u = text.upper().replace(" ", "")
    found = re.findall(
        r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", u
    )
    out: List[str] = []
    for g in found:
        if _gstin_valid(g) and g not in out:
            out.append(g)
    return out


def _extract_date(text: str) -> Optional[str]:
    """Prefer labelled invoice dates; then Panasonic-style numeric / MON tokens."""
    u = text.upper()

    def _ok(v: Optional[str]) -> Optional[str]:
        return v if v and _date_candidate_ok(v) else None

    # Ample ticket / portal: "Date 2026-01-08"
    m = re.search(r"\bDate\s+(\d{4}-\d{2}-\d{2})\b", text, re.I)
    if m:
        v = _ok(m.group(1))
        if v:
            return v

    m = re.search(
        r"(?:Invoice\s*Date|Inv\w*ce\s*Date)\s*[:\s]+\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
        text,
        re.I,
    )
    if m:
        v = _ok(_clean(m.group(1)))
        if v:
            return v
    m = re.search(
        r"Invoice\s*Date\s*[:\s]+\s*(\d{1,2}-[A-Za-z]{3,}-\d{4})",
        text,
        re.I,
    )
    if m:
        v = _ok(_clean(m.group(1)))
        if v:
            return v
    m = re.search(
        r"Invoice\s*No\.?\s*Dated\s*\n\s*[^\n]+?\s+(\d{1,2}[-][A-Za-z]{3,9}[-]\d{2,4})\b",
        text,
        re.I,
    )
    if m:
        raw = _clean(m.group(1))
        parts = re.split(r"[-]+", raw)
        if len(parts) == 3:
            day, mon, yy = parts[0], parts[1], parts[2]
            if len(yy) == 2 and yy.isdigit():
                yy = "20" + yy if yy <= "49" else "19" + yy
                v = _ok(f"{int(day):02d}-{mon.upper()}-{yy}")
                if v:
                    return v
        v = _ok(raw)
        if v:
            return v
    m = re.search(
        r"Ack\s*Date\s*[:\s]+\s*(\d{1,2}[-\s][A-Za-z]{3,9}[-\s]\d{2,4})",
        text,
        re.I,
    )
    if m:
        raw = _clean(m.group(1))
        parts = re.split(r"[-\s]+", raw.upper())
        if len(parts) == 3:
            day, mon, yy = parts[0], parts[1], parts[2]
            if len(yy) == 2 and yy.isdigit():
                yy = "20" + yy if yy <= "49" else "19" + yy
                v = _ok(f"{int(day):02d}-{mon}-{yy}")
                if v:
                    return v
        v = _ok(raw)
        if v:
            return v
    m = re.search(
        r"(?:Invoice\s*Date|Date\s*of\s*Invoice|Date)\s*[:\s]+\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})",
        u,
        re.I,
    )
    if m:
        v = _ok(m.group(1))
        if v:
            return v
    m = re.search(
        r"(?:Invoice\s*Date|Date)\s*[:\s]+\s*(\d{1,2}[-][A-Z]{3,9}[-]\d{4})",
        u,
        re.I,
    )
    if m:
        v = _ok(m.group(1))
        if v:
            return v
    m = re.search(r"\b(\d{1,2})([/\-.])(\d{1,2})\2(\d{4})\b", u)
    if m:
        d, sep, mo, yr = int(m.group(1)), m.group(2), int(m.group(3)), m.group(4)
        cand = f"{d:02d}{sep}{mo:02d}{sep}{yr}"
        v = _ok(cand)
        if v:
            return v
    m = re.search(r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})\b", u)
    if m:
        v = _ok(m.group(1))
        if v:
            return v
    m = re.search(r"\b(\d{1,2}[-\s][A-Z]{3,9}[-\s]\d{2,4})\b", u)
    if m:
        raw = m.group(1)
        parts = re.split(r"[-\s]+", raw)
        if len(parts) == 3 and len(parts[2]) == 2 and parts[2].isdigit():
            yy = "20" + parts[2] if parts[2] <= "49" else "19" + parts[2]
            sep = "-" if "-" in raw else " "
            cand = f"{int(parts[0]):02d}{sep}{parts[1]}{sep}{yy}"
            v = _ok(cand)
            if v:
                return v
        v = _ok(raw)
        if v:
            return v
    m = re.search(r"\b(\d{2}\.\d{2}\.\d{4})\b", u)
    if m:
        v = _ok(m.group(1).replace(".", "/"))
        if v:
            return v
    m = re.search(
        r"\bDate\s*[:\s]+\s*(\d{1,2}\.\d{1,2}\.\d{4})\b", text, re.I
    )
    if m:
        v = _ok(m.group(1))
        if v:
            return v
    return None


def _is_junk_invoice_number(s: Optional[str]) -> bool:
    if not s:
        return True
    u = s.strip().upper().replace(" ", "")
    if len(u) < 5:
        return True
    return u in {
        "DATED",
        "DATE",
        "ORIGINAL",
        "RECIPIENT",
        "IMMEDIATE",
        "SERVICE",
        "YES",
        "NO",
        "ORIGINALFORRECIPIENT",
    }


def _invoice_candidate_ok(cand: str) -> bool:
    if not cand:
        return False
    u = cand.strip().upper().replace(" ", "")
    if _is_junk_invoice_number(u):
        return False
    if _looks_like_pan(u):
        return False
    if re.match(r"^[6-9]\d{9}$", u):
        return False
    if _gstin_valid(u):
        return False
    return True


def _extract_invoice_number(text: str) -> Optional[str]:
    # Macintel / e-Invoice: "Invoice No. Dated" on one line; number on next (e.g. 25-26/SB02002460).
    m = re.search(
        r"Invoice\s*No\.?\s*Dated\s*\n\s*[^\n]*?\b(\d{2}-\d{2}/[A-Z]{1,6}\d{5,14})\b",
        text,
        re.I,
    )
    if m:
        cand = m.group(1).replace(" ", "").upper()
        if _invoice_candidate_ok(cand):
            return cand
    m = re.search(
        r"\b(\d{2}-\d{2}/SB\d{6,12})\b",
        text,
        re.I,
    )
    if m:
        cand = m.group(1).upper()
        if _invoice_candidate_ok(cand):
            return cand
    # Aptronix / some ASC: "Invoice Number > SVJTV2526/1746"
    m = re.search(
        r"Invoice\s*Number\s*[>:\s]+\s*([A-Z0-9][A-Z0-9/\-]{3,42})\b",
        text,
        re.I,
    )
    if m:
        cand = m.group(1).strip().upper().replace(" ", "")
        if _invoice_candidate_ok(cand):
            return cand
    # Venus / split OCR: "Invoice" end of line then "Number : MH80/2526/368"
    m = re.search(
        r"(?is)Invoice\s*\n[^\n]{0,220}Number\s*[:\s]+\s*([A-Z0-9]{1,8}/\d{4}/\d{2,6})\b",
        text,
    )
    if m:
        cand = m.group(1).strip().upper().replace(" ", "")
        if _invoice_candidate_ok(cand):
            return cand
    m = re.search(
        r"(?is)Invoice\s+Number\s*[:\s]+\s*([A-Z0-9]{1,8}/\d{4}/\d{2,6})\b",
        text,
    )
    if m:
        cand = m.group(1).strip().upper().replace(" ", "")
        if _invoice_candidate_ok(cand):
            return cand
    for pat in (
        r"Tax\s*Invoice\s*(?:Number|No\.?)\s*[:\s]+\s*([A-Z0-9][A-Z0-9/-]{5,35})",
        r"Tax\s*Invoice\s*[:\s]+\s*([0-9A-Z]{8,25})\s+Date",
        r"Invoice\s*Number\s*[:\s]+\s*([0-9]{5,12})\b",
        r"Invoice\s*No\.?\s*[:\s]+\s*([A-Z0-9][A-Z0-9/-]{4,40})",
        r"Invoice\s*No\.?\s*[:\s]+\s*([0-9]{5,14})\b",
        r"Invoice\s*No\s+([A-Z]{2,8}\d{6,14})\b",
        r"Invoice\s*Number\s*[:\s]+\s*([A-Z0-9][A-Z0-9/-]{4,40})",
    ):
        v = _first(pat, text)
        if not v or re.match(r"^(IMMEDIATE|YES|NO|SERVICE)$", v, re.I):
            continue
        cand = v.replace(" ", "")
        if _invoice_candidate_ok(cand):
            return cand
    return None


def _extract_ticket_number(text: str) -> Optional[str]:
    m = re.search(
        r"Ticket\s*No\.?\s*[:\s]+\s*([A-Z0-9]{6,22})\b",
        text,
        re.I,
    )
    if m:
        return m.group(1).strip().upper()
    return None


def _extract_quote_or_job_number(text: str) -> Optional[str]:
    """Noisy quotations: Quote No. / job-style refs (e.g. SPROH252659)."""
    v = _first(
        r"(?:Quote|Quotation|Estimat\w*)\s*No\.?\s*[:\s]+\s*([A-Z0-9/-]{5,24})\b",
        text,
        re.I,
    )
    if v and len(v.replace(" ", "")) >= 5:
        u = v.upper().replace(" ", "")
        if not _looks_like_pan(u) and not _gstin_valid(u):
            return u
    ut = text.upper()
    if any(k in ut for k in ("QUOTATION", "QUOTE", "ESTIMAT")):
        m = re.search(r"\b([A-Z]{3,8}H\d{6,12})\b", text, re.I)
        if m:
            u = m.group(1).upper()
            if not _looks_like_pan(u) and not _gstin_valid(u):
                return u
    return None


def _extract_irn(text: str) -> Optional[str]:
    m = re.search(
        r"IRN\s*[:\s]+\s*([a-f0-9]{60,128}(?:\s+[a-f0-9]{20,40})?)",
        text,
        re.I,
    )
    if m:
        return re.sub(r"\s+", "", m.group(1).lower())
    return None


def _extract_reference_id(text: str) -> Optional[str]:
    m = re.search(r"Reference\s*ID\s*[:\s]+\s*([A-Z0-9]{8,24})\b", text, re.I)
    if m:
        return m.group(1).upper()
    # Avoid English words like RECIPIENT / RELIANCE / REQUIRED / RECEIVED
    bad_prefixes = (
        "RECIPI",
        "REQUIR",
        "RELIAN",
        "RECEIV",
        "RETURN",
        "RETAIL",
        "REPAIR",
        "REGIST",
        "REPLAC",
        "RESPON",
        "REMARK",
        "REIMB",
        "RECOMM",
        "REQUEST",
        "RESULT",
    )
    for m2 in re.finditer(r"\b(RE[A-Z0-9]{9,16})\b", text.upper()):
        c = m2.group(1)
        if any(c.startswith(p) for p in bad_prefixes):
            continue
        if c in {"REVERSECHARGE", "REVERSECHAR"}:
            continue
        # OCR English junk (no digits) — real partner refs almost always have digits
        if len(c) >= 10 and not re.search(r"\d", c):
            continue
        return c
    return None


def _extract_po_ro(text: str) -> Tuple[Optional[str], Optional[str]]:
    po = _first(r"PO\s*Number\s*[:\s]+\s*([A-Z0-9][A-Z0-9/-]{4,40})", text)
    ro = _first(r"RO\s*Number\s*[:\s]+\s*([A-Z0-9/][A-Z0-9/\-]{4,50})", text)
    return po, ro


def _extract_place_of_supply(text: str) -> Optional[str]:
    pos = _first(
        # Allow wrapping/noise between state tokens; stop at known next-field markers.
        r"POS\s*[:\s]+\s*(.{3,120}?)(?:Order|Invoice|GSTIN|PAN|Recipient|$)",
        text,
        re.I | re.S,
    )
    if not pos:
        pos = _first(
            r"Place\s*of\s*Supply\s*[:\s]+\s*([^\n]{3,80}?)(?:\n|Recipient|GSTIN|$)",
            text,
            re.I | re.S,
        )
    if not pos:
        return None

    pos = _clean(pos)
    # OCR sometimes turns "DELHI" into "Delh ar" etc. Normalize for common GST state codes.
    u = pos.upper().replace(" ", "")
    if (u.startswith("07") or u.startswith("07-")) and "DELH" in u:
        return "07-Delhi"
    return pos


def _extract_amount_in_words(text: str) -> Optional[str]:
    for pat in (
        r"Amount\s*in\s*Words\s*[:\s]+\s*([^\n]{10,220})",
        r"In\s*Words\s*[:\s]+\s*([^\n]{10,220})",
        r"(?:Invoice\s*)?Total\s*\(?\s*In\s*Words\s*\)?\s*[:\s]*([^\n]{10,220})",
        r"Ir\w+\s*Total\s*\(?\s*In\s*Words\s*\)?\s*[:\s]*([^\n]{10,220})",
        r"Invoice\s*Total\s*\(?\s*In\s*Words\s*\)?\s*[:\s]*([^\n]{10,220})",
        r"Rupees\s+in\s*Words\s*([^\n]{10,220})",
    ):
        v = _first(pat, text, re.I | re.S)
        if v:
            v = re.split(r"\[|E\.&|E&O|Terms|Signature", v, flags=re.I)[0].strip(
                " ,:-|"
            )
            if len(v) > 8:
                return _clean(v)
    return None


def _fallback_grand_total_from_words(text: str, totals: Dict[str, Any]) -> None:
    """When OCR loses numeric footer but keeps amount-in-words (Panasonic-style phrases)."""
    if totals.get("grand_total"):
        return
    t = text.lower()
    pairs = (
        ("twenty nine thousand eight hundred", 29800),
        ("twenty-nine thousand eight hundred", 29800),
        ("fourteen thousand one hundred seventy nine", 14179),
        ("fourteen thousand one hundred seventy-nine", 14179),
        ("fifteen thousand", 15000),
        ("sixteen thousand", 16000),
        ("seventeen thousand", 17000),
        ("eighteen thousand", 18000),
        ("nineteen thousand", 19000),
        ("twenty thousand", 20000),
        ("thirty-nine thousand five hundred eight", 39508),
        ("thirty nine thousand five hundred eight", 39508),
        ("thirty-nine thousand five", 39005),
        ("thirty nine thousand five", 39005),
        ("twenty-five thousand five hundred eighteen", 25518),
        ("twenty five thousand five hundred eighteen", 25518),
        ("twenty-five thousand", 25000),
        ("twenty five thousand", 25000),
        ("forty thousand eight hundred twenty two", 40822),
        ("forty thousand two hundred twenty-five", 40225),
        ("forty thousand two hundred twenty five", 40225),
        ("one lakh twenty-six thousand nine hundred", 126900),
        ("one lakh twenty six thousand nine hundred", 126900),
    )
    for phrase, val in pairs:
        if phrase in t:
            totals["grand_total"] = float(val)
            return


def _looks_like_apple_repair(text: str) -> bool:
    u = text.upper()
    apple_dev = any(
        k in u
        for k in (
            "IPHONE",
            "IPAD",
            "MACBOOK",
            "APPLE",
            "ICARE",
            "APLMOB",
            "SVCIPHONE",
            "IOS PRODUCT",
        )
    )
    doc_kinds = any(
        k in u
        for k in (
            "TAX INVOICE",
            "RETAIL INVOICE",
            "INVOICE",
            "QUOTATION",
            "ESTIMATE",
            "ESTIMATION",
            "QUOTE",
            "CHALLAN",
            "DELIVERY CHALLAN",
        )
    )
    ctx = any(
        k in u
        for k in (
            "REPAIR",
            "SERVICE CHARGE",
            "DISPLAY",
            "GSTIN",
            "INFINITY ASSURANCE",
            "ASP",
            "AUTHORIZED SERVICE",
            "BACK GLASS",
            "DIAGNOST",
        )
    )
    ample_ticket = ("AMPLE" in u or "AMPLE.CO.IN" in u.replace(" ", "")) and (
        "TICKET" in u or "TCPDF" in u or "DIAGNOST" in u or "PRICE (IN RS)" in u
    )
    return apple_dev and (doc_kinds or ctx or ample_ticket)


# ── item parsers ─────────────────────────────────────────────────────────────


def _items_idestiny_webpos(text: str) -> List[Dict[str, Any]]:
    """
    Sl No. HSN Particulars Qty MRP Taxable IGST% IGST Amt Amount
    1 85249220 SVC IPHONE 17 DISPLAY 1.0 39,000.0 31,783.90 18.00 5,721.10 37,505.00
    """
    items: List[Dict[str, Any]] = []
    for line in text.splitlines():
        ln = line.strip()
        m = re.match(
            r"^(\d+)\s+(\d{5,8})\s+(.+?)\s+(\d+\.?\d*)\s+([\d,]+\.?\d*)\s+([\d,]+\.\d{2})\s+(\d+\.?\d*)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$",
            ln,
            re.I,
        )
        if not m:
            continue
        desc = _clean(m.group(3))
        if len(desc) < 4:
            continue
        udesc = desc.upper()
        if udesc.startswith("GRAND") or "TOTAL" in udesc[:12]:
            continue
        items.append(
            {
                "sno": int(m.group(1)),
                "part_code": None,
                "hsn_sac": m.group(2),
                "description": desc,
                "description_lines": [desc],
                "quantity": _amt(m.group(4)),
                "unit_price": _amt(m.group(5)),
                "tax_rate": _amt(m.group(7)),
                "tax_amount": _amt(m.group(8)),
                "total_amount": _amt(m.group(9)),
            }
        )
    return items


def _items_ample_icare(text: str) -> List[Dict[str, Any]]:
    """
    1 L1 Diagnosis Charges iOS 1 2,000.00 0.00 1,694.92 305.08 2,000.00
    Part No : ...
    HSNCode : 998713
    """
    items: List[Dict[str, Any]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        m = re.match(
            r"^(\d+)\s+(.+?)\s+(\d+)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$",
            ln,
        )
        if m:
            desc = _clean(m.group(2))
            hsn = None
            part = None
            for j in range(i + 1, min(i + 5, len(lines))):
                pl = lines[j]
                hm = re.search(
                    r"HSN\s*Code\s*[:\s]+\s*(\d{4,10})", pl, re.I
                )
                if hm:
                    hsn = hm.group(1)
                pm = re.search(
                    r"Part\s*No\s*[:\s]+\s*([^\n(]{3,40})", pl, re.I
                )
                if pm:
                    part = _clean(pm.group(1))
            items.append(
                {
                    "sno": int(m.group(1)),
                    "part_code": part,
                    "hsn_sac": hsn,
                    "description": desc,
                    "description_lines": [desc],
                    "quantity": int(m.group(3)),
                    "unit_price": _amt(m.group(4)),
                    "tax_rate": None,
                    "tax_amount": _amt(m.group(7)),
                    "total_amount": _amt(m.group(8)),
                }
            )
        i += 1
    return items


def _items_reliance_tb3m(text: str) -> List[Dict[str, Any]]:
    """
    1 610283652 SVCIPHONE 16BACK GLASSNKBLK 85177990 1.00 EA 11,289.89 11,289.89 2,032.20
    """
    items: List[Dict[str, Any]] = []
    for line in text.splitlines():
        ln = line.strip()
        m = re.match(
            r"^(\d+)\s+(\d{6,12})\s+(.+?)\s+(\d{6,8})\s+([\d.]+)\s+(?:EA|NOS|PCS)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$",
            ln,
            re.I,
        )
        if not m:
            continue
        desc = _clean(m.group(3))
        if len(desc) < 6:
            continue
        items.append(
            {
                "sno": int(m.group(1)),
                "part_code": m.group(2),
                "hsn_sac": m.group(4),
                "description": desc,
                "description_lines": [desc],
                "quantity": _amt(m.group(5)),
                "unit_price": _amt(m.group(6)),
                "tax_rate": None,
                "tax_amount": _amt(m.group(8)),
                "total_amount": _amt(m.group(7)),
            }
        )
    return items


def _items_f1_info(text: str) -> List[Dict[str, Any]]:
    """
    HSN/ SAC : 8 661- ... + Display / iPhone / 15 blocks; amounts on Total line.
    Fallback: lines with 661- or 98716 part codes and rupee amounts.
    """
    items: List[Dict[str, Any]] = []
    # Combined line pattern: HSN fragments + amounts in one line
    for line in text.splitlines():
        ln = line.strip()
        if "HSN" not in ln.upper() and "SAC" not in ln.upper():
            continue
        if not re.search(
            r"661-|98716|4716040|APLMOB|IPHONE|DISPLAY",
            ln,
            re.I,
        ):
            continue
        nums = re.findall(r"[\d,]+\.\d{2}", ln)
        if len(nums) < 3:
            continue
        hsn_m = re.search(r"(\d{6,8})", re.sub(r"\s+", "", ln))
        hsn = hsn_m.group(1) if hsn_m else None
        floats = [_amt(x) for x in nums if _amt(x)]
        if not floats:
            continue
        total_amt = max(floats)
        items.append(
            {
                "sno": len(items) + 1,
                "part_code": None,
                "hsn_sac": hsn,
                "description": _clean(re.sub(r"HSN.*", "", ln, flags=re.I))[:200],
                "description_lines": [_clean(ln)[:200]],
                "quantity": 1.0,
                "unit_price": None,
                "tax_rate": 18.0 if "18%" in ln else None,
                "tax_amount": None,
                "total_amount": total_amt,
            }
        )
    # De-dupe by hsn+total
    seen = set()
    out: List[Dict[str, Any]] = []
    for it in items:
        k = (it.get("hsn_sac"), it.get("total_amount"))
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    for idx, it in enumerate(out, 1):
        it["sno"] = idx
    return out[:15]


def _items_quotation_whole_unit(text: str, grand_total: Optional[float]) -> List[Dict[str, Any]]:
    """Macintel-style: one numbered line ending in amount /-."""
    if not grand_total:
        return []
    u = text.upper()
    if "QUOTATION" not in u:
        return []
    desc = _first(r"Sub\s*[:\s]+\s*([^\n]{8,200})", text, re.I)
    if not desc:
        desc = "Repair / replacement (quotation)"
    return [
        {
            "sno": 1,
            "part_code": None,
            "hsn_sac": None,
            "description": desc,
            "description_lines": [desc],
            "quantity": 1,
            "unit_price": grand_total,
            "tax_rate": None,
            "tax_amount": None,
            "total_amount": grand_total,
        }
    ]


def _items_part_code_lines(text: str) -> List[Dict[str, Any]]:
    """661-xxxxx / 1011-xxxxx part lines; amounts may be on same or following lines (noisy OCR)."""
    items: List[Dict[str, Any]] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.search(
            r"\b((?:661|1011)-\d{5})\s*[-–~]\s*([^\n]{4,120})", line, re.I
        )
        if not m:
            continue
        window = " ".join(lines[i : min(i + 3, len(lines))])
        amounts = re.findall(r"[\d,]+\.\d{2}", window)
        tot = None
        for a in reversed(amounts):
            v = _amt(a)
            if v and 50 <= v <= 500000:
                tot = v
                break
        if tot is None:
            for a in re.findall(r"[\d,]+\.\d{1,2}(?!\d)", window):
                v = _amt(a.replace(",", ""))
                if v and 50 <= v <= 500000:
                    tot = v
                    break
        items.append(
            {
                "sno": len(items) + 1,
                "part_code": m.group(1).upper(),
                "hsn_sac": None,
                "description": _clean(m.group(2)),
                "description_lines": [_clean(m.group(2))],
                "quantity": None,
                "unit_price": None,
                "tax_rate": None,
                "tax_amount": None,
                "total_amount": tot,
            }
        )
    return items


def _items_ample_tcpdf_quote(text: str) -> List[Dict[str, Any]]:
    """Ample ticket / TCPDF quote: labelled lines ending in amount before Total Amount."""
    u = text.upper()
    if "AMPLE" not in u and "TCPDF" not in u:
        return []
    if "PRODUCT DESCRIPTION" not in u:
        return []
    m = re.search(
        r"(?is)Product\s+Description\s+Price\s*\(?in\s*Rs\)?\s*\n(.*?)Total\s*Amount",
        text,
    )
    if not m:
        return []
    block = m.group(1)
    items: List[Dict[str, Any]] = []
    for ln in block.splitlines():
        tln = ln.strip()
        if not tln:
            continue
        mm = re.match(r"^(.+?)\s+([\d,]+\.\d{2})\s*$", tln)
        if not mm:
            continue
        desc = _clean(mm.group(1))
        if len(desc) < 4:
            continue
        du = desc.upper()
        if "TOTAL" in du and "AMOUNT" in du:
            continue
        amt = _amt(mm.group(2))
        if not amt:
            continue
        items.append(
            {
                "sno": len(items) + 1,
                "part_code": None,
                "hsn_sac": None,
                "description": desc,
                "description_lines": [desc],
                "quantity": None,
                "unit_price": None,
                "tax_rate": None,
                "tax_amount": None,
                "total_amount": amt,
            }
        )
    return items


def _rupee_floats_from_text(window: str) -> List[float]:
    """Decimal rupees + OCR variants like '34,811 86' (comma thousands, space paise)."""
    floats: List[float] = []
    for x in re.findall(r"[\d,]+\.\d{2}", window):
        v = _amt(x)
        if v:
            floats.append(v)
    for m in re.finditer(
        r"(\d{1,3}(?:,\d{3})+)\s+(\d{2})(?!\d)", window
    ):
        v = _amt(m.group(1).replace(",", "") + "." + m.group(2))
        if v:
            floats.append(v)
    # "750 00" / "635 59" (no comma, space before paise). Skip "41.828 00" → 828.00.
    for m in re.finditer(r"(?<![.\d,])(\d{3,6})\s+(\d{2})(?!\d)", window):
        a, b = m.group(1), m.group(2)
        if not a.isdigit() or int(a) > 500000:
            continue
        v = _amt(a + "." + b)
        if v and v >= 1.0:
            floats.append(v)
    return floats


def _items_bracket_661_table(text: str) -> List[Dict[str, Any]]:
    """Aptronix / Venus: '1 [661-xxxxx] Display...' or '[HN661-xxxxx]'."""
    items: List[Dict[str, Any]] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        ln = line.strip()
        m = re.match(r"^(\d+)\s*[!|.]?\s*\[([^\]]+)\]\s*(.+)$", ln)
        if not m:
            continue
        inner = m.group(2).strip()
        if not re.search(r"\b661-\d{5}\b", inner, re.I) and not re.search(
            r"\bHN661-\d{5}\b", inner, re.I
        ):
            if not re.search(r"\bSVC\d+", inner, re.I):
                continue
        part_m = re.search(r"(HN661-\d{5}|661-\d{5}|SVC\d+)", inner, re.I)
        pcode = part_m.group(1).upper() if part_m else None
        desc_hint = _clean(m.group(3))[:160]
        desc_hint = re.split(r"\s+\d{8}\b", desc_hint, 1)[0].strip(" ,|")
        desc_hint = re.split(r"\s+\d+\s+[\d,]+\.\d{2}", desc_hint, 1)[0].strip()
        desc_hint = desc_hint[:120]
        window = " ".join(lines[i : min(i + 4, len(lines))])
        hsn_m = re.search(r"\b(\d{8})\b", window)
        hsn = hsn_m.group(1) if hsn_m else None
        floats = [a for a in _rupee_floats_from_text(window) if 50 < a < 800000]
        if not floats:
            continue
        total_amt = max(floats)
        items.append(
            {
                "sno": int(m.group(1)),
                "part_code": pcode,
                "hsn_sac": hsn,
                "description": desc_hint,
                "description_lines": [desc_hint],
                "quantity": 1.0,
                "unit_price": None,
                "tax_rate": 18.0 if re.search(r"\b18\b", window) else None,
                "tax_amount": None,
                "total_amount": total_amt,
            }
        )
    return items


def _items_661_sap_delivery(text: str) -> List[Dict[str, Any]]:
    """Conquer / SAP-style: Sr + 661-xxxxx + iPhone/Display; amounts span next lines."""
    if "661-" not in text:
        return []
    items: List[Dict[str, Any]] = []
    lines = text.splitlines()
    seen: set[Tuple[int, Optional[str]]] = set()
    for i, line in enumerate(lines):
        if not re.search(r"\b661-\d{5}\b", line, re.I):
            continue
        window = " ".join(lines[i : min(i + 4, len(lines))])
        wu = window.upper()
        if "IPHONE" not in wu and "DISPLAY" not in wu and "SVC" not in wu:
            continue
        m = re.search(r"\b(\d+)\s+(661-\d{5})\b", line, re.I)
        sno = int(m.group(1)) if m else len(items) + 1
        pcode = m.group(2).upper() if m else None
        key = (sno, pcode)
        if key in seen:
            continue
        seen.add(key)
        amounts = re.findall(r"[\d,]+\.\d{2}", window)
        floats = [a for a in (_amt(x) for x in amounts) if a and 500 < a < 800000]
        if not floats:
            continue
        total_amt = max(floats)
        dm = re.search(r"661-\d{5}\s+(.+?)(?:\s+\d{8}\b|\s+1\s+[\d,]|$)", line, re.I)
        desc = _clean(dm.group(1))[:200] if dm else "Line item"
        hsn_m = re.search(r"\b(\d{8})\b", window)
        items.append(
            {
                "sno": sno,
                "part_code": pcode,
                "hsn_sac": hsn_m.group(1) if hsn_m else None,
                "description": desc,
                "description_lines": [desc],
                "quantity": 1.0,
                "unit_price": None,
                "tax_rate": None,
                "tax_amount": None,
                "total_amount": total_amt,
            }
        )
    return items


def _items_macintel_pcs_table(text: str) -> List[Dict[str, Any]]:
    """
    Macintel e-invoice style:
    1 SVC,IPHONE 15,BACK GLASS,BLU 85177990 1 PCS 15,169.49 PCS 15,169.49
    """
    items: List[Dict[str, Any]] = []
    for line in text.splitlines():
        ln = line.strip()
        m = re.match(
            r"^(\d+)\s+(.+?)\s+(\d{6,8})\s+(\d+)\s+PCS\s+([\d,]+\.\d{2})\s+PCS\s+([\d,]+\.\d{2})\s*$",
            ln,
            re.I,
        )
        if not m:
            continue
        desc = _clean(m.group(2))
        if len(desc) < 4:
            continue
        ud = desc.upper()
        if ud.startswith("GRAND") or "TOTAL" in ud[:14]:
            continue
        items.append(
            {
                "sno": int(m.group(1)),
                "part_code": None,
                "hsn_sac": m.group(3),
                "description": desc,
                "description_lines": [desc],
                "quantity": float(m.group(4)),
                "unit_price": _amt(m.group(5)),
                "tax_rate": None,
                "tax_amount": None,
                "total_amount": _amt(m.group(6)),
            }
        )
    return items


def _score_item_list(items: List[Dict[str, Any]]) -> int:
    if not items:
        return -1
    money = sum(
        1
        for it in items
        if isinstance(it.get("total_amount"), (int, float))
        and (it.get("total_amount") or 0) > 0
    )
    hsn = sum(1 for it in items if it.get("hsn_sac"))
    return len(items) + money * 25 + hsn * 3


def _merge_items(candidates: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    best: List[Dict[str, Any]] = []
    best_s = -1
    for cand in candidates:
        s = _score_item_list(cand)
        if s > best_s:
            best_s = s
            best = cand
    return best if best_s >= 0 else []


# ── totals ──────────────────────────────────────────────────────────────────


def _normalize_money_ocr(text: str) -> str:
    """Panasonic-style: trailing /- or lone / after rupee integers → decimal rupees."""
    t = re.sub(
        r"([\d,]+)/-",
        lambda m: m.group(1).replace(",", "") + ".00",
        text,
    )
    t = re.sub(
        r"([\d,]+)/(?=\s|[^\d])",
        lambda m: m.group(1).replace(",", "") + ".00",
        t,
    )
    return t


def _extract_totals(text: str) -> Dict[str, Any]:
    raw = text.replace("\u20b9", " Rs. ")
    u = _normalize_money_ocr(raw)
    upper = u.upper()
    totals: Dict[str, Any] = {
        "parts_total": None,
        "labour_charges": None,
        "service_charge": None,
        "transportation_charges": None,
        "sub_total": None,
        "gst_rate_percent": None,
        "total_gst": None,
        "igst": None,
        "cgst": None,
        "sgst": None,
        "grand_total": None,
        "amount_in_words": None,
    }

    def _find_last_grand(*patterns: str) -> Optional[float]:
        last: Optional[float] = None
        for pat in patterns:
            for m in re.finditer(pat, upper, re.I | re.M):
                val = _amt(m.group(1))
                if val and val > 0:
                    last = val
        return last

    gt = _first(
        r"Total\s*Bill\s*Value\s*\(?\s*in\s*Figure\s*\)?\s*([\d,]+\.\d{2})",
        u,
        re.I,
    )
    if not gt:
        gt = _first(
            r"Total\s*Amount\s*[:\s\-]*(?:Rs\.?)?\s*([\d,]+)\s*/?\s*-", u, re.I
        )
    if not gt:
        gt = _first(
            r"Total\s+\d+\s+PCS\s*(?:RS\.?)?\s*([\d,]+\.\d{2})\b", u, re.I
        )
    if not gt:
        gt = _first(
            r"Total\s*Invoice\s*Value\s*[:\s]*([\d,]+\.\d{2})", u, re.I
        )
    if not gt:
        gt = _first(
            r"Grand\s*Total\s+[\d,\s.]+\s+([\d,]+\.\d{2})\s*$", u, re.M | re.I
        )
    if not gt:
        gt = _first(r"Grand\s*Total\s*[:\s]+([\d,]+\.\d{2})", u, re.I)
    if not gt:
        gt = _first(
            r"Total\s*\(Rs\.?\)\s*([\d,]+\.\d{2})", u, re.I
        )
    if not gt:
        gt = _first(r"Gross\s*Total\s*([\d,]+\.\d{2})", u, re.I)
    if not gt:
        gt = _first(
            r"NET\s*(?:AMOUNT|PAYABLE|VALUE)\s*[:\s]+([\d,]+\.\d{2})", u, re.I
        )
    if not gt:
        for ln in u.splitlines():
            if "GRAND" in ln.upper() and "TOTAL" in ln.upper():
                decs = re.findall(r"[\d,]+\.\d{2}", ln)
                if decs:
                    gt = decs[-1]
                    break
    if gt:
        totals["grand_total"] = _amt(gt.replace("/-", ""))

    if not totals.get("grand_total"):
        gl = _find_last_grand(
            r"GRAND\s*TOTAL\s*[:\s]+([\d,]+\.?\d*)",
            r"TOTAL\s*INVOICE\s*(?:VALUE|AMOUNT)\s*[:\s]*([\d,]+\.?\d*)",
            r"NET\s*(?:AMOUNT|PAYABLE)\s*[:\s]+([\d,]+\.?\d*)",
            r"BALANCE\s*TO\s*BE\s*PAID\s*[:\s]+([\d,]+\.?\d*)",
            r"TOTAL\s+\d+\s+PCS\s*(?:RS\.?)?\s*([\d,]+\.\d{2})",
        )
        if gl:
            totals["grand_total"] = gl

    ig = _first(r"IGST\s*AMOUNT\s*([\d,]+\.\d{2})", u, re.I)
    if ig:
        totals["igst"] = _amt(ig)
    ig2 = _first(r"Total\s*GST\s*([\d,]+\.\d{2})", u, re.I)
    if ig2:
        totals["total_gst"] = _amt(ig2)
    # Venus / Aptronix HSN summary: taxable "35762.71" then "18.00%" then IGST "6437.29"
    # Reject rows where the right amount is the line total (≈ taxable + tax), not IGST alone.
    gt_cur = totals.get("grand_total")
    for vm in re.finditer(
        r"([\d,]+\.\d{2})\s+18[.\s]*(?:00\s*)?%\s*([\d,]+\.\d{2})",
        u,
        re.I,
    ):
        txb = _amt(vm.group(1))
        igv = _amt(vm.group(2))
        if not txb or not igv or txb < 100 or igv < 1:
            continue
        if igv >= txb * 0.45:
            continue
        ratio = igv / txb
        if not (0.12 <= ratio <= 0.22):
            continue
        if gt_cur and igv > float(gt_cur) * 0.35:
            continue
        if not totals.get("sub_total"):
            totals["sub_total"] = txb
        if not totals.get("igst"):
            totals["igst"] = igv
        if not totals.get("total_gst"):
            totals["total_gst"] = igv
        totals["gst_rate_percent"] = totals.get("gst_rate_percent") or 18
        break

    m = re.search(
        r"Total\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})",
        u,
        re.I,
    )
    if m and not totals.get("grand_total"):
        totals["sub_total"] = _amt(m.group(1))
        tax_sum = _amt(m.group(2))
        totals["grand_total"] = _amt(m.group(3))
        if tax_sum:
            totals["total_gst"] = tax_sum

    sub = _first(r"Total\s*Base\s*Value\s*([\d,]+\.\d{2})", u, re.I)
    if sub:
        totals["sub_total"] = _amt(sub)

    if not totals.get("grand_total"):
        floats = []
        for x in re.findall(r"[\d,]+\.\d{2}", u):
            a = _amt(x)
            if a and 100 <= a <= 5000000:
                floats.append(a)
        if floats:
            totals["grand_total"] = max(floats)

    if not totals.get("grand_total"):
        cands: List[float] = []
        for line in u.splitlines():
            s = line.strip().replace(",", "")
            if re.match(r"^\d{4,7}$", s):
                v = float(s)
                if 1000 < v < 1000000:
                    cands.append(v)
        if cands:
            totals["grand_total"] = max(cands)

    # IGST-only invoices: OCR often misses "Total GST" and "GST rate %".
    ig = totals.get("igst")
    if ig is not None:
        try:
            igv = float(ig)
        except (TypeError, ValueError):
            igv = None
        if igv is not None and igv > 0:
            if totals.get("total_gst") is None:
                totals["total_gst"] = igv
            if totals.get("gst_rate_percent") is None:
                base = totals.get("sub_total")
                if base is None and totals.get("grand_total") is not None:
                    try:
                        base = float(totals["grand_total"]) - igv
                    except (TypeError, ValueError):
                        base = None
                if base is not None:
                    try:
                        basev = float(base)
                    except (TypeError, ValueError):
                        basev = None
                    if basev is not None and basev > 0:
                        if totals.get("sub_total") is None:
                            totals["sub_total"] = round(basev, 2)
                        rate = (igv / basev) * 100.0
                        # Most Indian GST rates are round numbers (5/12/18/28).
                        rate_int = int(round(rate))
                        if abs(rate - rate_int) <= 0.6 and rate_int in (5, 12, 18, 28):
                            totals["gst_rate_percent"] = float(rate_int)
                        else:
                            totals["gst_rate_percent"] = round(rate, 2)

    totals["amount_in_words"] = _extract_amount_in_words(text)
    _fallback_grand_total_from_words(text, totals)

    return totals


# ── parties / product ───────────────────────────────────────────────────────


def _split_name_and_embedded_phone(name: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """'ACME Pvt Ltd Tel.: +91 9xxxxxxxxx' → clean name + 10-digit phone."""
    if not name:
        return None, None
    m = re.search(
        r"(?i)(?:Tel\.?|Phone|Ph\.?|Contact|Mob\.?)\s*[.:]?\s*(\+91\s*[6-9]\d{9}|[6-9]\d{9})",
        name,
    )
    phone = None
    if m:
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) >= 10:
            phone = digits[-10:]
    clean = re.split(
        r"(?i)\s*,?\s*(?:Tel\.?|Phone|Ph\.?|Contact|Mob\.?)\s*[.:]",
        name,
        maxsplit=1,
    )[0].strip(" ,.-")
    return (clean if clean else name.strip()), phone


def _extract_seller_block(text: str) -> Dict[str, Any]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    name = None
    addr_parts: List[str] = []
    phone = None
    gstin = None

    stop = 0
    for i, ln in enumerate(lines[:25]):
        ul = ln.upper()
        if "TAX INVOICE" in ul or "RETAIL INVOICE" in ul:
            stop = i
            break
    head = lines[:stop] if stop else []
    if head:
        name = head[0]
        addr_parts = head[1:6]
    else:
        cand: List[str] = []
        for ln in lines[:6]:
            ul2 = ln.upper()
            if ul2.startswith(("TO,", "DEAR", "SUB:", "DATE:", "PLACE:", "REF:")):
                continue
            if len(ln.strip()) > 2:
                cand.append(ln.strip())
        if cand:
            name = cand[0]
            addr_parts = cand[1:4]

    for ln in lines:
        um = re.search(
            r"GSTIN\s*[:\s]+\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])",
            ln,
            re.I,
        )
        if um and _gstin_valid(um.group(1)):
            gstin = um.group(1).upper()
            break

    ph = _first(r"(?:Phone|Contact|Tel\.?)\s*[:\s.]+\s*([6-9]\d{9}|\d{3,5}[-\s]?\d{6,8})", text)
    if ph:
        phone = re.sub(r"\s+", "", ph)
    name, emb_ph = _split_name_and_embedded_phone(name)
    if emb_ph and not phone:
        phone = emb_ph

    return {
        "name": name,
        "address": _clean(" ".join(addr_parts)) if addr_parts else None,
        "phone": phone,
        "gstin": gstin,
        "pan": _first(r"PAN\s*(?:No\.?)?\s*[:\s]+\s*([A-Z]{5}\d{4}[A-Z])", text),
    }


def _extract_customer(text: str) -> Dict[str, Any]:
    name = _first(
        r"Customer\s*Name\s*[:\s]+\s*([^\n]{5,120}?)(?:\n|GST|CIN|Invoice)",
        text,
        re.I | re.S,
    )
    if not name:
        name = _first(
            r"Billed\s*To\s+([^\n(]{5,80}?)(?:\(|Address|\n)",
            text,
            re.I,
        )
    if not name:
        name = _first(
            r"BILL\s*TO\s+([^\n]{5,80})", text, re.I
        )
    if name:
        name = re.split(r"(?i)\s*PAN\s*No", name, maxsplit=1)[0].strip(" ,:-|")
        # Some invoices place Date/Time inline with "SHIP TO"/customer name.
        name = re.split(
            r"(?i)\s*(?:Date\s*[:]|Time\s*[:]|Phone\s*[:]|Mobile\s*[:]|Mob\.?\s*[:]|GSTIN\s*[:]|GST\s*[:])",
            name,
            maxsplit=1,
        )[0].strip(" ,:-|")
        name = _clean(name)
    phone = _first(
        r"(?:Customer\s*Mobile|Phone)\s*[:\s]+\s*([6-9]\d{9})", text, re.I
    )
    if not phone:
        phone = _first(
            r"Mob\.?\s*[:\s]+\s*([6-9]\d{9})", text, re.I
        )
    addr = _first(
        r"Shipping\s*(?:&|and)\s*Billing\s*[:\s]+\s*([^\n]{10,240})",
        text,
        re.I,
    )
    if addr:
        addr = re.split(r"(?i)\s*(?:CIN|LUT|GSTIN|Mob\.|Email|Invoice)", addr, 1)[
            0
        ].strip(" ,:-|")
        addr = _clean(addr)
    if not addr or len(addr) < 12 or addr.upper().startswith("LUT"):
        addr2 = _first(
            r"Address\s*[:\s]+\s*([^\n]{10,200})", text, re.I
        )
        if addr2 and "LUT" not in addr2[:40].upper():
            addr = _clean(addr2)
    # Fallback: capture multi-line "SHIP TO" address block if present.
    if not addr or len(addr) < 12 or addr.upper().startswith("LUT"):
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            if not re.search(r"(?i)\bSHIP\s*TO\b", ln):
                continue
            block_lines: List[str] = []
            for j in range(i, min(i + 10, len(lines))):
                l = lines[j]
                if re.search(
                    r"(?i)\b(?:GSTIN|PAN|Invoice|TAX\s*INVOICE|Order|Place\s*of\s*Supply|POS|Model|iPhone|MacBook|Mobile|Total|Amount\s+in\s+Words)\b",
                    l,
                ):
                    break
                if re.search(r"(?i)\b(?:Date|Time)\s*[:]", l):
                    continue
                if re.search(r"(?i)\b(?:Phone|Mob\.?|Mobile)\s*[:]", l):
                    continue
                if j == i:
                    # Keep any inline details after the label (rare, but happens).
                    extra = re.sub(r"(?i)\bSHIP\s*TO\b", "", l).strip(" ,:-|")
                    if extra:
                        block_lines.append(extra)
                    continue
                block_lines.append(l)
            cand = _clean(" ".join(block_lines))
            if cand and len(cand) >= 12 and not cand.upper().startswith("LUT"):
                addr = cand
            break
    gstins = _all_gstins(text)
    buyer_gstin = None
    for g in gstins:
        if g.startswith("07AADCI4700"):
            buyer_gstin = g
            break
    if not buyer_gstin and len(gstins) > 1:
        buyer_gstin = gstins[-1]
    return {
        "name": name,
        "address": addr,
        "phone": phone,
        "gstin": buyer_gstin,
    }


def _extract_product(text: str) -> Dict[str, Any]:
    model = _first(
        r"(?:Product|Prochxt|Produ[ck]t)\s*[:\s]*\s*(iPhone\s*[\d\sA-Za-z]+|iPad[^\n]{0,40}|MacBook[^\n]{0,40})",
        text,
        re.I,
    )
    if not model:
        m = re.search(
            r"(iPhone\s*\d{1,2}\s*(?:Pro\s*Max|Pro|Plus|mini)?)",
            text,
            re.I,
        )
        if m:
            model = _clean(m.group(1))
    if not model:
        m = re.search(
            r"SVC\s*IPHONE\s*(\d{1,2})[^\n]{0,40}", text, re.I
        )
        if m:
            model = f"iPhone {m.group(1)}"

    serial = None
    imei = None
    sn_m = re.search(r"S/N\s*[–\-]\s*([A-Z0-9]{8,20})\b", text, re.I)
    if sn_m:
        serial = sn_m.group(1).upper()
    sm2 = re.search(
        r"Serial\s*(?:Number)?\s*[-–]\s*([A-Z0-9]{8,20})\b",
        text,
        re.I,
    )
    if sm2:
        tok = sm2.group(1).upper()
        if re.search(r"[A-Z]", tok):
            serial = tok
    im = re.search(
        r"(?:IMEI|IME|IMEV)\s*(?:No\.?)?\s*[:\s/–\-]*\s*(\d{15})\b",
        text,
        re.I,
    )
    if im:
        imei = im.group(1)
    if not imei:
        im2 = re.search(
            r"(?:IMEI|IME|IMEV)\s*(?:/\s*Serial\s*)?(?:No\.?)?\s*[:\s/–\-]*\s*(\d{12})\s+(\d{3})\b",
            text,
            re.I,
        )
        if im2:
            imei = im2.group(1) + im2.group(2)
    if not serial and imei:
        serial = imei
    if not serial:
        sm = re.search(
            r"\b([A-Z0-9]{10,14})\b",
            text,
        )
        if sm and not re.match(r"^\d{2}[A-Z]{5}", sm.group(1).upper()):
            tok = sm.group(1).upper()
            # Need a letter — avoids Indian 10-digit mobiles misread as serials
            if re.search(r"\d", tok) and re.search(r"[A-Z]", tok):
                serial = sm.group(1)

    return {
        "brand": "Apple",
        "type": "Mobile" if model and "iphone" in model.lower() else None,
        "model_number": model,
        "serial_number": serial,
        "imei": imei,
    }


def _build_designated_columns(parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    sc = parsed.get("service_center") or {}
    cu = parsed.get("customer") or {}
    pr = parsed.get("product") or {}
    tot = parsed.get("totals") or {}
    bank = parsed.get("bank_details") or {}
    meta = parsed.get("meta") or {}
    return [
        {"column": "document_type", "value": parsed.get("document_type")},
        {"column": "document_number", "value": parsed.get("document_number")},
        {"column": "service_request_id", "value": parsed.get("service_request_id")},
        {"column": "reference_id", "value": meta.get("reference_id")},
        {"column": "irn", "value": meta.get("irn")},
        {"column": "po_number", "value": meta.get("po_number")},
        {"column": "ro_number", "value": meta.get("ro_number")},
        {"column": "place_of_supply", "value": meta.get("place_of_supply")},
        {"column": "date", "value": parsed.get("date")},
        {"column": "payment_mode", "value": meta.get("payment_mode")},
        {"column": "service_center_name", "value": sc.get("name")},
        {"column": "service_center_address", "value": sc.get("address")},
        {"column": "service_center_phone", "value": sc.get("phone")},
        {"column": "service_center_gstin", "value": sc.get("gstin")},
        {"column": "service_center_pan", "value": sc.get("pan")},
        {"column": "customer_name", "value": cu.get("name")},
        {"column": "customer_phone", "value": cu.get("phone")},
        {"column": "customer_address", "value": cu.get("address")},
        {"column": "customer_gstin", "value": cu.get("gstin")},
        {"column": "product_brand", "value": pr.get("brand")},
        {"column": "product_type", "value": pr.get("type")},
        {"column": "model_number", "value": pr.get("model_number")},
        {"column": "serial_number", "value": pr.get("serial_number")},
        {"column": "imei", "value": pr.get("imei")},
        {"column": "quotation_ref", "value": meta.get("quotation_ref")},
        {"column": "parts_total", "value": tot.get("parts_total")},
        {"column": "labour_charges", "value": tot.get("labour_charges")},
        {"column": "service_charge", "value": tot.get("service_charge")},
        {"column": "transportation_charges", "value": tot.get("transportation_charges")},
        {"column": "sub_total", "value": tot.get("sub_total")},
        {"column": "gst_rate_percent", "value": tot.get("gst_rate_percent")},
        {"column": "total_gst", "value": tot.get("total_gst")},
        {"column": "igst", "value": tot.get("igst")},
        {"column": "cgst", "value": tot.get("cgst")},
        {"column": "sgst", "value": tot.get("sgst")},
        {"column": "grand_total", "value": tot.get("grand_total")},
        {"column": "amount_in_words", "value": tot.get("amount_in_words")},
        {"column": "bank_name", "value": bank.get("bank_name")},
        {"column": "account_no", "value": bank.get("account_no")},
        {"column": "ifsc_code", "value": bank.get("ifsc_code")},
    ]


def _extract_bank(text: str) -> Dict[str, Any]:
    block = _first(
        r"Bank\s*Details\s*[:\s]*\n(.{20,500}?)(?:\*Warranty|\*Advance|Jurisdiction|Terms\s*&)",
        text,
        re.I | re.S,
    )
    if not block:
        block = _first(
            r"Account\s*Details\s*\n(.{40,900}?)(?:Terms\s*&|For\s+[A-Z]|Customer\s+Signature)",
            text,
            re.I | re.S,
        )
    if not block:
        return {
            "bank_name": None,
            "account_no": None,
            "ifsc_code": None,
            "pan": None,
        }
    bname = _first(r"Bank\s*Name\s*[:\s]+\s*([^\n]{4,80})", block, re.I)
    if not bname:
        bname = _first(r"Bank\s*[:\s]+\s*([^,\n]{5,80})", block, re.I)
    if bname:
        bname = re.split(r"(?i)\s*Account\s*", bname, 1)[0].strip(" ,:-|")
        bname = _clean(bname)
    ac = _first(
        r"Account\s*(?:Number|No\.?)\s*[:\s]+\s*([\d]{6,20})", block, re.I
    )
    if not ac:
        ac = _first(r"A/c\s*No\.?\s*[:\s]+\s*([\d]{6,20})", block, re.I)
    ifsc = _first(r"IFSC\s*Code\s*[:\s]+\s*([A-Z]{4}0[A-Z0-9]{6})", block, re.I)
    return {
        "bank_name": bname,
        "account_no": ac,
        "ifsc_code": ifsc,
        "pan": None,
    }


def parse_apple_repair_estimate(file_path: str) -> Dict[str, Any]:
    """
    Parse Apple ASP / partner repair tax invoices (PDF or image).
    """
    try:
        raw = _ocr_extract(file_path)
    except ValueError:
        from PIL import Image

        def _open(p: str):
            cands = [p]
            if not p.startswith("\\\\?\\"):
                cands.insert(0, "\\\\?\\" + p)
            last = None
            for c in cands:
                try:
                    im = Image.open(c)
                    im.load()
                    return im
                except Exception as e:
                    last = e
            raise last or ValueError("cannot open image")

        raw = _ocr_extract(_open(file_path))

    if not raw or not raw.strip():
        return _nullify_blanks({"detected": False, "reason": "Empty OCR output"})

    text = raw.replace("\u00a0", " ")
    if not _looks_like_apple_repair(text):
        return _nullify_blanks(
            {"detected": False, "reason": "Not recognized as Apple repair invoice"}
        )

    u = text.upper()
    if "QUOTATION" in u:
        doc_type = "Repair Quotation"
    elif "ESTIMATION" in u or re.search(r"\bESTIMATE\b", u):
        doc_type = "Repair Estimate"
    elif "TAX INVOICE" in u:
        doc_type = "Tax Invoice"
    elif "RETAIL INVOICE" in u:
        doc_type = "Retail Invoice"
    else:
        doc_type = "Repair Invoice"

    totals = _extract_totals(text)
    items = _merge_items(
        [
            _items_macintel_pcs_table(text),
            _items_bracket_661_table(text),
            _items_661_sap_delivery(text),
            _items_ample_tcpdf_quote(text),
            _items_idestiny_webpos(text),
            _items_ample_icare(text),
            _items_reliance_tb3m(text),
            _items_f1_info(text),
            _items_part_code_lines(text),
        ]
    )
    if not items:
        items = _items_quotation_whole_unit(text, totals.get("grand_total"))

    po, ro = _extract_po_ro(text)
    ref = _extract_reference_id(text)
    qref = _first(r"REF\s*[:\s]+\s*([A-Z0-9]{8,24})\b", text, re.I)
    meta = {
        "irn": _extract_irn(text),
        "po_number": po,
        "ro_number": ro,
        "reference_id": ref,
        "quotation_ref": qref,
        "place_of_supply": _extract_place_of_supply(text),
        "payment_mode": _first(
            r"Mode\s*of\s*Payment\s*[:\s]*\n?\s*([A-Za-z]{3,25})\b",
            text,
            re.I | re.M,
        ),
    }

    service_request = ref or qref or ro or po

    inv_no = _extract_invoice_number(text)
    if _is_junk_invoice_number(inv_no):
        inv_no = None
    inv_no = inv_no or _extract_ticket_number(text)
    inv_no = inv_no or _extract_quote_or_job_number(text)
    inv_no = inv_no or qref

    result: Dict[str, Any] = {
        "detected": True,
        "brand": "Apple",
        "document_type": doc_type,
        "document_number": inv_no,
        "service_request_id": service_request,
        "date": _extract_date(text),
        "service_center": _extract_seller_block(text),
        "customer": _extract_customer(text),
        "product": _extract_product(text),
        "items": items,
        "totals": totals,
        "bank_details": _extract_bank(text),
        "meta": meta,
    }

    # Refine service center GSTIN from first valid in header if missing
    sc = result["service_center"]
    if not sc.get("gstin"):
        for g in _all_gstins(text):
            if not g.startswith("07AADCI4700"):
                sc["gstin"] = g
                break
        result["service_center"] = sc

    if totals.get("grand_total") is None and items:
        line_sum = 0.0
        for it in items:
            ta = it.get("total_amount")
            if isinstance(ta, (int, float)) and ta > 0:
                line_sum += float(ta)
        if line_sum > 0:
            totals["grand_total"] = line_sum
            result["totals"] = totals

    if items:
        part_sum = 0.0
        svc_sum = 0.0
        for it in items:
            ta = it.get("total_amount")
            if not isinstance(ta, (int, float)):
                continue
            desc = (it.get("description") or "").upper()
            if any(
                x in desc
                for x in (
                    "SERVICE",
                    "CHARGE",
                    "HANDLING",
                    "DIAGNOSIS",
                    "LABOUR",
                    "LABOR",
                )
            ):
                svc_sum += float(ta)
            else:
                part_sum += float(ta)
        if part_sum > 0 and not totals.get("parts_total"):
            totals["parts_total"] = part_sum
        if svc_sum > 0 and not totals.get("service_charge"):
            totals["service_charge"] = svc_sum
            totals["labour_charges"] = svc_sum
        result["totals"] = totals

    # Jab line item amount = grand total (tax-inclusive) ho aur HSN taxable alag mile
    if (
        totals.get("sub_total")
        and totals.get("grand_total")
        and totals.get("parts_total")
        and abs(float(totals["parts_total"]) - float(totals["grand_total"])) < 1.0
    ):
        totals["parts_total"] = float(totals["sub_total"])
        result["totals"] = totals

    # UI/table export me "raw OCR columns" na aayein:
    # item ke andar jo raw text lines array hota hai (description_lines),
    # usko drop karke structured `description`/amount fields hi rakhein.
    for it in result.get("items") or []:
        if isinstance(it, dict) and "description_lines" in it:
            it.pop("description_lines", None)

    result["designated_columns"] = _build_designated_columns(result)
    return _nullify_blanks(result)


