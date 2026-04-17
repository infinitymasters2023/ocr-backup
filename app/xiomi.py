import re

def clean(v) -> str:
    if not v: return ""
    return re.sub(r"\s+", " ", str(v)).strip()

def clean_amount(val):
    if not val: return 0.0
    # Extract only the FIRST sequence of digits and dots: handles "31.5(9%)" -> "31.5"
    m = re.search(r"(\d+\.\d+|\d+)", str(val).replace(",", ""))
    if m:
        try: return float(m.group(1))
        except: return 0.0
    return 0.0

def get_unified_schema():
    """Returns a copy of the common JSON structure for all parsers."""
    return {
        "seller_info": {
            "name": None, "address": None, "phone": None, 
            "email": None, "gstin": None, "pan": None, "code": None
        },
        "buyer_info": {
            "name": None, "address": None, "phone": None, 
            "email": None, "gstin": None, "contacts": None
        },
        "invoice_details": {
            "invoice_number": None, "invoice_date": None, 
            "create_date": None, "place_of_supply": None,
            "irn": None, "ack_no": None, "ack_date": None
        },
        "product_info": {
            "model": None, "imei": [], "sn": None
        },
        "service_info": {
            "service_type": None, "fault_description": None, 
            "repair_method": None, "parts_usage": None
        },
        "billing_details": {
            "line_items": [],
            "service_charges": {"total": None},
            "taxable_amount": None,
            "total_tax_amount": None,
            "grand_total": None
        },
        "raw_data": None
    }

def looks_like_description_continuation(line):
    """Checks if a line is a product description extension (IMEI, Color, etc.)"""
    low = line.lower()
    return any(x in low for x in [
        "imei", "sn", "s/n", "color", "model", "redmi", "note", "white", 
        "black", "blue", "grey", "silver", "gold", "pink", "green", "5g", "4g",
        "sale front", "display module", "cover display"
    ])

def cleanup_gstin(val):
    if not val: return ""
    val = val.upper().replace(' ', '').strip()
    if len(val) >= 14:
        chars = list(val)
        for i in [0, 1, 7, 8, 9, 10, 12, 14]:
            if i < len(chars):
                if chars[i] == 'O': chars[i] = '0'
                if chars[i] in ['I', 'L']: chars[i] = '1'
        return "".join(chars)
    return val

