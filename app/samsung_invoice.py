"""
Samsung Authorized Service Centre — Tax Invoice Parser (FIXED)
=============================================================
Fixes applied:
  1. Model regex: handles multi-line / extra chars after SM-
  2. Spare #1 (GH81-27147A): suffix detection fixed for jammed suffix+desc lines
  3. Buyer address: stronger ad-text filtering
  4. Totals: services_taxable_value now correctly extracted even with one Total row
"""

import re
import json
from pathlib import Path
import sys


def clean(v) -> str:
    return str(v).strip() if v else ""


def to_lines(ocr_input) -> list:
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


# ─────────────────────────────────────────────
#  INVOICE HEADER
# ─────────────────────────────────────────────

def parse_header(lines: list) -> dict:
    text = "\n".join(lines)

    def rx(pattern):
        m = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        return clean(m.group(1)) if m else ""

    # FIX 1: Model — handle OCR split where "SM-" is on one line and
    # value like "A266BLGMINS" comes after a "PAN Model" line
    model_val = ""
    line_list = text.splitlines()
    for i, l in enumerate(line_list):
        stripped = l.strip()
        # Detect a line that is just "SM-" (dangling prefix)
        if re.match(r"^SM-$", stripped):
            # Search forward for "Model" keyword then grab following line
            for j in range(i + 1, min(i + 5, len(line_list))):
                if "Model" in line_list[j]:
                    if j + 1 < len(line_list):
                        part = line_list[j + 1].strip()
                        if re.match(r"^[A-Z0-9]+$", part):
                            model_val = "SM-" + part
                    break
            if model_val:
                break

    # Standard inline case: "Model SM-A266BLGMINS"
    if not model_val:
        m = re.search(r"Model\s+(SM-[A-Z0-9]+)", text, re.IGNORECASE)
        if m:
            model_val = clean(m.group(1))

    return {
        "invoice_no":            rx(r"Invoice No\s+([A-Z0-9]+)"),
        "invoice_date":          rx(r"Invoice Date\s+(\d{2}[./]\d{2}[./]\d{4})"),
        "nature_of_transaction": "Supply of Goods and Services" if re.search(
                                     r"Nature of Transaction", text, re.IGNORECASE) else "",
        "state_code_name":       rx(r"State Code\s*[&]?\s*Name\s+(\S+)"),
        "place_of_supply":       rx(r"Place of Supply\s+(\S+)"),
        "bp_no":                 rx(r"BP No\s+(\d+)"),
        "so_no":                 rx(r"SO No\s+(\d+)"),
        "model":                 model_val,
        "serial_no":             rx(r"Serial No\s+([A-Z0-9]+)"),
        "repair_complete_date":  rx(r"Repair complete DT\s*[:\-]?\s*(\d{2}[./]\d{2}[./]\d{4})"),
    }


# ─────────────────────────────────────────────
#  SUPPLIER
# ─────────────────────────────────────────────

_SUP_RIGHT = re.compile(r"\s+Invoice\s+(No|Date)\s+\S+.*$", re.IGNORECASE)
_SUP_SKIP  = re.compile(
    r"^(Invoice\s+(No|Date)"
    r"|\d{2}[./]\d{2}[./]\d{4}$"
    r"|[A-Z0-9]{5,12}$"
    r"|Supply of|^Services$)",
    re.IGNORECASE
)


def parse_supplier(lines: list) -> dict:
    start = -1
    for i, l in enumerate(lines):
        if "Name & Address of the Supplier" in l:
            start = i + 1
            break

    addr = []
    if start != -1:
        for l in lines[start:]:
            if re.match(r"^(GSTIN|PAN|Contact No)", l, re.IGNORECASE):
                break
            cleaned = _SUP_RIGHT.sub("", l).strip()
            if cleaned and not _SUP_SKIP.match(cleaned):
                addr.append(cleaned)
            if len(addr) == 3:
                break

    text      = "\n".join(lines)
    contact_m = re.search(r"(Tel[:\s][\d\-/\s]+?)(?=\s*(?:Fax|Nature|$))", text, re.IGNORECASE)
    gstin_all = re.findall(r"GSTIN\s+([A-Z0-9]{15})", text)
    pan_all   = re.findall(r"PAN\s+([A-Z]{5}\d{4}[A-Z])\b", text)

    return {
        "name":          addr[0] if len(addr) > 0 else "",
        "address_line1": addr[1] if len(addr) > 1 else "",
        "address_line2": addr[2] if len(addr) > 2 else "",
        "contact_no":    clean(contact_m.group(1)) if contact_m else "",
        "gstin":         gstin_all[0] if gstin_all else "",
        "pan":           pan_all[0]   if pan_all   else "",
    }


