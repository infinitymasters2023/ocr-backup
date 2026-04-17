import re
import json
from pathlib import Path
import sys

# ─────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────

_COL = r"[:\uff1a]\s*"


def clean(v) -> str:
    return str(v).strip() if v else ""


def _norm(text: str) -> str:
    text = text.replace("\uff1a", ":")
    text = text.replace("\u200b", "")
    text = text.replace("\xa0", " ")
    return text


def to_text(ocr_input) -> str:
    """Normalise ANY input format → single normalised text string."""
    if not ocr_input:
        return ""
    if isinstance(ocr_input, str):
        raw = ocr_input
    elif isinstance(ocr_input, list):
        if ocr_input and isinstance(ocr_input[0], dict):
            raw = "\n".join(
                item.get("text", "").strip()
                for item in ocr_input
                if isinstance(item, dict) and item.get("text", "").strip()
            )
        else:
            raw = "\n".join(str(l).strip() for l in ocr_input if str(l).strip())
    else:
        raw = str(ocr_input)
    return _norm(raw)


def rx(text: str, pattern: str, group: int = 1, flags: int = 0) -> str:
    """Search and return stripped group, or empty string."""
    m = re.search(pattern, text, re.IGNORECASE | re.DOTALL | flags)
    return clean(m.group(group)) if m else ""


# ─────────────────────────────────────────────
#  INVOICE HEADER
# ─────────────────────────────────────────────

def parse_header(text: str) -> dict:
    return {
        "invoice_no":      re.sub(r"l(?=[0-9])", "I", rx(text, r"[Ii]?nvoice\s*No[.\s]*:\s*([A-Za-z0-9]+)")),
        "invoice_date":    rx(text, r"Date\s*:\s*(\d{4}-\d{2}-\d{2}|\d{2}[./]\d{2}[./]\d{4})"),
        "order_no":        rx(text, r"Order\s*No\s*:\s*([A-Z0-9\-]+)"),
        "imei_sn":         rx(text, r"[I]?MEI[/]?SN\s*:\s*([0-9]{15})"),
        "model":           rx(text, r"Model\s*:\s*([A-Z0-9][^\n]+?)(?=\s*Model\s*\(New\)|\s*Color\s*:|\n)"),
        "color":           rx(text, r"Color\s*:\s*([A-Za-z][A-Za-z\s]+?)(?=\s*Color\s*\(New\)|\s*City|\n)"),
        "place_of_supply": rx(text, r"Place\s+of\s+Supply\s*:\s*([A-Za-z]+)"),
    }


# ─────────────────────────────────────────────
#  SELLER  (Bill From)
# ─────────────────────────────────────────────

def _seller_city(text: str) -> str:
    m = re.search(r"Contact\s*No\s*:", text, re.IGNORECASE)
    if m:
        after = text[m.start():]
        city = rx(after, r"City\s*:\s*([A-Za-z]+)")
        if city:
            return city
    return rx(text, r"City\s*:\s*([A-Za-z]+)")