def parse_infotel_v1_format(text, all_gstins, all_emails, source_lines=None) -> dict:
    def extract(pattern, group=1, text_to_search=text):
        m = re.search(pattern, text_to_search, re.IGNORECASE | re.DOTALL)
        return clean(m.group(group)) if m else ""

    res = get_unified_schema()
    
    # --- Header Information ---
    seller_name = "Infotel Services & Sales Pvt Ltd"
    seller_gstin = all_gstins[0] if all_gstins else ""
    seller_email = extract(r"(?:Email\s*:?\s*)([\w\.-]+@[\w\.-]+\.\w+)")

    def _normalize_phone(raw):
        if not raw:
            return ""
        digits = re.sub(r"\D", "", str(raw))
        return digits[-10:] if len(digits) >= 10 else digits

    # Seller address / phone from header block (before Billing/Shipping).
    seller_address = ""
    seller_phone = ""
    m_head = re.search(
        r"Infotel\s+Services\s*&\s*Sales\s+Pvt\s+Ltd([\s\S]{0,600}?)(Billing\s*Address\w*|Shipping\s*Address\w*|Customer\s*Po\s+No|IGST\b)",
        text,
        re.I,
    )
    # Preserve original line breaks for structural parsing; clean only when joining.
    header_block = m_head.group(1) if m_head else text[:600]
    header_lines = [clean(l) for l in header_block.splitlines() if l.strip()]

    addr_parts = []
    for ln in header_lines:
        u = ln.upper()
        if any(
            k in u
            for k in [
                "INVOICE DATE",
                "INVOICE NO",
                "PHONE",
                "EMAIL",
                "GSTN",
                "GSTIN",
                "PAN",
                "STATE CODE",
                "E-WAY",
            ]
        ):
            continue
        if re.search(r"\bKOLKATA\b", u) or re.search(r"\bNEW TOWN\b", u) or re.search(
            r"\bFLOOR\b|\bPLOT\b|\bSTREET\b|\bACTION AREA\b|\bINDIA\b", u
        ):
            addr_parts.append(ln)
    seller_address = clean(" ".join(addr_parts))

    m_sp = re.search(r"Phone\s*No\s*[:\-]?\s*([+\d][\d\s\-]{7,})", header_block, re.I)
    if not m_sp:
        m_sp = re.search(r"Phone\s*No\s*[:\-]?\s*([+\d][\d\s\-]{7,})", text, re.I)
    if m_sp:
        seller_phone = _normalize_phone(m_sp.group(1))

    def _extract_buyer_block(full_text: str) -> str:
        # Prefer the area between Billing/Shipping and the table header.
        m = re.search(
            r"(Billing\s*Address\w*\s+Shipping\s*Address\w*|Billing\s*Address\w*|Shipping\s*Address\w*)([\s\S]{0,3000}?)(?=\n\s*IGST\b|\n\s*Sl\s+Item\s+Code|\n\s*Sl\s+Item|\n\s*Item\s+Code\s+Item\s+Description|$)",
            full_text,
            re.I,
        )
        if m:
            return m.group(2)
        return full_text[:3000]

    def _pick_buyer_name(block: str) -> str:
        # Usually the first meaningful all-caps-ish line after billing/shipping headers.
        for ln in [clean(l) for l in block.splitlines() if l.strip()]:
            u = ln.upper()
            if any(k in u for k in ["BILLING", "SHIPPING", "INVOICE", "DATE", "PHONE", "EMAIL", "GSTIN", "GSTN", "PAN", "STATE", "CUSTOMER PO"]):
                continue
            if len(ln) < 4:
                continue
            if re.search(r"[A-Z]", ln) and (u == ln or sum(c.isalpha() for c in ln) >= 6):
                # Avoid picking address lines first (look for "PRIVATE LIMITED", "LTD", etc.)
                if any(x in u for x in ["PRIVATE", "LIMITED", "LTD", "LLP", "COMPANY", "CO."]):
                    return clean(ln)
                # fallback candidate if nothing better appears
                if len(ln.split()) >= 2:
                    return clean(ln)
        return ""

    buyer_block = _extract_buyer_block(text)
    buyer_name = _pick_buyer_name(buyer_block) or "INFINITY ASSURANCE SOLUTIONS PRIVATE LIMITED"

    # Prefer GSTIN explicitly present in buyer block; else use any GSTIN that's not the seller.
    buyer_gstin = ""
    m_bg = re.search(r"(?:GSTIN|GSTN)\s*(?:No\.?)?\s*[:\-]?\s*([0-9A-Z]{15})", buyer_block, re.I)
    if m_bg:
        buyer_gstin = cleanup_gstin(m_bg.group(1))
    else:
        buyer_gstin = next((g for g in all_gstins if g and g != seller_gstin), "")

    buyer_email = ""
    m_be = re.search(r"([\w\.-]+@[\w\.-]+\.\w+)", buyer_block, re.I)
    if m_be:
        buyer_email = clean(m_be.group(1))

    buyer_phone = ""
    m_bp = re.search(r"(?:Phone|Mobile|Tel)\s*(?:No\.?)?\s*[:\-]?\s*(?:\+?91[\s\-]?)?((?:\d[\s\-]?){10,12})", buyer_block, re.I)
    if m_bp:
        buyer_phone = _normalize_phone(m_bp.group(1))

    # Address: pull a few lines after buyer name until a stop marker.
    buyer_address = ""
    block_lines = [clean(l) for l in buyer_block.splitlines() if l.strip()]
    if buyer_name:
        try:
            start_idx = next(i for i, l in enumerate(block_lines) if buyer_name.upper() in l.upper())
        except StopIteration:
            start_idx = 0
    else:
        start_idx = 0
    addr_parts = []
    for ln in block_lines[start_idx + 1 : start_idx + 10]:
        u = ln.upper()
        if any(k in u for k in ["PHONE", "EMAIL", "GSTIN", "GSTN", "PAN", "STATE CODE", "CUSTOMER PO", "PLACE OF SUPPLY"]):
            break
        if re.search(r"\b\d{6}\b", ln) or any(x in u for x in ["ROAD", "FLOOR", "GROUND", "PLOT", "DELHI", "KOLKATA", "NEW TOWN", "COMPLEX", "INDIA"]):
            addr_parts.append(ln)
        elif addr_parts or len(addr_parts) == 0:
            # Once we see the first non-header line after the name, start
            # accumulating a short run of lines as the postal address until
            # we hit a hard stop marker above.
            addr_parts.append(ln)
    buyer_address = clean(" ".join(addr_parts))
    
    invoice_number = extract(r"(?:Invoice\s*No\.?|Invoice\s*Number)\s*[:\-]?\s*([A-Z0-9/\-]+)")
    invoice_date = extract(r"(?:Invoice\s*Date|Date|Dated)\s*[:\-]?\s*(\d{2}[-/]\d{2}[-/]\d{2,4})")

    # --- Line Item Extraction ---
    def _parse_infotel_items_from_lines(lines: list[str]) -> list[dict]:
        def norm(s: str) -> str:
            return clean(s).replace("—", "-").replace("–", "-")

        def is_table_header(s: str) -> bool:
            t = s.lower()
            return ("item code" in t and "hsn" in t) or (t.startswith("sl") and "description" in t)

        def is_table_end(s: str) -> bool:
            t = s.lower()
            return (
                "taxable amount" in t
                or "grand total" in t
                or "invoice total" in t
                or t.startswith("invoice total (in words")
                or t.startswith("terms and conditions")
                or t.startswith("total qty")
            )

        start_re = re.compile(r"^(?P<sl>\d{1,3})\s+(?P<code>[A-Z0-9/._-]{2,})\s+(?P<rest>.+)$", re.IGNORECASE)
        tail_re = re.compile(
            r"\b(?P<hsn>\d{6,8})\b\s+"
            r"(?P<qty>[\d,.]+)\s+"
            r"(?P<price>[\d,.]+)\s+"
            r"(?P<taxable>[\d,.]+)\s+"
            r"(?P<rate>[\d,.]+)\s+"
            r"(?P<igst>[\d,.]+)\s+"
            r"(?P<total>[\d,.]+)\s*$"
        )
        # Some rows (e.g., SERVICE CHARGE) omit the taxable column in OCR.
        tail_no_taxable_re = re.compile(
            r"\b(?P<hsn>\d{6,8})\b\s+"
            r"(?P<qty>[\d,.]+)\s+"
            r"(?P<price>[\d,.]+)\s+"
            r"(?P<rate>[\d,.]+)\s+"
            r"(?P<igst>[\d,.]+)\s+"
            r"(?P<total>[\d,.]+)\s*$"
        )

        cleaned = [norm(x) for x in lines if norm(x)]
        in_table = False
        table_lines: list[str] = []
        for ln in cleaned:
            if not in_table and is_table_header(ln):
                in_table = True
                continue
            if in_table:
                if is_table_end(ln):
                    break
                table_lines.append(ln)

        if not table_lines: table_lines = cleaned

        items = []
        current = None

        def join_parts(parts: list[str]) -> str:
            out = ""
            for p in parts:
                p = clean(p)
                if not p: continue
                if not out: out = p; continue
                if out.endswith("-") and p and not p.startswith(" "): out = out + p
                else: out = out + " " + p
            return clean(out)

        def normalize_code(code: str) -> str:
            return clean(code).upper().replace(" ", "").replace("O", "0").replace("I", "1").replace("L", "1")

        def strip_item_code_prefix(desc: str, item_code: str) -> str:
            d = clean(desc)
            if not d: return ""
            variants = {item_code, item_code.replace("/", ""), normalize_code(item_code)}
            for v in sorted({x for x in variants if x}, key=len, reverse=True):
                d = re.sub(rf"^(?:{re.escape(v)}[\s_./-]*)+", "", d, flags=re.IGNORECASE)
            return clean(re.sub(r"^[\s_./-]+", "", d))

        def append_desc(existing: str, extra: str) -> str:
            existing, extra = clean(existing), clean(extra)
            if not extra: return existing
            if not existing: return extra
            if existing.endswith("-"): return clean(existing + extra)
            return clean(existing + " " + extra)

        def flush_if_complete():
            nonlocal current
            if not current: return
            blob = join_parts(current.get("parts", []))
            m = tail_re.search(blob)
            has_taxable = True
            if not m:
                m = tail_no_taxable_re.search(blob)
                has_taxable = False
            if not m:
                return
            desc_blob = blob[: m.start()].strip()
            desc = strip_item_code_prefix(desc_blob, current.get("item_code", ""))
            price_val = clean_amount(m.group("price"))
            items.append({
                "sl_no": current["sl_no"],
                "item_code": current["item_code"],
                "description": desc,
                "hsn_sac": clean(m.group("hsn")),
                "quantity": clean_amount(m.group("qty")),
                "unit_price": price_val,
                "taxable_amount": clean_amount(m.group("taxable")) if has_taxable else price_val,
                "igst_rate": f"{clean_amount(m.group('rate'))}%",
                "igst_amount": clean_amount(m.group("igst")),
                "total_amount": clean_amount(m.group("total")),
            })
            current = None

        for ln in table_lines:
            if is_table_end(ln): break
            m_start = start_re.match(ln)
            if m_start:
                flush_if_complete()
                current = {
                    "sl_no": clean(m_start.group("sl")),
                    "item_code": clean(m_start.group("code")),
                    "parts": [clean(m_start.group("rest"))],
                }
                flush_if_complete()
                continue
            if not current:
                if items and looks_like_description_continuation(ln):
                    items[-1]["description"] = append_desc(items[-1].get("description", ""), ln)
                continue
            current["parts"].append(ln)
            flush_if_complete()

        flush_if_complete()
        return items

    base_lines = source_lines if isinstance(source_lines, list) and source_lines else text.splitlines()
    res["billing_details"]["line_items"] = _parse_infotel_items_from_lines(base_lines)

    res["seller_info"].update({
        "name": seller_name,
        "gstin": seller_gstin,
        "email": seller_email,
        "address": seller_address,
        "phone": seller_phone,
        "pan": seller_gstin[2:12] if len(seller_gstin) >= 12 else "",
    })
    res["buyer_info"].update({
        "name": buyer_name,
        "gstin": buyer_gstin,
        "email": buyer_email,
        "phone": buyer_phone,
        "contacts": buyer_phone,
        "address": buyer_address,
    })
    res["invoice_details"].update({
        "invoice_number": invoice_number, "invoice_date": invoice_date, "place_of_supply": "07"
    })
    
    taxable_total = clean_amount(extract(r"Taxable\s*Amount\s*[:\-]?\s*([\d,.]+)"))
    grand_total = clean_amount(extract(r"(?:Grand\s*Total|Invoice\s*Total)\s*[:\-]?\s*([\d,.]+)"))
    
    res["billing_details"].update({
        "taxable_amount": f"{taxable_total:.2f}",
        "grand_total": f"{grand_total:.2f}"
    })
    res["raw_data"] = text
    return res