# ─────────────────────────────────────────────
#  BUYER  (FIX 3: stronger ad-text filtering)
# ─────────────────────────────────────────────

# FIX 3: Expanded skip patterns to catch Samsung ad content more reliably
_BUYER_SKIP = re.compile(
    r"Samsung Axis|10% Extra|Products & services|Scan to apply|\*T&C|^Rs \d+"
    r"|Repair complete|Cashback|monthly|annually|variant|limits|applicable"
    r"|Signature variant|Infinite variant",
    re.IGNORECASE
)
_BUYER_STOP = re.compile(r"^(Contact No[\s:]+\d|GSTIN\s+[A-Z0-9]{15})", re.IGNORECASE)
_BUYER_TRIM = re.compile(r"\s+(10% Extra|Products & services|Samsung Axis).*$", re.IGNORECASE)


def parse_buyer(lines: list) -> dict:
    start = -1
    for i, l in enumerate(lines):
        if "Name & Address of the Buyer" in l:
            start = i + 1
            break

    addr = []
    if start != -1:
        for l in lines[start:]:
            if _BUYER_STOP.match(l):
                break
            if _BUYER_SKIP.search(l):
                continue
            cleaned = _BUYER_TRIM.sub("", l).strip()
            if cleaned:
                addr.append(cleaned)

    text      = "\n".join(lines)
    gstin_all = re.findall(r"GSTIN\s+([A-Z0-9]{15})", text)
    pan_all   = re.findall(r"PAN\s+([A-Z]{5}\d{4}[A-Z])\b", text)
    m_contact = re.search(r"Contact No[\s:]+(\d{10})", text)

    return {
        "name":          addr[0] if len(addr) > 0 else "",
        "address_line1": addr[1] if len(addr) > 1 else "",
        "address_line2": addr[2] if len(addr) > 2 else "",
        "city_pin":      addr[3] if len(addr) > 3 else "",
        "gstin":         gstin_all[1] if len(gstin_all) > 1 else "",
        "pan":           pan_all[1]   if len(pan_all)   > 1 else "",
        "contact_no":    m_contact.group(1) if m_contact else "",
    }


# ─────────────────────────────────────────────
#  SERVICES
# ─────────────────────────────────────────────

def parse_services(lines: list) -> list:
    text = "\n".join(lines)
    sec_m = re.search(
        r"Details of Services(.+?)(?:Details of Spares|$)", text, re.DOTALL | re.IGNORECASE)
    if not sec_m:
        return []

    section = sec_m.group(1)
    flat = re.sub(r"\s+", " ", section).strip()

    row_re = re.compile(
        r"(\d+)\s+(LAB|OTH|FRT)\s+([A-Za-z][A-Za-z\s]+?)\s+(\d{6})\s+"
        r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})"
        r"\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})"
        r"\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})"
        r"\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})"
        r"\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})"
    )

    results = []
    for m in row_re.finditer(flat):
        results.append({
            "sl_no":         m.group(1),
            "service_code":  m.group(2),
            "description":   clean(m.group(3)),
            "sac_code":      m.group(4),
            "rate":          m.group(5),
            "value":         m.group(6),
            "discount":      m.group(7),
            "taxable_value": m.group(8),
            "sgst_rate":     m.group(9),
            "sgst_amount":   m.group(10),
            "cgst_rate":     m.group(11),
            "cgst_amount":   m.group(12),
            "igst_rate":     m.group(13),
            "igst_amount":   m.group(14),
            "cess_rate":     m.group(15),
            "cess_amount":   m.group(16),
        })

    if len(results) < 3:
        results = _parse_services_fallback(flat)

    return results


