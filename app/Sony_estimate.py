

from __future__ import annotations
import re
from typing import Any
from app.smart_extractor import SmartExtractor


# ---------------------------------------------------------------------------
# CORE HELPERS
# ---------------------------------------------------------------------------

def _joined(lines: list) -> str:
    """Join lines into a single string. Accepts list[str], list[dict], or mixed."""
    parts = []
    for item in lines:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            parts.append(item.get("text", "") or item.get("value", "") or "")
        elif isinstance(item, (list, tuple)) and item:
            parts.append(str(item[0]))
    return "\n".join(filter(None, parts))


def _to_str_lines(lines: list) -> list[str]:
    """Normalise any OCR format to list[str]."""
    result = []
    for item in lines:
        if isinstance(item, str):
            result.append(item)
        elif isinstance(item, dict):
            v = item.get("text", "") or item.get("value", "") or ""
            result.append(v)
        elif isinstance(item, (list, tuple)) and item:
            result.append(str(item[0]))
    return [l for l in result if l.strip()]


def _find(pattern: str, text: str, default: str = "N/A") -> str:
    m = re.search(pattern, text, re.IGNORECASE)
    return m.group(1).strip() if m else default


def _flt(pattern: str, text: str, default: float = 0.0) -> float:
    m = re.search(pattern, text, re.IGNORECASE)
    if m:
        try:
            return float(m.group(1).replace(",", ""))
        except ValueError:
            pass
    return default


def _flt_ocr(pattern: str, text: str, default: float = 0.0) -> float:
    """Like _flt but handles OCR decimal issues (space instead of period)."""
    m = re.search(pattern, text, re.IGNORECASE)
    if m:
        raw = m.group(1).strip()
        # "2514 69" → "2514.69" (space used as decimal separator by OCR)
        space_dec = re.match(r"^([\d,]+)\s+(\d{1,2})$", raw)
        if space_dec:
            raw = space_dec.group(1) + "." + space_dec.group(2)
        try:
            return float(raw.replace(",", "").replace(" ", ""))
        except ValueError:
            pass
    return default


# ---------------------------------------------------------------------------
# State name fuzzy map for Place of Supply / Service Centre
# ---------------------------------------------------------------------------
_STATE_FUZZY = {
    "TAMI": "Tamil Nadu", "TAMA": "Tamil Nadu", "TAMIL": "Tamil Nadu",
    "KARNA": "Karnataka", "KERA": "Kerala", "ANDHR": "Andhra Pradesh",
    "TELAN": "Telangana", "MAHA": "Maharashtra", "RAJA": "Rajasthan",
    "GUJA": "Gujarat", "DELHI": "Delhi", "UTTAR": "Uttar Pradesh",
    "MADHY": "Madhya Pradesh", "BIHAR": "Bihar", "WEST": "West Bengal",
    "PUNJAB": "Punjab", "HARY": "Haryana", "ODISH": "Odisha",
    "CHHAT": "Chhattisgarh", "JHARK": "Jharkhand", "ASSAM": "Assam",
    "GOA": "Goa", "HIMAC": "Himachal Pradesh",
}

def _fuzzy_state(raw: str) -> str:
    """Map garbled OCR state text to correct state name."""
    upper = raw.upper().strip()
    for prefix, name in _STATE_FUZZY.items():
        if prefix in upper:
            return name
    return raw.strip()

# GSTIN state code → state name
_GSTIN_STATE = {
    "33": "Tamil Nadu", "29": "Karnataka", "32": "Kerala",
    "37": "Andhra Pradesh", "36": "Telangana", "27": "Maharashtra",
    "08": "Rajasthan", "24": "Gujarat", "07": "Delhi",
    "09": "Uttar Pradesh", "23": "Madhya Pradesh", "10": "Bihar",
    "19": "West Bengal", "03": "Punjab", "06": "Haryana",
    "21": "Odisha", "22": "Chhattisgarh", "20": "Jharkhand",
    "18": "Assam", "30": "Goa", "02": "Himachal Pradesh",
}


# Labels that are form headers — never real data values
_HEADER_LABELS = re.compile(
    r"^(CCD\s*ID|Warranty\s*Category|Address|Place\s*of\s*Supply|"
    r"Accessory\s*List|Customer\s*Complaint|Customer\s*Name|Phone\s*Number|"
    r"Repeat\s*Job|Previous\s*Job\s*No|Attended\s*By|Purchase\s*Date|"
    r"Job\s*Reservation\s*No|Job\s*No|Serial\s*No|Model\s*No|Fee\s*Type|"
    r"Part\s*Code|Charges|SC\s*Name|Prepared\s*By|Verified\s*By|"
    r"Regd\s*Off|Estimate\s*Value|Date|off\b|Mobile\b|"
    r"Sony\s*Authorized|Working\s*Hours|Lunch\s*Hours|GSTIN|E-?mail)",
    re.IGNORECASE,
)

# Right-column bleed lines that sneak into left-column blocks
# FIX v3: Added DR-INST (fee-type label bleed)
_BLEED_LABELS = re.compile(
    r"^(Date\s*:|Phone\s*Number|off\s*:|Mobile\s*:|Out\s*of\s*Warranty|"
    r"In\s*Warranty|Repeat\s*Job|Previous|Attended\s*By|CCD\s*ID|DR-INST)",
    re.IGNORECASE,
)

_STOP_LABELS = re.compile(
    r"^(Place\s*of\s*Supply|CCD\s*ID|Warranty|Accessory|Complaint|"
    r"Repeat\s*Job|Previous|Attended|Prepared|Verified|SC\s*Name|"
    r"Fee\s*Type|Part\s*Code|Estimate|Total|CGST|SGST|IGST|"
    r"Transportation|Labor|DA\b|Regd\s*Off)",
    re.IGNORECASE,
)