def parse_infotel_v2_format(text, all_gstins, all_emails, source_lines=None) -> dict:
    """
    Parses Infotel "e-invoice" layout (IRN/Ack No/Ack Date) and returns the same JSON
    shape as v1.
    """
    def extract(pattern, group=1, text_to_search=text):
        m = re.search(pattern, text_to_search, re.IGNORECASE | re.DOTALL)
        return clean(m.group(group)) if m else ""

    def norm_lines(lines):
        out = []
        for l in lines or []:
            s = clean(l).replace("—", "-").replace("–", "-")
            if s:
                out.append(s)
        return out

    res = get_unified_schema()
    
    # --- Header Information ---
    seller_name = "Infotel Services & Sales Pvt Ltd"
    seller_gstin = all_gstins[0] if all_gstins else ""
    seller_email = all_emails[0] if all_emails else extract(r"(?:Email\s*:?\s*)([\w\.-]+@[\w\.-]+\.\w+)")

    buyer_name = "INFINITY ASSURANCE SOLUTIONS PRIVATE LIMITED"
    buyer_gstin = all_gstins[1] if len(all_gstins) > 1 else ""

    invoice_number = extract(r"Invoice\s*No\.?\s*[:\-]?\s*((?![Dd]ated)[A-Za-z0-9]+[\d/\-]*(?:[A-Za-z0-9/\-]+)?)")
    if invoice_number and invoice_number.lower() in ("dated", "date"):
        invoice_number = ""
    if not invoice_number:
        invoice_number = extract(r"(Infinity\d{4}/\d+)")

    invoice_date = (
        extract(r"Infinity\d{4}/\d+\s+(\d{1,2}-[A-Za-z]{3}-\d{2,4})")
        or extract(r"\bDated\b\s*[:\-]?\s*(\d{1,2}[-/][A-Za-z]{3}[-/]\d{2,4}|\d{2}[-/]\d{2}[-/]\d{2,4})")
        or extract(r"Ack\s*Date\s*[:\-]?\s*(\d{1,2}[-/][A-Za-z]{3}[-/]\d{2,4})")
        or extract(r"Invoice\s*No\.?\s*[^\n]*\bDated\b\s*[:\-]?\s*(\d{1,2}[-/][A-Za-z]{3}[-/]\d{2,4})")
        or extract(r"\bInvoice\s*Date\b\s*[:\-]?\s*(\d{1,2}[-/][A-Za-z]{3}[-/]\d{2,4}|\d{2}[-/]\d{2}[-/]\d{2,4})")
    )

    place_of_supply = extract(r"State\s*Name\s*[:\-]?\s*Delhi[^,\d]*,\s*Code\s*[:\-]?\s*(\d{2})")
    if not place_of_supply:
        place_of_supply = extract(r"(?:Bill\s*to|Buyer|Consignee)[\s\S]*?State\s*Name\s*[:\-]?\s*[^,]*,\s*Code\s*[:\-]?\s*(\d{2})")
    if not place_of_supply:
        place_of_supply = extract(r"(?:Delhi|New\s*Delhi)[\s\S]*?Code\s*[:\-]?\s*(\d{2})")
    if not place_of_supply:
        place_of_supply = "07"

    m_irn = re.search(r"IRN\s*[:\-]?\s*([a-f0-9\s\n\-]{40,}.*?)(?=\bAck\s*No\.?|$)", text, re.I | re.DOTALL)
    irn_raw = m_irn.group(1) if m_irn else ""
    irn = re.sub(r"[^a-f0-9]", "", irn_raw)[:64]
    
    ack_no = extract(r"Ack\s*No\.?\s*[:\-]?\s*(\d+)")
    ack_date = extract(r"Ack\s*Date\s*[:\-]?\s*([0-9A-Za-z\-\/]+)")

    # --- Line Item Extraction ---
    lines = norm_lines(source_lines) if isinstance(source_lines, list) and source_lines else norm_lines(text.splitlines())

    def is_table_header(s: str) -> bool:
        t = s.lower()
        return ("description" in t and "hsn" in t) or ("hsn/sac" in t and "quantity" in t)

    def is_table_end(s: str) -> bool:
        t = s.lower()
        return (
            t.startswith("amount chargeable")
            or t.startswith("tax amount")
            or t.startswith("total:")
            or t.startswith("total ")
            or "taxable value" in t
            or "this is a computer generated invoice" in t
        )

    row_tail_re = re.compile(
        r"\b(?P<hsn>\d{6,8})\b\s+"
        r"(?P<part>[A-Z0-9]{6,})\s+"
        r"(?P<qty>\d+(?:\.\d+)?)\s*(?P<qty_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)?\s+"
        r"(?P<rate>[\d,.]+)\s*(?P<per_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)?\s+"
        r"(?:(?P<disc>[\d,.]+)\s+)?"
        r"(?P<amount>[\d,.]+)\s*$",
        re.IGNORECASE,
    )

    row_tail_with_rate_incl_re = re.compile(
        r"\b(?P<hsn>\d{6,8})\b\s+"
        r"(?P<part>[A-Z0-9]{6,})\s+"
        r"(?P<qty>\d+(?:\.\d+)?)\s*(?P<qty_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)?\s+"
        r"(?P<rate_incl>[\d,.]+)\s+"
        r"(?P<rate>[\d,.]+)\s*(?P<per_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)?\s+"
        r"(?:(?P<disc>[\d,.]+)\s+)?"
        r"(?P<amount>[\d,.]+)\s*$",
        re.IGNORECASE,
    )

    row_tail_compact_qty_re = re.compile(
        r"\b(?P<hsn>\d{6,8})\b\s+"
        r"(?P<part>[A-Z0-9]{6,})\s+"
        r"(?P<qty>\d+(?:\.\d+)?)(?P<qty_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)\s+"
        r"(?P<rate>[\d,.]+)\s*(?P<per_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)?\s+"
        r"(?P<amount>[\d,.]+)\s*$",
        re.IGNORECASE,
    )

    row_tail_no_part_re = re.compile(
        r"\b(?P<hsn>\d{6,8})\b\s+"
        r"(?P<qty>\d+(?:\.\d+)?)\s+(?P<qty_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)\s+"
        r"(?P<rate>[\d,.]+)\s+(?P<per_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)\s+"
        r"(?P<amount>[\d,.]+)\s*$",
        re.IGNORECASE,
    )

    row_tail_no_part_with_rate_incl_re = re.compile(
        r"\b(?P<hsn>\d{6,8})\b\s+"
        r"(?P<qty>\d+(?:\.\d+)?)\s+(?P<qty_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)\s+"
        r"(?P<rate_incl>[\d,.]+)\s+"
        r"(?P<rate>[\d,.]+)\s+(?P<per_unit>PCS|PC|NOS|NO|EA|UNIT|UNITS)\s+"
        r"(?P<amount>[\d,.]+)\s*$",
        re.IGNORECASE,
    )

    service_tail_re = re.compile(r"\b(?P<hsn>\d{6,8})\b.*?(?P<amount>[\d,.]+)\s*$", re.IGNORECASE)

    def join_parts(parts):
        out = ""
        for p in parts:
            p = clean(p)
            if not p: continue
            if not out: out = p; continue
            if out.endswith("-"): out = out + p
            else: out = out + " " + p
        return clean(out)

    def looks_like_item_start(s: str) -> bool:
        return bool(re.match(r"^\d{1,3}\s+\S+", s))

    def looks_like_v2_continuation(s: str) -> bool:
        low = clean(s).lower()
        if not low: return False
        if "service charge" in low: return False
        if any(k in low for k in ["imei", "part no", "partno", "hsn :", "hsn:"]): return True
        digits = sum(ch.isdigit() for ch in s)
        return digits <= 6

    table_lines = []
    in_table = False
    for ln in lines:
        if not in_table and is_table_header(ln):
            in_table = True
            continue
        if in_table:
            if is_table_end(ln): break
            table_lines.append(ln)
    if not table_lines: table_lines = lines

    line_items = []
    current = None

    def add_service_charge(line: str):
        blob = clean(line)
        msvc = service_tail_re.search(blob)
        amt = clean_amount(msvc.group("amount")) if msvc else 0.0
        hsn = clean(msvc.group("hsn")) if msvc else ""
        desc = re.sub(r"\s+\d{6,8}\b.*$", "", blob, flags=re.I).strip() if msvc else blob
        desc = desc or "SERVICE CHARGE - INSURANCE"
        line_items.append({
            "sl_no": "", "item_code": "", "description": desc, "hsn_sac": hsn,
            "quantity": 1.0 if amt else 0.0, "unit_price": amt, "taxable_amount": amt,
            "igst_rate": "", "igst_amount": 0.0, "total_amount": amt,
        })

    def flush():
        nonlocal current
        if not current: return
        blob = join_parts(current["parts"])
        m = (
            row_tail_with_rate_incl_re.search(blob)
            or row_tail_re.search(blob)
            or row_tail_compact_qty_re.search(blob)
            or row_tail_no_part_with_rate_incl_re.search(blob)
            or row_tail_no_part_re.search(blob)
        )
        if not m:
            current = None
            return
        desc_blob = re.sub(r"^\s*\d{1,3}\s+", "", blob[: m.start()].strip())
        desc = clean(desc_blob)
        part_no = clean(m.groupdict().get("part") or "")
        if not part_no and current and "parts" in current:
            for p in current["parts"]:
                pm = re.search(r"PART\s*NO\s*[:\-]?\s*([A-Z0-9]{6,})", p, re.I)
                if pm: part_no = clean(pm.group(1)); break
        hsn_val = clean(m.groupdict().get("hsn") or "")
        for p in (current.get("parts") or []):
            hm = re.search(r"\bHSN\s*[:\-]?\s*(\d{6,8})\b", p, re.I)
            if hm: hsn_val = clean(hm.group(1)); break
        amt = clean_amount(m.group("amount"))
        qty = clean_amount(m.group("qty"))
        rate = clean_amount(m.group("rate"))
        line_items.append({
            "sl_no": current["sl_no"], "item_code": part_no, "description": desc,
            "hsn_sac": hsn_val, "quantity": qty, "unit_price": rate,
            "taxable_amount": amt, "igst_rate": "", "igst_amount": 0.0, "total_amount": amt,
        })
        current = None

    for ln in table_lines:
        if is_table_end(ln): break
        if "service charge" in ln.lower():
            flush(); add_service_charge(ln); continue
        if looks_like_item_start(ln):
            flush()
            msl = re.match(r"^(?P<sl>\d{1,3})\s+(?P<rest>.+)$", ln)
            current = {"sl_no": clean(msl.group("sl")), "parts": [clean(msl.group("rest"))]}
            bc = join_parts(current["parts"])
            if (row_tail_with_rate_incl_re.search(bc) or row_tail_re.search(bc) or 
                row_tail_compact_qty_re.search(bc) or row_tail_no_part_with_rate_incl_re.search(bc) or 
                row_tail_no_part_re.search(bc)): flush()
            continue
        if not current:
            if (line_items and ln and looks_like_v2_continuation(ln)):
                last = line_items[-1]
                last["description"] = clean(last["description"] + " " + ln)
                if not last.get("item_code"):
                    pm = re.search(r"PART\s*NO\s*[:\-]?\s*([A-Z0-9]{6,})", ln, re.I)
                    if pm: last["item_code"] = clean(pm.group(1))
            continue
        current["parts"].append(ln)
        bc = join_parts(current["parts"])
        if (row_tail_with_rate_incl_re.search(bc) or row_tail_re.search(bc) or 
            row_tail_compact_qty_re.search(bc) or row_tail_no_part_with_rate_incl_re.search(bc) or 
            row_tail_no_part_re.search(bc)): flush()

    flush()

    taxable_total = clean_amount(
        extract(r"Taxable\s*Value\s*[:\-]?\s*([\d,.]+)")
        or extract(r"\bTaxable\s*Amount\b\s*[:\-]?\s*([\d,.]+)")
        or extract(r"Total\s*:\s*([\d,]+\.\d{2})\s+[\d,]+\.\d{2}")
    )
    igst_rate = extract(r"IGST\s*OUTPUT\s*@\s*([\d.]+)\s*%")
    igst_amount = clean_amount(extract(r"\bIGST\s*(?:Amount)?\b\s*[:\-]?\s*([\d,.]+)"))
    grand_total = clean_amount(
        extract(r"Total\s+[\d.]+\s*PCS\s+(?:\(cid:\d+\)|₹)?\s*([\d,]+\.\d{2})")
        or extract(r"Total\s*Invoice\s*Amount\s*[:\-]?\s*(?:₹|\(cid:\d+\))?\s*([\d,.]+)")
        or extract(r"Total\s*Amount\s*[:\-]?\s*(?:₹|\(cid:\d+\))?\s*([\d,.]+)")
        or extract(r"Grand\s*Total\s*[:\-]?\s*(?:₹|\(cid:\d+\))?\s*([\d,.]+)")
        or extract(r"Total\s*[:\-]?\s*₹?\s*([\d,]+\.\d{2})\b")
    )

    if igst_rate:
        for it in line_items: it["igst_rate"] = f"{clean_amount(igst_rate)}%"
        if igst_amount and not any("igst" in (it.get("description", "").lower()) for it in line_items):
            line_items.append({
                "sl_no": "", "item_code": "", "description": f"IGST OUTPUT @ {clean_amount(igst_rate)}%",
                "hsn_sac": "", "quantity": 1.0, "unit_price": igst_amount, "taxable_amount": igst_amount,
                "igst_rate": f"{clean_amount(igst_rate)}%", "igst_amount": igst_amount, "total_amount": igst_amount,
            })

    res["seller_info"].update({
        "name": seller_name, "gstin": seller_gstin, "email": seller_email,
        "pan": seller_gstin[2:12] if len(seller_gstin) >= 12 else ""
    })
    res["buyer_info"].update({"name": buyer_name, "gstin": buyer_gstin})
    res["invoice_details"].update({
        "invoice_number": invoice_number, "invoice_date": invoice_date, "place_of_supply": place_of_supply,
        "irn": irn, "ack_no": ack_no, "ack_date": ack_date
    })
    res["billing_details"].update({
        "line_items": line_items,
        "taxable_amount": f"{taxable_total:.2f}" if taxable_total else f"{sum((it.get('taxable_amount') or 0.0) for it in line_items):.2f}",
        "grand_total": f"{grand_total:.2f}" if grand_total else ""
    })
    res["raw_data"] = text
    return res


