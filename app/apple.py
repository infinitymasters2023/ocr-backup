import re
import json
import os
import threading
from typing import Any, Collection, Dict, List, Optional, Set, Union

import cv2
import numpy as np
import base64

from app.purchase_bill import extract_text
from app.barcode_reader import BarcodeReader, _parse_qr_data
from app.pdf_utils import pdf_to_images


def _clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _first_group(pattern: str, text: str, flags: int = re.IGNORECASE) -> Optional[str]:
    m = re.search(pattern, text, flags)
    if not m:
        return None
    try:
        g = m.group(1)
    except IndexError:
        return None
    return g.strip() if g else None


def _all_groups(pattern: str, text: str, flags: int = re.IGNORECASE) -> list[str]:
    return [m.strip() for m in re.findall(pattern, text, flags)]


def _normalize_date_fragment(s: str) -> Optional[str]:
    """Return DD/MM/YYYY or DD-MM-YYYY fragment if parseable; else None."""
    s = (s or "").strip()
    if not s:
        return None
    m = re.search(
        r"(?i)^(\d{1,2})[-/](Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-/](\d{2,4})$",
        s.split()[0] if s else "",
    )
    if m:
        months = {
            "jan": "01",
            "feb": "02",
            "mar": "03",
            "apr": "04",
            "may": "05",
            "jun": "06",
            "jul": "07",
            "aug": "08",
            "sep": "09",
            "oct": "10",
            "nov": "11",
            "dec": "12",
        }
        dd = m.group(1).zfill(2)
        mm = months[m.group(2).lower()[:3]]
        yy = m.group(3)
        if len(yy) == 2:
            yy = "20" + yy
        return f"{dd}/{mm}/{yy}"
    m2 = re.search(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b", s)
    if m2:
        return m2.group(1).replace("-", "/")
    m3 = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", s)
    if m3:
        return m3.group(1)
    return None


def _extract_date(text: str) -> Optional[str]:
    t = text.replace("~", "-")
    m = re.search(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b", t)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t)
    if m:
        return m.group(1)
    return None


def _extract_invoice_date_smart(text: str) -> Optional[str]:
    """
    Prefer real invoice date lines — avoid LUT / registration 'dt :' noise.
    """
    m = re.search(r"(?i)\bInvoice\s*Date\s*[:.]?\s*([^\n]+)", text)
    if m:
        frag = _normalize_date_fragment(m.group(1))
        if frag:
            return frag
    m = re.search(
        r"(?i)\bDate\s*[:.]?\s*("
        r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
        r"(?:\s+\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?)?"
        r"|"
        r"\d{1,2}[-/](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-/]\d{2,4}"
        r"(?:\s+\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?)?"
        r")",
        text,
    )
    if m:
        frag = _normalize_date_fragment(m.group(1))
        if frag:
            return frag
    return None


def _extract_invoice_datetime(text: str) -> Optional[str]:
    """iCare: Date: … ; iPlanet: Invoice Date : …"""
    m = re.search(r"(?i)\bInvoice\s*Date\s*[:.]?\s*([^\n]+)", text)
    if m:
        return _clean_text(m.group(1))
    m = re.search(
        r"(?i)\bDate\s*[:.]?\s*("
        r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
        r"(?:\s+\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?)?"
        r"|"
        r"\d{1,2}[-/](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-/]\d{2,4}"
        r"(?:\s+\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?)?"
        r")",
        text,
    )
    if m:
        return _clean_text(m.group(1))
    return None


def _header_before_billing(text: str) -> str:
    m = re.search(r"(?i)\bBilling\s+Address\b", text)
    if m:
        return text[: m.start()]
    return text


def _fix_double_commas(s: str) -> str:
    if not s:
        return ""
    return _clean_text(re.sub(r",\s*,+", ", ", s))


def _clip_header_before_invoice_meta(hdr: str) -> str:
    """Seller block must not include INVOICE DETAILS / Invoice Number."""
    h = hdr
    for pat in (
        r"(?i)\bINVOICE\s+DETAILS\b",
        r"(?i)\bInvoice\s+Number\s*[:.]",
        r"(?i)\bInvoice\s+Date\s*[:.]",
        r"(?i)\bCase\s*Id\s*[:.]",
    ):
        m = re.search(pat, h)
        if m:
            h = h[: m.start()]
    return h.rstrip()


def _money_val(s: Optional[str]) -> str:
    if not s:
        return ""
    return s.replace(",", "").strip()


# Invoice OCR often captures section headers ("Invoice Details") as the number.
_INVOICE_NO_STOPWORDS = frozenset(
    {
        "DETAILS",
        "NUMBER",
        "DATE",
        "TAX",
        "INVOICE",
        "COPY",
        "ORIGINAL",
        "DUPLICATE",
        "PAGE",
        "FROM",
        "TO",
        "HERE",
        "BELOW",
        "SUMMARY",
        "NOS",
        "NO",
        "TYPE",
        "FORMAT",
    }
)


def _is_plausible_invoice_number(s: str) -> bool:
    """Reject section headers; real repair invoice nos almost always contain a digit or slash."""
    t = (s or "").strip()
    if len(t) < 4 or len(t) > 48:
        return False
    u = re.sub(r"\s+", " ", t).strip().upper().strip("._-")
    if u in _INVOICE_NO_STOPWORDS or u in ("N/A", "NA", "NIL", "NONE", "TBD", "-"):
        return False
    if "/" in t or re.search(r"\d", t):
        return True
    return False


def _extract_invoice_number_slash(text: str) -> Optional[str]:
    """Formats like MH60/2526/945 (common on Apple ASP tax invoices)."""
    for pat in (
        r"(?i)Invoice\s*(?:Number|No\.?)\s*[:.]?\s*([A-Z]{2}\d{2}/\d+/\d+)\b",
        r"(?i)\bInvoice\s+Number\s*[:.]?\s*([A-Z]{2}\d{2}/\d+/\d+)\b",
        r"(?i)\b([A-Z]{2}\d{2}/\d{4}/\d{3,5})\b",
    ):
        m = re.search(pat, text)
        if m:
            cand = m.group(1).strip()
            if _is_plausible_invoice_number(cand):
                return cand
    return None


def _parse_condensed_repair_line_item(blob: str, line_no: int = 1) -> Optional[Dict[str, Any]]:
    """
    Single-line goods row glued by OCR, e.g.:
    'IPHONE 17,DISPLAY+BKGLASS RPR CRG,AL 998716 1 47,500.00 0.00 40,254.24 18% 47,500.00'
    → description, optional part ref, qty, unit_price, discount, taxable, tax%, amount_rs.
    """
    s = _clean_text((blob or "").replace("\n", " "))
    if len(s) < 25:
        return None
    m = re.search(
        r"""
        ^(?P<desc>.+?)\s+
        (?P<qty>\d+)\s+
        (?P<rate>[\d,]+\.\d{2})\s+
        (?P<disc>[\d,]+\.\d{2})\s+
        (?P<taxable>[\d,]+\.\d{2})\s+
        (?P<taxpct>\d+)\s*%\s+
        (?P<amt>[\d,]+\.\d{2})\s*$
        """,
        s,
        re.VERBOSE,
    )
    if not m:
        return None
    desc = (m.group("desc") or "").strip().rstrip(",")
    part_num = ""
    pm = re.search(r"(?i),?\s*([A-Z]{1,4})\s+(\d{5,12})\s*$", desc)
    if pm:
        part_num = f"{pm.group(1).upper()}{pm.group(2)}"
        desc = desc[: pm.start()].strip().rstrip(",")

    row: Dict[str, Any] = {
        "line_no": line_no,
        "description": desc,
        "description_lines": [desc] if desc else [],
        "description_full": desc,
        "part_number": part_num,
        "hsn_code": "",
        "hsn_sac": "",
        "serial_number": "",
        "quantity": m.group("qty"),
        "unit_price": _money_val(m.group("rate")),
        "discount": _money_val(m.group("disc")),
        "taxable_value": _money_val(m.group("taxable")),
        "tax_percent": m.group("taxpct"),
        "sgst_amount": "",
        "cgst_amount": "",
        "igst_amount": "",
        "amount_rs": _money_val(m.group("amt")),
    }
    return row


def _sanitize_icare_money_fields(out: Dict[str, Any]) -> None:
    """Drop bogus SUB TOTAL like '1' when document total is large."""
    st = str(out.get("sub_total") or "").strip()
    doc = str(
        (out.get("totals") or {}).get("document_total")
        or out.get("gross_total")
        or out.get("line_amount")
        or ""
    ).replace(",", "")
    try:
        doc_f = float(doc) if doc else 0.0
    except ValueError:
        doc_f = 0.0
    if st and re.fullmatch(r"\d{1,2}", st.replace(".", "")) and doc_f >= 1000:
        out["sub_total"] = ""
        if isinstance(out.get("totals"), dict):
            out["totals"]["sub_total"] = ""


def _parse_one_iplanet_item_chunk(chunk: str, line_no: int) -> Optional[Dict[str, Any]]:
    """
    One goods row: description lines, HSN|SAC, S No, SGST/CGST/IGST pipe line, qty/price/tax/net row.
    """
    chunk = (chunk or "").strip()
    if not chunk:
        return None
    row: Dict[str, Any] = {
        "line_no": line_no,
        "description": "",
        "description_lines": [],
        "description_full": "",
        "part_number": "",
        "hsn_code": "",
        "hsn_sac": "",
        "serial_number": "",
        "quantity": "",
        "unit_price": "",
        "taxable_value": "",
        "tax_percent": "",
        "discount": "",
        "sgst_amount": "",
        "cgst_amount": "",
        "igst_amount": "",
        "amount_rs": "",
    }
    igstv = _first_group(r"(?i)\bIGST\s*@\s*[\d.]+\s*:\s*([\d,]+\.?\d*)", chunk)
    sgstv = _first_group(r"(?i)\bSGST\s*@\s*[\d.]+\s*:\s*([\d,]+\.?\d*)", chunk)
    cgstv = _first_group(r"(?i)\bCGST\s*@\s*[\d.]+\s*:\s*([\d,]+\.?\d*)", chunk)
    if igstv:
        row["igst_amount"] = _money_val(igstv)
    if sgstv:
        row["sgst_amount"] = _money_val(sgstv)
    if cgstv:
        row["cgst_amount"] = _money_val(cgstv)

    hsn = _first_group(r"(?i)\bHSN\s*\|\s*SAC\s*[:.]?\s*(\d{4,12})\b", chunk)
    if not hsn:
        hsn = _first_group(r"(?i)\bHSN\s*(?:Code)?\s*[:.]?\s*(\d{4,12})\b", chunk)
    if hsn:
        row["hsn_sac"] = hsn
        row["hsn_code"] = hsn

    for line in chunk.splitlines():
        lm = re.match(r"(?i)\s*S\s*No\s*[:.]?\s*(.*)$", line.strip())
        if lm:
            val = (lm.group(1) or "").strip().rstrip("|").strip()
            if val and re.match(r"(?i)^[A-Z0-9][A-Z0-9-]{3,40}$", val):
                row["serial_number"] = val
            break

    hsn_cut = re.search(r"(?i)\bHSN\s*\|", chunk)
    desc_src = chunk[: hsn_cut.start()] if hsn_cut else chunk
    desc_lines: List[str] = []
    for ln in desc_src.splitlines():
        tln = ln.strip()
        if not tln:
            continue
        if re.match(r"(?i)^S\s*No\s*[:.]?", tln):
            break
        if re.match(r"^\d+\.\d+\s+[\d,]+\.\d+", tln):
            break
        if re.match(r"^\d{1,2}\s+\d+\.\d+\s+[\d,]+\.\d+", tln):
            break
        desc_lines.append(tln)
    row["description_lines"] = desc_lines
    row["description"] = desc_lines[0] if desc_lines else ""
    row["description_full"] = "\n".join(desc_lines)

    last_nums: Any = None
    for m2 in re.finditer(
        r"(?m)^\s*\d{1,2}\s+(\d+\.\d+)\s+([\d,]+\.\d+)\s+(\d+\.\d+)\s+([\d,]+\.\d+)\s+([\d,]+\.\d+)\s*$",
        chunk,
    ):
        last_nums = m2
    if not last_nums:
        for m2 in re.finditer(
            r"(?m)^\s*(\d+\.\d+)\s+([\d,]+\.\d+)\s+(\d+\.\d+)\s+([\d,]+\.\d+)\s+([\d,]+\.\d+)\s*$",
            chunk,
        ):
            last_nums = m2
    if not last_nums:
        last_nums = re.search(
            r"\b(\d+\.\d+)\s+([\d,]+\.\d+)\s+(\d+\.\d+)\s+([\d,]+\.\d+)\s+([\d,]+\.\d+)",
            chunk,
        )
    if last_nums:
        row["quantity"] = last_nums.group(1)
        up = _money_val(last_nums.group(2))
        row["unit_price"] = up
        row["taxable_value"] = up
        row["tax_percent"] = last_nums.group(3)
        ta = _money_val(last_nums.group(4))
        row["amount_rs"] = _money_val(last_nums.group(5))
        if not row.get("igst_amount") and re.search(r"(?i)\bIGST\s*@", chunk):
            row["igst_amount"] = ta

    return row


def _parse_iplanet_goods_table_line_based(sec: str) -> list[dict[str, Any]]:
    """
    Split on HSN | SAC rows; each item runs from after previous IGST line to end of current IGST line.
    Handles OCR where qty row is '1 1.00 12410.16 ...'.
    """
    lines = [L.rstrip() for L in sec.splitlines()]
    if not lines:
        return []
    if len(lines) >= 1 and re.match(r"(?i)Sr\.??\s*No.*DESCRIPTION", lines[0]):
        lines = lines[1:]

    hsn_idx = [i for i, L in enumerate(lines) if re.match(r"(?i)\s*HSN\s*\|\s*SAC", L)]
    if not hsn_idx:
        return []

    rows: list[dict[str, Any]] = []
    prev_end = -1
    for j, ix in enumerate(hsn_idx):
        start = prev_end + 1
        igst_k: Optional[int] = None
        for k in range(ix, len(lines)):
            if re.search(r"(?i)\bIGST\s*@", lines[k]):
                igst_k = k
                break
        if igst_k is None:
            if j + 1 < len(hsn_idx):
                igst_k = max(ix, hsn_idx[j + 1] - 1)
            else:
                igst_k = len(lines) - 1
        chunk = "\n".join(lines[start : igst_k + 1]).strip()
        prev_end = igst_k
        parsed = _parse_one_iplanet_item_chunk(chunk, j + 1)
        if parsed:
            rows.append(parsed)
    return rows


def _parse_iplanet_goods_table(text: str) -> list[dict[str, Any]]:
    """All line items from Sr.No / DESCRIPTION OF GOODS … until Amount in Words."""
    m = re.search(
        r"(?is)(?:Sr\.??\s*No[^\n]*DESCRIPTION[^\n]*|DESCRIPTION\s+OF\s+GOODS[^\n]*)\s*\n+(.*?)(?=\bAmount\s+in\s+Words\b)",
        text,
    )
    if not m:
        return []
    sec = m.group(1).strip()
    by_hsn = _parse_iplanet_goods_table_line_based(sec)
    if len(by_hsn) >= 1:
        return by_hsn

    parts = re.split(r"(?m)^\s*(\d{1,2})\s*$", sec)
    rows: list[dict[str, Any]] = []
    j = 1
    while j + 1 < len(parts):
        idx_s = parts[j].strip()
        body = parts[j + 1]
        j += 2
        if not idx_s.isdigit():
            continue
        parsed = _parse_one_iplanet_item_chunk(body, int(idx_s))
        if parsed:
            rows.append(parsed)
    return rows


def _sum_money(vals: List[str]) -> str:
    s = 0.0
    for v in vals:
        try:
            s += float((v or "0").replace(",", ""))
        except ValueError:
            pass
    return f"{s:.2f}" if s else ""


def _extract_primary_total(text: str) -> Optional[str]:
    """Final payable — prefer GROSS TOTAL / Grand Total, not SUB TOTAL / TAX TOTAL."""
    for pat in (
        r"(?i)\bGROSS\s*TOTAL\s*[:.]?\s*([\d,]+\.?\d*)",
        r"(?i)\bGrand\s*Total\s*[:.]?\s*([\d,]+\.?\d*)",
        r"(?i)\bNET\s*(?:Amount|PAYABLE)\s*[:.]?\s*([\d,]+\.?\d*)",
        r"(?i)\bTotal\s*\(\s*Rs\.?\s*\)\s*[:.]?\s*([\d,]+\.?\d*)",
        r"(?i)\bTotal\s*\(?Rs\.?\)?\s*[:.]?\s*([\d,]+\.?\d*)\s*(?:\n|$)",
    ):
        v = _first_group(pat, text)
        if v:
            return _money_val(v)
    m = re.search(
        r"(?i)(?<![A-Za-z])(?:^|\n)\s*Total\s*[:.]?\s*([\d,]+\.?\d*)\s*(?:\n|$)",
        text,
    )
    if m:
        return _money_val(m.group(1))
    return None


def _extract_case_id(text: str) -> Optional[str]:
    return _first_group(r"(?i)\bCase\s*Id\s*[:.]?\s*([A-Z0-9][A-Z0-9_-]{4,40})\b", text)


def _extract_s_no_serials(text: str) -> list[str]:
    """iPlanet table: S No:DRCHHP001590000UG2 (not Case Id)."""
    found: list[str] = []
    seen: Set[str] = set()
    for m in re.finditer(r"(?i)\bS\s*No\s*[:.]?\s*([A-Z0-9][A-Z0-9]{6,42})\b", text):
        tok = m.group(1).strip()
        if not tok or tok.upper() in seen:
            continue
        seen.add(tok.upper())
        found.append(tok)
    return found


def _block_after_label(text: str, label_rx: str, end_rxs: List[str]) -> str:
    """Slice text starting after label until first end pattern."""
    m = re.search(label_rx, text, re.I | re.DOTALL)
    if not m:
        return ""
    rest = text[m.end() :]
    best = len(rest)
    for erx in end_rxs:
        em = re.search(erx, rest, re.I | re.MULTILINE)
        if em:
            best = min(best, em.start())
    return rest[:best].strip()


def _extract_icare_extended(text: str) -> Dict[str, Any]:
    """
    iCare / Ample Technologies repair tax invoice — fields from typical PDF/OCR layout.
    Safe to call on any text; missing fields stay "" or [].
    """
    t = text
    out: Dict[str, Any] = {
        "document_type": "",
        "invoice_datetime": "",
        "customer_id": "",
        "place_of_supply": "",
        "executive": "",
        "advance_order_number": "",
        "customer_name": "",
        "customer_address": "",
        "customer_phone": "",
        "customer_email": "",
        "ship_to_email": "",
        "ship_to_block": "",
        "seller_gstin": "",
        "seller_phone": "",
        "seller_email": "",
        "service_center_address": "",
        "product_description": "",
        "part_number": "",
        "hsn_code": "",
        "quantity": "",
        "unit_price": "",
        "discount": "",
        "taxable_value": "",
        "sgst_amount": "",
        "cgst_amount": "",
        "line_amount": "",
        "gross_total": "",
        "item_discount": "",
        "subtotal_pre_tax": "",
        "amount_in_words": "",
        "payment_mode": "",
        "remarks": "",
        "total_quantity": "",
        "cin": "",
        "seller_website": "",
        "case_id": "",
        "sub_total": "",
        "tax_total": "",
        "seller_legal_name": "",
        "seller_address_block": "",
        "seller_pan": "",
        "lut_code": "",
        "buyer_gstin": "",
        "remark": "",
        "terms_and_conditions": "",
        "invoice_details_block": "",
        "product_descriptions_all": [],
        "line_items_count": 0,
        "goods_table_summary": "",
        "line_items": [],
        "totals": {},
    }

    hdr = _header_before_billing(t)

    dt = _extract_invoice_datetime(t)
    if dt:
        out["invoice_datetime"] = dt

    m = re.search(r"(?i)\bTAX\s+INVOICE\b", t)
    if m:
        out["document_type"] = "TAX INVOICE"

    v = _first_group(r"(?i)\bCustomer\s*ID\s*[:.]?\s*(\d+)\b", t)
    if v:
        out["customer_id"] = v

    cv = _extract_case_id(t)
    if cv:
        out["case_id"] = cv.strip()

    v = _first_group(r"(?i)\bPlace\s*of\s*Supply\s*[:.]?\s*([^\n]+?)(?:\n|$)", t)
    if v:
        out["place_of_supply"] = _clean_text(v)

    v = _first_group(r"(?i)\bExecutive\s*[:.]?\s*([^\n]+)", t)
    if v:
        out["executive"] = _clean_text(v)

    v = _first_group(r"(?i)\bAdvance\s*Order\s*(?:No\.?|Number)\s*[:.]?\s*([A-Z0-9][A-Z0-9-]{2,22})\b", t)
    if v:
        out["advance_order_number"] = v.strip()

    v = _first_group(r"(?i)\bGSTIN\s*[:.]?\s*(\d{2}[A-Z0-9]{13})\b", hdr)
    if not v:
        v = _first_group(r"(?i)\bGST\s*(?:NO|IN|NUMBER)\s*[:.]?\s*(\d{2}[A-Z0-9]{13})\b", hdr)
    if v:
        out["seller_gstin"] = v.upper()

    v = _first_group(r"(?i)\bTel\s*[:.]?\s*([\d\s\-+]{8,25})", hdr)
    if not v:
        v = _first_group(r"(?i)\bContact\s*[:.]?\s*([\d\s\-+]{8,25})", hdr)
    if v:
        out["seller_phone"] = _clean_text(v)

    em_seller = re.search(r"(?i)\bE\s*[-]?\s*Mail\s*[:.]?\s*(\S+@\S+)", hdr)
    if not em_seller:
        em_seller = re.search(r"(?i)\be\s*Mail\s*[:.]?\s*(\S+@\S+)", hdr)
    if em_seller:
        out["seller_email"] = em_seller.group(1).strip().rstrip(".,;)")
    else:
        em_seller = re.search(r"(?i)\b(?:care|support)@[a-z0-9._-]+\.[a-z]{2,}\b", hdr)
        if em_seller:
            out["seller_email"] = em_seller.group(0).strip()

    hdr_seller = _clip_header_before_invoice_meta(hdr)
    smgk = re.search(
        r"(?is)\bTax\s+Invoice\s*\s*\n+\s*([^\n]+)\n(.*?)(?=\n\s*Contact\s*|\n\s*E[- ]?Mail\s*|\n\s*CIN\s*:)",
        hdr_seller,
    )
    if smgk:
        out["seller_legal_name"] = _clean_text(smgk.group(1))
        out["seller_address_block"] = _fix_double_commas(smgk.group(2).replace("\n", " ").strip())

    pan_v = _first_group(r"(?i)\bPAN\s*[:.]?\s*([A-Z]{5}\d{4}[A-Z])\b", hdr)
    if pan_v:
        out["seller_pan"] = pan_v.upper()

    lut_v = _first_group(r"(?i)\bLUT\s+Code\s*[:]?\s*([^\n]+)", t)
    if lut_v:
        out["lut_code"] = _clean_text(lut_v)

    m2 = re.search(r"(?i)([0-9]{1,3}[^,\n]{0,8}[^.\n]{0,60}(?:THRISSUR|Kerala|Bengaluru|Bangalore)[^.\n]{0,40})", t)
    if m2:
        out["service_center_address"] = _clean_text(m2.group(1))

    bill_blk = _block_after_label(
        t,
        r"(?i)\bBILL\s*TO\s*:?\s*",
        [
            r"(?i)\bSHIP\s*TO\s*:?\s*",
            r"(?i)\bS\.?\s*No\b",
            r"(?i)\bProduct\s*Description\b",
            r"(?i)\bHSN\s*(?:Code)?\b",
        ],
    )
    if bill_blk:
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in bill_blk.splitlines() if ln.strip()]
        phone_ln = next((i for i, ln in enumerate(lines) if re.search(r"(?i)^Phone\s*:", ln)), -1)
        email_ln = next((i for i, ln in enumerate(lines) if re.search(r"(?i)^email\s*:", ln)), -1)
        cut = len(lines)
        for idx in (phone_ln, email_ln):
            if idx >= 0:
                cut = min(cut, idx)
        header_lines = lines[:cut] if cut < len(lines) else lines
        if phone_ln >= 0:
            pm = re.search(r"(?i)Phone\s*[:]?\s*(\+?\d[\d\s\-]{8,14})", lines[phone_ln])
            if pm:
                out["customer_phone"] = re.sub(r"\s+", "", pm.group(1))
        if email_ln >= 0:
            em = re.search(r"(?i)email\s*[:]?\s*(\S+@\S+)", lines[email_ln])
            if em:
                out["customer_email"] = em.group(1).strip().rstrip(".,;)")
        if header_lines:
            name0 = header_lines[0].rstrip(".").strip()
            if not re.search(r"(?i)^(Phone|email|GSTIN|PAN)\s*:", name0):
                out["customer_name"] = name0
            addr_part = header_lines[1:] if len(header_lines) > 1 else []
            addr_part = [x for x in addr_part if not re.search(r"(?i)^(Phone|email)\s*:", x)]
            if addr_part:
                out["customer_address"] = _fix_double_commas(", ".join(addr_part))

    if not out["customer_name"]:
        bill2 = _block_after_label(
            t,
            r"(?i)\bBilling\s+Address\s*",
            [
                r"(?i)\bSr\.?\s*No\b",
                r"(?i)\bDESCRIPTION\s+OF\s+GOODS\b",
                r"(?i)\bINVOICE\s+DETAILS\b",
                r"(?i)\bGST\s*[:.]?\s*\d{2}[A-Z0-9]{13}\b",
            ],
        )
        if bill2:
            bgst = _first_group(r"(?i)\bGST\s*[:.]?\s*(\d{2}[A-Z0-9]{13})\b", bill2)
            if bgst:
                out["buyer_gstin"] = bgst.upper()
            lines = [re.sub(r"\s+", " ", ln).strip() for ln in bill2.splitlines() if ln.strip()]
            mob_i = next((i for i, ln in enumerate(lines) if re.search(r"(?i)^Mobile\s*No\s*:", ln)), -1)
            em_i = next((i for i, ln in enumerate(lines) if re.search(r"(?i)^Email\s*:", ln)), -1)
            cut2 = len(lines)
            for idx in (mob_i, em_i):
                if idx >= 0:
                    cut2 = min(cut2, idx)
            hlines = lines[:cut2] if cut2 < len(lines) else lines
            if mob_i >= 0:
                pm = re.search(r"(?i)Mobile\s*No\s*[:]?\s*(\+?\d[\d\s\-]{8,14})", lines[mob_i])
                if pm:
                    out["customer_phone"] = re.sub(r"\s+", "", pm.group(1))
            if em_i >= 0:
                em = re.search(r"(?i)Email\s*[:]?\s*(\S+@\S+)", lines[em_i])
                if em:
                    out["customer_email"] = em.group(1).strip().rstrip(".,;)")
            if hlines:
                n0 = hlines[0].strip()
                if not re.search(r"(?i)^(Mobile|Email|GSTIN|PAN)\s*:", n0):
                    out["customer_name"] = n0
                rest = hlines[1:] if len(hlines) > 1 else []
                rest = [x for x in rest if not re.search(r"(?i)^(Mobile|Email)\s*:", x)]
                if rest:
                    out["customer_address"] = _fix_double_commas(", ".join(rest))

    ship_blk = _block_after_label(
        t,
        r"(?i)\bSHIP\s*TO\s*:?\s*",
        [
            r"(?i)\bS\.?\s*No\b",
            r"(?i)\bProduct\s*Description\b",
            r"(?i)\bBILL\s*TO\b",
            r"(?i)\bTotal\s*Quantity\b",
        ],
    )
    if ship_blk:
        out["ship_to_block"] = ship_blk[:500]
        sm = re.search(r"(?i)\bemail\s*[:]?\s*(\S+@\S+)", ship_blk)
        if sm:
            out["ship_to_email"] = sm.group(1).strip().rstrip(".,;)")

    pd_blk = _block_after_label(
        t,
        r"(?i)\bProduct\s*Description\s*:?\s*",
        [
            r"(?i)\bQty\b",
            r"(?i)\bUnit\s*Price\b",
            r"(?i)\bS\.?\s*No\b",
            r"(?i)\bGross\s*Total\b",
        ],
    )
    if pd_blk and len(pd_blk) < 400:
        out["product_description"] = _clean_text(pd_blk.replace("\n", " "))
    v = _first_group(
        r"(?is)((?:Display|Battery|Camera|White|Black|Back\s*Glass|Front\s*Camera|iPhone|iPad|MacBook|Apple\s*Watch)[^\n]{0,180})",
        t,
    )
    if v and (not out["product_description"] or len(v) > len(out["product_description"])):
        out["product_description"] = _clean_text(v)

    v = _first_group(r"(?i)\bPart\s*No\s*[:.]?\s*([\d\-]{6,24})\b", t)
    if v:
        out["part_number"] = v.strip()

    v = _first_group(r"(?i)\bHSN\s*\|\s*SAC\s*[:.]?\s*(\d{4,12})\b", t)
    if not v:
        v = _first_group(r"(?i)\bHSN\s*(?:Code)?\s*[:.]?\s*(\d{4,12})\b", t)
    if v:
        out["hsn_code"] = v

    v = _first_group(r"(?i)\bQty\s*[:.]?\s*(\d+)\b", t)
    if v:
        out["quantity"] = v

    v = _first_group(r"(?i)\bUnit\s*Price\s*[:.]?\s*([\d,]+\.?\d*)\b", t)
    if v:
        out["unit_price"] = _money_val(v)

    v = _first_group(r"(?i)(?:^|\n)\s*Discount\s*[:.]?\s*([\d,]+\.?\d*)\b", t)
    if v:
        out["discount"] = _money_val(v)

    v = _first_group(r"(?i)Price\s*\(\s*Taxable\s*Value\s*\)\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if not v:
        v = _first_group(r"(?i)\(\s*Taxable\s*Value\s*\)\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["taxable_value"] = _money_val(v)

    v = _first_group(r"(?i)\bSGST\s*(?:AMOUNT)?\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["sgst_amount"] = _money_val(v)

    v = _first_group(r"(?i)\bCGST\s*(?:AMOUNT)?\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["cgst_amount"] = _money_val(v)

    v = _first_group(r"(?i)\bGross\s*Total\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["gross_total"] = _money_val(v)

    v = _first_group(r"(?i)\bSUB\s*TOTAL\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["sub_total"] = _money_val(v)

    v = _first_group(r"(?i)\bTAX\s*TOTAL\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["tax_total"] = _money_val(v)

    v = _first_group(r"(?i)\bItem\s*Discount\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["item_discount"] = _money_val(v)

    v = _first_group(r"(?i)Sub\s*Total\s*\(?\s*Pre\s*Tax\s*\)?\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["subtotal_pre_tax"] = _money_val(v)

    v = _first_group(r"(?i)\bAmount\s*\(\s*Rs\.?\s*\)\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if v:
        out["line_amount"] = _money_val(v)

    v = _first_group(r"(?i)\bTotal\s*Quantity\s*[:.]?\s*(\d+)\b", t)
    if v:
        out["total_quantity"] = v

    v = _first_group(r"(?i)\b(?:Total\s+)?[Aa]mount\s+in\s+[Ww]ords\s*[:.]?\s*([^\n]+)", t)
    if v:
        out["amount_in_words"] = _clean_text(v)

    v = _first_group(r"(?i)\bPayment\s*Mode\s*[:.]?\s*([^\n]+)", t)
    if v:
        out["payment_mode"] = _clean_text(v)

    v = _first_group(r"(?i)\bRemarks\s*(?:&\s*Offer\s*Names)?\s*[:.]?\s*([^\n]+)", t)
    if v:
        out["remarks"] = _clean_text(v)

    remark_v = _first_group(r"(?i)\bRemark\s*s?\s*[:.]?\s*([^\n]*)", t)
    if remark_v is not None:
        rv = remark_v.strip()
        if rv and not re.search(r"(?i)SUB\s*TOTAL|TAX\s*TOTAL|GROSS\s*TOTAL", rv):
            out["remark"] = _clean_text(rv)

    tc_blk = _block_after_label(
        t,
        r"(?i)\bTerms\s*(?:&\s*)?Conditions\s*:?\s*",
        [
            r"(?i)\bwww\.",
            r"(?i)\bINVOICE\s+DETAILS\b",
            r"(?i)\bPage\s+\d+\s+of\s+\d+\b",
            r"(?i)\bCustomer\s+Signature\b",
            r"(?i)\bAuthorised\s+Signatory\b",
            r"(?i)\(Goods\s+Received",
            r"(?i)\bFor\s+Consolidated\s+Private\s+Limited\b",
        ],
    )
    if tc_blk:
        out["terms_and_conditions"] = tc_blk.strip()[:12000]

    inv_blk = _block_after_label(
        t,
        r"(?i)\bINVOICE\s+DETAILS\s*",
        [
            r"(?i)\bBilling\s+Address\b",
            r"(?is)Sr\.?\s*No\s*[^\n]*DESCRIPTION",
            r"(?i)\bDESCRIPTION\s+OF\s+GOODS\b",
            r"(?i)\bPage\s+\d+\s+of",
            r"(?i)\bAn\s+Electronic\s+document",
        ],
    )
    if inv_blk:
        ib = inv_blk.strip()
        if len(ib) > 2400:
            ib = ib[:2400] + "\n… [truncated]"
        out["invoice_details_block"] = ib

    v = _first_group(r"(?i)\bCIN\s*[:.]?\s*([A-Z0-9]{15,25})\b", t)
    if v:
        out["cin"] = v.upper()

    wm = re.search(r"(?i)\b(www\.ample\.co\.in)\b", t)
    if wm:
        out["seller_website"] = wm.group(1).lower()
    else:
        wm = re.search(r"(?i)\b(www\.[a-z0-9][a-z0-9.-]{1,40}\.(?:com|in|co\.in))\b", t)
        if wm:
            out["seller_website"] = wm.group(1).lower()

    tot_doc = _first_group(r"(?i)\bTotal\s*\(\s*Rs\.?\s*\)\s*[:.]?\s*([\d,]+\.?\d*)\s*(?:\n|$)", t)
    if not tot_doc:
        tot_doc = _first_group(r"(?i)\bTotal\s*\(?Rs\.?\)?\s*[:.]?\s*([\d,]+\.?\d*)", t)
    if not tot_doc and out["gross_total"]:
        tot_doc = out["gross_total"]

    out["totals"] = {
        "gross_total": out["gross_total"],
        "sub_total": out["sub_total"],
        "tax_total": out["tax_total"],
        "item_discount": out["item_discount"],
        "subtotal_pre_tax": out["subtotal_pre_tax"],
        "sgst_amount": out["sgst_amount"],
        "cgst_amount": out["cgst_amount"],
        "line_amount": out["line_amount"],
        "document_total": _money_val(tot_doc) if tot_doc else "",
        "line_items_net_sum": "",
        "line_igst_sum": "",
    }

    iplanet_rows = _parse_iplanet_goods_table(t)
    if len(iplanet_rows) >= 1:
        out["line_items"] = iplanet_rows
        out["line_items_count"] = len(iplanet_rows)
        r0 = iplanet_rows[0]
        out["product_description"] = r0.get("description") or out["product_description"]
        out["product_descriptions_all"] = [str(x.get("description") or "") for x in iplanet_rows if str(x.get("description") or "").strip()]
        out["goods_table_summary"] = "\n---\n".join((x.get("description_full") or x.get("description") or "").strip() for x in iplanet_rows if (x.get("description_full") or x.get("description") or "").strip())
        out["hsn_code"] = r0.get("hsn_code") or out["hsn_code"]
        out["part_number"] = r0.get("part_number") or out["part_number"]
        out["quantity"] = r0.get("quantity") or out["quantity"]
        out["unit_price"] = r0.get("unit_price") or out["unit_price"]
        out["taxable_value"] = r0.get("taxable_value") or out["taxable_value"]
        out["discount"] = r0.get("discount") or out["discount"]
        if r0.get("sgst_amount"):
            out["sgst_amount"] = r0["sgst_amount"]
        if r0.get("cgst_amount"):
            out["cgst_amount"] = r0["cgst_amount"]
        out["line_amount"] = r0.get("amount_rs") or out["line_amount"]
        nets = [str(x.get("amount_rs") or "") for x in iplanet_rows if x.get("amount_rs")]
        igsts = [str(x.get("igst_amount") or "") for x in iplanet_rows if x.get("igst_amount")]
        out["totals"]["line_items_net_sum"] = _sum_money(nets)
        out["totals"]["line_igst_sum"] = _sum_money(igsts)
    else:
        mrow = re.search(r"(?i)(?:^|\n)\s*1\.00\s+([\d,]+\.\d+)\s+(\d+\.\d+)\s+([\d,]+\.\d+)\s+([\d,]+\.\d+)", t)
        if mrow:
            if not out["quantity"]:
                out["quantity"] = "1"
            if not out["unit_price"]:
                out["unit_price"] = _money_val(mrow.group(1))
            if not out["line_amount"]:
                out["line_amount"] = _money_val(mrow.group(4))

        row: Dict[str, Any] = {
            "line_no": 1,
            "description": out["product_description"],
            "description_lines": [out["product_description"]] if out["product_description"] else [],
            "description_full": out["product_description"],
            "part_number": out["part_number"],
            "hsn_code": out["hsn_code"],
            "hsn_sac": out["hsn_code"],
            "quantity": out["quantity"],
            "unit_price": out["unit_price"],
            "discount": out["discount"],
            "taxable_value": out["taxable_value"],
            "tax_percent": "",
            "sgst_amount": out["sgst_amount"],
            "cgst_amount": out["cgst_amount"],
            "igst_amount": "",
            "amount_rs": out["line_amount"],
        }
        condensed = _parse_condensed_repair_line_item(out.get("product_description") or "", 1)
        if condensed:
            row.update(
                {
                    "description": condensed.get("description") or row["description"],
                    "description_lines": condensed.get("description_lines") or row["description_lines"],
                    "description_full": condensed.get("description_full") or row["description_full"],
                    "part_number": condensed.get("part_number") or row["part_number"],
                    "quantity": condensed.get("quantity") or row["quantity"],
                    "unit_price": condensed.get("unit_price") or row["unit_price"],
                    "discount": condensed.get("discount") or row["discount"],
                    "taxable_value": condensed.get("taxable_value") or row["taxable_value"],
                    "tax_percent": condensed.get("tax_percent") or row["tax_percent"],
                    "amount_rs": condensed.get("amount_rs") or row["amount_rs"],
                    "igst_amount": condensed.get("igst_amount") or row["igst_amount"],
                }
            )
            out["product_description"] = row["description"]
            if row.get("taxable_value") and row.get("amount_rs"):
                try:
                    tax_tot = float(row["amount_rs"]) - float(row["taxable_value"])
                    if tax_tot >= 0:
                        out["tax_total"] = f"{tax_tot:.2f}"
                        out["totals"]["tax_total"] = out["tax_total"]
                        row["igst_amount"] = out["tax_total"]
                except ValueError:
                    pass
            if row.get("taxable_value"):
                out["subtotal_pre_tax"] = row["taxable_value"]
                out["totals"]["subtotal_pre_tax"] = row["taxable_value"]
            if row.get("amount_rs"):
                out["line_amount"] = row["amount_rs"]
                out["gross_total"] = row["amount_rs"]
                out["totals"]["line_amount"] = row["amount_rs"]
                out["totals"]["gross_total"] = row["amount_rs"]
                out["totals"]["document_total"] = row["amount_rs"]
            out["sub_total"] = ""
            out["totals"]["sub_total"] = ""

        if any(v for k, v in row.items() if k not in ("line_no", "description_lines", "tax_percent", "igst_amount")):
            out["line_items"] = [row]
            out["line_items_count"] = 1

    _sanitize_icare_money_fields(out)

    return out


def _apple_qr_enabled() -> bool:
    """QR decode is opt-in. Set APPLE_ENABLE_QR=1 to turn on."""
    return os.environ.get("APPLE_ENABLE_QR", "").lower() in ("1", "true", "yes")


def _extract_total_amount(text: str) -> Optional[str]:
    t = text.replace(",", "")
    patterns = [
        r"GRAND\s*TOTAL\s*[:\-]?\s*₹?\s*([0-9]+(?:\.[0-9]{2})?)",
        r"TOTAL\s*(?:AMOUNT)?\s*[:\-]?\s*₹?\s*([0-9]+(?:\.[0-9]{2})?)",
        r"AMOUNT\s*\(\s*RS\.?\s*\)\s*[:\-]?\s*([0-9]+(?:\.[0-9]{2})?)",
        r"AMOUNT\s*Rs\.?\s*[:\-]?\s*([0-9]+(?:\.[0-9]{2})?)",
        r"\bPAYABLE\s*[:\-]?\s*₹?\s*([0-9]+(?:\.[0-9]{2})?)",
    ]
    for p in patterns:
        val = _first_group(p, t)
        if val:
            return val
    return None


def _extract_order_number(text: str) -> Optional[str]:
    t = text
    patterns = [
        r"\bORDER\s*(?:NUMBER|NO\.?)\s*[:\-]?\s*([A-Z0-9][A-Z0-9-]{5,22})\b",
        r"\bORDER\s*(?:REFERENCE|REF)\s*[:\-]?\s*([A-Z0-9][A-Z0-9-]{5,22})\b",
        r"\bORDER\s*ID\s*[:\-]?\s*([A-Z0-9][A-Z0-9-]{5,22})\b",
        r"\bAdvance\s*Order\s*No\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9-]{5,22})\b",
        r"\b(?:Repair|Service)\s*Order\s*(?:No\.?|Number)?\s*[:\-]?\s*([A-Z0-9][A-Z0-9-]{5,22})\b",
        r"\bRO\s*No\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9-]{5,22})\b",
    ]
    for p in patterns:
        val = _first_group(p, t)
        if val:
            return val
    return None


def _extract_invoice_number(text: str) -> Optional[str]:
    slash = _extract_invoice_number_slash(text)
    if slash:
        return slash
    t = text
    patterns = [
        r"(?i)\bINVOICE\s*(?:NUMBER|NO\.?)\s*[:\-]?\s*([A-Z0-9][A-Z0-9/_.\-]{3,42})\b",
        r"(?i)\bTAX\s*INVOICE\s*(?:NO\.?)?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/_.\-]{3,42})\b",
        r"(?i)\bINVOICE\s*NO\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/_.\-]{3,42})\b",
        r"(?i)\bINV\.?\s*NO\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/_.\-]{3,42})\b",
    ]
    for p in patterns:
        val = _first_group(p, t)
        if val and _is_plausible_invoice_number(val):
            return val.strip("._-")
    return None


def _extract_imeis(text: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for m in re.finditer(r"\b\d{15}\b", text):
        d = m.group(0)
        if d not in seen:
            seen.add(d)
            out.append(d)
    for m in re.finditer(r"(?i)\bIMEI\s*[:.]?\s*([\d\s\-]{15,22})", text):
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) == 15 and digits not in seen:
            seen.add(digits)
            out.append(digits)
    if not out:
        for line in text.splitlines():
            if not re.search(r"(?i)\bIMEI\b", line):
                continue
            compact = re.sub(r"[\s\-_.]+", "", line)
            for m in re.finditer(r"\d{15}", compact):
                d = m.group(0)
                if d not in seen:
                    seen.add(d)
                    out.append(d)
    return out


def _serial_exclude_set(*vals: Optional[str]) -> Set[str]:
    """Uppercased tokens we must not treat as device serial."""
    out: Set[str] = set()
    for v in vals:
        if not v:
            continue
        t = str(v).strip().upper()
        if t:
            out.add(t)
    return out


def _extract_serials(text: str, exclude: Optional[Collection[str]] = None) -> list[str]:
    banned = _serial_exclude_set(*(exclude or ()))
    serials: list[str] = []
    u = text.upper()
    for s in _all_groups(r"\b[A-Z0-9]{4,18}_[A-Z0-9]{4,35}\b", u):
        su = s.upper()
        if su in banned:
            continue
        if any(c.isdigit() for c in s) and s not in serials:
            serials.append(s)
    for s in _all_groups(r"\b([A-Z0-9]{10,24})\b", u):
        su = s.upper()
        if su in banned:
            continue
        if any(c.isdigit() for c in s) and s not in serials:
            serials.append(s)
    return serials[:5]


def _clear_serial_if_same_as_ids(data: Dict[str, Any]) -> None:
    """OCR often has no real serial; heuristic picks invoice no — never reuse that."""
    sn = (data.get("serial_number") or "").strip().upper()
    if not sn:
        return
    inv = (data.get("invoice_number") or "").strip().upper()
    ordn = (data.get("order_number") or "").strip().upper()
    cid = (data.get("case_id") or "").strip().upper()
    if inv and sn == inv:
        data["serial_number"] = ""
    if ordn and sn == ordn:
        data["serial_number"] = ""
    if cid and sn == cid:
        data["serial_number"] = ""


def _apply_s_no_hardware_serial(data: Dict[str, Any], raw_text: str) -> None:
    """Prefer table S No:… over Case Id / fuzzy alnum picks (iPlanet)."""
    cid = (data.get("case_id") or "").strip().upper()
    cur = (data.get("serial_number") or "").strip().upper()
    if cur and not cid:
        return
    if cur and cid and cur != cid:
        return
    for tok in _extract_s_no_serials(raw_text):
        u = tok.upper()
        if cid and u == cid:
            continue
        inv = (data.get("invoice_number") or "").strip().upper()
        if inv and u == inv:
            continue
        if len(tok) >= 8:
            data["serial_number"] = tok
            return


def _ocr_lines_to_text(ocr_result: Any) -> str:
    """Convert OCR / pdfplumber pipeline output into one string for regex parsing."""
    if not ocr_result:
        return ""
    out: List[str] = []
    for item in ocr_result:
        if item is None:
            continue
        if isinstance(item, str):
            s = item.strip()
            if s:
                out.append(s)
        elif isinstance(item, dict):
            t = str(item.get("text", "")).strip()
            if t:
                out.append(t)
        elif isinstance(item, (list, tuple)):
            for sub in item:
                if isinstance(sub, str) and sub.strip():
                    out.append(sub.strip())
                elif isinstance(sub, dict) and sub.get("text"):
                    out.append(str(sub["text"]).strip())
    return "\n".join(out)


def _qr_decode_timed(file_path: str) -> Optional[dict]:
    """
    QR decode can take minutes on large PDFs (many OpenCV passes).
    Set APPLE_QR_TIMEOUT_SEC=0 to disable timeout.
    """
    try:
        raw = os.environ.get("APPLE_QR_TIMEOUT_SEC", "22")
        timeout_sec = float(raw)
    except ValueError:
        timeout_sec = 22.0
    if timeout_sec <= 0:
        return _qr_decode(file_path)

    out: List[Optional[dict]] = [None]
    err: List[BaseException] = []

    def _worker() -> None:
        try:
            out[0] = _qr_decode(file_path)
        except BaseException as e:
            err.append(e)

    th = threading.Thread(target=_worker, daemon=True)
    th.start()
    th.join(timeout=timeout_sec)
    if th.is_alive():
        return {
            "error": "qr_decode_timeout",
            "timeout_sec": timeout_sec,
            "hint": "Increase APPLE_QR_TIMEOUT_SEC or rely on PDF text fields.",
        }
    if err:
        return {"error": f"qr_decode_failed: {str(err[0])}"}
    return out[0]


def _qr_decode_via_barcode_reader(file_path: str) -> Optional[dict]:
    """
    Same stack as /barcode/read: BarcodeReader (pyzbar + DataMatrix + OpenCV),
    then PyMuPDF-rendered PNGs if direct PDF read fails (renderer mismatch).
    """
    if not file_path or not os.path.isfile(file_path):
        return None

    reader = BarcodeReader()
    path_lower = file_path.lower()

    # 1) Fast path: first 2 PDF pages / image — OpenCV-only inside decode_invoice_qr
    try:
        d = reader.decode_invoice_qr(file_path)
        if d and isinstance(d, dict):
            out = dict(d)
            out["_qr_source"] = "barcode_reader.decode_invoice_qr"
            return out
    except Exception:
        pass

    # 2) Full multi-engine scan (PDF: all pages via pdf2image / pdfium)
    try:
        r = reader.read(file_path)
    except Exception:
        r = None
    if r:
        if r.get("qr"):
            parsed = _parse_qr_data(r["qr"][0])
            parsed["_qr_source"] = "barcode_reader.read"
            parsed["qr_all"] = list(r.get("qr") or [])
            return parsed
        for item in r.get("raw") or []:
            if isinstance(item, dict) and item.get("type") == "QRCODE" and item.get("value"):
                parsed = _parse_qr_data(item["value"])
                parsed["_qr_source"] = "barcode_reader.read(raw)"
                return parsed

    # 3) PDF: render with PyMuPDF (pdf_utils) then read each PNG — mirrors main.py /barcode/read
    if path_lower.endswith(".pdf"):
        img_paths: list[str] = []
        try:
            try:
                dpi = int(os.environ.get("APPLE_QR_DPI", "220"))
            except ValueError:
                dpi = 220
            try:
                max_pages = int(os.environ.get("APPLE_QR_MAX_PAGES", "1"))
            except ValueError:
                max_pages = 1

            img_paths = pdf_to_images(file_path, dpi=dpi, max_pages=max_pages)
            for p in img_paths:
                try:
                    r2 = reader.read(p)
                except Exception:
                    continue
                if r2 and r2.get("qr"):
                    parsed = _parse_qr_data(r2["qr"][0])
                    parsed["_qr_source"] = "barcode_reader.read+fitz_png"
                    parsed["qr_all"] = list(r2.get("qr") or [])
                    return parsed
                for item in (r2 or {}).get("raw") or []:
                    if isinstance(item, dict) and item.get("type") == "QRCODE" and item.get("value"):
                        parsed = _parse_qr_data(item["value"])
                        parsed["_qr_source"] = "barcode_reader.read+fitz_png(raw)"
                        return parsed
        finally:
            for p in img_paths:
                try:
                    if p and os.path.exists(p):
                        os.remove(p)
                except Exception:
                    pass

    return None


def _qr_decode(file_path: str) -> Optional[dict]:
    """
    Robust QR decoding for Apple invoices — wired to app.barcode_reader (same as /barcode/read),
    with legacy OpenCV + fitz fallback for stubborn PDFs.
    """
    try:
        d = _qr_decode_via_barcode_reader(file_path)
        if d:
            return d
    except Exception:
        pass

    if (file_path or "").lower().endswith(".pdf"):
        return _qr_decode_pdf_via_fitz(file_path)
    return None


def _try_decode_qr_gray(gray: np.ndarray) -> Optional[str]:
    qr_det = cv2.QRCodeDetector()
    if gray is None or gray.size == 0:
        return None

    h, w = gray.shape[:2]

    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)

    def _decode_once(img: np.ndarray) -> Optional[str]:
        if img is None or img.size == 0:
            return None
        try:
            ok, decoded_info, _, _ = qr_det.detectAndDecodeMulti(img)
            if ok and decoded_info:
                for d in decoded_info:
                    if isinstance(d, str) and d.strip():
                        return d.strip()
        except Exception:
            pass
        try:
            data, _, _ = qr_det.detectAndDecode(img)
            if data and data.strip():
                return data.strip()
        except Exception:
            pass
        return None

    if h > 20 and w > 20:
        y_cut = int(h *  0.55)
        x_cut = int(w * 0.42)
        quick_tiles = [
            gray,
            enhanced,
            gray[:y_cut, x_cut:],
            enhanced[:y_cut, x_cut:],
            gray[:y_cut, :],
        ]
        for tile in quick_tiles:
            hit = _decode_once(tile)
            if hit:
                return hit

    variants = [
        gray,
        enhanced,
        cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2),
        cv2.bitwise_not(gray),
    ]

    def _crops(img: np.ndarray) -> list[np.ndarray]:
        hh, ww = img.shape[:2]
        return [
            img,
            img[: int(hh * 0.6), int(ww * 0.5) :],
            img[: int(hh * 0.6), : int(ww * 0.5)],
            img[int(hh * 0.4) :, int(ww * 0.5) :],
            img[int(hh * 0.4) :, : int(ww * 0.5)],
        ]

    for v in variants:
        for cimg in _crops(v):
            hit = _decode_once(cimg)
            if hit:
                return hit
            try:
                big = cv2.resize(cimg, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
                hit = _decode_once(big)
                if hit:
                    return hit
            except Exception:
                pass

    return None


def _qr_decode_pdf_via_fitz(file_path: str) -> Optional[dict]:
    img_paths: list[str] = []
    try:
        try:
            dpi = int(os.environ.get("APPLE_QR_DPI", "220"))
        except ValueError:
            dpi = 220
        try:
            max_pages = int(os.environ.get("APPLE_QR_MAX_PAGES", "1"))
        except ValueError:
            max_pages = 1

        img_paths = pdf_to_images(file_path, dpi=dpi, max_pages=max_pages)

        for p in img_paths:
            img_bgr = cv2.imread(p)
            if img_bgr is None:
                continue
            gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
            raw = _try_decode_qr_gray(gray)
            if raw:
                parsed: Dict[str, Any] = {"raw": raw}
                normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
                lines = [ln.strip() for ln in normalized.split("\n") if ln.strip()]
                looks_like_kv = (
                    "\n" in normalized
                    and any(re.search(r"\b[A-Za-z0-9 _./-]+\s*[:=]\s*.+", ln) for ln in lines)
                )
                if looks_like_kv:
                    for line in lines:
                        if "=" in line:
                            k, _, v = line.partition("=")
                            k = k.strip()
                            v = v.strip()
                            if k and v:
                                parsed[k] = v
                        elif ":" in line and not line.lstrip().startswith("{"):
                            k, _, v = line.partition(":")
                            k = k.strip()
                            v = v.strip()
                            if k and v:
                                parsed[k] = v
                return parsed

        if os.environ.get("APPLE_ENABLE_DMTX", "").lower() in ("1", "true", "yes"):
            try:
                from PIL import Image
                try:
                    from pylibdmtx.pylibdmtx import decode as _dmtx_decode  # type: ignore
                except Exception:
                    _dmtx_decode = None

                if _dmtx_decode:
                    for p in img_paths:
                        img_bgr = cv2.imread(p)
                        if img_bgr is None:
                            continue
                        rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
                        pil = Image.fromarray(rgb)
                        decoded = _dmtx_decode(pil)
                        for obj in decoded:
                            try:
                                value = obj.data.decode("utf-8", errors="replace").strip()
                            except Exception:
                                continue
                            if value:
                                return {"raw": value, "dmtx": [value]}
            except Exception:
                pass

        return None
    finally:
        for p in img_paths:
            try:
                if p and os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass


def _extract_from_qr_payload(qr_data: Optional[dict]) -> Dict[str, Any]:
    """
    qr_data from barcode_reader.decode_invoice_qr() is usually:
      - {"raw": "..."} or
      - {"someKey": "someValue", ...}
    """
    out: Dict[str, Any] = {}
    if not qr_data:
        return out

    raw = ""
    if isinstance(qr_data, dict):
        raw = str(qr_data.get("raw") or qr_data)
    else:
        raw = str(qr_data)

    raw_clean = raw.replace("\\n", "\n")

    try:
        parts = raw_clean.split(".")
        if len(parts) >= 2:
            payload_b64 = parts[1]
            padded = payload_b64 + "=" * ((4 - len(payload_b64) % 4) % 4)
            decoded = json.loads(base64.urlsafe_b64decode(padded))
            inner = decoded.get("data")
            if isinstance(inner, str):
                inner = json.loads(inner)
            if isinstance(inner, dict):
                doc_no = inner.get("DocNo") or inner.get("TaxInvoiceNo")
                if doc_no:
                    out["invoice_number"] = str(doc_no)
                doc_dt = inner.get("DocDt")
                if doc_dt and isinstance(doc_dt, str):
                    out["date"] = doc_dt.strip()
                tot_val = inner.get("TotInvVal")
                if tot_val is not None:
                    try:
                        out["total_amount"] = f"{float(tot_val):.2f}"
                    except Exception:
                        out["total_amount"] = str(tot_val)
    except Exception:
        pass

    inv = out.get("invoice_number") or _extract_invoice_number(raw_clean)
    if inv and not out.get("invoice_number"):
        out["invoice_number"] = inv

    order = _extract_order_number(raw_clean)
    if order:
        out["order_number"] = order

    date = out.get("date") or _extract_date(raw_clean)
    if date and not out.get("date"):
        out["date"] = date

    total = out.get("total_amount") or _extract_total_amount(raw_clean)
    if total and not out.get("total_amount"):
        out["total_amount"] = total

    if re.search(r"(?i)\bIMEI\b", raw_clean):
        imeis = _extract_imeis(raw_clean)
        if imeis:
            out["imei"] = imeis[0]
            out["imei_list"] = imeis

    if re.search(r"(?i)\b(SERIAL|S/?N|SN)\b", raw_clean):
        serials = _extract_serials(raw_clean)
        if serials:
            out["serial_number"] = serials[0]
            out["serial_list"] = serials
    return out


def _merge_icare_extended(data: Dict[str, Any], raw_text: str) -> None:
    """Attach iCare layout fields; do not clobber confident core OCR fields."""
    ext = _extract_icare_extended(raw_text)
    protected = {"brand", "invoice_number", "serial_number", "order_number", "date", "total_amount", "imei"}
    for key, val in ext.items():
        if val == "" or val == [] or val == {}:
            continue
        if key == "totals":
            data["totals"] = val
            continue
        if key == "line_items":
            data["line_items"] = val
            continue
        if key in protected and str(data.get(key, "")).strip():
            continue
        data[key] = val

    adv = str(ext.get("advance_order_number") or "").strip()
    if adv and not str(data.get("order_number") or "").strip():
        data["order_number"] = adv

    if not str(data.get("date") or "").strip() and ext.get("invoice_datetime"):
        d2 = _extract_date(str(ext["invoice_datetime"]))
        if d2:
            data["date"] = d2

    doc_tot = (ext.get("totals") or {}).get("document_total") if isinstance(ext.get("totals"), dict) else ""
    if doc_tot and not str(data.get("total_amount") or "").strip():
        data["total_amount"] = str(doc_tot)

    sn = str(data.get("serial_number") or "").strip()
    imei = str(data.get("imei") or "").strip()
    rows = data.get("line_items")
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        r0 = rows[0]
        if sn and not str(r0.get("serial_number") or "").strip():
            r0["serial_number"] = sn
        if imei and not str(r0.get("imei") or "").strip():
            r0["imei"] = imei


def parse_apple_invoice(
    source: Union[str, list],
    *,
    file_path_for_qr: Optional[str] = None,
) -> dict:
    """
    Parse Apple / iCare / iPlanet repair tax invoice (text + extended fields).

    - ``source`` **str** = file path → ``extract_text`` + QR path.
    - ``source`` **list** = OCR lines → ``_ocr_lines_to_text``; pass ``file_path_for_qr`` for QR.

    **QR is off by default** (fast). Set env ``APPLE_ENABLE_QR=1`` to decode QR after text parse.
    Text / regex extraction always runs first; QR only fills missing fields when enabled.
    """
    qr_path: Optional[str] = None
    if isinstance(source, str):
        raw_text = extract_text(source)
        qr_path = source
    elif isinstance(source, list):
        raw_text = _ocr_lines_to_text(source)
        qr_path = file_path_for_qr
    else:
        return {"error": f"parse_apple_invoice: unsupported source type {type(source)!r}"}

    if raw_text.startswith("DEBUG_ERROR:"):
        debug: Dict[str, Any] = {"error": raw_text, "qrData": None}
        if qr_path and _apple_qr_enabled():
            qr_data = _qr_decode_timed(qr_path)
            debug["qrData"] = qr_data
            if qr_data and isinstance(qr_data, dict) and "error" not in qr_data:
                debug.update(_extract_from_qr_payload(qr_data))
        return debug

    if not raw_text.strip():
        if qr_path and _apple_qr_enabled():
            data_empty: Dict[str, Any] = {"error": "Empty document"}
            qr_data = _qr_decode_timed(qr_path)
            data_empty["qrData"] = qr_data
            if qr_data and isinstance(qr_data, dict) and "error" not in qr_data:
                data_empty.update(_extract_from_qr_payload(qr_data))
            return data_empty
        return {"error": "Empty document"}

    data: Dict[str, Any] = {
        "brand": "Apple",
        "order_number": "",
        "invoice_number": "",
        "date": "",
        "total_amount": "",
        "serial_number": "",
        "imei": "",
        "case_id": "",
    }

    case_v = _extract_case_id(raw_text)
    if case_v:
        data["case_id"] = case_v.strip()

    order_match = re.search(
        r"(?i)Order\s*(?:Number|No\.?)\s*[:.]?\s*([A-Z0-9][A-Z0-9-]{5,22})\b",
        raw_text,
    )
    if order_match:
        data["order_number"] = order_match.group(1).strip()
    elif case_v and not data.get("order_number"):
        data["order_number"] = case_v.strip()

    slash_inv = _extract_invoice_number_slash(raw_text)
    if slash_inv:
        data["invoice_number"] = slash_inv

    inv_match = re.search(
        r"(?i)Invoice\s*(?:Number|No\.?)\s*[:.]?\s*([A-Z0-9][A-Z0-9/_.\-]{4,40})",
        raw_text,
    )
    if not data.get("invoice_number") and inv_match:
        cand = inv_match.group(1).strip("_-")
        if _is_plausible_invoice_number(cand):
            data["invoice_number"] = cand

    sn_match = re.search(
        r"(?i)(?:Serial\s*No\.?|S\s*No\.?|SN\b|S/N)\s*[:.]?\s*([A-Z0-9][A-Z0-9_\-]{8,50})",
        raw_text,
    )
    if sn_match:
        data["serial_number"] = sn_match.group(1).strip()
    _clear_serial_if_same_as_ids(data)

    imeis_first = _extract_imeis(raw_text)
    if imeis_first:
        data["imei"] = imeis_first[0]

    pt = _extract_primary_total(raw_text)
    if pt:
        data["total_amount"] = pt
    else:
        amt_match = re.search(r"(?i)Total\s*.*?([\d,]+\.\d{2})", raw_text)
        if amt_match:
            data["total_amount"] = amt_match.group(1).replace(",", "")

    if not data.get("order_number"):
        v = _extract_order_number(raw_text)
        if v:
            data["order_number"] = v
    _clear_serial_if_same_as_ids(data)

    if not data.get("invoice_number"):
        v = _extract_invoice_number(raw_text)
        if v:
            data["invoice_number"] = v

    if not data.get("date"):
        v = _extract_invoice_date_smart(raw_text)
        if v:
            data["date"] = v
    if not data.get("date"):
        v = _extract_date(raw_text)
        if v:
            data["date"] = v

    if not data.get("total_amount"):
        v = _extract_total_amount(raw_text)
        if v:
            data["total_amount"] = v.replace(",", "")

    if not data.get("serial_number"):
        excl = [
            data.get("invoice_number"),
            data.get("order_number"),
            data.get("case_id"),
        ]
        serials = _extract_serials(raw_text, exclude=excl)
        if serials:
            data["serial_number"] = serials[0]
    _clear_serial_if_same_as_ids(data)
    _apply_s_no_hardware_serial(data, raw_text)
    _clear_serial_if_same_as_ids(data)

    if not data.get("imei"):
        imeis2 = _extract_imeis(raw_text)
        if imeis2:
            data["imei"] = imeis2[0]
            data["imei_list"] = imeis2
    elif imeis_first:
        data["imei_list"] = imeis_first
    else:
        data["imei_list"] = []

    _merge_icare_extended(data, raw_text)

    try:
        _ta_chk = float(str(data.get("total_amount") or "").replace(",", ""))
    except ValueError:
        _ta_chk = 0.0
    _st_bad = str(data.get("sub_total") or "").strip()
    if _st_bad in ("0", "1", "2") and _ta_chk >= 1000:
        data["sub_total"] = ""
        if isinstance(data.get("totals"), dict):
            data["totals"]["sub_total"] = ""

    gt_fix = str(data.get("gross_total") or "").replace(",", "").strip()
    if gt_fix:
        data["total_amount"] = gt_fix
    elif isinstance(data.get("totals"), dict) and str(
        (data.get("totals") or {}).get("document_total") or ""
    ).strip():
        data["total_amount"] = str(data["totals"]["document_total"]).replace(",", "")

    if data.get("invoice_datetime"):
        d_fix = _extract_invoice_date_smart(raw_text)
        if d_fix:
            data["date"] = d_fix

    # QR optional — never replace full pipeline; only backfill gaps when APPLE_ENABLE_QR=1
    skip_qr = os.environ.get("APPLE_SKIP_QR", "").lower() in ("1", "true", "yes")
    if skip_qr or not _apple_qr_enabled():
        data["qrData"] = None
        qr_fields: Dict[str, Any] = {}
    else:
        qr_data = _qr_decode_timed(qr_path) if qr_path else None
        data["qrData"] = qr_data
        _usable_qr = (
            qr_data
            and isinstance(qr_data, dict)
            and "error" not in qr_data
            and "skipped" not in qr_data
        )
        qr_fields = _extract_from_qr_payload(qr_data) if _usable_qr else {}

    for k in ("order_number", "invoice_number", "date", "total_amount", "serial_number", "imei"):
        if (not data.get(k)) and k in qr_fields:
            data[k] = qr_fields[k]
    if qr_fields.get("imei_list") and not data.get("imei_list"):
        data["imei_list"] = qr_fields["imei_list"]
    if qr_fields.get("serial_list") and not data.get("serial_list"):
        data["serial_list"] = qr_fields["serial_list"]

    # Merge / QR can set imei without imei_list — keep response consistent for clients
    if str(data.get("imei") or "").strip() and not data.get("imei_list"):
        data["imei_list"] = [str(data["imei"]).strip()]

    rows2 = data.get("line_items")
    if isinstance(rows2, list):
        for z in rows2:
            if not isinstance(z, dict):
                continue
            if data.get("serial_number") and not str(z.get("serial_number") or "").strip():
                z["serial_number"] = str(data["serial_number"]).strip()
            if data.get("imei") and not str(z.get("imei") or "").strip():
                z["imei"] = str(data["imei"]).strip()

    return data