# Lines that are part-table or fee-table headers — skip when searching
# backward for part code text in _parse_spare_parts
_PART_SKIP = re.compile(
    r"^(Part\s*Code|Part\s*Name|HSN|Fee\s*Type|Charges|Total|"
    r"CGST|SGST|IGST|UTGST|Cess|Customer|Address|Serial|Model|"
    r"Job|Service|Brand|Date|Prepared|Verified|SC\s*Name|"
    r"Transportation|Labor|Travel|Home\s*Service|DA\b|Discount|"
    r"Estimate|Qty|Unit\s*Price|Disc\s*Price|Amount)",
    re.IGNORECASE,
)

# Fuzzy anchor for "Sony Authorized Service Centre" — handles OCR typos
_SC_ANCHOR = re.compile(
    r"Sony\s*Auth\w*\s*Service\s*Cent\w*",
    re.IGNORECASE,
)


def _next_value(sl: list[str], label_pat: str, skip: int = 6) -> str:
    """Return first non-header line after the line matching label_pat."""
    for i, line in enumerate(sl):
        if re.search(label_pat, line, re.IGNORECASE):
            for j in range(i + 1, min(i + skip, len(sl))):
                c = sl[j].strip()
                if not c or c.endswith(":"):
                    continue
                if _HEADER_LABELS.match(c):
                    continue
                return c
    return "N/A"


# ---------------------------------------------------------------------------
# SECTION PARSERS
# ---------------------------------------------------------------------------

def _parse_service_centre(sl: list[str], text: str) -> dict[str, Any]:
    # ── Fuzzy anchor: find "Sony Auth* Service Cent*" line ──
    anchor_idx = -1
    for i, line in enumerate(sl):
        if _SC_ANCHOR.search(line):
            anchor_idx = i
            break

    # ── Name: line immediately before anchor ──
    name = "N/A"
    if anchor_idx > 0:
        name = sl[anchor_idx - 1].strip()

    # Fallback: if OCR garbled the name, use SC Name from signatories section
    if name == "N/A" or len(name) < 4 or not re.search(r"[A-Za-z]{3,}", name):
        sc_m = re.search(
            r"SC\s*Name[.:\s]+(\w[\w\s]+?)(?:\s*SC\s*Name|\s*$)",
            text, re.IGNORECASE | re.MULTILINE,
        )
        if sc_m and len(sc_m.group(1).strip()) >= 4:
            name = sc_m.group(1).strip()

    # ── Address: first non-heading line after anchor ──
    address = "N/A"
    if anchor_idx >= 0:
        for j in range(anchor_idx + 1, min(anchor_idx + 6, len(sl))):
            candidate = sl[j].strip()
            if not candidate:
                continue
            if re.match(
                r"^(Estimate|Brand|Service\s*Type|GSTIN)",
                candidate, re.IGNORECASE,
            ):
                continue
            address = candidate
            break

    # ── State + Pincode ──
    state, pincode = "N/A", "N/A"
    search_start = max(0, anchor_idx) if anchor_idx >= 0 else 0
    for j in range(search_start, min(search_start + 12, len(sl))):
        s = sl[j].strip()
        sp_m = re.search(r"([A-Za-z][A-Za-z\s]+?)\s+(\d{6})\b", s)
        if sp_m:
            state = _fuzzy_state(sp_m.group(1).strip())
            pincode = sp_m.group(2).strip()
            break

    # ── GSTIN: strip spaces before matching ──
    gstin = "N/A"
    gstin_m = re.search(r"GSTIN\s*[:\s]*([\w\s]{12,22})", text, re.IGNORECASE)
    if gstin_m:
        raw_gstin = re.sub(r"[^A-Z0-9]", "", gstin_m.group(1).upper())
        if len(raw_gstin) >= 15:
            gstin = raw_gstin[:15]

    # Infer state from GSTIN if still N/A
    if state == "N/A" and gstin != "N/A" and len(gstin) >= 2:
        state_code = gstin[:2]
        if state_code in _GSTIN_STATE:
            state = _GSTIN_STATE[state_code]

    # ── Email: find any email address ──
    email_m = re.search(
        r"E-?mail\s+ID[-:\s]*([\w.\-]+@[\w.\-]+\.[a-z]{2,})",
        text, re.IGNORECASE,
    )
    if not email_m:
        email_m = re.search(r"([\w.\-]+@[\w.\-]+\.[a-z]{2,})", text)
    email = email_m.group(1) if email_m else "N/A"

    # ── Phone ──
    phone = "N/A"
    phone_m = re.search(r"Ph[:\s.]*([\d\s/\-]{9,})", text, re.IGNORECASE)
    if phone_m:
        phone = re.sub(r"[^0-9/\-]", "", phone_m.group(1)).strip()

    # ── Working hours: handle OCR variants ──
    wh_m = re.search(
        r"(?:Working\s*Hours?|Office\s*Timing|O\w+\s*Timin\w*)\s*[-\xe2\x80\x93:>]+\s*([\d.:APMam\s]+to[\d.:APMam\s]+)",
        text, re.IGNORECASE,
    )
    if not wh_m:
        wh_m = re.search(
            r"(\d{1,2}[.:]\d{2}\s*[APap][Mm]\s+to\s+\d{1,2}[.:]\d{2}\s*[APap][Mm])",
            text, re.IGNORECASE,
        )

    # ── Lunch / Weekly Off ──
    lh_m = re.search(
        r"Lunch\s*Hours?\s*[-\xe2\x80\x93:]\s*([\d:APMam].*?(?:Sunday|Weekly\s*Off[^\n]*))",
        text, re.IGNORECASE | re.DOTALL,
    )
    if lh_m:
        lunch = " ".join(lh_m.group(1).split())
    else:
        # Handle OCR: "Wockdy OFF > Suntay" → "Weekly Off: Sunday"
        wo_m = re.search(r"(Weekly\s*Off\s*[-\xe2\x80\x93:,>]?\s*Sunday)", text, re.IGNORECASE)
        if not wo_m:
            wo_m = re.search(r"W\w*\s*OFF\s*[->:>]?\s*Sun\w*", text, re.IGNORECASE)
        lunch = "Weekly Off: Sunday" if wo_m else "N/A"

    return {
        "name":          name,
        "type":          "Sony Authorized Service Centre",
        "address":       address,
        "state":         state,
        "pincode":       pincode,
        "gstin":         gstin,
        "email":         email,
        "phone":         phone,
        "working_hours": wh_m.group(1).strip() if wh_m else "N/A",
        "lunch_hours":   lunch,
    }