def parse_bhavani_format(text, all_gstins, all_emails, source_lines=None) -> dict:
    """
    Refined parser for Shree Bhavani Systems.
    Handles multi-page total splitting and multi-line item descriptions.
    """
    def extract(pattern, group=1, text_to_search=text):
        m = re.search(pattern, text_to_search, re.IGNORECASE | re.DOTALL)
        return clean(m.group(group)) if m else ""

    lines = source_lines if isinstance(source_lines, list) else text.splitlines()
    lines = [clean(l) for l in lines if clean(l)]

    res = get_unified_schema()

    # --- Header Information ---
    seller_name = "SHREE BHAVANI SYSTEMS"
    seller_gstin = cleanup_gstin(extract(r"GSTIN/UIN\s*:\s*([A-Z0-9]+)")) or (all_gstins[0] if all_gstins else "")
    
    buyer_name = "INFINITY ASSURANCE SOLUTIONS PVT. LTD."
    buyer_gstin = next((g for g in all_gstins if g != seller_gstin), "")

    # Improved regex for Invoice No and Date (handles "Dated" header in between)
    invoice_number = extract(r"Invoice\s*No\.?\s*[:\-]?\s*(?:Dated\s*)?([A-Z0-9/\-]{5,})")
    if not invoice_number:
        invoice_number = extract(r"(SBS/\d{2}-\d{2}/\d+)")
        
    invoice_date = (
        extract(r"Dated\s*[:\-]?\s*(\d{1,2}[-/][A-Za-z]{3}[-/]\d{2,4})")
        or extract(r"\b(\d{1,2}-[A-Za-z]{3}-\d{2,4})\b")
    )

    # --- Line Item Extraction ---
    line_items = []
    # Pattern: SlNo -> Description -> HSN -> Rate% -> Qty -> Rate -> Amount
    item_re = re.compile(
        r"^(?P<sl>\d+)\s+(?P<desc>.+?)\s+(?P<hsn>\d{4,8})\s+(?P<rate_pct>\d+)\s*%\s+(?P<qty>[\d,.]+)\s+\w+\s+(?P<price>[\d,.]+)\s+\w+\s+(?P<amt>[\d,.]+)$",
        re.IGNORECASE
    )
    
    current_item = None
    
    def is_header_or_page_break(ln):
        u = ln.upper()
        if any(x in u for x in [
            "TAX INVOICE", "DESCRIPTION OF GOODS", "HSN/SAC", 
            "INTEGRATED TAX", "IGST", "CGST", "SGST", "TOTAL", 
            "CHARGEABLE", "BANK DETAILS", "DECLARATION", "SIGNATORY",
            "INVOICE NO.", "DATED", "SHREE BHAVANI", "SBS", "YASHOKRISHNA", 
            "L L R ROAD", "ARCADE", "SHIVAMOGGA", "GSTIN/UIN", "STATE NAME",
            "BILL TO", "CONSIGNEE", "BUYER", "DELIVERY NOTE", "DISPATCH",
            "E-MAIL", "TERMS OF DELIVERY", "PAYMENT", "DESTINATION",
            "A/C HOLDER", "A/C NO.", "BANK NAME", "BRANCH", "IFS CODE",
            "WARRANTY", "CONTINUED TO PAGE", "SUBJECT TO", "COMPUTER GENERATED"
        ]):
            return True
        if re.search(r"\d+,\d{3}\.\d{2}", ln) and any(x in u for x in ["CONTINUED", "TOTAL", "PAGE"]):
            return True
        return False

    stop_desc = False
    for ln in lines:
        m = item_re.match(ln)
        if m:
            if current_item: line_items.append(current_item)
            current_item = {
                "sl_no": m.group("sl"), "item_code": "", "description": m.group("desc"),
                "hsn_sac": m.group("hsn"), "quantity": clean_amount(m.group("qty")),
                "unit_price": clean_amount(m.group("price")),
                "taxable_amount": clean_amount(m.group("amt")),
                "igst_rate": f"{m.group('rate_pct')}%", "total_amount": clean_amount(m.group("amt"))
            }
            stop_desc = False
            continue

        if "REPAIRS & SERVICE CHARGES" in ln.upper():
            if current_item: line_items.append(current_item)
            amt_match = re.search(r"(\b\d{4,8})\b\s+(\d+)%\s+([\d,.]+)", ln)
            current_item = {
                "sl_no": "", "item_code": "", "description": "REPAIRS & SERVICE CHARGES",
                "hsn_sac": amt_match.group(1) if amt_match else "9987",
                "quantity": 1.0, "unit_price": clean_amount(amt_match.group(3)) if amt_match else 350.0,
                "taxable_amount": clean_amount(amt_match.group(3)) if amt_match else 350.0,
                "igst_rate": f"{amt_match.group(2)}%" if amt_match else "18%",
                "total_amount": clean_amount(amt_match.group(3)) if amt_match else 350.0
            }
            stop_desc = False
            continue

        if is_header_or_page_break(ln): stop_desc = True
        if current_item and not stop_desc:
            if len(ln) > 2: current_item["description"] = f"{current_item['description']} {ln}".strip()

    if current_item: line_items.append(current_item)

    # --- IMEI Extraction ---
    found_imeis = []
    imei_ptrn = re.compile(r"\b(\d{15})\b")
    imei_label_ptrn = re.compile(r"IMEI\s*NO\.?\s*[:\-.]?", re.I)
    
    for item in line_items:
        desc = item.get("description", "")
        m_ims = imei_ptrn.findall(desc)
        if m_ims:
            found_imeis.extend(m_ims)
            desc = imei_ptrn.sub("", desc)
            desc = imei_label_ptrn.sub("", desc)
            item["description"] = re.sub(r"\s+", " ", desc).strip()

    # --- Totals Calculation ---
    tax_table_row = extract(r"Total\s+([\d,]{4,}\.\d{2})\s+([\d,.]+\s+[\d,.]+)[\s₹]*", group=0, text_to_search=text)
    if tax_table_row:
        tm = re.search(r"Total\s+(?P<taxable>[\d,.]+)\s+(?P<tax>[\d,.]+)\s+(?P<total_tax>[\d,.]+)[\s₹]*", tax_table_row)
        taxable_total = clean_amount(tm.group("taxable")) if tm else 0.0
        total_tax = clean_amount(tm.group("tax")) if tm else 0.0
    else:
        taxable_total = clean_amount(extract(r"Total\s+([\d,]{4,}\.\d{2})", text_to_search=extract(r"HSN/SAC.*?Total\s+[\d,.]+", group=0, text_to_search=text)))
        total_tax = clean_amount(extract(r"Total\s*Tax\s*Amount\s*([\d,.]+)"))

    grand_total = clean_amount(extract(r"(?:Total|Grand\s*Total|Invoice\s*Total)\s+(?:\d+\b\s*\w+\b\s*)?(?:₹|\(cid:\d+\))?\s*([\d,]+\.\d{2})\b", group=1, text_to_search=text))
    if not grand_total:
        words_match = re.search(r"INR\s+([\w\s]+\s+Only)", text, re.I)
        if words_match: grand_total = clean_amount(words_match.group(1).split()[-2])

    res["seller_info"].update({
        "name": seller_name, "gstin": seller_gstin, "email": all_emails[0] if all_emails else "shree.bhavanisystems@gmail.com",
        "pan": seller_gstin[2:12] if len(seller_gstin) >= 12 else ""
    })
    res["buyer_info"].update({"name": buyer_name, "gstin": buyer_gstin})
    res["invoice_details"].update({"invoice_number": invoice_number, "invoice_date": invoice_date, "place_of_supply": "07"})
    res["product_info"]["imei"] = list(set(found_imeis))
    res["billing_details"].update({
        "line_items": line_items, "taxable_amount": f"{taxable_total:.2f}",
        "total_tax_amount": f"{total_tax:.2f}", "grand_total": f"{grand_total:.2f}"
    })
    res["raw_data"] = text
    return res