def _parse_services_fallback(flat: str) -> list:
    services = []
    anchor_re = re.compile(
        r"(\d+)\s+(LAB|OTH|FRT)\s+(.*?)\s+(\d{6})\s+"
        r"([\d,]+\.\d{2})"
        r"\s+([\d,]+\.\d{2})"
        r"\s+([\d,]+\.\d{2})"
        r"\s+([\d,]+\.\d{2})"
        r"(?:\s+([\d,]+\.\d{2}))?"
        r"(?:\s+([\d,]+\.\d{2}))?"
        r"(?:\s+([\d,]+\.\d{2}))?"
        r"(?:\s+([\d,]+\.\d{2}))?"
        r"(?:\s+([\d,]+\.\d{2}))?"
        r"(?:\s+([\d,]+\.\d{2}))?"
        r"(?:\s+([\d,]+\.\d{2}))?"
        r"(?:\s+([\d,]+\.\d{2}))?",
        re.IGNORECASE
    )

    def g(m, n):
        return m.group(n) or "0.00"

    for m in anchor_re.finditer(flat):
        services.append({
            "sl_no":         m.group(1),
            "service_code":  m.group(2).upper(),
            "description":   clean(m.group(3)),
            "sac_code":      m.group(4),
            "rate":          g(m, 5),
            "value":         g(m, 6),
            "discount":      g(m, 7),
            "taxable_value": g(m, 8),
            "sgst_rate":     g(m, 9),
            "sgst_amount":   g(m, 10),
            "cgst_rate":     g(m, 11),
            "cgst_amount":   g(m, 12),
            "igst_rate":     g(m, 13),
            "igst_amount":   g(m, 14),
            "cess_rate":     g(m, 15),
            "cess_amount":   g(m, 16),
        })

    return services


# ─────────────────────────────────────────────
#  SPARES  (FIX 2: suffix detection for jammed suffix+desc lines)
# ─────────────────────────────────────────────

_PRE_STOP = re.compile(
    r"^(Total Amount|Details of|SI\.?No|Part\s+code|HSN)",
    re.IGNORECASE
)