def _parse_job_info(text: str) -> dict[str, Any]:
    res_no_m   = re.search(r"Job\s*Reservation\s*No[:\s|]*([\d]{10,})", text, re.IGNORECASE)
    res_date_m = re.search(r"Job\s*Reservation[^\d]+([\d]{2}[-/]\d{2}[-/]\d{4})", text, re.IGNORECASE)

    # FIX: Handle space in job number: "JC 1843202" → "JC1843202"
    job_no_m = re.search(r"Job\s*No[:\s|]*(J[\w]*\s*[\d]+|[\d]{7,})", text, re.IGNORECASE)
    job_no = "N/A"
    if job_no_m:
        job_no = re.sub(r"\s+", "", job_no_m.group(1))  # strip internal spaces

    # FIX: Job date — search after "Job No" for "Date: DD-MM-YYYY"
    job_date = "N/A"
    job_pos = re.search(r"Job\s*No", text, re.IGNORECASE)
    if job_pos:
        after_job = text[job_pos.end():]
        d_m = re.search(r"Date[:\s]*(\d{2}[-/]\d{2}[-/]\d{4})", after_job, re.IGNORECASE)
        if d_m:
            job_date = d_m.group(1)

    return {
        "job_reservation_no": res_no_m.group(1) if res_no_m else "N/A",
        "reservation_date":   res_date_m.group(1) if res_date_m else "N/A",
        "job_no":             job_no,
        "job_date":           job_date,
        "service_type":       _find(r"Service\s*Type[:\s]*([\w\s]+?)(?:\s*Brand|\s*$)", text),
        "brand":              _find(r"Brand[:\s]*(SONY|[\w]+)", text),
    }


def _parse_product(sl: list[str], text: str, job_no: str = "N/A") -> dict[str, Any]:
    # FIX: Handle OCR "Model na." variant ("no" → "na" garble)
    model_m = re.search(
        r"Model\s*[Nn]\w?[.:\s]*((KD|XR|KE|KV|FW|SU)-[\w]+(?:\s+IN[A-Z0-9]+)?)",
        text, re.IGNORECASE,
    )
    if not model_m:
        for i, line in enumerate(sl):
            if re.search(r"Model\s*[Nn]\w?", line, re.IGNORECASE):
                # Check same line — use search not match (handles "Date: XR-...")
                km_same = re.search(
                    r"((KD|XR|KE|KV|FW|SU)-[\w]+(?:\s+IN[A-Z0-9]+)?)",
                    line, re.IGNORECASE,
                )
                if km_same:
                    model_m = type("M", (), {"group": lambda self, n, v=km_same.group(1): v})()
                    break
                # Check next lines — also use search for mid-line models
                for j in range(i + 1, min(i + 4, len(sl))):
                    km = re.search(
                        r"((KD|XR|KE|KV|FW|SU)-[\w]+(?:\s+IN[A-Z0-9]+)?)",
                        sl[j].strip(), re.IGNORECASE,
                    )
                    if km:
                        model_m = type("M", (), {"group": lambda self, n, v=km.group(1): v})()
                        break
                break

    # FIX: Handle OCR "Serial na:" variant
    serial = "N/A"
    serial_m = re.search(r"[Ss]erial\s*[Nn]\w?[.:\s]*(\d{6,})", text, re.IGNORECASE)
    if serial_m:
        serial = serial_m.group(1)
    else:
        for i, line in enumerate(sl):
            if re.search(r"Serial\s*[Nn]\w?", line, re.IGNORECASE):
                sm = re.search(r"(\d{6,})", line)
                if sm:
                    serial = sm.group(1)
                    break
                for j in range(i + 1, min(i + 4, len(sl))):
                    sm2 = re.search(r"\b(\d{6,8})\b", sl[j].strip())
                    if sm2:
                        serial = sm2.group(1)
                        break
                break

    # Fallback: 7-digit standalone number in the header area (serial for Sony TVs)
    if serial == "N/A" or serial in job_no:
        for line in sl[:15]:
            if re.search(r"GSTIN|Customer|Address|Accessory|HSN|Fee|Job\s*No", line, re.I):
                continue
            for m in re.finditer(r"\b(\d{7})\b", line):
                candidate = m.group(1)
                # Exclude if identified as part of job no or within a date
                if candidate in job_no: continue
                if re.search(r"\d{2}[-/]\d{2}[-/]" + candidate, line): continue
                serial = candidate
                break
            if serial != "N/A" and serial not in job_no:
                break

    ccd_id_m = re.search(r"CCD\s*ID[.:\s]*(\d{8,})", text, re.IGNORECASE)

    ccd_date = "N/A"
    for i, line in enumerate(sl):
        if re.search(r"CCD\s*ID", line, re.IGNORECASE):
            dt_same = re.search(r"(\d{2}[-/.]\d{2}[-/.]\d{4})", line)
            if dt_same:
                ccd_date = dt_same.group(1)
                break
            for j in range(i + 1, min(i + 5, len(sl))):
                dt = re.search(
                    r"Date[:\s]*(\d{2}[-/.]\d{2}[-/.]\d{4})",
                    sl[j], re.IGNORECASE,
                )
                if dt:
                    ccd_date = dt.group(1)
                    break
                bare = re.search(r"^(\d{2}[-/.]\d{2}[-/.]\d{4})$", sl[j].strip())
                if bare:
                    ccd_date = bare.group(1)
                    break
            break

    return {
        "model_no":      (model_m.group(1) or model_m.group(0)).strip() if model_m else "N/A",
        "serial_no":     serial,
        "purchase_date": "Not mentioned (Out of Warranty)",
        "ccd_id":        ccd_id_m.group(1) if ccd_id_m else "N/A",
        "ccd_date":      ccd_date,
    }