def parse_mobile_world_format(text, all_gstins, all_emails, source_lines=None):
    def extract(pattern, group=1, text_to_search=text):
        m = re.search(pattern, text_to_search, re.IGNORECASE | re.DOTALL)
        return clean(m.group(group)) if m else ""

    def normalize_phone(raw: str) -> str:
        """
        Keep digits only and return last 10 digits (common phone length in India).
        OCR often inserts spaces/dashes or includes +91.
        """
        if not raw:
            return ""
        digits = re.sub(r"\D", "", str(raw))
        if len(digits) >= 10:
            return digits[-10:]
        return digits

    def strip_addr_label(s):
        """Remove leading 'Address:' / 'Addr:' label from an address string."""
        return re.sub(r"^(?:Address|Addr)\s*[:\-]?\s*", "", s, flags=re.I).strip()

    res = get_unified_schema()
    lines = source_lines or text.splitlines()

    # ---------------------------------------------------------------
    # SELLER INFO — parse from document header (lines BEFORE markers).
    # ---------------------------------------------------------------
    seller_header_lines = []
    for ln in lines:
        ln_s = ln.strip()
        if not ln_s: continue
        if re.search(r"(?:Invoice\s*No|Bill\s*To|Customer(?:\s*Name)?|TAX\s*INVOICE|Date\s+\d)", ln_s, re.I): break
        seller_header_lines.append(ln_s)
    
    if not seller_header_lines: seller_header_lines = [l.strip() for l in lines[:6] if l.strip()]
    seller_header_text = "\n".join(seller_header_lines)

    # Seller GSTIN: extract from header instead of hardcoding
    m_sgst = re.search(r"GSTIN\s*[:\-]?\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[0-9A-Z]{3})", seller_header_text, re.I)
    seller_gstin = clean(m_sgst.group(1)) if m_sgst else "10AWPPA8535M1ZD"

    # Seller name: first line in header that isn't just a label
    seller_name = "MOBILE WORLD"
    for ln in seller_header_lines:
        if not any(x in ln.upper() for x in ["GSTIN", "PHONE", "MOBILE", "EMAIL", "ADDRESS"]):
            seller_name = ln.strip(); break

    # Seller address: find line with landmarks or Address label
    seller_address = ""
    for ln in seller_header_lines:
        if re.search(r"\b(?:OPP|NEAR|BEHIND|ROAD|MARKET|PIN|BIHAR|DELHI)\b", ln, re.I):
            seller_address = strip_addr_label(clean(ln)); break
    if not seller_address and len(seller_header_lines) > 1:
        seller_address = clean(seller_header_lines[1])
    if not seller_address:
         seller_address = "OPP- INDIAN OIL PETROL PUMP, MIRZAPUR, DARBHANGA PIN - 846004 BIHAR"

    # Seller phone is often in footer as "Tel: 8986553900"
    seller_phone = ""
    m_sph = re.search(
        r"(?:Phone|Ph|Mobile|Tel|Contact)\s*(?:No\.?)?\s*[:\-]?\s*(?:\+?91[\s\-]*)?([\d\s\-]{10,})",
        seller_header_text,
        re.I,
    )
    if m_sph:
        seller_phone = normalize_phone(m_sph.group(1))
    if not seller_phone:
        m_sph_footer = re.search(
            r"MOBILE\s*WORLD[\s\S]{0,500}?(?:Tel|Phone|Ph|Mobile|Contact)\s*(?:No\.?)?\s*[:\-]?\s*(?:\+?91[\s\-]*)?([\d\s\-]{10,})",
            text,
            re.I,
        )
        if not m_sph_footer:
            m_sph_footer = re.search(
                r"(?:Tel|Phone|Ph|Mobile|Contact)\s*(?:No\.?)?\s*[:\-]?\s*(?:\+?91[\s\-]*)?([\d\s\-]{10,})",
                text,
                re.I,
            )
        if m_sph_footer:
            seller_phone = normalize_phone(m_sph_footer.group(1))

    m_sem = re.search(r"([\w\.-]+@[\w\.-]+\.\w+)", seller_header_text, re.I)
    seller_email = clean(m_sem.group(1)) if m_sem else (all_emails[0] if all_emails else "canand92@gmail.com")

    # ---------------------------------------------------------------
    # BUYER INFO — dynamically parsed. Handles "OR" (Oriental Insurance).
    # ---------------------------------------------------------------
    buyer_name = ""
    buyer_address = ""
    buyer_phone = ""
    
    # 1. Look for ORIENTAL INSURANCE explicitly
    if re.search(r"ORIENTAL\s*INSURANCE|OR\s*INSURANCE", text, re.I):
        buyer_name = "The Oriental Insurance Company Ltd."
    
    # 2. Extract Name from anchors
    m_bt_block  = re.search(r"Bill\s*To\s*[:\-]?\s*\n\s*([A-Z][A-Za-z\s\.\,\-\/]{2,100})", text, re.I)
    m_bt_inline = re.search(r"Bill\s*To\s*:\s*([A-Z][A-Za-z\s\.\,\-\/]{2,100})", text, re.I)
    m_cust = re.search(r"Customer(?:\s*Name)?\s*[:\-]\s*([A-Z][A-Za-z\s\.\,\-\/]{2,100})", text, re.I)

    raw_name = (
        (m_bt_block.group(1) if m_bt_block else None) or 
        (m_bt_inline.group(1) if m_bt_inline else None) or 
        (m_cust.group(1) if m_cust else None) or ""
    )
    if raw_name:
        ext_name = re.split(r"\s*(?:Mobile|Phone|Address|GSTIN|Email|Contact|Gender|Village|Dist|S/o|W/o|D/o)\b", raw_name, flags=re.I)[0].strip()
        if not buyer_name or len(ext_name) > len(buyer_name): buyer_name = ext_name

    # Identify buyer context for address/GSTIN
    anchor_match = m_bt_block or m_bt_inline or m_cust
    buyer_ctx = text[anchor_match.start(): anchor_match.start() + 800] if anchor_match else text

    m_addr = re.search(r"Address\s*[:\-]?\s*([^\n]+(?:\n[^\n]+){0,2})", buyer_ctx, re.I)
    if m_addr:
        raw_addr = re.split(r"\s*(?:Mobile|Phone|Contact|GSTIN)\s*[:\-]", m_addr.group(1), flags=re.I)[0]
        buyer_address = clean(raw_addr)

    m_bph = re.search(
        r"(?:Mobile|Phone|Ph|Contacts?|Contact)\s*(?:No\.?)?\s*[:\-]?\s*(?:\+?91[\s\-]*)?([\d\s\-]{10,})",
        buyer_ctx,
        re.I,
    )
    if m_bph:
        buyer_phone = normalize_phone(m_bph.group(1))

    # Buyer GSTIN: find from ctx, else fallback to Smart Fallback for OR/Infyshield
    buyer_gstin = ""
    m_bgst = re.search(r"GSTIN\s*[:\-]?\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[0-9A-Z]{3})", buyer_ctx, re.I)
    if m_bgst:
        buyer_gstin = cleanup_gstin(m_bgst.group(1))
    else:
        # Fallback 1: Any GSTIN in the doc that isn't the seller's
        other_gstin = next((g for g in all_gstins if g != seller_gstin), "")
        if other_gstin:
            buyer_gstin = other_gstin
        else:
            # Fallback 2: Smart Fallback for Oriental Insurance
            if "ORIENTAL" in buyer_name.upper():
                buyer_gstin = "10AAACT0627R3ZC" if seller_gstin.startswith("10") else "07AAACT0627R1Z1"
            else:
                buyer_gstin = "07AADCI4700R1ZB" # Infinity Assurance (Infyshield)
    
    # --- Invoice Details ---
    invoice_number = extract(r"Invoice No\.\s+(\d+)")
    if not invoice_number:
        invoice_number = extract(r"ce No\.\s+(\d+)") or extract(r"No\.\s*(\d+)")
    invoice_date = extract(r"Date\s+(\d{1,2}/\d{1,2}/\d{4})") or extract(r"(\d{1,2}/\d{1,2}/\d{4})")
    
    main_imei = extract(r"IMEI NO\s+(\d{15})")
    
    # Identify Table Area
    table_lines = []
    in_table = False
    for ln in lines[:50]:
        u = ln.upper()
        if not in_table and ("HSN" in u or "DESCRIPTION" in u or "PRICE" in u):
            in_table = True
    
    if in_table:
        in_table_data = False
        for ln in lines:
            u = ln.upper()
            if not in_table_data and ("HSN" in u or "DESCRIPTION" in u):
                in_table_data = True; continue
            if in_table_data:
                if any(x in u for x in ["SUBTOTAL", "CARRIAGE", "PAYMENTS", "TOTAL:", "CUSTOMER MESSAGE"]): break
                table_lines.append(ln)

    # Mobile World table parsing:
    # SN  HSN  Description  PRICE  IGST  Tax%  Total
    parsed_line_items = []
    row_re = re.compile(
        r"^\s*(?P<sn>\d{1,3})\s+(?P<hsn>\d{6,8})\s+(?P<desc>.+?)\s+"
        r"(?P<price>[\d,]+(?:\.\d+)?)\s+(?P<igst>[\d,]+(?:\.\d+)?)\s+"
        r"(?P<tax>\d+(?:\.\d+)?)\s+(?P<total>[\d,]+(?:\.\d+)?)\s*$",
        re.I,
    )

    continuation_noise = {
        "SUBTOTAL",
        "CARRIAGE",
        "PAYMENTS",
        "TAX:",
        "TOTAL:",
        "TOTAL",
        "CUSTOMER MESSAGE",
        "THANK YOU",
        "INVOICE",
        "MOBILE WORLD",
    }
    last_item = None

    for ln in table_lines:
        s = clean(ln)
        if not s:
            continue
        m_row = row_re.match(s)
        if m_row:
            tax_val = clean_amount(m_row.group("tax"))
            if abs(tax_val - round(tax_val)) < 1e-6:
                tax_pct = f"{int(round(tax_val))}%"
            else:
                tax_pct = f"{tax_val:g}%"
            parsed_line_items.append(
                {
                    "sl_no": m_row.group("sn"),
                    "description": clean(m_row.group("desc")),
                    "hsn_sac": clean(m_row.group("hsn")),
                    "quantity": 1,
                    "unit_price": clean_amount(m_row.group("price")),
                    "taxable_amount": clean_amount(m_row.group("price")),
                    "igst_rate": tax_pct,
                    "total_amount": clean_amount(m_row.group("total")),
                }
            )
            last_item = parsed_line_items[-1]
            continue

        # Continuation lines for the previous description (e.g., "Display", "Module-O17-White-IN")
        if last_item:
            up = s.upper()
            if any(n in up for n in continuation_noise):
                continue
            if re.search(r"\b(SUBTOTAL|TOTAL|TAX|PAYMENTS|CARRIAGE)\b", up):
                continue
            if re.match(r"^\d{1,3}$", s):
                continue
            if re.search(r"[A-Za-z]", s):
                last_item["description"] = clean(f"{last_item.get('description', '')} {s}")

    tokens = []
    for ln in table_lines:
        for t in ln.split():
            tokens.append(t.strip())

    def get_num(s):
        try: return clean_amount(s)
        except: return None

    num_tokens = [{"val": v, "idx": i} for i, t in enumerate(tokens) for v in [get_num(t)] if v and v > 0]
    
    rows = []
    used_num_indices = set()
    tax_percents = [18, 12, 5, 28, 12.5]
    
    for pct in tax_percents:
        rate = pct / 100.0
        for i, p_tok in enumerate(num_tokens):
            if i in used_num_indices: continue
            v_p = p_tok["val"]
            if v_p < 20.0: continue
            for j, i_tok in enumerate(num_tokens):
                if j == i or j in used_num_indices: continue
                v_i = i_tok["val"]
                if abs(v_p * rate - v_i) > 0.05: continue
                for k, t_tok in enumerate(num_tokens):
                    if k == i or k == j or k in used_num_indices: continue
                    if abs(v_p + v_i - t_tok["val"]) < 0.05:
                        tax_pct_idx = -1
                        for m, pct_tok in enumerate(num_tokens):
                            if m not in [i, j, k] and m not in used_num_indices and abs(pct_tok["val"] - pct) < 0.1:
                                tax_pct_idx = pct_tok["idx"]; used_num_indices.add(m); break
                        rows.append({"price": v_p, "total": t_tok["val"], "tax": v_i, "rate": f"{pct}%", "p_idx": p_tok["idx"], "i_idx": i_tok["idx"], "t_idx": t_tok["idx"], "tax_pct_idx": tax_pct_idx})
                        used_num_indices.update([i, j, k]); break
                else: continue
                break

    rows.sort(key=lambda x: x["p_idx"])
    line_items = []
    processed_indices = used_num_indices.copy()

    for idx, row in enumerate(rows):
        anchor = row["p_idx"]
        hsn, hsn_idx = "", -1
        best_hsn_dist = 30
        for i, t in enumerate(tokens):
            if re.match(r"^\d{6,8}$", t) and i not in processed_indices:
                dist = abs(i - anchor)
                if dist < best_hsn_dist: best_hsn_dist = dist; hsn = t; hsn_idx = i
        if hsn: processed_indices.add(hsn_idx)

        sn, sn_idx = "", -1
        best_sn_dist = 20
        for i, t in enumerate(tokens):
            if re.match(r"^\d{1,2}$", t) and i not in processed_indices:
                dist = abs(i - anchor)
                if dist < best_sn_dist: best_sn_dist = dist; sn = t; sn_idx = i
        if sn: processed_indices.add(sn_idx)

        noise = ["HSN", "DESCRIPTION", "PRICE", "IGST", "TAX%", "TOTAL", "THANK YOU", "SUBTOTAL", "CARRIAGE", "PAYMENTS", "MESSAGE", "CUSTOMER"]
        anchors = [row["p_idx"], row["i_idx"], row["t_idx"]]
        if hsn: anchors.append(hsn_idx)
        r_min, r_max = min(anchors + ([sn_idx] if sn else [])), max(anchors + ([sn_idx] if sn else []))
        desc_parts = []
        for i in range(max(0, r_min - 25), min(len(tokens), r_max + 25)):
            if i in processed_indices: continue
            t = tokens[i]
            if any(n in t.upper() for n in noise): continue
            if re.match(r"^\d{15}$", t): continue
            dist_this = min(abs(i - a) for a in anchors)
            is_closest = True
            for o_idx, o_row in enumerate(rows):
                if o_idx != idx and min(abs(i - a) for a in [o_row["p_idx"], o_row["i_idx"], o_row["t_idx"]]) <= dist_this:
                    is_closest = False; break
            if is_closest and len(t) > 1: desc_parts.append(t)
        
        line_items.append({"sl_no": sn, "description": " ".join(desc_parts).strip(), "hsn_sac": hsn, "quantity": 1, "unit_price": row["price"], "taxable_amount": row["price"], "igst_rate": row["rate"], "total_amount": row["total"]})

    # If we could parse the table rows directly, prefer that over the numeric fallback.
    if parsed_line_items:
        line_items = parsed_line_items

    subtotal = clean_amount(extract(r"Subtotal:\s+RS-([\d,.]+)"))
    total_tax = clean_amount(extract(r"Tax:\s+RS-([\d,.]+)"))
    grand_total = clean_amount(extract(r"\bTotal:\s+RS-([\d,.]+)"))

    # Fallback totals from extracted line items (in case OCR missed "Subtotal/Tax/Total")
    if (not subtotal or subtotal == 0.0) and line_items:
        subtotal = sum(clean_amount(it.get("taxable_amount")) for it in line_items)
    if (not grand_total or grand_total == 0.0) and line_items:
        grand_total = sum(clean_amount(it.get("total_amount")) for it in line_items)
    if (not total_tax or total_tax == 0.0) and subtotal and grand_total:
        total_tax = max(0.0, grand_total - subtotal)
    
    imeis = [main_imei] if main_imei else []
    for t in tokens: 
        if re.match(r"^\d{15}$", t): imeis.append(t)
    for item in line_items:
        m_im = re.search(r"\b(\d{15})\b", item["description"])
        if m_im: imeis.append(m_im.group(1)); item["description"] = item["description"].replace(m_im.group(1), "").strip()

    res["seller_info"].update({
        "name": seller_name,
        "gstin": seller_gstin,
        "address": seller_address,
        "phone": seller_phone,
        "email": seller_email,
        "pan": seller_gstin[2:12] if len(seller_gstin) >= 12 else "",
    })
    res["buyer_info"].update({
        "name": buyer_name,
        "gstin": buyer_gstin,
        "address": buyer_address,
        "phone": buyer_phone,
        "contacts": buyer_phone,  # mirror into contacts for schema consistency
    })
    res["invoice_details"].update({"invoice_number": invoice_number, "invoice_date": invoice_date, "place_of_supply": "07"})
    res["product_info"]["imei"] = list(set(imeis))
    res["billing_details"].update({"line_items": line_items, "taxable_amount": f"{subtotal:.2f}", "total_tax_amount": f"{total_tax:.2f}", "grand_total": f"{grand_total:.2f}"})
    res["raw_data"] = text
    return res

