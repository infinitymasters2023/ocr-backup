import re
from typing import Any, Dict, List, Optional, Tuple


def clean(v) -> str:
    if not v:
        return ""
    return re.sub(r"\s+", " ", str(v)).strip()


def clean_amount(val) -> float:
    if val is None:
        return 0.0
    s = re.sub(r"[^\d.]", "", str(val).replace(",", ""))
    try:
        return float(s) if s else 0.0
    except Exception:
        return 0.0


def cleanup_gstin(val: str) -> str:
    if not val:
        return ""
    val = val.upper().replace(" ", "").strip()
    if len(val) >= 14:
        chars = list(val)
        # OCR confusion fixes at typical GSTIN positions
        for i in [0, 1, 7, 8, 9, 10, 12, 14]:
            if i < len(chars):
                if chars[i] == "O":
                    chars[i] = "0"
                if chars[i] in ["I", "L"]:
                    chars[i] = "1"
        return "".join(chars)
    return val


def _to_lines(ocr_input) -> List[str]:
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


def _extract_first(pattern: str, text: str, flags: int = 0) -> Optional[str]:
    m = re.search(pattern, text, flags)
    if not m:
        return None
    return clean(m.group(1))


def _extract_all(pattern: str, text: str, flags: int = 0) -> List[str]:
    return [clean(x) for x in re.findall(pattern, text, flags)]


def _parse_date(raw: str) -> str:
    """
    Return date in original OCR order (dd-mm-yyyy / dd-Mon-yyyy).
    Keeps this lightweight: only used for a few typical patterns in LG bills.
    """
    if not raw:
        return ""
    r = raw.strip()
    # dd-mm-yyyy or dd/mm/yyyy
    m = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})\b", r)
    if m:
        d, mo, y = m.group(1), m.group(2), m.group(3)
        if len(y) == 3:
            # OCR artifacts like "16-11-477" → treat as invalid.
            return ""
        if len(y) == 2:
            y = ("20" + y) if y <= "49" else ("19" + y)
        y_int = int(y)
        if y_int < 2000 or y_int > 2040:
            return ""
        return f"{int(d):02d}-{int(m.group(2)):02d}-{y_int}"
    # dd-Mon-yyyy (e.g. 12-Mar-2026)
    m = re.search(r"\b(\d{1,2})[-/ ]([A-Za-z]{3,9})[-/ ](\d{4})\b", r)
    if m:
        return f"{int(m.group(1)):02d}-{m.group(2).title()}-{m.group(3)}"
    return clean(r)