def parse_spares(lines: list) -> list:

    text = "\n".join(lines)

    sec_m = re.search(
        r"Details\s+of\s+Spares(.+?)(?:Total Amount|Freight|Insurance)",
        text,
        re.DOTALL | re.IGNORECASE
    )
    if not sec_m:
        return []

    section = sec_m.group(1)

    print("\n----- SPARES OCR TEXT -----\n")
    print(section)
    print("\n---------------------------\n")

    matches = list(re.finditer(r"GH\d{2}-", section))
    if not matches:
        return []

    chunks = []
    prev_chunk_end = 0

    for i, m in enumerate(matches):
        body_start = m.start()
        body_end   = matches[i + 1].start() if i + 1 < len(matches) else len(section)
        body       = section[body_start:body_end]

        gap_text   = section[prev_chunk_end:body_start]
        pre_lines  = [l.strip() for l in gap_text.splitlines() if l.strip()]

        _JUNK_LINE = re.compile(
            r"^(SI\.?No|Part\s*[Cc]ode|HSN|Qty|Rate|Discount|Details|Total"
            r"|SGST|UTGST|CGST|IGST|Cess|Taxable|Tax\s*Amount"
            r"|Amount|Value|Code|Description"
            r"|\d{1,2}\s+GH|GH\d{2}-|\d{8}"
            r"|[\d\s\.\,]+$)",
            re.IGNORECASE
        )
        pre_lines  = [l for l in pre_lines if not _JUNK_LINE.match(l)]

        pre_block = "\n".join(pre_lines)
        chunk     = (pre_block + "\n" + body).strip() if pre_block else body

        chunks.append(chunk)
        prev_chunk_end = body_end

    # ──────────────────────────────────────────────────────────────────────
    def analyse_chunk(chunk):
        clines    = chunk.splitlines()

        gh_idx = next(
            (idx for idx, l in enumerate(clines) if re.match(r"GH\d{2}-", l.strip())),
            0
        )
        _PRE_GH_JUNK = re.compile(
            r"^(SI\.?No|Part|HSN|Qty|Rate|Discount|Details|Total"
            r"|SGST|UTGST|CGST|IGST|Cess|Taxable|Tax\s*Amount"
            r"|Amount|Value|Code|Description"
            r"|\d{8}|[\d\s\.\,]+$)",
            re.IGNORECASE
        )
        pre_gh_lines = [
            l.strip() for l in clines[:gh_idx]
            if l.strip() and not _PRE_GH_JUNK.match(l.strip())
        ]

        blob_line = ""
        blob_idx  = -1

        for idx, line in enumerate(clines):
            if re.search(r"\d{8}", line.strip()) and blob_idx == -1:
                blob_line = line.strip()
                blob_idx  = idx

        # ── FIX 2: Suffix detection using Samsung part code convention ──
        # Samsung suffixes after GH##- are: 5 digits + 1 letter (+ optional /XX)
        # e.g. "27147A", "37049C", "37049C/AB"
        # The line may be JUST the suffix, or suffix jammed with description:
        #   "27147AA266B,WPA6035,SVC,-,-" → suffix="27147A", rest="A266B,..."
        #   "37049C" → suffix="37049C", rest=""

        suffix_val  = ""
        suffix_idx  = -1
        suffix_rest = ""

        for idx, line in enumerate(clines):
            if blob_idx != -1 and idx <= blob_idx:
                continue
            s = line.strip()
            if not s or not s[0].isdigit():
                continue

            # Try Samsung convention: 5 digits + 1 letter + optional /XX
            sfx_m = re.match(r"^(\d{5}[A-Z](?:/[A-Z]{1,2})?)(.*)$", s)
            if sfx_m:
                candidate = sfx_m.group(1)
                remainder = sfx_m.group(2).lstrip(",;-_ ")
                # Reject if remainder starts with digit (HSN/number)
                if remainder and remainder[0].isdigit():
                    continue
                suffix_val  = candidate
                suffix_rest = remainder
                suffix_idx  = idx
                break

            # Fallback: 4-6 digits + 1-2 letters
            dig_m = re.match(r"^(\d{4,6})", s)
            if not dig_m:
                continue
            digits    = dig_m.group(1)
            after_dig = s[dig_m.end():]
            letter_m  = re.match(r"^([A-Z]+)", after_dig)
            if not letter_m:
                continue
            letters   = letter_m.group(1)
            after_let = after_dig[len(letters):]

            slash = ""
            slash_m = re.match(r"^(/[A-Z]{1,2})", after_let)
            if slash_m:
                slash     = slash_m.group(1)
                after_let = after_let[len(slash):]

            suffix_letters = letters[:2] if len(letters) >= 2 else letters
            desc_prefix    = letters[len(suffix_letters):] + after_let
            candidate      = digits + suffix_letters + slash
            raw_rest       = desc_prefix.strip()

            if raw_rest and raw_rest[0].isdigit():
                continue

            suffix_val  = candidate
            suffix_rest = raw_rest
            suffix_idx  = idx
            break

        # ── Post-suffix lines ─────────────────────────────────────────────
        post_suffix = []
        if suffix_rest:
            post_suffix.append(suffix_rest)
        if suffix_idx != -1:
            for line in clines[suffix_idx + 1:]:
                t = line.strip()
                if t:
                    post_suffix.append(t)

        # ── Prefix-line inline desc ───────────────────────────────────────
        prefix_inline = ""
        if gh_idx < len(clines):
            after = re.sub(r"GH\d{2}-\s*", "", clines[gh_idx]).strip()
            prefix_inline = re.sub(r"[-_\s]+$", "", after).strip()

        # ── Before-HSN text on blob line ──────────────────────────────────
        before_hsn_raw = ""
        if blob_line:
            no_sl          = re.sub(r"^\d+\s+", "", blob_line)
            before_hsn_raw = re.sub(r"\d{8}.*$", "", no_sl).strip()

        return {
            "clines":         clines,
            "blob_line":      blob_line,
            "blob_idx":       blob_idx,
            "suffix_val":     suffix_val,
            "suffix_idx":     suffix_idx,
            "suffix_rest":    suffix_rest,
            "post_suffix":    post_suffix,
            "prefix_inline":  prefix_inline,
            "before_hsn_raw": before_hsn_raw,
            "pre_gh":         pre_gh_lines,
        }

    analysed = [analyse_chunk(c) for c in chunks]

    # ──────────────────────────────────────────────────────────────────────
    def extract_qty_and_amounts(after_hsn: str):
        s = after_hsn.lstrip()

        qty_m = re.match(r"(\d{1,4}\.\d{2})", s)
        qty   = qty_m.group(1) if qty_m else ""
        rest  = s[qty_m.end():] if qty_m else s

        amounts = []
        pos     = 0
        while pos < len(rest) and len(amounts) < 15:
            if not rest[pos].isdigit():
                pos += 1
                continue
            m_n = re.match(r"(\d{1,3}(?:,\d{3})*\.\d{2}|\d+\.\d{2})", rest[pos:])
            if m_n:
                amounts.append(m_n.group(1))
                pos += m_n.end()
            else:
                pos += 1

        return qty, amounts

    # ──────────────────────────────────────────────────────────────────────
    spares = []

    for i, (chunk, info) in enumerate(zip(chunks, analysed)):

        prefix = matches[i].group()
        suffix = info["suffix_val"]

        if not suffix:
            print(f"[WARN] No suffix found for chunk: {chunk[:120]!r}")
            continue

        part_code = prefix + suffix

        sl_m  = re.search(r"(?:^|\n)\s*(\d+)\s+\S", chunk)
        sl_no = sl_m.group(1) if sl_m else str(len(spares) + 1)

        # ── Numeric fields ─────────────────────────────────────────────────
        hsn_code = qty = rate = value = discount = taxable_value = ""
        blob_line = info["blob_line"]

        if blob_line:
            hsn_m = re.search(r"(\d{8})", blob_line)
            if hsn_m:
                hsn_code  = hsn_m.group(1)
                after_hsn = blob_line[hsn_m.end():]
                qty, amounts = extract_qty_and_amounts(after_hsn)
                if len(amounts) >= 4:
                    rate          = amounts[0]
                    value         = amounts[1]
                    discount      = amounts[2]
                    taxable_value = amounts[3]

        # ── Description ───────────────────────────────────────────────────
        desc_start = ""
        if i > 0 and not info.get("pre_gh"):
            prev_post = analysed[i - 1]["post_suffix"]
            if prev_post:
                desc_start = prev_post[-1]

        post_tail = info["post_suffix"][0] if info["post_suffix"] else ""

        desc_parts = [p for p in [
            " ".join(info.get("pre_gh", [])),
            desc_start,
            info["prefix_inline"],
            info["before_hsn_raw"],
            post_tail,
        ] if p]

        description = " ".join(desc_parts)
        description = re.sub(r"\s{2,}", " ", description).strip()
        description = re.sub(r"-\s+", "-", description)

        spares.append({
            "sl_no":         sl_no,
            "part_code":     part_code,
            "description":   description,
            "hsn_code":      hsn_code,
            "qty":           qty,
            "rate":          rate,
            "value":         value,
            "discount":      discount,
            "taxable_value": taxable_value,
            "raw_text":      chunk.strip(),
        })

    return spares