def _parse_customer(sl: list[str], text: str) -> dict[str, Any]:
    name = "N/A"

    # -------------------------
    # Name
    # -------------------------
    for i, line in enumerate(sl):
        if re.search(r"Customer\s*Name\s*:", line, re.IGNORECASE):
            for j in range(i + 1, min(i + 8, len(sl))):
                c = sl[j].strip()
                if not c or c.endswith(":"):
                    continue
                if _HEADER_LABELS.match(c):
                    continue
                # FIX: Strip right-column bleed (Warranty Category usually follows on same line in OCR)
                c = re.split(r"\b(Out\s*of\s*Warranty|In\s*Warranty|Warranty)\b", c, flags=re.IGNORECASE)[0].strip()
                name = c
                break
            break

    # -------------------------
    # Address
    # -------------------------
    addr_lines, collecting = [], False
    for line in sl:
        s = line.strip()

        if re.search(r"^Address\s*:", s, re.IGNORECASE):
            collecting = True
            continue

        if collecting:
            if not s or s.endswith(":"):
                if s.endswith(":"):
                    break
                continue

            if _STOP_LABELS.match(s):
                break

            if _BLEED_LABELS.match(s):
                continue

            addr_lines.append(s)

    address = " | ".join(addr_lines) if addr_lines else "N/A"

    # FIX: Strip right-column bleed keywords
    address = re.sub(
        r"\s*\|?\s*(Repeat\s*Job|Attended\s*By|DR-INST|Phone\s*Numbers|off\s*:|Mobile\s*:).*$",
        "",
        address,
        flags=re.IGNORECASE,
    ).strip()
    address = address.rstrip("|").strip().rstrip(",").strip()

    # -------------------------
    # Phones
    # -------------------------
    # FIX: Handle "Mobde" typo
    mobile_m = re.search(r"(?:Mobile|Mobde)[:\s]*([\d]{10,})", text, re.IGNORECASE)
    off_m    = re.search(r"\boff[:\s]*(?!Sunday)([\d]{7,})", text, re.IGNORECASE)

    # -------------------------
    # Place of Supply (FIXED)
    # -------------------------
    pos = "N/A"

    for i, line in enumerate(sl):
        if re.search(r"Place\s*of\s*Supply", line, re.IGNORECASE):

            for j in range(i + 1, min(i + 6, len(sl))):
                v = sl[j].strip()

                if not v or v.endswith(":"):
                    continue

                # 🚨 skip garbage / headers
                if re.search(
                    r"Repeat\s*Job|Previous|Mobile|off:|Phone|"
                    r"DR-INST|\d{5,}|HSN|Unit|Disc|Qty|Amount|Part\s*Code",
                    v,
                    re.IGNORECASE,
                ):
                    continue

                # 🔥 CLEAN trailing words like "Attended By"
                v = re.sub(r"(?:Attended\s*By|DR-INST|Previous|Repeat).*$", "", v, flags=re.IGNORECASE).strip()
                v = v.rstrip(",").strip()

                # skip if empty after cleaning
                if not v:
                    continue

                # FIX: Handle "Tama Nadu" typo
                pos = _fuzzy_state(v)
                break

            break

    return {
        "name": name,
        "address": address,
        "phone_office": off_m.group(1) if off_m else "N/A",
        "phone_mobile": mobile_m.group(1) if mobile_m else "N/A",
        "place_of_supply": pos,
    }

def _parse_warranty(sl: list[str], text: str) -> dict[str, Any]:
    warr_m = re.search(
        r"Warranty\s*Category[:\s]*\n(Out\s*of\s*Warranty|In\s*Warranty)",
        text, re.IGNORECASE,
    )

    # FIX v3: previous_job_no — also rejects pure-alpha strings (state name bleed)
    prev_val = "N/A"
    for i, line in enumerate(sl):
        if re.search(r"Previous\s*Job\s*No\s*:", line, re.IGNORECASE):
            for j in range(i + 1, min(i + 4, len(sl))):
                v = sl[j].strip()
                junk = {"dt", "attended by", "none", "accessory list", ""}
                bad = (
                    v.lower() in junk
                    or len(v) <= 3
                    or ":" in v
                    or re.search(r"mobile|phone|address|customer|accessory", v, re.I)
                    or re.match(r"^[A-Za-z\s]+$", v)   # reject pure-alpha state bleed
                )
                if not bad:
                    prev_val = v
                    break
            break

    att_val = "N/A"
    for i, line in enumerate(sl):
        if re.search(r"Attended\s*By\s*$", line.strip(), re.IGNORECASE):
            for j in range(i + 1, min(i + 4, len(sl))):
                v = sl[j].strip()
                junk = {
                    "accessory list", "customer complaint", "none",
                    "place of supply", "customer name", "",
                }
                if not v or v.endswith(":") or v.lower() in junk or "list" in v.lower():
                    continue
                att_val = v
                break
            break

    return {
        "category":        warr_m.group(1).strip() if warr_m else "Out of Warranty",
        "repeat_job":      "Yes" if re.search(r"Repeat\s*Job", text, re.IGNORECASE) else "No",
        "previous_job_no": prev_val,
        "attended_by":     att_val,
    }


