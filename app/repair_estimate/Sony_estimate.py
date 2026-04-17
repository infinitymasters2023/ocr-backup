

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
    # name: line immediately before "Sony Authorized Service Centre"
    name = "N/A"
    for i, line in enumerate(sl):
        if re.search(r"Sony\s*Authorized\s*Service\s*Centre", line, re.IGNORECASE):
            if i > 0:
                name = sl[i - 1].strip()
            break

    # FIX v3: address — skip left-column heading bleed ("Estimate", "Brand" …)
    address = "N/A"
    for i, line in enumerate(sl):
        if re.search(r"Sony\s*Authorized\s*Service\s*Centre", line, re.IGNORECASE):
            for j in range(i + 1, min(i + 6, len(sl))):
                candidate = sl[j].strip()
                if not candidate:
                    continue
                if re.match(
                    r"^(Estimate|Brand|Service\s*Type|GSTIN)$",
                    candidate, re.IGNORECASE,
                ):
                    continue
                address = candidate
                break
            break

    # state + pincode
    state, pincode = "N/A", "N/A"
    for i, line in enumerate(sl):
        if re.search(r"Sony\s*Authorized\s*Service\s*Centre", line, re.IGNORECASE):
            first_state_candidate = "N/A"
            for j in range(i + 2, min(i + 8, len(sl))):
                s = sl[j].strip()
                if re.search(
                    r"Working|Office\s*Timing|Lunch|Weekly|GSTIN|E-?mail|Ph:|Service\s*Type",
                    s, re.IGNORECASE,
                ):
                    break
                sp_m = re.search(r"^([A-Za-z][A-Za-z\s]+?)\s+(\d{6})\s*$", s)
                if sp_m:
                    state, pincode = sp_m.group(1).strip(), sp_m.group(2).strip()
                    break
                sp2 = re.search(r"([A-Za-z][A-Za-z\s]{3,}?)\s+(\d{6})", s)
                if sp2:
                    state, pincode = sp2.group(1).strip(), sp2.group(2).strip()
                    break
                if re.match(r"^\d{6}$", s):
                    pincode = s
                    state = first_state_candidate
                    break
                if first_state_candidate == "N/A" and re.match(r"^[A-Za-z][A-Za-z\s]{3,}$", s):
                    first_state_candidate = s
            break

    gstin_m = re.search(r"GSTIN[:\s]*([A-Z0-9]{15})", text, re.IGNORECASE)
    gstin   = gstin_m.group(1) if gstin_m else "N/A"

    email_m = re.search(
        r"E-?mail\s+ID[-:\s]*([\w.\-]+@[\w.\-]+\.[a-z]{2,})",
        text, re.IGNORECASE,
    )
    email = email_m.group(1) if email_m else "N/A"

    phone_m = re.search(r"Ph[:\s]*([\d\s/S\-]{9,})", text, re.IGNORECASE)
    phone   = re.sub(r"[^0-9/\-]", "", phone_m.group(1)).strip() if phone_m else "N/A"

    wh_m = re.search(
        r"(?:Working\s*Hours?|Office\s*Timing)\s*[-–:]\s*([\d:APMam\s]+to[\d:APMam\s]+)",
        text, re.IGNORECASE,
    )
    # Fallback: bare time range without label
    if not wh_m:
        wh_m = re.search(
            r"(\d{1,2}[.:]\d{2}\s*[APap][Mm]\s+to\s+\d{1,2}[.:]\d{2}\s*[APap][Mm])",
            text, re.IGNORECASE,
        )

    lh_m = re.search(
        r"Lunch\s*Hours?\s*[-–:]\s*([\d:APMam].*?(?:Sunday|Weekly\s*Off[^\n]*))",
        text, re.IGNORECASE | re.DOTALL,
    )
    if lh_m:
        lunch = " ".join(lh_m.group(1).split())
    else:
        wo_m = re.search(r"(Weekly\s*Off\s*[-–:,]?\s*Sunday)", text, re.IGNORECASE)
        lunch = wo_m.group(1).strip() if wo_m else "N/A"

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
    job_no_m   = re.search(r"Job\s*No[:\s|]*(J[\w]+|[\d]{7,})", text, re.IGNORECASE)
    job_date_m = re.search(r"Job\s*No[:\s|]*[\w]+[^\d]+([\d]{2}[-/]\d{2}[-/]\d{4})", text, re.IGNORECASE)

    return {
        "job_reservation_no": res_no_m.group(1) if res_no_m else "N/A",
        "reservation_date":   res_date_m.group(1) if res_date_m else "N/A",
        "job_no":             job_no_m.group(1) if job_no_m else "N/A",
        "job_date":           job_date_m.group(1) if job_date_m else "N/A",
        "service_type":       _find(r"Service\s*Type[:\s]*([\w\s]+?)(?:\s*Brand|\s*$)", text),
        "brand":              _find(r"Brand[:\s]*(SONY|[\w]+)", text),
    }