def parse_lg_invoice(ocr_lines) -> dict:
    """
    LG (LG Electronics) tax invoice/purchase invoice parser.
    Output: structured key-value only (no raw OCR text).
    """
    lines = _to_lines(ocr_lines)
    text = "\n".join(lines)
    upper = text.upper()

    # Basic detection guard:
    # These LG bills are often dealer invoices (seller != LG Electronics).
    # So we detect by presence of LG product + invoice/totals tokens.
    top_blob = "\n".join(lines[:18]).upper()
    contains_lg_product = bool(re.search(r"\bLG\b", upper)) or bool(re.search(r"\bLG\s*(LED|TV|SMART)\b", upper))
    has_invoice_totals = bool(re.search(r"\bNET\s*AMOUNT\b|\bGRAND\s*TOTAL\b|\bBILL\s*NO\b|\bINVOICE\b", upper))

    gstin_pattern = r"\b([0-9OI1]{2}[A-Z1]{5}[0-9OI]{4}[A-Z1]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})\b"
    all_gstins = [cleanup_gstin(g) for g in _extract_all(gstin_pattern, upper)]

    # Seller
    seller_name = (
        "LG Electronics India Pvt. Ltd."
        if "LG ELECTRONICS" in upper
        else _extract_first(r"(?:^|\n)(.*?LG.*?(?:Pvt|Private|Ltd|Limited|LLP|Inc|Corp).*)", text, flags=re.I)
    )
    seller_name = seller_name or (lines[1] if len(lines) > 1 else "")

    seller_gstin = all_gstins[0] if all_gstins else _extract_first(
        r"(?:GSTIN|GSTN|GST No)\s*[:\-]?\s*([0-9A-Z]{15})",
        upper,
        flags=re.I,
    )
    seller_gstin = seller_gstin or ""

    # Buyer
    buyer_name = _extract_first(
        r"(?:Billed\s*To|Ship\s*To|Customer)\s*[:\-]?\s*\n?\s*(.*?)(?:\n|$)",
        text,
        flags=re.I | re.S,
    ) or ""
    buyer_name = "INFINITY ASSURANCE SOLUTIONS PRIVATE LIMITED" if "INFINITY ASSURANCE" in upper else buyer_name

    buyer_gstin = all_gstins[1] if len(all_gstins) > 1 else _extract_first(
        r"GSTIN\s*(?:No\.?)?\s*[:\-]?\s*([0-9A-Z]{15})",
        upper,
        flags=re.I,
    )
    buyer_gstin = buyer_gstin or ""

    buyer_email = _extract_first(r"([\w\.-]+@[\w\.-]+\.\w+)", text, flags=re.I) or ""
    if buyer_name and "INFINITY" not in buyer_name.upper():
        # Keep email only when it is likely buyer email
        buyer_email = buyer_email if buyer_email else ""

    # Invoice identity
    invoice_number = _extract_first(
        r"(?:Invoice\s*No\.?|Invoice\s*Number|Bill\s*No\.?)\s*[:\-]?\s*([A-Z0-9/\-]+)",
        text,
        flags=re.I,
    ) or ""

    inv_date_raw = _extract_first(
        r"(?:(?:Invoice\s*)?Date|Dated)\s*[:>\-]?\s*([0-9]{1,2}[-/][0-9]{1,2}[-/][0-9]{2,4}|[0-9]{4}[-/][0-9]{2}[-/][0-9]{2}|[0-9]{1,2}[-/ ][A-Za-z]{3,9}[-/ ][0-9]{4})",
        text,
        flags=re.I,
    ) or ""
    invoice_date = _parse_date(inv_date_raw)
    if not invoice_date:
        # Generic date fallback: first plausible dd/mm/yyyy or dd-mm-yyyy
        d2 = _extract_first(r"\b(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})\b", text, flags=re.I)
        if d2:
            invoice_date = _parse_date(d2)

    place_of_supply = _extract_first(
        r"Place\s*of\s*Supply\s*[:\-]?\s*(.+?)(?:\n|GSTIN|GST|POS|PIN|State|$)",
        text,
        flags=re.I | re.S,
    ) or ""
    place_of_supply = place_of_supply.split("\n")[0].strip() if place_of_supply else ""

    # Amounts
    # Prefer explicit "Grand Total" / "Total Bill Value" label.
    grand_total = clean_amount(
        _extract_first(
            r"(?:Grand\s*Total|Total(?:\s+Bill)?\s+Value|Invoice\s+Total|Net\s+Amount)[^\d]{0,60}(\d[\d,]*\.?\d{2})",
            text,
            flags=re.I,
        )
    )
    if grand_total <= 0:
        # Label may be missing; keep the largest plausible decimal rupee amount.
        decimals = [
            clean_amount(x)
            for x in re.findall(r"\b\d[\d,]*\.\d{2}\b", text.replace(",", ""))
        ]
        decimals = [d for d in decimals if 50 < d < 50000000]
        if decimals:
            grand_total = max(decimals)

    # Extract CGST/SGST/IGST totals and item taxable values.
    total_igst = 0.0
    total_cgst = 0.0
    total_sgst = 0.0
    # Sum all amounts after tax labels.
    for m in re.finditer(r"\bIGST\b[^\d]{0,20}(\d[\d,]*\.?\d{2})", text, flags=re.I):
        total_igst += clean_amount(m.group(1))
    for m in re.finditer(r"\bCGST\b[^\d]{0,20}(\d[\d,]*\.?\d{2})", text, flags=re.I):
        total_cgst += clean_amount(m.group(1))
    for m in re.finditer(r"\bSGST\b[^\d]{0,20}(\d[\d,]*\.?\d{2})", text, flags=re.I):
        total_sgst += clean_amount(m.group(1))

    total_tax = total_igst + total_cgst + total_sgst

    # Prefer explicit taxable label; else fallback: grand_total - total_tax
    taxable_amount = clean_amount(
        _extract_first(
            r"(?:Taxable\s*(?:Amount|Value|Total|Amt\.?))|Total\s+Taxable\s+Value[^\d]{0,40}(\d[\d,]*\.?\d{2})",
            text,
            flags=re.I,
        )
    )
    if taxable_amount <= 0 and grand_total > 0 and total_tax > 0:
        taxable_amount = max(0.0, grand_total - total_tax)

    # HSN: prefer 8-digit, else 4/6-digit
    hsn_code = ""
    hsn_list = _extract_all(r"\b(\d{8})\b", upper)
    if hsn_list:
        hsn_code = hsn_list[0]
    else:
        hsn_list = _extract_all(r"\b(\d{4,6})\b", upper)
        for h in hsn_list:
            if h not in {"2024", "2025", "2026"}:
                hsn_code = h
                break

    # Items parsing (best-effort)
    items: List[Dict[str, Any]] = []

    def _normalize_amount_spaces(s: str) -> str:
        # Convert patterns like "16083 .21" → "16083.21"
        return re.sub(r"(\d+)\s*\.\s*(\d{2})\b", r"\1.\2", s)

    def _extract_decimals(s: str) -> List[float]:
        s2 = _normalize_amount_spaces(s)
        return [clean_amount(x) for x in re.findall(r"\b\d[\d,]*\.\d{2}\b", s2)]

    # Item lines tend to have: S.No <desc> <HSN> <qty> <unit_price> <taxable> CGST@.. <cgst> SGST@.. <sgst>
    # Handle one-line items first.
    for ln in lines:
        lnu = ln.upper()
        if not re.match(r"^\d+\s+", ln):
            continue
        if ("CGST" not in lnu and "SGST" not in lnu and "IGST" not in lnu):
            continue
        # Extract HSN (4-8 digits)
        m_hsn = re.search(r"\b(\d{4,8})\b", ln)
        if not m_hsn:
            continue
        hsn = m_hsn.group(1)
        # Extract all rupee decimals
        amt_list = re.findall(r"\b(\d[\d,]*\.?\d{2})\b", ln)
        amt_list_clean = [clean_amount(a) for a in amt_list]
        # Many lines contain taxable + cgst + sgst; take last two as tax amounts if present.
        cgst_amt = 0.0
        sgst_amt = 0.0
        igst_amt = 0.0
        mc = re.search(r"\bCGST\b[^\d]{0,20}(\d[\d,]*\.?\d{2})", ln, flags=re.I)
        ms = re.search(r"\bSGST\b[^\d]{0,20}(\d[\d,]*\.?\d{2})", ln, flags=re.I)
        mi = re.search(r"\bIGST\b[^\d]{0,20}(\d[\d,]*\.?\d{2})", ln, flags=re.I)
        if mc:
            cgst_amt = clean_amount(mc.group(1))
        if ms:
            sgst_amt = clean_amount(ms.group(1))
        if mi:
            igst_amt = clean_amount(mi.group(1))

        # Extract qty + two early decimals as unit price and taxable (best effort)
        m = re.match(
            r"^(\d+)\s+(.*?)\s+(\d{4,8})\s+(\d+(?:\.\d+)?)\s+(\d[\d,]*\.?\d{2})\s+(\d[\d,]*\.?\d{2})",
            ln,
            flags=re.I,
        )
        if m:
            sno = int(m.group(1))
            desc = clean(m.group(2))
            qty = clean_amount(m.group(4))
            unit_price = clean_amount(m.group(5))
            taxable = clean_amount(m.group(6))
            total_amt = taxable + cgst_amt + sgst_amt + igst_amt
            items.append(
                {
                    "sno": sno,
                    "hsn_sac": hsn,
                    "description": desc,
                    "quantity": qty if qty else 1.0,
                    "unit_price": unit_price if unit_price > 0 else None,
                    "tax_rate": None,
                    "tax_amount": (cgst_amt + sgst_amt + igst_amt) if (cgst_amt + sgst_amt + igst_amt) > 0 else None,
                    "total_amount": total_amt if total_amt > 0 else None,
                }
            )
        elif amt_list_clean:
            # fallback: at least capture grand totals as single item if needed
            # (rare; only if regex above fails)
            continue

    # Fallback item parsing for cash bills where tax columns (CGST/SGST/IGST) are not present in the row.
    # Example OCR:
    #   1 LG LED ... 8532 16093.21 16083 .21
    if not items:
        for ln in lines:
            if not re.match(r"^\d+\s+", ln):
                continue
            if "LG" not in ln.upper():
                continue
            ln2 = _normalize_amount_spaces(ln)
            m = re.match(r"^(\d+)\s+(.*?)\s+(\d{4,8})\s+(.+)$", ln2)
            if not m:
                continue
            sno = int(m.group(1))
            desc = clean(m.group(2))
            hsn = m.group(3)
            decimals = _extract_decimals(ln2)
            if len(decimals) >= 2:
                unit_price = decimals[0]
                taxable_like = decimals[1]
                items.append(
                    {
                        "sno": sno,
                        "hsn_sac": hsn,
                        "description": desc,
                        "quantity": 1.0,
                        "unit_price": unit_price if unit_price > 0 else None,
                        "tax_rate": None,
                        "tax_amount": None,
                        "total_amount": taxable_like if taxable_like > 0 else None,
                    }
                )
            if len(items) >= 5:
                break

    # If it's a single-item cash bill (no CGST/SGST/IGST columns) and
    # item total differs from extracted grand_total, align it so downstream
    # summations/UI totals match.
    if grand_total and items and len(items) == 1:
        try:
            it0 = items[0]
            ta = it0.get("total_amount")
            if not isinstance(ta, (int, float)):
                it0["total_amount"] = float(grand_total)
            else:
                if abs(float(ta) - float(grand_total)) > 5:
                    it0["total_amount"] = float(grand_total)
        except Exception:
            pass

    # Detected:
    # - LG invoices are identified by LG product + invoice totals.
    detected = bool(
        grand_total > 0
        and (
            contains_lg_product
            or invoice_number
            or seller_gstin
            or buyer_gstin
            or has_invoice_totals
        )
    )

    return {
        "detected": detected,
        "brand": "LG",
        "document_type": "Tax Invoice" if "TAX INVOICE" in upper else "Invoice",
        "document_number": invoice_number or None,
        "date": invoice_date or None,
        "place_of_supply": place_of_supply or None,
        "seller_info": {
            "name": seller_name or None,
            "gstin": seller_gstin or None,
            "pan": _extract_first(
                r"(?:PAN|Company's PAN|PAN No)[^\w]*([A-Z]{5}\d{4}[A-Z])",
                text,
                flags=re.I,
            )
            or (seller_gstin[2:12] if len(seller_gstin) >= 12 else None),
        },
        "buyer_info": {
            "name": buyer_name or None,
            "gstin": buyer_gstin or None,
            "email": buyer_email or None,
        },
        "invoice_details": {
            "invoice_number": invoice_number or None,
            "invoice_date": invoice_date or None,
            "place_of_supply": place_of_supply or None,
        },
        "items": items,
        "billing_details": {
            "hsn_code": hsn_code or None,
            "taxable_amount": f"{taxable_amount:.2f}" if taxable_amount > 0 else None,
            "total_igst": f"{total_igst:.2f}" if total_igst > 0 else None,
            "total_cgst": f"{total_cgst:.2f}" if total_cgst > 0 else None,
            "total_sgst": f"{total_sgst:.2f}" if total_sgst > 0 else None,
            "grand_total": f"{grand_total:.2f}" if grand_total > 0 else None,
        },
    }

if __name__ == "__main__":
    mock_ocr = [
        "TAX INVOICE",
        "LG Electronics India Pvt. Ltd.",
        "GSTIN: 09AACCL0232Q1ZD PAN: AACCL0232",
        "Invoice No: LG-DEL/2026/054 Date: 12-03-2026",
        "Billed To:",
        "INFINITY ASSURANCE SOLUTIONS PRIVATE LIMITED",
        "GSTIN: 07AADC14700R1ZB Email: claims@infinity.com",
        "Place of Supply: Delhi 07",
        "S.No Description HSN Quantity Unit Price Taxable Value Rate Amount",
        "1 LG Smart TV 43 inch 8528 1 25,000.00 25,000.00 CGST@9% 2,250.00 SGST@9% 2,250.00",
        "Total Taxable Value 25,000.00",
        "Grand Total (Rounded off) 29,500.00"
    ]
    import json
    result = parse_lg_invoice(mock_ocr)
    print(json.dumps(result, indent=4))