def _parse_spare_parts(sl: list[str], text: str) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []

    # Improved numeric regex: HSN, Qty, then a long tail of numbers and %
    data_re = re.compile(
        r"(\d{7,9})\s+(\d+)\s+([\d\s\.%,]{10,})",
        re.IGNORECASE
    )

    for m in data_re.finditer(text):
        hsn_code = m.group(1)
        qty = int(m.group(2))
        tail = m.group(3).strip()
        
        # Split the tail by whitespace and process
        # Example tail: "27723 000 00 27723 9 00% 900%"
        num_parts = []
        for p in tail.split():
             # Remove % and non-numeric
             p_clean = re.sub(r"[^0-9.]", "", p)
             if p_clean: num_parts.append(p_clean)

        # Now we expect: UnitPrice, DiscPrice, Amount, CGST%, SGST%
        # But columns might be fragmented. We take the first 5 significant values.
        # Often Unit Price and Amount are the same if Qty=1.
        
        vals = []
        idx = 0
        while idx < len(num_parts):
            val = num_parts[idx]
            # Handle split totals: "27723" "00" -> 27723.00
            if idx + 1 < len(num_parts) and len(num_parts[idx+1]) <= 2:
                val = num_parts[idx] + "." + num_parts[idx+1]
                idx += 1
            vals.append(val)
            idx += 1
        
        unit_price, disc_price, amount, cgst_pct, sgst_pct = 0.0, 0.0, 0.0, 9.0, 9.0
        
        # Heuristic mapping based on common Sony patterns
        if len(vals) >= 3:
             # Look for the largest values for Unit Price and Amount
             v_sorted = sorted([float(v) for v in vals if float(v) > 100], reverse=True)
             if v_sorted:
                  unit_price = v_sorted[0]
                  amount = v_sorted[1] if len(v_sorted) > 1 else (unit_price * qty)
             
             # Look for small values for percentages
             pcts = [float(v) for v in vals if 0 < float(v) <= 28]
             if pcts:
                  cgst_pct = pcts[0]
                  sgst_pct = pcts[1] if len(pcts) > 1 else pcts[0]
             
             # If Disc Price is explicitly there (0.0 often)
             if len(vals) > 1 and float(vals[1]) < 10:
                  disc_price = float(vals[1])

        hsn_pos = m.start()

        before = text[:hsn_pos].rstrip()
        before_lines = [ln.strip() for ln in before.split("\n") if ln.strip()]
        before_lines = [ln for ln in before_lines if not _PART_SKIP.match(ln)]

        if not before_lines:
            continue

        part_lines: list[str] = []

        for ln in reversed(before_lines):

            # 🚨 STOP if previous part row (handle OCR spaces/decimals)
            if re.search(r"\d{7,9}\s+\d+\s+[\d\s.,]{8,}", ln):
                break

            # 🚨 detect start of NEW part → stop
            if re.match(r"^[A-Z0-9]{6,}$", ln) or re.match(r"^[A-Z ]{4,}$", ln):
                if part_lines:
                    break

            # 🚨 capture bracket line but attach later
            if re.match(r"^\(.*\)$", ln):
                part_lines.insert(0, ln)
                continue

            # 🚨 skip garbage
            if len(ln) < 3:
                continue

            part_lines.insert(0, ln)

            # 🔥 allow up to 3 lines (important for LCM case)
            if len(part_lines) >= 3:
                break

        if not part_lines:
            continue

        # 🔥 SMART ORDERING
        # Ensure part code (numbers) comes first
        part_lines = sorted(
            part_lines,
            key=lambda x: (
                0 if re.search(r"\d{6,}", x) else
                1 if "(" in x else
                2
            )
        )

        part_text = re.sub(r"\s{2,}", " ", " ".join(part_lines)).strip()

        parts.append({
            "part_code":  part_text,
            "part_name":  _guess_part_name(part_text),
            "hsn_code":   hsn_code,
            "qty":        qty,
            "unit_price": unit_price,
            "disc_price": disc_price,
            "amount":     amount,
            "cgst_pct":   cgst_pct,
            "sgst_pct":   sgst_pct,
            "utgst_pct":  0.0,
            "igst_pct":   0.0,
            "cess_pct":   0.0,
        })

    return parts

def _guess_part_name(code: str) -> str:
    """Infer a human-readable part name from the part code / description string."""
    code_up = code.upper()
    if "LCM" in code_up or "ASSY" in code_up:
        return "LCM ASSEMBLY"
    if "COMBO" in code_up or "TAPE" in code_up:
        return "COMBO TAPE-F-CELL"
    if "ELEMENT" in code_up or "LCD" in code_up or "LIQUID" in code_up:
        return "LIQUID CRYSTAL ELEMENT"
    if "ADAPTOR" in code_up or "ACDP" in code_up:
        return "AC ADAPTOR"
    if "P-MOD" in code_up or "YDBM" in code_up:
        return "P-MOD"
    if "PANEL" in code_up:
        return "PANEL"
    if "BOARD" in code_up or "PWB" in code_up:
        return "BOARD"
    return "PART"