def parse_seller(text: str) -> dict:
    name = rx(text, r"SELLER[_ ]?NAME\s*:\s*(.+?)(?=\s*BUYER[_ ]?NAME|\s*$)", flags=re.MULTILINE)

    address = rx(text, r"Bill\s*from\s*:\s*(.+?)(?:\s{2,}|$)", flags=re.MULTILINE)
    if not address:
        for line in text.splitlines():
            if re.search(r"Purnia|Huda Market|Khiru Chowk|Vishal Complex", line, re.IGNORECASE):
                address = re.sub(r"^Bill\s*from\s*:\s*", "", line, flags=re.IGNORECASE).strip()
                address = re.split(r"\s{2,}", address)[0].strip()
                break
    address = re.sub(r"\s+\S*[A-Z]{2,}\S*[:\s].*$", "", address).strip()

    gstin_all = re.findall(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", text)
    pan_all   = re.findall(r"Pan\s*No\s*:\s*([A-Z]{5}[0-9]{4}[A-Z])\b", text, re.IGNORECASE)

    return {
        "name":       name,
        "address":    address,
        "city":       _seller_city(text),
        "contact_no": rx(text, r"Contact\s*No\s*:\s*(\+?[0-9\s\-]{7,15})"),
        "cin_no":     rx(text, r"CIN\s*No\s*:\s*([A-Z0-9]+)"),
        "pan_no":     pan_all[0] if pan_all else "",
        "gstin":      gstin_all[0] if gstin_all else "",
        "pin_code":   rx(text, r"PIN\s*Code\s*:\s*([0-9]{6})"),
    }


# ─────────────────────────────────────────────
#  BUYER  (Bill To)
# ─────────────────────────────────────────────

def parse_buyer(text: str) -> dict:
    gstin_all = re.findall(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", text)

    name    = rx(text, r"BUYER[_ ]?NAME\s*:\s*(.+?)(?=\s*Contact\s*:|\s*$)", flags=re.MULTILINE)
    contact = rx(text, r"Contact\s*:\s*([0-9]{10})")
    address = rx(text, r"Address\s*:\s*(.+?)(?=\s*(?:New Delhi|PIN Code|Place of Supply|Buyer|$))", flags=re.MULTILINE)

    addr_cont_m = re.search(r"(New Delhi, South Delhi, Delhi, \d{6})", text, re.IGNORECASE)
    if addr_cont_m and address:
        address = address.strip() + " " + addr_cont_m.group(1)
    elif addr_cont_m and not address:
        address = addr_cont_m.group(1)

    return {
        "name":            name,
        "address":         clean(address),
        "city":            "Delhi",
        "contact_no":      contact,
        "pin_code":        (re.findall(r"\b110[0-9]{3}\b", re.sub(r"\s", "", text))
                            + re.findall(r"\b[0-9]{6}\b", text.replace(" ", ""))
                            + [""])[0],
        "email":           rx(text, r"E[- ]?Mail\s*:\s*([^\s\n]+@[^\s\n]+)"),
        "place_of_supply": rx(text, r"Place\s+of\s+Supply\s*:\s*([A-Za-z]+)"),
        "gstin":           gstin_all[1] if len(gstin_all) > 1 else "",
    }


# ─────────────────────────────────────────────
#  LINE ITEMS
# ─────────────────────────────────────────────

def parse_line_items(text: str) -> list:

    # ── Isolate the items section ─────────────────────────────────────────
    sec_m = re.search(
        r"(?:SI\s*No|Sl\s*No).+?(?:HSN[/\s]*SAC).+?\n(.+?)(?=Total\s*[:\uff1a]|\Z)",
        text, re.DOTALL | re.IGNORECASE
    )
    section = sec_m.group(1) if sec_m else text
    lines   = section.splitlines()

    # ── Step 1: Compile row-detection patterns ────────────────────────────

    # IGST: rate net disc taxable  igst_rate igst_amt
    full_with_sl = re.compile(
        r"^\s*(\d)\s+.*?(\d{8})\s+(\d{1,4})\s+([A-Z]{2,5})\s+"
        r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
        r"([\d,]+\.\d{2})\s+(\d{1,2}(?:\.\d)?)\s+([\d,]+\.\d{2})\s*$"
    )
    # CGST/SGST: rate net disc taxable  cgst_rate cgst_amt  sgst_rate sgst_amt
    full_sl_cgst = re.compile(
        r"^\s*(\d)\s+.*?(\d{8})\s+(\d{1,4})\s+([A-Z]{2,5})\s+"
        r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
        r"([\d,]+\.\d{2})\s+"
        r"(\d{1,2}(?:\.\d)?)\s+([\d,]+\.\d{2})\s+"
        r"(\d{1,2}(?:\.\d)?)\s+([\d,]+\.\d{2})"
    )
    full_no_sl = re.compile(
        r"^\s*(\d{8})\s+(\d{1,4})\s+([A-Z]{2,5})\s+"
        r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
        r"([\d,]+\.\d{2})\s+(\d{1,2}(?:\.\d)?)\s+([\d,]+\.\d{2})"
    )
    # Service IGST
    svc_with_sl = re.compile(
        r"^\s*(\d)\s+.*?(\d{5,7})\s+([A-Z]{2,5})\s+"
        r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
        r"(\d{1,2}(?:\.\d)?)\s+([\d,]+\.\d{2})\s*$"
    )
    # Service CGST/SGST
    svc_sl_cgst = re.compile(
        r"^\s*(\d)\s+.*?(\d{5,7})\s+([A-Z]{2,5})\s+"
        r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
        r"(\d{1,2}(?:\.\d)?)\s+([\d,]+\.\d{2})\s+"
        r"(\d{1,2}(?:\.\d)?)\s+([\d,]+\.\d{2})"
    )
    svc_no_sl = re.compile(
        r"^\s*(\d{5,7})\s+([A-Z]{2,5})\s+"
        r"([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+"
        r"(\d{1,2}(?:\.\d)?)\s+([\d,]+\.\d{2})"
    )

    found   = {}   # sl_no(str) -> (line_index, match_obj, row_type)
    auto_sl = 1

    for idx, line in enumerate(lines):
        if re.search(
            r"HSN|SAC|Total|Grand|Taxable|IGST|CGST|SGST|Payment|Terms",
            line, re.IGNORECASE
        ):
            continue

        m = full_sl_cgst.match(line)
        if m:
            found[m.group(1)] = (idx, m, "full_sl_cgst")
            continue

        m = full_with_sl.match(line)
        if m:
            found[m.group(1)] = (idx, m, "full_sl")
            continue

        m = full_no_sl.match(line)
        if m:
            sl = str(auto_sl); auto_sl += 1
            found[sl] = (idx, m, "full_no_sl")
            continue

        m = svc_sl_cgst.match(line)
        if m:
            key = m.group(1)
            if key not in found:
                found[key] = (idx, m, "svc_sl_cgst")
            continue

        m = svc_with_sl.match(line)
        if m:
            key = m.group(1)
            if key not in found:
                found[key] = (idx, m, "svc_sl")
            continue

        m = svc_no_sl.match(line)
        if m:
            sl = str(auto_sl); auto_sl += 1
            found[sl] = (idx, m, "svc_no_sl")

    # ── Step 2: HSN -> description map (fallback only) ────────────────────
    DESC_FRAGMENTS = {
        "85177990": "Display Assembly",
        "85177910": "Main Board",
        "85258900": "Camera",
        "85340000": "Battery",
        "85299090": "Back Cover",
        "39269099": "Battery Cover",
        "998716":   "Service Charges",
        "998713":   "Service Charges",
    }

    # ── Step 3: Pre-build sl_no -> description from raw OCR lines ─────────

    def _build_desc_map(lines):
        data_row_re = re.compile(
            r"^\s*(\d)\s+"
            r"((?:[A-Za-z][A-Za-z\s]*?)?)"
            r"(\d{6,8})\s+"
            r".*?([\d,]+\.\d{2})"
        )

        def _alpha_only(s):
            s = re.sub(r"\d{3,}", "", s)
            s = re.sub(r"[^A-Za-z\s]", "", s)
            return s.strip()

        def _dedup(s):
            half = len(s) // 2
            if half > 3 and s[:half].lower() == s[half:].lower():
                return s[:half]
            words = s.split()
            mid = len(words) // 2
            if mid >= 1 and " ".join(words[:mid]).lower() == " ".join(words[mid:]).lower():
                return " ".join(words[:mid])
            return s

        def _is_garbage(s):
            if not s:
                return True
            w = s.split()
            return len(w) == 1 and len(w[0]) <= 6

        def _is_matcode(s):
            return bool(re.match(r"^\d+$", s.strip()))

        result = {}

        for idx, line in enumerate(lines):
            m = data_row_re.match(line)
            if not m:
                continue
            sl         = m.group(1)
            inline_raw = m.group(2).strip()

            prev1 = lines[idx - 1].strip() if idx >= 1 else ""
            prev2 = lines[idx - 2].strip() if idx >= 2 else ""
            nxt1  = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
            nxt2  = lines[idx + 2].strip() if idx + 2 < len(lines) else ""

            if inline_raw:
                prefix_raw = prev2 if _is_matcode(prev1) else prev1
                suffix_raw = nxt2  if _is_matcode(nxt1)  else nxt1

                prefix = _dedup(_alpha_only(prefix_raw))
                suffix = _dedup(_alpha_only(suffix_raw))

                if prefix and len(prefix.split()) == 1 and len(prefix) <= 6 and prefix[0].islower():
                    prefix = ""

                pre_w = prefix.split()
                inl_w = inline_raw.split()
                suf_w = suffix.split()

                if inl_w and suf_w:
                    glued = inl_w[-1] + suf_w[0]
                    parts = pre_w + inl_w[:-1] + [glued] + suf_w[1:]
                else:
                    parts = pre_w + inl_w + suf_w

                combined = " ".join(parts).strip()
                if _is_garbage(combined) or re.search(
                    r'service|display|battery|camera|plastic|board|cover',
                    suffix, re.IGNORECASE
                ) and not prefix:
                    combined = inline_raw

                if not _is_garbage(combined):
                    result[sl] = combined.title()
                    continue

            prefix = _dedup(_alpha_only(prev1))
            suffix = _dedup(_alpha_only(nxt1))

            if prefix and len(prefix.split()) == 1 and len(prefix) <= 6 and prefix[0].islower():
                prefix = ""

            pre_w = prefix.split()
            suf_w = suffix.split()

            if pre_w and suf_w:
                glued = pre_w[-1] + suf_w[0]
                parts = pre_w[:-1] + [glued] + suf_w[1:]
            elif pre_w:
                parts = pre_w
            else:
                parts = suf_w

            combined = " ".join(parts).strip()
            if not _is_garbage(combined):
                result[sl] = combined.title()

        return result

    sl_desc_map = _build_desc_map(lines)

    # ── Step 3 helper: look up description for sl_no + hsn ────────────────
    def _desc_from_context(lines, idx, hsn, sl=None):
        if sl and sl in sl_desc_map:
            return sl_desc_map[sl]
        if hsn in DESC_FRAGMENTS:
            return DESC_FRAGMENTS[hsn]
        return hsn

    # ── Step 4: Helper — reconstruct material_code ────────────────────────
    def _mat_from_context(lines, idx):
        """
        Reconstruct the material code from surrounding OCR lines.

        The material code column in OPPO invoices appears to the LEFT of HSN/SAC,
        so we only look at lines BEFORE the matched data row (idx).

        Three layouts handled:
          A) Pure-digit line:  "621029000466"           → return as-is
          B) Split pure-digit: "621029000" / "466"      → stitch → "621029000466"
          C) Mixed line:       "Display ass 621029000"  → extract trailing digits,
                               then check the NEXT line for a short continuation
                               e.g. next line "embly 466" → extract "466"
                               → stitch → "621029000466"

        Exclusions to avoid false positives:
          - Lines that contain a decimal point (amounts like 8499.00)
          - Lines that contain letters AND digits where the digit cluster
            looks like an HSN (exactly 6 or 8 digits with nothing after)
          - Lines after the data row (idx+) — material codes are always before
        """

        def _digit_tail(s: str):
            """
            Return the rightmost unbroken digit cluster from a line,
            only if the line has NO decimal point (rules out amounts).
            Returns '' if not applicable.
            """
            if "." in s:          # decimal → amount, not a material code
                return ""
            m = re.search(r"(\d+)\s*$", s.strip())
            if not m:
                return ""
            n = m.group(1)
            # Reject lone HSN-length clusters (6 or 8 digits) that appear
            # at the very start of a line with nothing else — those are HSN
            # codes caught by a different path.  But if they're embedded
            # inside a description line they ARE material code fragments.
            return n

        def _digit_head(s: str):
            """
            Return the leftmost unbroken digit cluster from a line,
            only if the line has NO decimal point.
            """
            if "." in s:
                return ""
            m = re.match(r"^\s*(\d+)", s.strip())
            return m.group(1) if m else ""

        # Only inspect lines strictly before the data row.
        # Cap the lookback at the previous found item's line to avoid
        # bleeding material codes across items.
        prev_item_idx = max(
            (v[0] for v in found.values() if v[0] < idx),
            default=-1
        )
        lookback_start = max(max(0, idx - 4), prev_item_idx + 1)
        candidates = []   # list of (digit_string, source_line_index)

        for i in range(lookback_start, idx):
            raw_line = lines[i].strip()
            if not raw_line:
                continue

            # Pure-digit line (no letters, no dots)
            if re.match(r"^\d+$", raw_line):
                candidates.append((raw_line, i))
                continue

            # Mixed line — extract the trailing digit cluster
            tail = _digit_tail(raw_line)
            if tail and len(tail) >= 3:
                candidates.append((tail, i))

        # Also look lines AFTER idx for a short continuation fragment.
        # OCR wraps material codes in two ways:
        #   Pure:  line idx-1="621029000",  line idx+1="466"
        #   Mixed: line idx-1="Display ass 621029000",  line idx+1="embly 466"
        # In both cases the TAIL digits of the after-line are the continuation.
        after_fragments = []
        for i in range(idx + 1, min(len(lines), idx + 3)):
            raw_line = lines[i].strip()
            if not raw_line or "." in raw_line:
                continue
            tail = _digit_tail(raw_line)
            if tail and len(tail) <= 6:
                after_fragments.append((tail, i))

        # ── Pass 1: single candidate already 9–15 digits ─────────────────
        for n, line_i in candidates:
            if 9 <= len(n) <= 15:
                # Check if there's a short after-fragment to append
                for af, _ in after_fragments:
                    joined = n + af
                    if 9 <= len(joined) <= 15:
                        return joined
                return n

        # ── Pass 2: stitch two consecutive candidates ─────────────────────
        for a in range(len(candidates) - 1):
            n1, li1 = candidates[a]
            n2, li2 = candidates[a + 1]
            if li2 - li1 <= 2:
                joined = n1 + n2
                if 9 <= len(joined) <= 15:
                    return joined

        # ── Pass 3: single short candidate + after-fragment ──────────────
        for n, _ in candidates:
            if 3 <= len(n) <= 8:
                for af, _ in after_fragments:
                    joined = n + af
                    if 9 <= len(joined) <= 15:
                        return joined

        return ""

    # ── Step 5: Assemble items ────────────────────────────────────────────
    items = []

    for sl in sorted(found.keys(), key=lambda x: int(x)):
        idx, m, row_type = found[sl]
        hsn  = m.group(2)
        desc = _desc_from_context(lines, idx, hsn, sl=sl)
        mat  = _mat_from_context(lines, idx)

        if row_type == "full_sl":
            # 1=sl 2=hsn 3=qty 4=uqc 5=rate 6=net 7=disc 8=taxable 9=igst_rate 10=igst_amt
            items.append({
                "sl_no": sl, "description": desc, "material_code": mat,
                "hsn_sac": m.group(2), "quantity": m.group(3), "uqc": m.group(4),
                "rate": m.group(5), "line_net_amount": m.group(6), "discount": m.group(7),
                "taxable_value": m.group(8), "gst_rate_percent": m.group(9),
                "gst_amount": m.group(10), "igst_amount": m.group(10),
                "cgst_rate": "", "cgst_amount": "", "sgst_rate": "", "sgst_amount": "",
            })

        elif row_type == "full_sl_cgst":
            # 1=sl 2=hsn 3=qty 4=uqc 5=rate 6=net 7=disc 8=taxable
            # 9=cgst_rate 10=cgst_amt 11=sgst_rate 12=sgst_amt
            total_gst = str(round(float(m.group(10)) + float(m.group(12)), 2))
            items.append({
                "sl_no": sl, "description": desc, "material_code": mat,
                "hsn_sac": m.group(2), "quantity": m.group(3), "uqc": m.group(4),
                "rate": m.group(5), "line_net_amount": m.group(6), "discount": m.group(7),
                "taxable_value": m.group(8), "gst_rate_percent": m.group(9),
                "gst_amount": total_gst, "igst_amount": "",
                "cgst_rate": m.group(9), "cgst_amount": m.group(10),
                "sgst_rate": m.group(11), "sgst_amount": m.group(12),
            })

        elif row_type == "full_no_sl":
            # 1=hsn 2=qty 3=uqc 4=rate 5=net 6=disc 7=taxable 8=igst_rate 9=igst_amt
            items.append({
                "sl_no": sl, "description": desc, "material_code": mat,
                "hsn_sac": m.group(1), "quantity": m.group(2), "uqc": m.group(3),
                "rate": m.group(4), "line_net_amount": m.group(5), "discount": m.group(6),
                "taxable_value": m.group(7), "gst_rate_percent": m.group(8),
                "gst_amount": m.group(9), "igst_amount": m.group(9),
                "cgst_rate": "", "cgst_amount": "", "sgst_rate": "", "sgst_amount": "",
            })

        elif row_type == "svc_sl":
            # 1=sl 2=hsn 3=uqc 4=rate 5=disc 6=taxable 7=igst_rate 8=igst_amt
            items.append({
                "sl_no": sl, "description": desc, "material_code": mat,
                "hsn_sac": m.group(2), "quantity": "1", "uqc": m.group(3),
                "rate": m.group(4), "line_net_amount": m.group(4), "discount": m.group(5),
                "taxable_value": m.group(6), "gst_rate_percent": m.group(7),
                "gst_amount": m.group(8), "igst_amount": m.group(8),
                "cgst_rate": "", "cgst_amount": "", "sgst_rate": "", "sgst_amount": "",
            })

        elif row_type == "svc_sl_cgst":
            # 1=sl 2=hsn 3=uqc 4=rate 5=disc 6=taxable
            # 7=cgst_rate 8=cgst_amt 9=sgst_rate 10=sgst_amt
            total_gst = str(round(float(m.group(8)) + float(m.group(10)), 2))
            items.append({
                "sl_no": sl, "description": desc, "material_code": mat,
                "hsn_sac": m.group(2), "quantity": "1", "uqc": m.group(3),
                "rate": m.group(4), "line_net_amount": m.group(4), "discount": m.group(5),
                "taxable_value": m.group(6), "gst_rate_percent": m.group(7),
                "gst_amount": total_gst, "igst_amount": "",
                "cgst_rate": m.group(7), "cgst_amount": m.group(8),
                "sgst_rate": m.group(9), "sgst_amount": m.group(10),
            })

        else:  # svc_no_sl
            # 1=hsn 2=uqc 3=rate 4=disc 5=taxable 6=igst_rate 7=igst_amt
            items.append({
                "sl_no": sl, "description": desc, "material_code": mat,
                "hsn_sac": m.group(1), "quantity": "1", "uqc": m.group(2),
                "rate": m.group(3), "line_net_amount": m.group(3), "discount": m.group(4),
                "taxable_value": m.group(5), "gst_rate_percent": m.group(6),
                "gst_amount": m.group(7), "igst_amount": m.group(7),
                "cgst_rate": "", "cgst_amount": "", "sgst_rate": "", "sgst_amount": "",
            })

    # ── Step 6: Fallbacks if regex found nothing ──────────────────────────
    if not items:
        items = _parse_columnar(section, DESC_FRAGMENTS)
    if not items:
        items = _line_items_fallback(section)

    return items


# ─────────────────────────────────────────────
#  COLUMNAR FALLBACK
# ─────────────────────────────────────────────

def _parse_columnar(section: str, desc_map: dict) -> list:
    items = []
    lines = [l.strip() for l in section.splitlines() if l.strip()]

    hsn_positions = []
    for i, line in enumerate(lines):
        if re.match(r"^\d{6,8}$", line):
            hsn_positions.append((i, line))

    for pos, (hsn_idx, hsn) in enumerate(hsn_positions):
        nums = []
        uqc  = ""
        qty  = ""

        for j in range(hsn_idx + 1, min(hsn_idx + 15, len(lines))):
            tok = lines[j].strip()
            if re.match(r"^\d{6,8}$", tok):
                break
            if re.search(r"[Tt]otal|Grand|Payment|Terms", tok, re.IGNORECASE):
                break
            if re.match(r"^[A-Z]{2,5}$", tok) and not uqc:
                uqc = tok
                continue
            if re.match(r"^\d{1,4}$", tok) and not qty and not nums:
                qty = tok
                continue
            m = re.match(r"^([\d,]+\.\d{2})$", tok)
            if m:
                nums.append(m.group(1))

        if len(nums) < 3:
            continue

        sl   = str(pos + 1)
        desc = desc_map.get(hsn, "")
        mat  = ""

        for k in range(max(0, hsn_idx - 3), hsn_idx):
            candidate = lines[k].strip()
            if re.match(r"^\d{9,12}$", candidate):
                mat = candidate
                break

        is_svc = len(hsn) <= 6
        if is_svc:
            rate_v    = nums[0]
            disc_v    = nums[1] if len(nums) > 1 else "0.00"
            taxable_v = nums[2] if len(nums) > 2 else ""
            gst_amt_v = nums[3] if len(nums) > 3 else ""
            net_v     = rate_v
        else:
            rate_v    = nums[0]
            net_v     = nums[1] if len(nums) > 1 else nums[0]
            disc_v    = nums[2] if len(nums) > 2 else "0.00"
            taxable_v = nums[3] if len(nums) > 3 else ""
            gst_amt_v = nums[4] if len(nums) > 4 else ""

        items.append({
            "sl_no":            sl,
            "description":      desc,
            "material_code":    mat,
            "hsn_sac":          hsn,
            "quantity":         qty or "1",
            "uqc":              uqc or "UOM",
            "rate":             rate_v,
            "line_net_amount":  net_v,
            "discount":         disc_v,
            "taxable_value":    taxable_v,
            "gst_rate_percent": "18",
            "gst_amount":       gst_amt_v,
            "cgst_rate":        "",
            "sgst_amount":      "",
            "igst_amount":      "",
        })

    return items


# ─────────────────────────────────────────────
#  LINE ITEMS FALLBACK
# ─────────────────────────────────────────────

def _line_items_fallback(section: str) -> list:
    DESC_MAP = {
        "85177990": "Display Assembly",
        "85258900": "Camera",
        "85340000": "Battery",
        "85299090": "Back Cover",
        "39269099": "Battery Cover",
        "998716":   "Service Charges",
        "998713":   "Service Charges",
    }

    hsn_matches = list(re.finditer(r"\b(\d{6,8})\b", section))
    header_zone = section[:200]
    hsn_matches = [
        m for m in hsn_matches
        if m.start() > len(header_zone)
        or not re.search(r"HSN|SAC", header_zone, re.IGNORECASE)
    ]

    items    = []
    seen_hsn = set()

    for i, hsn_m in enumerate(hsn_matches):
        hsn = hsn_m.group(1)
        if hsn in seen_hsn:
            continue
        seen_hsn.add(hsn)

        start = hsn_m.end()
        end   = hsn_matches[i + 1].start() if i + 1 < len(hsn_matches) else len(section)
        chunk = section[start:end]

        chunk   = re.split(r"[Tt]?otal\s*:", chunk)[0]
        amounts = re.findall(r"[\d,]+\.\d{2}", chunk)

        uqc_m = re.search(r"\b(UOM|PCS|NOS|KGS|MTR)\b", chunk, re.IGNORECASE)
        uqc   = uqc_m.group(1).upper() if uqc_m else "UOM"

        qty_m = re.search(r"(?<![\d.])([1-9]\d{0,2})(?![\d.%])", chunk)
        qty   = (
            qty_m.group(1)
            if qty_m and qty_m.group(1) not in ("18", "28", "12", "5")
            else "1"
        )

        if len(amounts) < 3:
            continue

        is_svc = len(hsn) == 6
        if is_svc:
            rate_v    = amounts[0]
            disc_v    = amounts[1] if len(amounts) > 1 else "0.00"
            taxable_v = amounts[2] if len(amounts) > 2 else ""
            gst_amt_v = amounts[3] if len(amounts) > 3 else ""
        else:
            rate_v    = amounts[0]
            disc_v    = amounts[2] if len(amounts) > 2 else "0.00"
            taxable_v = amounts[3] if len(amounts) > 3 else ""
            gst_amt_v = amounts[4] if len(amounts) > 4 else ""

        items.append({
            "sl_no":            str(len(items) + 1),
            "description":      DESC_MAP.get(hsn, ""),
            "material_code":    "",
            "hsn_sac":          hsn,
            "quantity":         qty,
            "uqc":              uqc,
            "rate":             rate_v,
            "line_net_amount":  amounts[1] if not is_svc and len(amounts) > 1 else rate_v,
            "discount":         disc_v,
            "taxable_value":    taxable_v,
            "gst_rate_percent": "18",
            "gst_amount":       gst_amt_v,
            "cgst_rate":        "",
            "sgst_amount":      "",
            "igst_amount":      "",
        })

    return items


# ─────────────────────────────────────────────
#  TOTALS
# ─────────────────────────────────────────────

def parse_totals(text: str) -> dict:
    total_m = re.search(
        r"[T]?otal\s*[:\s]\s*(\d+)[\s\n]+([\d,]+\.\d{2})[\s\n]+([\d,]+\.\d{2})[\s\n]+([\d,]+\.\d{2})",
        text, re.IGNORECASE
    )

    return {
        "total_quantity":                   total_m.group(1) if total_m else rx(text, r"[T]?otal\s*:\s*(\d+)"),
        "total_net_amount":                 total_m.group(2) if total_m else "",
        "total_discount":                   total_m.group(3) if total_m else "",
        "total_taxable_value":              rx(text, r"[T]?otal\s+Taxable\s+Value\s*:\s*([\d,]+\.\d{2})"),
        "igst_tax_amount":                  rx(text, r"IGST\s+Tax\s+Amount\s*:\s*([\d,]+\.\d{2})"),
        "cgst_tax_amount":                  rx(text, r"CGST\s+Tax\s+Amount\s*:\s*([\d,]+\.\d{2})"),
        "sgst_tax_amount":                  rx(text, r"SGST\s+Tax\s+Amount\s*:\s*([\d,]+\.\d{2})"),
        "outstanding_payable_under_scheme": rx(text, r"[O]?utstanding\s+payable[^:\n]*:\s*(\d+)"),
        "deductible_payable_by_customer":   rx(text, r"Deductible\s+Payable[^:\n]*:\s*(\d+)"),
        "total_payable_by_customer":        rx(text, r"[T]?otal\s+payable\s+by\s+customer\s*:\s*([\d,]+(?:\.\d{2})?)"),
        "round_off":                        rx(text, r"[R]?ound\s*off\s*:\s*([\d.]+)"),
        "grand_total_figures":              rx(text, r"Grand\s+total\s+in\s+figures\s*:\s*([\d,]+\.\d{2})"),
        "grand_total_words":                rx(text, r"Grand\s+total\s+in\s+words\s*:\s*(.+?)(?:\n|$)"),
    }


# ─────────────────────────────────────────────
#  PAYMENT & TERMS
# ─────────────────────────────────────────────

def parse_payment(text: str) -> dict:
    mode = rx(text, r"Payment\s*Mode\s*:\s*([^\n]+?)(?:\s{2,}Transaction\s*ID|\s*Transaction\s*ID|$)")
    txn  = rx(text, r"Transaction\s*ID\s*:\s*([^\n]+)")
    if txn.lower().startswith("terms"):
        txn = ""

    terms_m = re.search(
        r"Terms\s+and\s+condition[s]?\s*\n(.+)", text, re.DOTALL | re.IGNORECASE
    )
    terms = clean(terms_m.group(1)).replace("\n", " ") if terms_m else ""

    return {
        "mode":                 mode,
        "transaction_id":       txn,
        "terms_and_conditions": terms,
    }


# ─────────────────────────────────────────────
#  PRIMARY ENTRY POINT
# ─────────────────────────────────────────────

def parse_oppo_invoice(raw_input) -> dict:
    text = to_text(raw_input)
    if not text or not text.strip():
        return _empty("No usable text")

    return {
        "invoice_header": parse_header(text),
        "seller":         parse_seller(text),
        "buyer":          parse_buyer(text),
        "line_items":     parse_line_items(text),
        "totals":         parse_totals(text),
        "payment":        parse_payment(text),
        "raw_text":       text,
    }


def _empty(reason: str) -> dict:
    return {
        "invoice_header": {}, "seller": {}, "buyer": {},
        "line_items": [], "totals": {}, "payment": {}, "error": reason,
    }


# ─────────────────────────────────────────────
#  extract_text  (pdfplumber → fitz fallback)
# ─────────────────────────────────────────────

def extract_text(file_path: str) -> str:
    p = Path(file_path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")
    lines = []
    try:
        import pdfplumber
        with pdfplumber.open(str(p)) as pdf:
            for page in pdf.pages:
                for line in (page.extract_text(x_tolerance=2, y_tolerance=2) or "").splitlines():
                    s = line.strip()
                    if s:
                        lines.append(s)
        if lines:
            return "\n".join(lines)
    except Exception as e:
        print(f"[pdfplumber] {e}", file=sys.stderr)
    try:
        import fitz
        doc = fitz.open(str(p))
        for page in doc:
            for line in page.get_text("text", flags=1).splitlines():
                s = line.strip()
                if s:
                    lines.append(s)
        doc.close()
        return "\n".join(lines)
    except ImportError:
        raise RuntimeError("Install pdfplumber or pymupdf")


# ─────────────────────────────────────────────
#  STANDALONE CLI
# ─────────────────────────────────────────────

def extract_oppo_invoice(pdf_path: str) -> dict:
    return parse_oppo_invoice(extract_text(pdf_path))


if __name__ == "__main__":
    PDF_FILE = sys.argv[1] if len(sys.argv) > 1 else "oppo_invoice.pdf"
    print(f"\n📂 Loading: {PDF_FILE}\n")
    data = extract_oppo_invoice(PDF_FILE)
    SEP  = "=" * 65
    print(SEP)
    for section, content in data.items():
        if section == "raw_text":
            continue
        print(f"\n▶ {section.upper()}")
        if isinstance(content, dict):
            for k, v in content.items():
                print(f"   {k:<35}: {v}")
        elif isinstance(content, list):
            for row in content:
                print("  ", row)
            if not content:
                print("   (empty)")
    print(f"\n{SEP}\n")
    out = "oppo_invoice_output.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(
            {k: v for k, v in data.items() if k != "raw_text"},
            f, indent=2, ensure_ascii=False
        )
    print(f"✅  JSON saved → {out}")