def _parse_product(sl: list[str], text: str) -> dict[str, Any]:
    model_m = re.search(
        r"Model\s*[Nn]o[.:\s]*((KD|XR|KE|KV|FW|SU)-[\w]+(?:\s+IN\d+)?)",
        text, re.IGNORECASE,
    )
    if not model_m:
        for i, line in enumerate(sl):
            if re.search(r"Model\s*[Nn]o", line, re.IGNORECASE):
                # Check same line first
                km_same = re.search(
                    r"((KD|XR|KE|KV|FW|SU)-[\w]+(?:\s+IN\d+)?)",
                    line, re.IGNORECASE,
                )
                if km_same:
                    model_m = type("M", (), {"group": lambda self, n, v=km_same.group(1): v})()
                    break
                for j in range(i + 1, min(i + 4, len(sl))):
                    km = re.match(
                        r"((KD|XR|KE|KV|FW|SU)-[\w]+(?:\s+IN\d+)?)",
                        sl[j].strip(), re.IGNORECASE,
                    )
                    if km:
                        model_m = type("M", (), {"group": lambda self, n, v=km.group(1): v})()
                        break
                break

    serial = "N/A"
    serial_m = re.search(r"[Ss]erial\s*[Nn]o[.:\s]*([\d]{6,})", text, re.IGNORECASE)
    if serial_m:
        serial = serial_m.group(1)
    else:
        for i, line in enumerate(sl):
            if re.search(r"Serial\s*[Nn]o", line, re.IGNORECASE):
                sm = re.search(r"([\d]{6,})", line)
                if sm:
                    serial = sm.group(1)
                    break
                for j in range(i + 1, min(i + 4, len(sl))):
                    v = sl[j].strip()
                    if re.match(r"^\d{6,}$", v):
                        serial = v
                        break
                break

    ccd_id_m = re.search(r"CCD\s*ID[.:\s]*([\d]{8,})", text, re.IGNORECASE)

    ccd_date = "N/A"
    for i, line in enumerate(sl):
        if re.search(r"CCD\s*ID", line, re.IGNORECASE):
            dt_same = re.search(r"([\d]{2}[-/.][\d]{2}[-/.][\d]{4})", line)
            if dt_same:
                ccd_date = dt_same.group(1)
                break
            for j in range(i + 1, min(i + 5, len(sl))):
                dt = re.search(
                    r"Date[:\s]*([\d]{2}[-/.][\d]{2}[-/.][\d]{4})",
                    sl[j], re.IGNORECASE,
                )
                if dt:
                    ccd_date = dt.group(1)
                    break
                bare = re.search(r"^([\d]{2}[-/.][\d]{2}[-/.][\d]{4})$", sl[j].strip())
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

    address = re.sub(
        r"\s*\|?\s*(Repeat\s*Job|Attended\s*By|DR-INST).*$",
        "",
        address,
        flags=re.IGNORECASE,
    ).strip()

    # -------------------------
    # Phones
    # -------------------------
    mobile_m = re.search(r"[Mm]obile[:\s]*([\d]{10,})", text)
    off_m    = re.search(r"\boff[:\s]*(?!Sunday)([\d]{7,})", text)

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
                v = re.sub(r"Attended\s*By.*$", "", v, flags=re.IGNORECASE).strip()

                # skip if empty after cleaning
                if not v:
                    continue

                pos = v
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

    data_re = re.compile(
        r"(\d{7,8})\s+"
        r"(\d+)\s+"
        r"([\d,]+\.?\d*)\s+"
        r"([\d,]+\.?\d*)\s+"
        r"([\d,]+\.?\d*)\s+"
        r"([\d.]+)%?\s+"
        r"([\d.]+)%?"
    )

    for m in data_re.finditer(text):
        hsn_pos = m.start()

        before = text[:hsn_pos].rstrip()
        before_lines = [ln.strip() for ln in before.split("\n") if ln.strip()]
        before_lines = [ln for ln in before_lines if not _PART_SKIP.match(ln)]

        if not before_lines:
            continue

        part_lines: list[str] = []

        for ln in reversed(before_lines):

            # 🚨 STOP if previous part row
            if re.search(r"\d{7,8}\s+\d+\s+[\d,]+\.\d+", ln):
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
            "hsn_code":   m.group(1),
            "qty":        int(m.group(2)),
            "unit_price": float(m.group(3).replace(",", "")),
            "disc_price": float(m.group(4).replace(",", "")),
            "amount":     float(m.group(5).replace(",", "")),
            "cgst_pct":   float(m.group(6)),
            "sgst_pct":   float(m.group(7)),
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
    cgst_fees = _flt(r"CGST\s+([\d.]+)", after_da, 0.0)
    sgst_fees = _flt(r"SGST\s+([\d.]+)", after_da, 0.0)

    return {
        "total_spare_parts_charges":      f(r"Total\s*Spare\s*Parts\s*Charg[eo]s\s+([\d,]+\.?\d*)"),
        "discount_spare_parts":           f(r"Discount[-\s]*Spare\s*Parts\s+([\d,]+\.?\d*)"),
        "cgst_on_parts":                  f(r"CGST\s+([\d,]+\.?\d*)\s"),
        "sgst_on_parts":                  f(r"SGST\s+([\d,]+\.?\d*)\s"),
        "utgst_on_parts":                 f(r"UTGST\s+([\d,]+\.?\d*)\s"),
        "igst_on_parts":                  f(r"IGST\s+([\d,]+\.?\d*)\s"),
        "cess_on_gst":                    f(r"Cess\s*on\s*GST\s+([\d,]+\.?\d*)"),
        "transportation_charge":          f(r"Transportation\s*Charge\s+([\d,]+\.?\d*)"),
        "discount_transportation_charge": f(r"Discount\s*Transportation\s*Charge\s+([\d,]+\.?\d*)"),
        "travel_allowance":               f(r"Travel\s*Allowance\s+([\d,]+\.?\d*)"),
        "discount_travel_allowance":      f(r"Discount\s*Travel\s*Allowance\s+([\d,]+\.?\d*)"),
        "home_service_fee":               f(r"Home\s*Service\s*Fee\s+([\d,]+\.?\d*)"),
        "discount_home_service_fee":      f(r"Discount\s*Home\s*Service\s*Fee\s+([\d,]+\.?\d*)"),
        "labor_fee":                      f(r"Labor\s*Fee\s+([\d,]+\.?\d*)"),
        "discount_labor_fee":             f(r"Discount\s*Labor\s*Fee\s+([\d,]+\.?\d*)"),
        "da":                             f(r"(?m)^DA\s+([\d,]+\.?\d*)"),
        "discount_da":                    f(r"Discount\s*DA\s+([\d,]+\.?\d*)"),
        "cgst_fees":                      cgst_fees,
        "sgst_fees":                      sgst_fees,
        "utgst_fees":                     0.0,
        "igst_fees":                      0.0,
        "estimate_value":                 estimate_value,
    }