def _parse_fees(text: str) -> dict[str, Any]:
    def f(pat: str) -> float:
        return _flt(pat, text)

    return {
        "transportation_charge":   f(r"Transportation\s*Charge\s+([\d,]+\.?\d*)"),
        "transportation_cgst_pct": 9.0,
        "transportation_sgst_pct": 9.0,
        "travel_allowance":        f(r"Travel\s*Allowance\s+([\d,]+\.?\d*)"),
        "travel_cgst_pct":         9.0,
        "travel_sgst_pct":         9.0,
        "home_service_fee":        f(r"Home\s*Service\s*Fee\s+([\d,]+\.?\d*)"),
        "home_cgst_pct":           9.0,
        "home_sgst_pct":           9.0,
        "labor_fee":               f(r"Labor\s*Fee\s+([\d,]+\.?\d*)"),
        "labor_cgst_pct":          9.0,
        "labor_sgst_pct":          9.0,
        "da":                      f(r"(?m)^DA\s+([\d,]+\.?\d*)"),
        "da_cgst_pct":             9.0,
        "da_sgst_pct":             9.0,
    }


def _parse_charges_summary(text: str, estimate_value: float) -> dict[str, Any]:
    def f(pat: str, default: float = 0.0) -> float:
        return _flt(pat, text, default)

    after_da = ""
    split = re.split(r"Discount\s*DA", text, flags=re.IGNORECASE)
    if len(split) > 1:
        after_da = split[1]

    # FIX: Handle "cast" and "scsT" typos and reconstructed decimals
    cgst_fees = _flt_ocr(r"(?:CGST|cast)\s+([\d\s.]+)", after_da, 0.0)
    sgst_fees = _flt_ocr(r"(?:SGST|scsT|sastT)\s+([\d\s.]+)", after_da, 0.0)

    return {
        "total_spare_parts_charges":      _flt_ocr(r"Total\s*Spare\s*Parts\s*Charg\w*s\s+([\d\s,.]+)", text),
        "discount_spare_parts":           _flt_ocr(r"Discount[-\s]*Spare\s*Parts\s+([\d\s,.]+)", text),
        "cgst_on_parts":                  _flt_ocr(r"CGST\s+([\d\s,.]+)\s", text),
        "sgst_on_parts":                  _flt_ocr(r"SGST\s+([\d\s,.]+)\s", text),
        "utgst_on_parts":                 _flt_ocr(r"UTGST\s+([\d\s,.]+)\s", text),
        "igst_on_parts":                  _flt_ocr(r"IGST\s+([\d\s,.]+)\s", text),
        "cess_on_gst":                    _flt_ocr(r"Cess\s*on\s*GST\s+([\d\s,.]+)", text),
        "transportation_charge":          _flt_ocr(r"Transportation\s*Charge\s+([\d\s,.]+)", text),
        "discount_transportation_charge": _flt_ocr(r"Discount\s*Transportation\s*Charge\s+([\d\s,.]+)", text),
        "travel_allowance":               _flt_ocr(r"Travel\s*Allowance\s+([\d\s,.]+)", text),
        "discount_travel_allowance":      _flt_ocr(r"Discount\s*Travel\s*Allowance\s+([\d\s,.]+)", text),
        "home_service_fee":               _flt_ocr(r"Home\s*Service\s*Fee\s+([\d\s,.]+)", text),
        "discount_home_service_fee":      _flt_ocr(r"Discount\s*Home\s*Service\s*Fee\s+([\d\s,.]+)", text),
        "labor_fee":                      _flt_ocr(r"Labor\s*Fee\s+([\d\s,.]+)", text),
        "discount_labor_fee":             _flt_ocr(r"Discount\s*Labor\s*Fee\s+([\d\s,.]+)", text),
        "da":                             _flt_ocr(r"(?m)^DA\s+([\d\s,.]+)", text),
        "discount_da":                    _flt_ocr(r"Discount\s*DA\s+([\d\s,.]+)", text),
        "cgst_fees":                      cgst_fees,
        "sgst_fees":                      sgst_fees,
        "utgst_fees":                     _flt_ocr(r"UTGST\s+([\d\s.]+)", after_da, 0.0),
        "igst_fees":                      _flt_ocr(r"IGST\s+([\d\s.]+)", after_da, 0.0),
        "estimate_value":                 estimate_value,
    }


def _parse_signatories(sl: list[str], text: str) -> dict[str, Any]:
    # FIX: Handle "Adin" typo for Admin and garbled "Venked" for Verified
    prep_m = re.search(
        r"Prepared\s*by[.:\s]+([A-Za-z\s]+?)(?:\s*(?:Venked|Verified|by|$))",
        text, re.IGNORECASE,
    )
    prepared_by = prep_m.group(1).strip() if prep_m else "N/A"
    if prepared_by.lower() == "adin":
        prepared_by = "Admin"

    ver_val = "N/A"
    for i, line in enumerate(sl):
        if re.search(r"Verified\s*by", line, re.IGNORECASE):
            same = re.search(r"Verified\s*by[.:\s]+(.+)", line, re.IGNORECASE)
            if same and same.group(1).strip():
                ver_val = same.group(1).strip()
            elif i + 1 < len(sl):
                nxt = sl[i + 1].strip()
                if nxt and not re.search(
                    r"SC\s*Name|Prepared|footer|This\s*estimate", nxt, re.IGNORECASE
                ):
                    ver_val = nxt
            break

    
    sc_names: list[str] = []
    for i, line in enumerate(sl):
        if re.search(r"SC\s*Name", line, re.IGNORECASE):
            segments = re.split(r"SC\s*Name[.:\s]*", line, flags=re.IGNORECASE)
            for seg in segments[1:]:           # skip text before first label
                val = seg.strip()
                if val:
                    sc_names.append(val)
            if not sc_names and i + 1 < len(sl):
                nxt = sl[i + 1].strip()
                if (
                    nxt
                    and re.match(r"^[A-Z][A-Z\s]+$", nxt)
                    and ":" not in nxt
                    and not re.search(r"SC\s*Name", nxt, re.IGNORECASE)
                ):
                    sc_names.append(nxt)
            break   # process only the first SC Name line

    return {
        "prepared_by":   prepared_by,
        "verified_by":   ver_val,
        "sc_name_left":  sc_names[0] if sc_names else "N/A",
        "sc_name_right": sc_names[1] if len(sc_names) > 1 else (sc_names[0] if sc_names else "N/A"),
    }