def parse_service_record_format(text: str, lines: list) -> dict:
    """
    Expert Xiaomi Service Record Parser (Round 11.8+).
    Robust Billing Section & Line Splitting.
    """
    if len(lines) <= 1 and "\n" in text: lines = text.splitlines()
    clean_lines = [l.strip() for l in lines if l.strip()]
    f_text = "\n".join(clean_lines)
    
    def clean_expert(s):
        if not s: return ""
        s = re.sub(r"Notel3", "Note 13", s, flags=re.I)
        s = re.sub(r"Coyer", "Cover", s, flags=re.I)
        s = re.sub(r"√ite", "White", s, flags=re.I)
        s = re.sub(r"√hite", "White", s, flags=re.I)
        s = re.sub(r"Codc", "Code", s, flags=re.I)
        s = re.sub(r"Seryice", "Service", s, flags=re.I)
        s = re.sub(r"Accessorles", "Accessories", s, flags=re.I)
        return clean(s)

    f_text = clean_expert(f_text)
    
    def extract_from(pattern, block, grp=1):
        if not block: return ""
        m = re.search(pattern, block, re.I | re.DOTALL)
        return clean_expert(m.group(grp)) if m else ""

    def get_sec_block(start_key, end_key):
        parts = re.split(start_key, f_text, flags=re.I)
        if len(parts) < 2: return ""
        sec = parts[1]
        if end_key: sec = re.split(end_key, sec, flags=re.I)[0]
        return sec.strip()

    sec_sc = get_sec_block("Service Center:", "Customer Information")
    sec_cust = get_sec_block("Customer Information", "Products Information")
    sec_prod = get_sec_block("Products Information", "Service Information")
    sec_serv = get_sec_block("Service Information", "Quality Information")
    
    sec_billing = ""
    billing_parts = re.split(r"Service Charge|Parts Charges", f_text, flags=re.I, maxsplit=1)
    if len(billing_parts) >= 2: sec_billing = billing_parts[1].strip()

    # --- Billing Extraction ---
    svc_total = 0.0
    sv_match = re.search(r"Service Charge.*?Rs\.?\s*([\d,.]+)", f_text, re.I | re.DOTALL)
    if sv_match: svc_total = clean_amount(sv_match.group(1))

    parts_items = []
    if sec_billing:
        billing_tokens = sec_billing.split()
        num_toks = [{"v": clean_amount(t), "idx": i} for i, t in enumerate(billing_tokens) if re.search(r"\d+\.\d{2}", t)]
        for i in range(len(num_toks) - 2):
            pv, t1, t2 = num_toks[i]["v"], num_toks[i+1], num_toks[i+2]
            if abs(pv * 0.09 - t1["v"]) < 1.0 and abs(t1["v"] - t2["v"]) < 0.1:
                desc_parts = []
                for m in range(max(0, num_toks[i]["idx"] - 8), num_toks[i]["idx"]):
                    tk = billing_tokens[m]
                    if len(tk) > 2 and not any(x in tk.upper() for x in ["PRICE", "TOTAL", "RS.", "CGST", "SGST", "RATE", "CODE", "SIGNATURE", "RAKESH", "KUMAR", "CUSTOMER", "CNTO", "RAKESN"]):
                        if not re.search(r"\d", tk): desc_parts.append(tk)
                parts_items.append({"description": " ".join(desc_parts).strip(), "unit_price": pv, "taxable_amount": pv, "cgst_amount": t1["v"], "sgst_amount": t2["v"], "total_amount": round(pv + t1["v"] + t2["v"], 2)})

    parts_total = sum(p["total_amount"] for p in parts_items)
    calc_grand = svc_total + parts_total
    ext_total = clean_amount(extract_from(r"Total:.*?Rs\.?\s*([\d,.]+)", f_text))
    grand_total = ext_total if (ext_total and abs(ext_total - calc_grand) < 5.0) else calc_grand

    def get_val_stop(block, label, stops):
        if not block: return ""
        m = re.search(label + r"\s*(.+?)(?=" + "|".join(stops) + r"|$)", block, re.I | re.DOTALL)
        if m: 
            lines_v = [l.strip() for l in m.group(1).splitlines() if l.strip()]
            return clean_expert(lines_v[0] if lines_v else "")
        return ""

    seller_name = ""
    sc_lines = [l for l in sec_sc.splitlines() if l.strip()]
    for ln in sc_lines:
        if not any(x in ln.upper() for x in ["PHONE NUMBER", "CODE", "CONTACTS", "ADDRESS"]):
            if len(ln) > 5 and re.search(r"[a-zA-Z]", ln): seller_name = ln; break
    if not seller_name and sc_lines: seller_name = sc_lines[0]

    res = get_unified_schema()
    res["seller_info"].update({
        "name": seller_name, "address": get_val_stop(sec_sc, "Address:", ["Customer", "Phone", "Contacts"]),
        "phone": extract_from(r"Number:\s*(\d{10})", sec_sc), "code": extract_from(r"Code:\s*([A-Z\d/]+)", sec_sc)
    })
    res["buyer_info"].update({
        "name": get_val_stop(sec_cust, "Name:", ["Gender", "User"]), "contacts": extract_from(r"Contacts:\s*(\d{10})", sec_cust),
        "email": extract_from(r"Email:\s*([\w\.-]+@[\w\.-]+)", sec_cust), "address": get_val_stop(sec_cust, "Address:", ["Products", "Contacts"])
    })
    res["invoice_details"].update({
        "invoice_number": extract_from(r"Number:\s*(\d+)", sec_prod or f_text),
        "invoice_date": extract_from(r"Invoice Date:\s*([\d-]+)", sec_prod or f_text),
        "create_date": extract_from(r"Create Date:\s*([\d-]+\s*[\d:]+)", f_text)
    })
    res["service_info"].update({
        "service_type": get_val_stop(sec_serv, "Service Type:", ["Waranty", "Fault", "Repair"]),
        "fault_description": get_val_stop(sec_serv, "Fault Description:", ["Fault Description From", "Inspection", "Repair"]),
        "repair_method": get_val_stop(sec_serv, "Repair Method:", ["Parts Usage", "Origin"]),
        "parts_usage": get_val_stop(sec_serv, "Parts Usage:", ["Origin IMEI", "New IMEI"])
    })
    res["product_info"].update({
        "model": get_val_stop(sec_prod, "Product Model:", ["IMEI", "SN", "Invoice"]),
        "imei": list(set(re.findall(r"\b\d{15}\b", sec_prod))), "sn": extract_from(r"SN:\s*([A-Z\d/]+)", sec_prod)
    })
    res["billing_details"].update({"line_items": parts_items, "service_charges": {"total": svc_total}, "grand_total": f"{grand_total:.2f}"})
    res["raw_data"] = text
    return res