# ─────────────────────────────────────────────
#  TOTALS  (FIX 4: correct services_taxable_value)
# ─────────────────────────────────────────────

# FIX: last 2-3 values are often jammed without spaces in OCR (e.g. "856.265,613.26")
_TOTAL_ROW = re.compile(
    r"Total Amount \(Rs\.\)\s+"
    r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
    r"([\d,]+\.\d{2})\s*([\d,]+\.\d{2})\s*([\d,]+\.\d{2})"
)


def parse_totals(lines: list) -> dict:
    text = "\n".join(lines)

    def rx(pattern):
        m = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        return clean(m.group(1)) if m else ""

    all_totals = _TOTAL_ROW.findall(text)
    svc_row    = all_totals[0]  if len(all_totals) > 0 else None
    last_row   = all_totals[-1] if len(all_totals) > 0 else None
    has_two    = (len(all_totals) >= 2)

    # FIX 4: Extract services and spares totals independently using section context
    svc_section_m = re.search(
        r"Details of Services(.+?)(?:Details of Spares|$)", text, re.DOTALL | re.IGNORECASE)
    svc_total_m = None
    if svc_section_m:
        svc_total_m = _TOTAL_ROW.search(svc_section_m.group(1))

    spr_section_m = re.search(
        r"Details of Spares(.+?)(?:Freight|Insurance|$)", text, re.DOTALL | re.IGNORECASE)
    spr_total_m = None
    if spr_section_m:
        spr_total_m = _TOTAL_ROW.search(spr_section_m.group(1))

    # Use section-specific totals if available, else fall back to position-based
    services_taxable = svc_total_m.group(1) if svc_total_m else (svc_row[0] if has_two else "")
    spares_taxable   = spr_total_m.group(1) if spr_total_m else (last_row[0] if last_row else "")

    # Use the spares row for combined tax figures (last total row = grand total of spares section)
    tax_row = spr_total_m if spr_total_m else (last_row if last_row else None)

    return {
        "services_taxable_value": services_taxable,
        "spares_taxable_value":   spares_taxable,
        "total_sgst":             svc_total_m.group(2) if svc_total_m else "",
        "total_cgst":             tax_row.group(3) if tax_row and hasattr(tax_row, 'group') else (last_row[2] if last_row else ""),
        "total_igst":             tax_row.group(4) if tax_row and hasattr(tax_row, 'group') else (last_row[3] if last_row else ""),
        "total_cess":             tax_row.group(5) if tax_row and hasattr(tax_row, 'group') else (last_row[4] if last_row else ""),
        "freight":                rx(r"Freight \(Rs\.\) \(E\)\s*(\d[\d,]*)"),
        "insurance":              rx(r"Insurance \(Rs\.\) \(F\)\s*(\d[\d,]*)"),
        "packing_material":       rx(r"Packing and Material Expenses \(Rs\.\) \(G\)\s*(\d[\d,]*)"),
        "total_amount_received":  rx(r"Total Amount to be received[^\n]*?(\d[\d,]+)\s*(?:\n|$)"),
        "total_in_words":         rx(r"(Rupees [A-Za-z ,]+only[^\n]*)"),
    }