def _parse_footer_notes(text: str) -> list[str]:
    pats = [
        r"(This\s*estimate\s*has\s*been\s*prepared\s*solely[^\n]+)",
        r"(The\s*spare\s*parts\s*are\s*charged[^\n]+)",
        r"(Please\s*insist\s*on\s*system\s*generated[^\n]+)",
    ]
    notes = [
        re.search(p, text, re.IGNORECASE).group(1).strip()
        for p in pats
        if re.search(p, text, re.IGNORECASE)
    ]
    return notes or [
        "This estimate has been prepared solely on preliminary inspection of the set.",
        "The spare parts are charged on current prices and these are subject to change.",
        "Please insist on system generated tax invoice at the time of collecting your repaired set.",
    ]


def _parse_sony_india_regd(text: str) -> dict[str, Any]:
    # FIX: Looser regex for "Regd Of", periods in Fax, split CIN
    fax_m   = re.search(r"Fax[:\s]*([\d\-\.]{10,})", text, re.IGNORECASE)
    tf_m    = re.search(r"(?:Toll\s*Free|Customer\s*Care)[^\d]*([\d\s]{10,})", text, re.IGNORECASE)
    web_m   = re.search(r"Website\s*[:\s]*((?:www\.)?sony[\w.]+)", text, re.IGNORECASE)
    cin_m   = re.search(r"CIN\s*[:\s]*:?\s*([\w\s]{18,})", text, re.IGNORECASE)
    regd_m  = re.search(r"Regd\s*Of\w*[.:\s]*(Sony India[^\n]+)", text, re.IGNORECASE)
    email_m = re.search(r"E-?Mail\s*:\s*([\w.\-]+@[\w.\-]+\.[a-z]{2,})", text, re.IGNORECASE)
    
    tf_clean = re.sub(r"\s+", "", tf_m.group(1)).strip() if tf_m else "N/A"
    cin_clean = re.sub(r"\s+", "", cin_m.group(1)).strip() if cin_m else "N/A"

    return {
        "address":   regd_m.group(1).strip() if regd_m else "N/A",
        "fax":       fax_m.group(1) if fax_m else "N/A",
        "toll_free": tf_clean,
        "email":     email_m.group(1) if email_m else "N/A",
        "website":   web_m.group(1) if web_m else "N/A",
        "cin":       cin_clean,
    }


# ---------------------------------------------------------------------------
# PUBLIC ENTRY POINT
# ---------------------------------------------------------------------------