def _parse_signatories(sl: list[str], text: str) -> dict[str, Any]:
    prep_m = re.search(
        r"Prepared\s*by[.:\s]+([A-Za-z][.\w]+(?:\s+[A-Za-z][\w]+)*)(?:\s*\n|\s*Verified)",
        text, re.IGNORECASE,
    )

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
        "prepared_by":   prep_m.group(1).strip() if prep_m else "N/A",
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
    fax_m   = re.search(r"Fax[:\s]*([\d\-]{10,})", text)
    tf_m    = re.search(r"(?:Toll\s*Free|Customer\s*Care)[^\d]*([\d\s]{10,})", text)
    web_m   = re.search(r"Website\s*[:\s]*((?:www\.)?sony[\w.]+)", text, re.IGNORECASE)
    cin_m   = re.search(r"CIN\s*[:\s]*:?\s*(U[\dA-Z]{18,})", text)
    regd_m  = re.search(r"Regd\s*Off[.:\s]*(Sony India[^\n]+)", text, re.IGNORECASE)
    email_m = re.search(r"E-?Mail\s*:\s*([\w.\-]+@[\w.\-]+\.[a-z]{2,})", text, re.IGNORECASE)
    tf_clean = re.sub(r"\s+", "", tf_m.group(1)).strip() if tf_m else "N/A"

    return {
        "address":   regd_m.group(1).strip() if regd_m else "N/A",
        "fax":       fax_m.group(1) if fax_m else "N/A",
        "toll_free": tf_clean,
        "email":     email_m.group(1) if email_m else "N/A",
        "website":   web_m.group(1) if web_m else "N/A",
        "cin":       cin_m.group(1) if cin_m else "N/A",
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
    ev_m = re.search(
        r"Estimate\s*Value[^0-9]*([\d,]+\.?\d*)",
        text, re.IGNORECASE | re.DOTALL,
    )
    estimate_value = float(ev_m.group(1).replace(",", "")) if ev_m else 0.0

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
    return {
        "service_centre": _parse_service_centre(sl, text),
        "job_info": _parse_job_info(text),
        "product": _parse_product(sl, text),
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
    
    # 1. Use SmartExtractor for fuzzy label findings
    # Service Centre Fallback
    sc_data = _parse_service_centre(sl, text)
    if sc_data["name"] == "N/A" or len(sc_data["name"]) < 3:
         sc_idx = SmartExtractor.fuzzy_find_label(sl, "sc_name")
         if sc_idx is not None:
              # Split by SC Name label to get values
              segs = re.split(r"sc\s*name", sl[sc_idx], flags=re.I)
              sc_vals = [s.strip(" .:") for s in segs if s.strip(" .:")]
              if sc_vals:
                   sc_data["name"] = sc_vals[0]

    # 2. Extract Key IDs using fuzzy labels
    job_no = "N/A"
    job_idx = SmartExtractor.fuzzy_find_label(sl, "job_no")
    if job_idx is not None:
         # Search same line and next 2 lines
         for k in range(job_idx, min(job_idx + 3, len(sl))):
              m = re.search(r"\b(J[A-Z]?\s*\d+|\d{7,})\b", sl[k], re.I)
              if m:
                   job_no = m.group(1).replace(" ", "")
                   break

    model_no = "N/A"
    model_idx = SmartExtractor.fuzzy_find_label(sl, "model_no")
    if model_idx is not None:
         # Search same line and next 3 lines
         for k in range(model_idx, min(model_idx + 4, len(sl))):
              m = re.search(r"\b((KD|XR|KE|KV|FW|SU)-[\w-]+)\b", sl[k], re.I)
              if m:
                   model_no = m.group(1)
                   break

    serial_no = "N/A"
    serial_idx = SmartExtractor.fuzzy_find_label(sl, "serial_no")
    if serial_idx is not None:
         # Search same line (only after the label) and next 3 lines
         for k in range(serial_idx, min(serial_idx + 4, len(sl))):
              line_to_search = sl[k]
              if k == serial_idx:
                   # Only search after the "Serial" word to avoid Job No collision
                   parts = re.split(r"serial", line_to_search, flags=re.I)
                   if len(parts) > 1: line_to_search = parts[1]
              
              m = re.search(r"\b(\d{7})\b", line_to_search)
              if m:
                   serial_no = m.group(1)
                   break

    # 3. Extract Estimate Value using Numeric Solver
    est_idx = SmartExtractor.fuzzy_find_label(sl, "estimate_value")
    estimate_value = 0.0
    if est_idx is not None:
         # Look in same line or next 3 lines for a value
         for j in range(est_idx, min(est_idx + 4, len(sl))):
              val = SmartExtractor.solve_decimal(sl[j])
              if val > 100: # Threshold for estimate value
                   estimate_value = val
                   break
    
    # Global Table Sanitization (Heal broken decimals like 000 00 -> 0.00)
    sanitized_lines = [SmartExtractor.sanitize_table_text(ln) for ln in lines]
    
    # Run original parser for base structure (now with improved input)
    result = parse_sony_estimate(sanitized_lines)
    
    # Update with v2 improvements
    if estimate_value > 0: result["estimate_value"] = estimate_value
    if job_no != "N/A": result["job_info"]["job_no"] = job_no
    if model_no != "N/A": result["product"]["model_no"] = model_no
    if serial_no != "N/A": result["product"]["serial_no"] = serial_no
    if sc_data["name"] != "N/A": result["service_centre"]["name"] = sc_data["name"]
    
    # Clean state
    result["customer"]["place_of_supply"] = SmartExtractor.normalize_state(result["customer"]["place_of_supply"])
    
    # Generate Designated Fields
    result["designated_fields"] = SmartExtractor.get_designated_fields(result)
    
    # Math Audit
    warnings = SmartExtractor.audit_math(result["spare_parts"], result["fees"], result["estimate_value"])
    result["parsing_warnings"] = warnings

    return result