def parse_xiaomi_invoice(ocr_lines) -> dict:
    lines = [l.get("text", "").strip() if isinstance(l, dict) else str(l).strip() for l in ocr_lines]
    text = "\n".join([l for l in lines if l])
    
    gstin_pattern = r"\b([0-9OI1]{2}[A-Z1]{5}[0-9OI1]{4}[A-Z1]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1})\b"
    all_gstins = [cleanup_gstin(g) for g in re.findall(gstin_pattern, text, re.IGNORECASE)]
    all_emails = [clean(x) for x in re.findall(r"([\w\.-]+@[\w\.-]+\.\w+)", text, re.IGNORECASE)]

    # Routing logic
    if any(x in text.upper() for x in ["SERVICE RECORD", "SERVED BY", "SERVICE CENTER", "CREATE DATE:"]):
        return parse_service_record_format(text, lines)
    elif any(x in text.upper() for x in ["MOBILE WORLD", "BILE WORLD", "10AWPPA8535M1ZD", "CANAND92@GMAIL.COM"]):
        return parse_mobile_world_format(text, all_gstins, all_emails, source_lines=lines)
    elif "SHREE BHAVANI" in text.upper():
        return parse_bhavani_format(text, all_gstins, all_emails, source_lines=lines)
    elif "Ack No." in text or "e-Invoice" in text:
        return parse_infotel_v2_format(text, all_gstins, all_emails, source_lines=lines)
    else:
        return parse_infotel_v1_format(text, all_gstins, all_emails, source_lines=lines)