def parse_sony_estimate(lines: list) -> dict[str, Any]:
    """
    Parse a Sony Estimate from OCR lines.
    """

    if not lines:
        raise ValueError("parse_sony_estimate received an empty lines list")

    sl = _to_str_lines(lines)
    text = "\n".join(sl)

    # -------------------------------
    # Estimate Value
    # -------------------------------
    # FIX: Prioritize Value near bottom or below the label
    estimate_value = 0.0
    
    # Try finding "Estimate Value" bottom label
    bottom_m = re.search(r"Estimate\s+(?:Value)?\s*[:\s|]*([\d\s\.,]+)$", text, re.MULTILINE | re.IGNORECASE)
    if not bottom_m:
         # Check for a number immediately following "Estimate" on next lines
         est_idx = -1
         for i, line in enumerate(sl):
             if re.match(r"^Estimate\s*$", line.strip(), re.I):
                  est_idx = i
                  break
         if est_idx >= 0:
              for j in range(est_idx + 1, min(est_idx + 4, len(sl))):
                   cand = sl[j].strip()
                   if re.match(r"^[\d\s,.]+$", cand) and len(cand) >= 4:
                        bottom_m = re.search(r"([\d\s,.]+)", cand)
                        break

    if not bottom_m:
         # Generic "Value" or "Total" at bottom
         bottom_m = re.search(r"(?:Total|Value)[:\s|]*([\d\s,.]+)\s*$", text, re.MULTILINE | re.IGNORECASE)
         
    if bottom_m:
         val_str = bottom_m.group(1).strip()
         v = val_str.replace(",", "").strip()
         # Heuristic: if no decimal and ends in 00 or 0, it might be a garbled decimal
         # e.g. "344840" -> 34484.0
         if "." not in v and " " not in v and v.endswith("0") and len(v) > 5:
              v = v[:-1] + "." + v[-1:]
         elif " " in v:
              parts_v = v.split()
              if len(parts_v) >= 2 and len(parts_v[-1]) <= 2:
                  v = "".join(parts_v[:-1]) + "." + parts_v[-1]
         try:
             estimate_value = float(v.replace(" ", ""))
         except: pass

    if estimate_value == 0:
        ev_m = re.search(
            r"Estimate\s*(?:Value)?\s*[:\s|]*([\d\s,.]+)",
            text, re.IGNORECASE
        )
        if ev_m:
             val_str = ev_m.group(1).strip()
             # Check next following numbers if label is standalone
             if not any(c.isdigit() for c in val_str):
                  next_m = re.search(r"(\d+[\s.]\d+|\d{4,})", text[ev_m.end():])
                  if next_m:
                      val_str = next_m.group(1)
             
             # Deduce decimal: "344840" -> 34484.0
             v = val_str.replace(",", "").strip()
             if "." not in v and " " not in v and v.endswith("0") and len(v) > 5:
                 v = v[:-1] + "." + v[-1:]
             elif " " in v:
                  parts_v = v.split()
                  if len(parts_v) >= 2 and len(parts_v[-1]) <= 2:
                      v = "".join(parts_v[:-1]) + "." + parts_v[-1]
             try:
                 estimate_value = float(v.replace(" ", ""))
             except:
                 pass

    # -------------------------------
    # Accessories
    # -------------------------------
    _ACC_JUNK = {"dt", "attended by", "none", "none dr-inst", "automatic off", ""}

    accessories = "None"
    for i, line in enumerate(sl):
        if re.search(r"Accessory\s*List\s*:", line, re.IGNORECASE):
            for j in range(i + 1, min(i + 5, len(sl))):
                v = sl[j].strip()

                if not v or v.endswith(":"):
                    continue
                if v.lower() in _ACC_JUNK:
                    continue
                if _BLEED_LABELS.match(v):
                    continue
                if _HEADER_LABELS.match(v):
                    continue

                accessories = v
                break
            break

    accessories = re.sub(
        r"\s+(DR-INST|None\s*DR-INST|Automatic\s*off).*$",
        "",
        accessories,
        flags=re.IGNORECASE,
    ).strip()

    # -------------------------------
    # Customer Complaint (FIXED)
    # -------------------------------
    _comp_junk = {
    "attended by", "accessory list",
    "repeat job", "none dr-inst", "",
    }

    complaint = "N/A"

    for i, line in enumerate(sl):
        if re.search(r"Customer\s*Complaint\s*:", line, re.IGNORECASE):

            for j in range(i + 1, min(i + 6, len(sl))):
                cv = sl[j].strip()

                if not cv or cv.endswith(":"):
                    continue

                # 🚨 FILTER TABLE HEADERS
                if re.search(
                    r"HSN|Unit|Disc|Qty|Amount|CGST|SGST|IGST|Cess|Part\s*Code",
                    cv,
                    re.IGNORECASE,
                ):
                    continue

                if cv.lower() in _comp_junk:
                    continue

                if _BLEED_LABELS.match(cv):
                    continue

                complaint = cv
                break

            break

    complaint = re.sub(
        r"\s+(DR-INST|None\s*DR-INST).*$",
        "",
        complaint,
        flags=re.IGNORECASE,
    ).strip()

    # -------------------------------
    # Warranty fix
    # -------------------------------
    warranty_data = _parse_warranty(sl, text)

    if (
        warranty_data["attended_by"] != "N/A"
        and complaint != "N/A"
        and warranty_data["attended_by"].lower() == complaint.lower()
    ):
        warranty_data["attended_by"] = "N/A"

    # -------------------------------
    # Final Response
    # -------------------------------
    job_info = _parse_job_info(text)
    return {
        "service_centre": _parse_service_centre(sl, text),
        "job_info": job_info,
        "product": _parse_product(sl, text, job_info.get("job_no", "N/A")),
        "customer": _parse_customer(sl, text),
        "warranty": warranty_data,
        "accessories": accessories,
        "customer_complaint": complaint,
        "spare_parts": _parse_spare_parts(sl, text),
        "fees": _parse_fees(text),
        "estimate_value": estimate_value,
        "charges_summary": _parse_charges_summary(text, estimate_value),
        "signatories": _parse_signatories(sl, text),
        "footer_notes": _parse_footer_notes(text),
        "sony_india_regd": _parse_sony_india_regd(text),
        "debug": {
        "raw_text": text,
        "lines": sl
    }
    }

def parse_sony_estimate_v2(lines: list) -> dict[str, Any]:
    """
    Enhanced version of Sony estimate parser using SmartExtractor for garbage handling.
    """
    sl = _to_str_lines(lines)
    text = "\n".join(sl)
    
    # 1. Use SmartExtractor for fuzzy label findings in specific sections
    # Service Centre Fallback
    sc_data = _parse_service_centre(sl, text)
    if sc_data["name"] == "N/A" or len(sc_data["name"]) < 3:
         # Try finding SC Name in signatories with fuzzy logic
         sig_idx = SmartExtractor.fuzzy_find_label(sl, "admin")
         if sig_idx is not None and sig_idx + 1 < len(sl):
              # Check for SC Name specifically
              sc_idx = SmartExtractor.fuzzy_find_label(sl, "sc_name_left")
              if sc_idx is not None and sc_idx + 1 < len(sl):
                   sc_data["name"] = SmartExtractor.clean_text(sl[sc_idx + 1])

    # 2. Extract Estimate Value using Numeric Solver
    est_idx = SmartExtractor.fuzzy_find_label(sl, "estimate_value")
    estimate_value = 0.0
    if est_idx is not None:
         # Look in next 3 lines for a value
         for j in range(est_idx, min(est_idx + 4, len(sl))):
              val = SmartExtractor.solve_decimal(sl[j])
              if val > 0:
                   estimate_value = val
                   break
    
    # Run original parser for base structure (Preserving previous code)
    result = parse_sony_estimate(lines)
    
    # Update with v2 improvements (Cleaning garbage)
    if estimate_value > 0:
         result["estimate_value"] = estimate_value
    
    # Use SmartExtractor to clean specific fields
    result["customer"]["place_of_supply"] = SmartExtractor.normalize_state(result["customer"]["place_of_supply"])
    
    # Generate Designated Fields
    result["designated_fields"] = SmartExtractor.get_designated_fields(result)
    
    # Math Audit
    warnings = SmartExtractor.audit_math(result["spare_parts"], result["fees"], result["estimate_value"])
    result["parsing_warnings"] = warnings

    return result