# ─────────────────────────────────────────────
#  PRIMARY ENTRY POINT
# ─────────────────────────────────────────────

def parse_samsung_invoice(ocr_lines) -> dict:
    lines = to_lines(ocr_lines)
    if not lines:
        return _empty("No usable lines")
    return {
        "invoice_header": parse_header(lines),
        "supplier":       parse_supplier(lines),
        "buyer":          parse_buyer(lines),
        "services":       parse_services(lines),
        "spares":         parse_spares(lines),
        "totals":         parse_totals(lines),
        "raw_text":       "\n".join(lines),
    }


def _empty(reason: str) -> dict:
    return {"invoice_header": {}, "supplier": {}, "buyer": {},
            "services": [], "spares": [], "totals": {}, "error": reason}


# ─────────────────────────────────────────────
#  SECONDARY ENTRY POINT
# ─────────────────────────────────────────────

def extract_samsung_invoice(pdf_path: str) -> dict:
    p = Path(pdf_path)
    if not p.exists():
        raise FileNotFoundError(f"PDF not found: {p}")

    try:
        import fitz
        lines = []
        doc = fitz.open(str(p))
        for page in doc:
            for line in page.get_text("text", flags=1).splitlines():
                s = line.strip()
                if s:
                    lines.append(s)
        doc.close()
    except ImportError:
        import pdfplumber
        lines = []
        with pdfplumber.open(str(p)) as pdf:
            for page in pdf.pages:
                for line in (page.extract_text() or "").splitlines():
                    s = line.strip()
                    if s:
                        lines.append(s)

    result = parse_samsung_invoice(lines)
    result["raw_text"] = "\n".join(lines)
    return result


# ─────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────

if __name__ == "__main__":
    PDF_FILE = sys.argv[1] if len(sys.argv) > 1 else "samsung_invoice.pdf"
    print(f"\n📂 Loading: {PDF_FILE}\n")
    data = extract_samsung_invoice(PDF_FILE)
    SEP = "=" * 65
    print(SEP)
    for section, content in data.items():
        if section == "raw_text":
            continue
        print(f"\n▶ {section.upper()}")
        if isinstance(content, dict):
            for k, v in content.items():
                print(f"   {k:<30}: {v}")
        elif isinstance(content, list):
            for row in content:
                print("  ", row)
            if not content:
                print("   (empty)")
    print(f"\n{SEP}\n")
    out = "samsung_invoice_output.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in data.items() if k != "raw_text"}, f, indent=2, ensure_ascii=False)
    print(f"✅  JSON saved → {out}")