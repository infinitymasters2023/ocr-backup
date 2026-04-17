import os
import re
import json
import logging
import threading
from typing import Dict, Any, List, Optional
from pathlib import Path

logger = logging.getLogger(__name__)

# Basic helpers
def _clean(val: str) -> str:
    """Clean extra spaces and return string"""
    return re.sub(r"\s+", " ", str(val)).strip()

def _amt(val: str) -> Optional[float]:
    if not val: return None
    try:
        return float(val.replace(",", "").strip())
    except ValueError:
        return None

def _nullify_blanks(d: Dict[str, Any]) -> Dict[str, Any]:
    for k, v in d.items():
        if isinstance(v, dict):
            d[k] = _nullify_blanks(v)
        elif isinstance(v, list):
            d[k] = [_nullify_blanks(item) if isinstance(item, dict) else item for item in v]
        else:
            if isinstance(v, str) and not v.strip():
                d[k] = None
    return d

def _first(pattern: str, text: str, flags=re.IGNORECASE) -> Optional[str]:
    m = re.search(pattern, text, flags)
    if not m: return None
    # Find the first non-None group
    for g in range(1, len(m.groups()) + 1):
        if m.group(g) is not None:
            return m.group(g).strip()
    return None

def _last(pattern: str, text: str, flags=re.IGNORECASE) -> Optional[str]:
    """Return the LAST match of group(1) — useful for amounts at end of long lines."""
    matches = list(re.finditer(pattern, text, flags))
    return matches[-1].group(1).strip() if matches else None

def _is_phone(text: str) -> bool:
    return bool(re.search(r"[6-9]\d{9}", text))

def _gstin_valid(text: str) -> bool:
    return bool(re.match(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", text))

def _normalize_amount(s: Optional[str]) -> Optional[float]:
    if not s: return None
    return _amt(s.replace(",", "").strip())

_TEMPLATES_FILE = os.path.join(os.path.dirname(__file__), "samsung_templates.json")
_TEMPLATES_LOCK = threading.Lock()

def _load_templates() -> List[Dict[str, Any]]:
    try:
        if os.path.exists(_TEMPLATES_FILE):
            with open(_TEMPLATES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.error(f"Failed to load templates from cache: {e}")
    return []

SHOP_TEMPLATES = _load_templates()

def _save_template(new_template: Dict[str, Any]) -> None:
    # Ensure thread-safe writing to the cache file
    with _TEMPLATES_LOCK:
        SHOP_TEMPLATES.append(new_template)
        try:
            with open(_TEMPLATES_FILE, "w", encoding="utf-8") as f:
                json.dump(SHOP_TEMPLATES, f, indent=4)
            logger.info(f"Successfully auto-registered new template: {new_template.get('id')}")
        except Exception as e:
            logger.error(f"Failed to save new template to cache: {e}")


def _identify_shop(text: str) -> Optional[Dict[str, Any]]:
    u = text.upper()
    # Pass 1: exact keyword match (fastest)
    for t in SHOP_TEMPLATES:
        if any(k in u for k in t["keywords"]):
            return t
    # Pass 2: fuzzy keyword match for OCR-corrupted shop names
    # Check each template's first/primary keyword with simple edit-distance tolerance
    try:
        from rapidfuzz import fuzz as _fuzz
        for t in SHOP_TEMPLATES:
            primary = t["keywords"][0]  # Most distinctive keyword
            # Slide a window of ±5 chars around each line
            for line in u.splitlines()[:15]:  # Only top 15 lines for speed
                line = line.strip()
                if len(line) < 4: continue
                score = _fuzz.partial_ratio(primary, line)
                if score >= 88:
                    return t
    except Exception:
        pass
    return None


def _ocr_extract(file_path) -> str:
    path_str = str(file_path)
    if path_str.lower().endswith(".pdf"):
        # FASTEST NATIVE PDF EXTRACTION (PyMuPDF / fitz)
        try:
            import fitz
            doc = fitz.open(path_str)
            all_text_lines = []
            for page in doc:
                # Try full structured text first (preserves reading order best)
                blocks = page.get_text("blocks")  # (x0,y0,x1,y1,text,block_no,type)
                if blocks:
                    # Sort blocks by top-Y then left-X
                    blocks.sort(key=lambda b: (round(b[1] / 5) * 5, b[0]))
                    for b in blocks:
                        if b[6] == 0:  # text block (not image)
                            block_lines = b[4].strip().splitlines()
                            all_text_lines.extend(l.strip() for l in block_lines if l.strip())
                else:
                    # Fallback: word-level extraction with adaptive Y-tolerance
                    words = page.get_text("words")
                    if not words: continue
                    words.sort(key=lambda w: (w[1], w[0]))
                    # Compute adaptive Y-tolerance from font size estimate
                    y_vals = [w[1] for w in words]
                    y_gaps = sorted(set(abs(y_vals[i+1]-y_vals[i]) for i in range(len(y_vals)-1) if abs(y_vals[i+1]-y_vals[i]) > 1))
                    y_tol = y_gaps[0] * 0.6 if y_gaps else 5
                    lines_w = []
                    current_line = [words[0]]
                    for i in range(1, len(words)):
                        if abs(words[i][1] - current_line[-1][1]) < y_tol:
                            current_line.append(words[i])
                        else:
                            lines_w.append(" ".join(w[4] for w in sorted(current_line, key=lambda x: x[0])))
                            current_line = [words[i]]
                    lines_w.append(" ".join(w[4] for w in sorted(current_line, key=lambda x: x[0])))
                    all_text_lines.extend(lines_w)
            doc.close()
            native_text = "\n".join(all_text_lines).strip()
            if len(native_text) > 100:
                logger.info("PyMuPDF native text extraction succeeded.")
                return native_text
        except Exception as e:
            logger.debug(f"PyMuPDF extraction failed: {e}")
        # Scanned PDF: fall through to image OCR pipeline

    # Image OCR pipeline (Tesseract via ocr_engine)
    from app.ocr_engine import extract_text
    return extract_text(file_path)

def _looks_like_samsung_repair(text: str) -> bool:
    u = text.upper()
    # Signal 1: Keywords — Samsung + repair/service context
    if "SAMSUNG" in u and ("ESTIMATE" in u or "REPAIR" in u or "SERVICE" in u or "INVOICE" in u):
        return True
    # Signal 2: Samsung part codes (GH82-, GH98-, GH81-, BN-, AD- etc)
    if re.search(r"GH[89\d][0-9]-[A-Z0-9]{5,8}", u):
        return True
    # Signal 3: SM- model numbers (even mangled: 8M-, 5M-, SMM-)
    if re.search(r"\b(?:SM|8M|5M|SMM)[- ][A-Z][0-9]{3,5}[A-Z0-9]{0,20}\b", u):
        return True
    # Signal 4: Specific noisy "SAMSUNG" misreads
    if any(s in u for s in ["SAM AGAR", "SAM SUG", "SAM SU", "SAM SUN", "SAMSU"]):
        return True
    # Signal 5: Spaced "S A M S U N G" or "S\tA\tM" (common watermark OCR)
    if re.search(r"S\s+A\s+M\s+S\s+U\s+N\s+G", u):
        return True
    # Signal 6: Known Samsung service center keywords
    if re.search(r"INFINITY\s*ASSUR|SOFYX\s*TECH|MOBILE\s*PLANET|SA\s*COMMUNICATION|GALAXY\s*WORD|DOT\s*COM\s*SYSTEM|XCELL\s*MOBILE", u):
        return True
    # Signal 7: Estimate letter with GH-part or SM-model on same doc
    if re.search(r"ESTIMAT(?:E|ION)\s+(?:LETTER|FOR\s+REPAIR|OF\s+REPAIR|CONFIRMATION)", u):
        if re.search(r"(?:SM[-\s]|GH[0-9]{2}[-\s]|GALAXY\s+[A-Z][0-9]|RZCY|R9ZY|RZGY)", u):
            return True
    # Signal 8: Samsung serial number prefixes (RZ, R9Z, RZCY common patterns)
    if re.search(r"\b(?:RZCY|R9ZY|RZGY|RZAY|RZBY)[A-Z0-9]{5,}", u):
        if re.search(r"REPAIR|ESTIMATE|SERVICE|CLAIM|BILL", u):
            return True
    # Signal 9: "TIMAT E NEER" or "NEER REPORT" (Galaxy Word service center OCR artifact)
    if "NEER REPORT" in u or "TIMAT E NEER" in u:
        return True
    # Signal 10: Infinity Assurance OCR corruptions
    if any(s in u for s in ["INFINITY ASSYCANCE", "INFINUTY ASSURANCE", "ASSYCANCE SOLUBANS"]):
        return True
    return False


def _extract_bill_no(text: str, t: Optional[Dict] = None) -> Optional[str]:
    if t and "bill_no_regex" in t:
        result = _first(t["bill_no_regex"], text)
        if result: return result
    # Handles: BILL NO - 4431925168, BILL NO. -443188631, BILL NO:-4432001853, BILLNO - 4432047729
    return (
        _first(r"BILL\s*NO[.:\-\s]+([A-Z0-9]{6,15})", text)
        or _first(r"BILLNO[/\-\s:]*([A-Z0-9]{6,15})", text)
        or _first(r"\bINV(?:OICE)?\s*(?:NO\.?|#)[:\-\s]*([A-Z0-9]{6,15})", text)
        # "TENT NO" / "VENT NO" — mangled BILL NO
        or _first(r"[BT](?:ILL|ENT)\s*NO[.:\-\s]+([0-9]{7,15})", text)
    )

def _extract_job_no(text: str, t: Optional[Dict] = None) -> Optional[str]:
    return (
        _first(r"JOB\s*NO[:\-.\s]+([A-Z0-9]{6,15})", text)
        # "call No. 4431524572" style
        or _first(r"(?:CALL|JOB|REF|SO|WO)\s*NO\.?\s*[:\-\s]*([4][0-9]{9})", text)
        # "Job No. 4432754976" after Sub: sentence
        or _first(r"\bJOB\s*NO\.?[,\s]*([0-9]{10})", text)
        # "SO, 4432201810" (service order)
        or _first(r"\bSO[,\s]+([4][0-9]{9})\b", text)
        # "S0. 4432201810" (OCR mangled SO)
        or _first(r"\bS0[.,\s]+([4][0-9]{9})\b", text)
    )

def _extract_complaint_no(text: str, t: Optional[Dict] = None) -> Optional[str]:
    return _first(r"COMPLAINT\s*NO[:\-.\s]+([A-Z0-9]+)", text)

def _extract_claim_no(text: str) -> Optional[str]:  
    # Standard "CLAIM NO. XXXXXXX" or "SO, 4432201810" (SO = service order)
    return (
        _first(r"CLAIM\s*NO\.?[:\-.\s]*(\d{5,15})", text)
        or _first(r"\bSO[,\s]+([4][0-9]{9})\b", text)
    )

def _extract_crn(text: str) -> Optional[str]:
    return _first(r"CRN[:\-.\s]*([A-Z0-9]+)", text)

def _extract_reg_no(text: str) -> Optional[str]:
    return _first(r"REG(?:\.|ULATION)?\s*NO[:\-.\s]*([A-Z0-9]+)", text)

def _extract_dop(text: str) -> Optional[str]:
    """Date of Purchase"""
    m = re.search(r"(?:D\.?O\.?P|DATE\s+OF\s+PURCHASE)[\s:\-]*([\d]{2}[./-][\d]{2}[./-][\d]{4})", text, re.IGNORECASE)
    return m.group(1) if m else None

def _extract_date(text: str, t: Optional[Dict] = None) -> Optional[str]:
    if t and "date_regex" in t:
        return _first(t["date_regex"], text)
    # Explicit label: DATED 23.03.2026 / DATE-09.03.2026 / DATE : 19.03.2026 / DATE-(8.03,2026
    m = re.search(r"DAT(?:E|ED)\.?[.:\s(-]*(\d{1,2}[.,/-]\d{1,2}[.,/-]\d{4})", text, re.IGNORECASE)
    if m: return m.group(1).replace(",", ".")
    # "DATED. 23.03 2026" → date with space before year
    m = re.search(r"DAT(?:E|ED)[.:\s-]*(\d{1,2}[./-]\d{1,2})\s+(\d{4})", text, re.IGNORECASE)
    if m: return f"{m.group(1)}.{m.group(2)}"
    # DATE 1903 2026 → no separator: 2-digit day + 2-digit month + space + 4-digit year
    m = re.search(r"DATE\s+(\d{2})(\d{2})\s*(\d{4})", text, re.IGNORECASE)
    if m: return f"{m.group(1)}.{m.group(2)}.{m.group(3)}"
    # Bare date DD.MM.YYYY or DD/MM/YYYY
    return _first(r"(\d{2}[./-]\d{2}[./-]\d{4})", text)

def _extract_model(text: str, t: Optional[Dict] = None) -> Optional[str]:
    if t and "model_regex" in t:
        result = _first(t["model_regex"], text.upper())
        if result: return result
    u = text.upper()
    # Fix common OCR misreads for SM- prefix
    u_fixed = (
        u.replace("SMM-", "SM-").replace("8M-", "SM-").replace("5M-", "SM-")
         .replace("ZM-", "SM-").replace("$M-", "SM-")
    )
    # Pattern 1: Standard SM-XXXXX (most reliable, e.g. SM-A366EZKKINS)
    m = re.search(r"\b(SM-[A-Z][0-9]{3,5}[A-Z0-9]{0,18})\b", u_fixed)
    if m: return m.group(1)
    # Pattern 2: Galaxy Model Name (e.g. GALAXY A14, GALAXY E166)
    m = re.search(r"\b(GALAXY\s+[A-Z][A-Z0-9]{1,12})\b", u_fixed)
    if m:
        val = m.group(1)
        if not any(w in val for w in ["WORD", "STORE", "SHOP", "CENTER", "SERVICE", "CARE", "MOBILE", "AUTHORIS"]):
            return val
    # Pattern 3: Inline Sub: sentence — "Model No.-SM-A166PZKBINS"
    m = re.search(r"(?:MODEL|MODE[LI]|MOOR|MOOEL)\s*N[Oo0]?\.?[-:\s]*([S][M]-[A-Z][0-9]{3,5}[A-Z0-9]{0,18})", u_fixed)
    if m: return m.group(1)
    # Pattern 4: OCR mangling of SM prefix — 'SM AIEEE ZK' → reconstruct
    m = re.search(r"\bSM\s+([A-Z][0-9]{3,4}[A-Z0-9]{3,18})\b", u_fixed)
    if m: return "SM-" + m.group(1)
    # Pattern 5: Bare model token like A176B, S928B, F741B embedded in text
    m = re.search(r"(?:MODEL|HANDSET).*?\b([AFEMS][0-9]{3,4}[A-Z]{1,5}[0-9]{0,2})\b", u)
    if m:
        tok = m.group(1)
        if not re.match(r'^[0-9]', tok) and len(tok) >= 5:
            return "SM-" + tok
    # Pattern 6: Fuzzy model correction as last resort
    fuzzy = _extract_model_fuzzy(text)
    if fuzzy: return fuzzy
    return None

def _extract_serial(text: str, t: Optional[Dict] = None) -> Optional[str]:
    u = text.upper()
    if t and "serial_regex" in t:
        result = _first(t["serial_regex"], u)
        if result: return result

    # Pattern 1: labeled SL.NO / SERIAL NO / SUL.NO / SLND / SL NO
    m = re.search(
        r"(?:SERIAL\s*NO\.?|SL\.?\s*NO[.:\-]*|SL\s*NO[.:\-]*|SUL\.?NO[.:\-]*|SLND[.:\-]*|S\.?N[O0]\.[.:\-]*|SN[O0][.:\-]*)"
        r"\s*([RZ9][A-Z0-9]{8,17})(?![\w-])",
        u, re.MULTILINE
    )
    if m: return m.group(1)

    # Pattern 2: Sub:-line packed serial — "SL.NO-RZCY21GTXSW" or "SLNO RZCYTOSKOYX"
    m2 = re.search(
        r"(?:SL\.?NO|SUL\.?NO|SLND|SERIAL\s*N[O0])[.:\s\-]*([RZ9][A-Z0-9]{8,17})",
        u
    )
    if m2: return m2.group(1)

    # Pattern 3: "Serial Number-RZCY21DK3XD"
    m3 = re.search(r"SERIAL\s+NUMBER[-\s:]*([RZ9][A-Z0-9]{8,17})", u)
    if m3: return m3.group(1)

    # Pattern 4: standalone Samsung serial prefixes (RZCY, R9ZY, RZGY, ROZY, R9ZG etc.)
    m4 = re.search(r"\b(R(?:ZCY|9ZY|ZGY|ZAY|ZBY|2CX|OZY|9ZG|ZEY|ICY)[A-Z0-9]{5,12})\b", u)
    if m4: return m4.group(1)

    # Pattern 5: any R/Z prefixed 11–15 char alphanumeric near a model number
    m5 = re.search(r"\b([RZ][A-Z0-9]{10,14})\b", u)
    if m5:
        cand = m5.group(1)
        # Must not look like an IMEI (all digits after first char)
        if not re.match(r'^[RZ]\d{10,}$', cand):
            return cand

    return None

def _extract_model_fuzzy(text: str) -> Optional[str]:
    try:
        from app.repair_estimate.fuzzy_matcher import fuzzy_correct_model
        return fuzzy_correct_model(text, threshold=80)
    except Exception:
        return None

def _extract_imei(text: str, t: Optional[Dict] = None) -> Optional[str]:
    u = text.upper()
    if t and "imei_regex" in t:
        result = _first(t["imei_regex"], u)
        if result: return result

    # Pattern 1: labeled IMEI (handles OCR spaces WITHIN the number)
    m = re.search(r"IME[I1]\s*(?:NO\.?|NR\.?|#)?[.:\s-]*(\d[\d\s]{12,18}\d)", u, re.DOTALL)
    if m:
        val = re.sub(r"\s+", "", m.group(1))
        if 14 <= len(val) <= 16: return val

    # Pattern 2: Sub: line — "IMEI NO.-359359371865459" or "IMEI NO. - 3513005 32818154"
    m2 = re.search(r"IME[I1][^\d\n]{0,15}(\d[\d\s]{12,16}\d)", u)
    if m2:
        val = re.sub(r"\s+", "", m2.group(1))
        if 14 <= len(val) <= 16: return val

    # Pattern 3: standalone 15-digit IMEI (starts 35x, 86x, 35x common Samsung)
    m3 = re.search(r"\b((?:35|86|38)[0-9]{13})\b", u)
    if m3: return m3.group(1)

    # Pattern 4: bare 15-digit numeric token (broad fallback)
    m4 = re.search(r"(?<![\d])(3[3-9][0-9]{13})(?![\d])", u)
    if m4: return m4.group(1)

    return None

def _extract_service_center(text: str, t: Optional[Dict] = None) -> Dict[str, Any]:
    u = text.upper()
    name = t.get("service_center_name") if t else None

    _SC_GARBAGE = [
        "ESTIMATE LETTER", "YOUR APPROVAL", "YOUR ESTIMATE", "THE ABOVE",
        "THIS IS TO INFORM", "THIS TS TO INFORM", "INFORM YOU", "DEAR SIR",
        "IE DATE", "REPAIR OF YOUR", "HANDSET BEARING"
    ]

    if not name:
        # "(For MAA VINDHWASANI ENTERPRISES)" → shop name
        name = _first(r"(?:FOR|\(FOR)\s+([A-Z][A-Z\s&.]{3,45}?)\s*(?:\)|ASC|MANAGER|SERVICE|\n|$)", u, re.MULTILINE)
        if name and any(w in name for w in _SC_GARBAGE):
            name = None
    if not name:
        # "ASC Name. THE MOBINET" style
        name = _first(r"ASC\s+NAME[:.\s]+([A-Z][A-Z\s]{3,40}?)(?:\n|SIGN|$)", u)
    if not name:
        # Header line: all-caps shop name not starting with known garbage keywords
        # Also check the line immediately AFTER a generic "SAMSUNG AUTHORISED SERVICE CENTRE" header
        lines_upper = u.splitlines()
        _GENERIC_SAMSUNG = ["SAMSUNG AUTHORISED", "SAMSUNG SERVICE CENTRE", "SAMSUNG CUSTOMER",
                            "SAM SAMSUNG", "SAMSUNG MSC", "SAMSUNG AUTHORIZED"]
        for idx, line in enumerate(lines_upper[:8]):
            ln = line.strip()
            if (len(ln) >= 4 and ln.isupper() and
                    not any(ln.startswith(w) for w in ["DEAR", "TO", "FOR", "DATE", "BILL", "SUB", "REPAIR"]) and
                    not any(g in ln for g in _SC_GARBAGE)):
                if re.search(r"[A-Z]{3,}", ln) and not re.search(r"\d{6,}", ln):
                    # If this line is a generic Samsung header, peek at the next non-empty line
                    if any(g in ln for g in _GENERIC_SAMSUNG):
                        for nxt in lines_upper[idx+1:idx+4]:
                            nln = nxt.strip()
                            if (len(nln) >= 4 and nln.isupper() and
                                    not any(nln.startswith(w) for w in ["SAMSUNG", "DEAR", "TO", "FOR", "DATE", "AUTHORIZED", "AUTHORISED", "S A M"]) and
                                    not re.search(r"\d{6,}", nln)):
                                name = nln[:50]
                                break
                        # If no specific name found after generic header, keep generic as last resort
                        if not name:
                            name = ln[:50]
                    else:
                        name = ln[:50]
                    break
    if not name:
        name = _first(r"([A-Z\s]{4,40}SERVICE\s+CENTER)", u)
    if not name:
        name = _first(r"CUSTOMER\s*SERVICE[\n\r\s]{1,4}([A-Z\s]+?)(?:\n|SAMSUNG)", u)
    # Final garbage check
    if name and any(g in name.upper() for g in _SC_GARBAGE):
        name = None

    address_lines = []
    lines = u.splitlines()
    for i, ln in enumerate(lines):
        if name and name[:15] in ln:
            for j in range(i+1, min(i+5, len(lines))):
                addr_ln = lines[j].strip()
                if any(k in addr_ln for k in ["ROAD", "STREET", "FLOOR", "MALL", "COMPLEX", "NEAR", "OPP", "DIST", "NAGAR"]):
                    address_lines.append(addr_ln)
                elif re.search(r"\d{6}", addr_ln):
                    address_lines.append(addr_ln)
                    break
    address = ", ".join(address_lines) if address_lines else None

    phone = _first(r"(?:TEL|MOB|PH(?:ONE)?)[:\s.]*([6-9]\d{9})", u) or _first(r"([6-9]\d{9})", u)

    # GSTIN: robust extraction with OCR correction
    gstin = _extract_gstin(u)

    return {
        "name": name,
        "address": address,
        "phone": phone,
        "gstin": gstin,
        "pan": _first(r"\bPAN\s*[-:]?\s*([A-Z]{5}\d{4}[A-Z])\b", u)
    }

def _extract_gstin(text: str) -> Optional[str]:
    """Robust GSTIN extractor: handles OCR corruption (O vs 0, spaces, label variants)."""
    u = text.upper()
    # Pattern 1: Standard 15-char GSTIN (with Z near end)
    m = re.search(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", u)
    if m: return m.group(1)
    # Pattern 2: Near GSTIN/GST NO label - grab the next 14-17 alphanum chars
    m2 = re.search(r"GST(?:IN)?[.:\s#-]*([A-Z0-9]{14,17})", u)
    if m2:
        v = m2.group(1).strip()
        # Fix leading O→0 (OCR misread)
        if v and v[0] == 'O': v = '0' + v[1:]
        if len(v) >= 14: return v
    # Pattern 3: GSTIN with spaces or garbage chars - near label, relax the Z requirement
    m3 = re.search(r"GST(?:IN)?\s*[=:\-\.\s]+([0-9O]{2}[A-Z0-9O]{10,14})", u)
    if m3:
        v = m3.group(1).replace('O', '0', 1).strip()
        if len(v) >= 14: return v
    return None


_CUSTOMER_NOISE = {
    "SAMSUNG", "SERVICE", "INFINIT", "INFORM", "ENGINEER", "HANDSET",
    "ESTIMATE", "REPAIR", "CENTRE", "CENTER", "AUTHOR"
}
_NAME_GARBAGE = (
    "^TO[,.]?\\s*$",  # handled separately
)


def _is_valid_name(name: Optional[str]) -> bool:
    if not name or len(name) < 3:
        return False
    nu = name.upper()
    if nu in ("THE", "FOR", "AND", "OUR", "MAN", "SIR", "DEAR", "SUB", "REF"):
        return False
    if re.search(r"\b(INFORM|ENGINEER|HANDSET|SAMSUNG|ESTIMATE|REPAIR|AUTHORIZED|CENTRE|CENTER)\b", nu):
        return False
    # Reject if starts with digit or looks like phone
    if re.match(r'^[0-9]', name):
        return False
    # Must have at least one proper word (2+ alpha chars)
    if not re.search(r'[A-Z]{2,}', nu):
        return False
    return True


def _extract_customer(text: str, t: Optional[Dict] = None) -> Dict[str, Any]:
    u = text.upper()
    name = None

    # Strategy 1: template-specific regex
    if t and "customer_name_regex" in t:
        raw = _first(t["customer_name_regex"], u)
        if raw:
            name = re.sub(r"[\r\n]+", " ", raw).strip()
            if not _is_valid_name(name):
                name = None

    # Strategy 2: "CUSTOMER NAME : Ahamed Chelli   CLAIM NO."
    if not name:
        m = re.search(
            r"CUSTOMER\s*NAM[EA][\s:|\-]+([A-Z][A-Z\s.]{2,40}?)\s*(?:CLAIM|CRN|DATE|ADDRESS|PH|MOB|\d|\n)",
            u
        )
        if m: name = _clean(m.group(1))

    # Strategy 3: Multi-line "CUSTOMER\nNAME" → value on same or next line
    if not name:
        lines = u.splitlines()
        for i, ln in enumerate(lines):
            if "CUSTOMER" in ln and "NAME" in ln:
                m = re.search(
                    r"CUSTOMER\s*NAM[EA][\s:|\-]*([ A-Z.]{3,40}?)(?:\s*(?:CLAIM|CRN|DATE|ADDRESS|PH|MOB|\d{10})|$)",
                    ln
                )
                if m and m.group(1).strip():
                    name = _clean(m.group(1))
                elif i + 1 < len(lines):
                    nxt = lines[i + 1].strip()
                    # Avoid picking address lines
                    if len(nxt) > 2 and not any(k in nxt for k in ["PH:", "MOB:", "DATE", "ADDRESS", "CLAIM"]):
                        name = nxt
                break

    # Strategy 4: "SUMAN BHARTI DATE : 17.03.2026" — name before DATE on same line
    if not name:
        m = re.search(r"^([A-Z][A-Z\s.]{3,40}?)\s+DATE\s*[:\-]", u, re.MULTILINE)
        if m:
            cand = _clean(m.group(1))
            words = cand.split()
            if 2 <= len(words) <= 5 and not any(w in cand for w in ["BILL", "NO", "SAMSUNG", "YOUR", "REPAIR", "AUTHORIZED"]):
                name = cand

    # Strategy 5: "C/O" or "C\O" prefix — "C/O. Mr-DHIRENDRA KUMAR MOB:"
    if not name:
        m = re.search(
            r"C[/\\][O0][.\s]*(?:MR\.?|MS\.?|MRS?\.?)?[-:\s]*([A-Z][A-Z\s.]{2,40}?)\s*(?:MOB|PH|TEL|\d{10}|$)",
            u, re.MULTILINE
        )
        if m:
            cand = _clean(m.group(1))
            if _is_valid_name(cand):
                name = cand

    # Strategy 6: Next non-empty line after "TO," or "TO."
    if not name:
        lines = u.splitlines()
        for i, ln in enumerate(lines):
            if re.match(r"^TO[,.\s]?\s*$", ln.strip()):
                for j in range(i + 1, min(i + 5, len(lines))):
                    nxt = lines[j].strip()
                    # Skip generic salutation lines
                    if nxt and len(nxt) > 3 and not any(w in nxt for w in [
                        "SAMSUNG", "BILL", "DATE", "INFINIT", "DEAR", "SIR", "MADAM", "MR /", "MS /"
                    ]):
                        name = _clean(nxt)
                        break
                if name: break

    # Strategy 7: "DEALER NAME:" or "BUYER NAME:" style
    if not name:
        m = re.search(
            r"(?:DEALER|BUYER|OWNER)\s+NAME\s*[:\-]+\s*([A-Z][A-Z\s.]{2,40}?)(?:\s*$|[\n,])",
            u, re.MULTILINE
        )
        if m: name = _clean(m.group(1))

    # Strategy 8: "Name & Address of the Buyer" → next non-empty line (Mobile Planet format)
    if not name:
        m = re.search(r"NAME\s*[&]\s*ADDRESS\s+OF\s+THE\s+BUYER[\n\r\s]+([A-Z][A-Z\s.]{2,40})[\n\r]", u)
        if m: name = _clean(m.group(1))

    # Normalize and validate
    if name:
        name = re.sub(r"[\r\n]+.*", "", name).strip()
        name = re.sub(r"\s+(?:MOB|PH|GSTIN|DATE|BILL|CLAIM|CRN|REG)\b.*$", "", name, flags=re.IGNORECASE).strip()
        if not _is_valid_name(name):
            name = None

    if t and "customer_phone_regex" in t:
        phone = _first(t["customer_phone_regex"], u) or _first(r"\b([6-9]\d{9})\b", u)
    else:
        phone = _first(r"\b([6-9]\d{9})\b", u)

    # Try to extract customer address: look for line after customer name
    address = None
    if name:
        nu = name.upper()
        lines = u.splitlines()
        for i, ln in enumerate(lines):
            if nu[:10] in ln:
                for j in range(i + 1, min(i + 3, len(lines))):
                    nxt = lines[j].strip()
                    if nxt and len(nxt) > 3 and not re.search(
                        r"MOB|PH|DATE|BILL|CLAIM|IMEI|SERIAL|MODEL|GSTIN", nxt
                    ):
                        if re.search(r"[A-Z]{3,}", nxt) and not re.search(r"^[6-9]\d{9}$", nxt):
                            address = nxt[:80]
                            break
                break

    return {"name": name, "address": address, "phone": phone}

# Part code patterns: GH/BN/AD standard codes, plus heavily OCR-mangled variants (GHa2-, GHBZ- etc.)
# ASSY/SVC/PBA only match with hyphen/dot (NOT space) to avoid matching 'SVC ASSY COVER' in descriptions
_PART_CODE_PAT = re.compile(
    r"\b((?:GH[A-Z0-9]{2}|BN[A-Z0-9]{2}|AD[A-Z0-9]{2}|CNS1|ASSY|SVC|PBA)[-._]+[A-Z0-9]{4,16})",
    re.I
)

# Amount pattern: digits with optional comma separators and 2 decimal places
# Matches amounts like 1,234.56 or 1234,56 (common OCR error) or 1234, 5678
_AMT_PAT = re.compile(r"\b([\d]{1,3}(?:[\s,]\d{3})*[.,\s]\d{2,4})\b")


def _parse_item_line_amounts(line_text: str):
    """
    Extract (unit_price, cgst_amt, sgst_amt, total_amount) from a single item line.
    Strategy: collect all monetary values on the line, the last one is the total.
    """
    # Find all potential amounts ignoring numbers followed by % or purely alphabetic contexts
    raw = re.findall(r'(?<![A-Za-z0-9])(\d{1,6}(?:,\d{3})*(?:\.\d{1,2})?)(?!\s*%|[A-Za-z0-9])', line_text)
    vals = []
    for r in raw:
        v = _normalize_amount(r)
        if v is None:
            continue
        # Skip HSN codes
        if '.' not in r and len(r.replace(',', '').replace(' ', '')) in (8, 11, 14, 15):
            continue
        # Skip years
        if v in [2024.0, 2025.0, 2026.0]:
            continue
        # Skip obvious tiny quantities if they're integer-like and small
        if v <= 2 and '.' not in r:
            continue
        if v > 0:
            vals.append(v)

    # Broad OCR-noise fallback (comma/space as decimal separator)
    if not vals:
        raw = re.findall(r'\b\d+(?:,\d{3})*[,\s]\d{2,4}\b', line_text)
        for r in raw:
            v = _normalize_amount(r)
            if v is None:
                continue
            if '.' not in r and len(r.replace(',', '').replace(' ', '')) in (8, 11, 14, 15):
                continue
            if v <= 28 and len(r.strip()) <= 2:
                continue
            if v not in [2024.0, 2025.0, 2026.0] and v > 0:
                vals.append(v)

    if not vals:
        return None, None, None, None

    total = vals[-1]
    unit_p = vals[-4] if len(vals) >= 4 else vals[0] if len(vals) >= 2 else None
    cgst_amt = vals[-3] if len(vals) >= 4 else None
    sgst_amt = vals[-2] if len(vals) >= 4 else None

    return unit_p, cgst_amt, sgst_amt, total


def _items_fallback_keyword(text: str) -> List[Dict[str, Any]]:
    """Extract line items for all GH/BN/AD part codes."""
    items = []
    seen_pc = set()
    seen_lines = set()
    lines = text.splitlines()

    for match in _PART_CODE_PAT.finditer(text.upper()):
        pc = match.group(1).strip()
        if pc in seen_pc:
            continue

        # Find the source line
        start_pos = match.start()
        line_start = text.rfind("\n", 0, start_pos) + 1
        if line_start in seen_lines:
            continue
        seen_lines.add(line_start)
        line_end_idx = text.find("\n", start_pos)
        if line_end_idx == -1:
            line_end_idx = len(text)
        item_line = text[line_start:line_end_idx]

        # Description: text between part code end and first number on same line
        after_pc = item_line[item_line.upper().find(pc) + len(pc):]
        desc_m = re.match(r"[\s,;]*([A-Z][A-Z0-9 /.()+_\-,]{1,60}?)(?=\s+[\d]|$)", after_pc.strip(), re.I)
        desc = _clean(desc_m.group(1)) if desc_m else pc
        # Clean HSN/SAC-like numeric suffixes from description
        desc = re.sub(r"\s+\d{8}$", "", desc).strip() or pc

        unit_p, cgst_amt, sgst_amt, total = _parse_item_line_amounts(after_pc)

        # If no amount found on same line, try next non-empty line (multi-line OCR format)
        if (total is None or total <= 0):
            next_line_start = text.find("\n", line_end_idx) + 1
            next_line_end = text.find("\n", next_line_start)
            if next_line_end == -1: next_line_end = len(text)
            next_line = text[next_line_start:next_line_end].strip()
            if next_line and not re.search(_PART_CODE_PAT, next_line.upper()):
                unit_p2, cgst2, sgst2, total2 = _parse_item_line_amounts(next_line)
                if total2 and total2 > 0:
                    unit_p, cgst_amt, sgst_amt, total = unit_p2, cgst2, sgst2, total2

        if total is None or total <= 0:
            continue

        seen_pc.add(pc)
        items.append({
            "sno": len(items) + 1,
            "part_code": pc,
            "hsn_sac": _first(r"\b(\d{8})\b", after_pc),
            "description": desc,
            "quantity": 1,
            "unit_price": unit_p,
            "cgst_amount": cgst_amt,
            "sgst_amount": sgst_amt,
            "total_amount": total,
        })

    # ── Salvage Pass 2: Row Geometry Heuristics (for missing part codes) ───────
    # When OCR is too bad to find GH82- codes, look for lines with 3+ decimal amounts
    _SKIP_SALVAGE_WORDS = [
        "TOTAL", "SUBTOTAL", "GRAND", "NET.AMT", "ROUND", "FIGURE", "LABOUR",
        "GST", "CGST", "SGST", "IGST", "SERVICE TAX", "TAX AMT", "PARTS TOTAL",
        "PH ", "GST NO", "TEL ", "DATE", "INV ", "ADDRESS", "REF.", "NAME",
        "CUSTOMER", "CONTACT", "NARHE", "OTHERS"
    ]
    for i, line in enumerate(lines):
        # Skip if we already harvested this line via Part Code
        if any(it.get("description", "") in line for it in items):
            continue
        u_line = line.upper()
        if any(w in u_line for w in _SKIP_SALVAGE_WORDS):
            continue
        # Look for 3+ monetary amounts (including integers) on the same line
        nums = re.findall(r'(?<![A-Za-z0-9])(\d{1,6}(?:,\d{3})*(?:\.\d{1,2})?)(?!\s*%|[A-Za-z0-9])', line)
        if len(nums) >= 3:
            try:
                vals = [_normalize_amount(n) for n in nums]
                # Filter obvious non-amount values: years, GST rates
                clean_vals = [v for v in vals if v and v not in [2024.0, 2025.0, 2026.0, 9.0, 18.0, 28.0]]
                if len(clean_vals) < 2: continue
                final_tot = clean_vals[-1]
                if final_tot and final_tot > 50:
                    desc_raw = re.sub(r"[\d,.%]+", "", line).strip()
                    desc_raw = re.sub(r"\s{2,}", " ", desc_raw).strip("| ,:-")
                    if len(desc_raw) > 3:
                        items.append({
                            "sno": len(items) + 1,
                            "part_code": None,
                            "description": desc_raw[:100],
                            "quantity": 1,
                            "unit_price": clean_vals[-2] if len(clean_vals) >= 2 else None,
                            "total_amount": final_tot
                        })
            except:
                continue

    # ── Salvage Pass 3: 2-amount heuristic for simpler bill formats ─────────────────────────────
    # Runs if Pass 1+2 found nothing OR found part codes but no amounts
    # Documents where item lines have ONLY (description + total), no inline GST columns
    # e.g. Galaxy Word: "GH82-38489A  DISPLAY ASSEMBLY  7,650.00"
    if not items:
        _SKIP3 = [
            "TOTAL", "GRAND", "SUBTOTAL", "SUB TOTAL", "GST", "CGST", "SGST", "IGST",
            "LABOUR", "SERVICE TAX", "FIGURE", "ROUND", "OTHERS",
            "DATE", "NAME", "ADDRESS", "PHONE", "MOB", "CONTACT",
            "PH:", "TEL:", "EMAIL", "GSTIN", "ESTIMATE"
        ]
        for line in lines:
            u_line = line.upper()
            if any(w in u_line for w in _SKIP3):
                continue
            # Must contain at least one part-like description word (alpha chars)
            if not re.search(r'[A-Za-z]{3,}', line):
                continue
            # Find 1 to 4 monetary amounts
            nums = re.findall(r'(?<![A-Za-z0-9])(\d{1,6}(?:,\d{3})*(?:\.\d{1,2})?)(?!\s*%|[A-Za-z0-9])', line)
            if len(nums) < 1 or len(nums) > 4:
                continue
            try:
                vals = [_normalize_amount(n) for n in nums]
                clean_vals = [v for v in vals if v and v > 50 and v not in [2024.0, 2025.0, 2026.0]]
                if not clean_vals:
                    continue
                final_tot = clean_vals[-1]
                # Description: text before the first number
                desc_raw = re.split(r'(?<![A-Za-z0-9])\d{1,6}(?:,\d{3})*(?:\.\d{1,2})?(?!\s*%|[A-Za-z0-9])', line)[0].strip()
                desc_raw = re.sub(r'^\s*\d+\s*[|.)]?\s*', '', desc_raw)  # remove leading sno
                desc_raw = re.sub(r'[|\[\]]+', ' ', desc_raw).strip(' ,-|')
                desc_raw = re.sub(r'\s{2,}', ' ', desc_raw)
                if len(desc_raw) >= 3 and final_tot > 50:
                    # Check for part code in description
                    pc_m = re.search(r'\b(GH[0-9B]{2}-[A-Z0-9]{5,8})\b', desc_raw, re.I)
                    items.append({
                        'sno': len(items) + 1,
                        'part_code': pc_m.group(1).upper() if pc_m else None,
                        'description': desc_raw[:100],
                        'quantity': 1,
                        'unit_price': clean_vals[-2] if len(clean_vals) >= 2 else final_tot,
                        'total_amount': final_tot
                    })
            except:
                continue

    return items[:25]  # Cap at 25 to avoid noise blowup

def _extract_totals(text: str, t: Optional[Dict] = None) -> Dict[str, Any]:
    u = text.upper()

    # ── Grand Total ──────────────────────────────────────────────────────────
    gt_pat = t.get("grand_total_regex") if t else None
    gt = _normalize_amount(_first(gt_pat, u)) if gt_pat else None

    if not gt:
        # "GRAND TOTAL" — grab LAST number on the line (handles trailing garbage)
        for m in re.finditer(r"GRAN[DT]\s*TOTAL[^\n]*", u):
            nums = re.findall(r"[\d,]+\.\d{2}", m.group())
            if nums:
                gt = _normalize_amount(nums[-1])
                break
    if not gt:
        # "TOTAL AMOUNT = 52733" / "TOTAL AMOUNT figures in Rs. 27653"
        m = re.search(r"TOTAL\s+AMOUNT[^\d\n]{0,60}([\d,]+(?:\.\d{2})?)", u)
        if m: gt = _normalize_amount(m.group(1))
    if not gt:
        # "Total Repair Charges  6338.44" or "TOTAL REPAIR 19515.07" or "rota 5,497.07"
        m = re.search(r"(?:TOTAL\s+REPAIR|ROTA[L]?)(?:\s*CHARGES?)?[^\d\n]{0,60}([\d,]+(?:\.\d{2})?)", u)
        if m:
            v = _normalize_amount(m.group(1))
            if v and v > 50: gt = v
    if not gt:
        # "Total Part Cost  T5290.02" / "Total Part Price"
        m = re.search(r"TOTAL\s*PART\s*(?:COST|PRICE)[^\d\n]{0,30}([\d,]+\.\d{2})", u)
        if m: gt = _normalize_amount(m.group(1))
    if not gt:
        # "TOTAL  8785.02" bare amount at end of a TOTAL line (SA Communication style)
        m = re.search(r"^TOTAL[\s:]+([\d,]{3,10}\.\d{2})\s*$", u, re.MULTILINE)
        if m: gt = _normalize_amount(m.group(1))
    if not gt:
        # "repair cost | 8262.65" or "figures @ Rs 5740" or "Total Amount @ Rs 5809"
        m = re.search(r"(?:REPAIR\s*COST|FIGURES?\s*(?:@\s*RS|IN\s*RS)|TOTAL\s*AMOUNT\s*FIGURES?\s*IN\s*RS\.?)\s*[|:]?\s*([\d,]{2,10}(?:\.\d{1,2})?)", u)
        if m: gt = _normalize_amount(m.group(1))
    if not gt:
        # Square bracket amount: [3363.58] — totals in table cells
        m = re.search(r"\[([\d,]+\.\d{2})\]", u)
        if m: gt = _normalize_amount(m.group(1))
    if not gt:
        # Star Vision style: "repair cost.*5740" or standalone amount on last lines
        for line in reversed(u.splitlines()[-15:]):
            line = line.strip()
            m = re.search(r"RS\.?\s*([\d,]{3,10}(?:\.\d{2})?)\s*$", line)
            if m:
                v = _normalize_amount(m.group(1))
                if v and v > 100:
                    gt = v
                    break
    if not gt:
        # "TOTAL AMOUNT 5,497.07" — any "TOTAL" line with trailing decimal amount
        m = re.search(r"^\s*TOTAL[^\n%A-Z]{0,30}([\d,]+\.\d{2})\s*$", u, re.MULTILINE)
        if m: gt = _normalize_amount(m.group(1))
    if not gt:
        # "Grant Total | 5262.85" or "Grunt Total" (OCR noise)
        m = re.search(r"GR[AUI][NAUI][TDC]\s+TOTAL[^\d]*([\d,]+\.\d{2})", u)
        if m: gt = _normalize_amount(m.group(1))
    # Discard obviously wrong tiny totals
    if gt is not None and gt < 50:
        gt = None

    # ── Parts Total ──────────────────────────────────────────────────────────
    pt_pat = t.get("parts_total_regex") if t else None
    pt = _normalize_amount(_first(pt_pat, u)) if pt_pat else None
    if not pt:
        m = re.search(r"PARTS?\s*TOTAL[^\d\n]{0,60}([\d,]+\.\d{2})", u)
        if m: pt = _normalize_amount(m.group(1))
    if not pt:
        m = re.search(r"TOT+AL\s*PARTS?[^\d\n]{0,60}([\d,]+\.\d{2})", u)
        if m: pt = _normalize_amount(m.group(1))
    if not pt:
        # "Total Part Cost" / "Total Part Price"
        m = re.search(r"TOTAL\s*PART\s*(?:COST|PRICE)[^\d\n]{0,30}([\d,]+\.\d{2})", u)
        if m: pt = _normalize_amount(m.group(1))
    if not pt:
        # "Total Part Price   10093.10" or "TOTAL PARTS Price"
        m = re.search(r"TOTAL\s*PARTS?\s*PRICE[^\d\n]{0,30}([\d,]+\.\d{2})", u)
        if m: pt = _normalize_amount(m.group(1))
    if not pt:
        # "SUB TOTAL", "SUBTOTAL", "SUB-TOTAL" — taxable amount before GST
        m = re.search(r"SUB[-\s]?TOTAL[^\d\n]{0,40}([\d,]+\.\d{2})", u)
        if m: pt = _normalize_amount(m.group(1))
    if not pt:
        # "NET AMOUNT", "NET AMT", "TAXABLE AMOUNT", "TAXABLE VALUE", "ASSESSABLE VALUE"
        m = re.search(r"(?:NET\s*AM(?:OUNT|T)|TAXABLE\s*(?:AMOUNT|VALUE|AMT)|ASSESSABLE\s*VALUE)[^\d\n]{0,40}([\d,]+\.\d{2})", u)
        if m: pt = _normalize_amount(m.group(1))


    # ── Labour Charge ─────────────────────────────────────────────────────────
    lc_pat = t.get("labour_charge_regex") if t else None
    lc = _normalize_amount(_first(lc_pat, u)) if lc_pat else None
    if not lc:
        # "LABOUR CHARGE 425.00", "LABOUR COST 350", "LABOR CHARGES", "LAB CHARGE"
        m = re.search(
            r"LAB(?:OU?R)?\s*(?:CHARGES?|COST|CHG|RS\.?)?[^\d\n]{0,60}([\d,]+(?:\.\d{2})?)",
            u
        )
        if m:
            lc_val = _normalize_amount(m.group(1))
            if lc_val and 50 <= lc_val <= 8000:
                lc = lc_val
    if not lc:
        # "LABOUR COST 350" or "LABOUR 550" as standalone line
        m = re.search(
            r"(?:^|[\s,])(?:LABOUR|LABOR|LAB(?:OUR)?)\s+COST\s+([\d,]+(?:\.\d{2})?)(?:\s|$)",
            u, re.MULTILINE
        )
        if m:
            lc_val = _normalize_amount(m.group(1))
            if lc_val and 50 <= lc_val <= 8000:
                lc = lc_val
    if not lc:
        # "Labour Charge  _ \\ 550" or bare "LABOUR  550" ending a line
        m = re.search(
            r"(?:^|[\s,])(?:LABOUR|LABOR|LAB)\s+(?:CHARGES?\s*)?[\s_~.\\]*([\d,]+(?:\.\d{2})?)\s*$",
            u, re.MULTILINE
        )
        if m:
            lc_val = _normalize_amount(m.group(1))
            if lc_val and 50 <= lc_val <= 8000:
                lc = lc_val
    if not lc:
        # "tapos Cmacges : 350.00" (OCR mangled LABOUR CHARGES)
        # Catches "Laver COSTION] Labor" and similar
        m = re.search(r"(?:LAV|LAB|LAP)(?:OU?R|OR)?\s*(?:C[OA]S?T|CH|\[)?[^\d\n]{0,30}([\d,]+(?:\.\d{2})?)\s*$", u, re.MULTILINE)
        if m:
            lc_val = _normalize_amount(m.group(1))
            if lc_val and 50 <= lc_val <= 8000:
                lc = lc_val
    if not lc:
        # Service charge as proxy for labour (e.g. Galaxy Word: "Service Charge | 350.00")
        m = re.search(r"SERVICE\s*CHARGE[^\d\n]{0,40}([\d,]+(?:\.\d{2})?)\s*$", u, re.MULTILINE)
        if m:
            lc_val = _normalize_amount(m.group(1))
            if lc_val and 50 <= lc_val <= 8000:
                lc = lc_val

    # ── GST (total GST paid — must be a real rupee amount, not a rate) ─────────
    total_gst = None
    # Look for a labelled GST line that ends with a monetary amount (has decimals)
    m = re.search(r"^\s*GST[^\n%]*\b([\d,]+\.\d{2})\s*$", u, re.MULTILINE)
    if m: total_gst = _normalize_amount(m.group(1))
    if not total_gst:
        # "GST 18.00% .... 76.50" — skip the rate, get the last number on the line
        m = re.search(r"GST\s+\d{1,2}\.?\d*%?[^\d\n]*([\d,]+\.\d{2})", u)
        if m: total_gst = _normalize_amount(m.group(1))

    # ── Others / Gas charging ─────────────────────────────────────────────────
    others = _normalize_amount(
        _first(r"OTHERS[^\d]*([\d,]+(?:\.\d{2})?)", u)
        or _first(r"GAS\s*CH(?:AR)?G[^\d]*([\d,]+(?:\.\d{2})?)", u)
    )

    # ── CGST / SGST / IGST totals (look for labelled summary lines) ─────────────────────
    # Pattern: allow optional rate (e.g. "9%" or "9.0%") between label and amount
    cgst = _normalize_amount(_last(r"CGST\s*(?:\d{1,2}\.?\d*%?)?\s*[^\d\n]{0,10}([\d,]+\.\d{2})", u))
    if not cgst:
        cgst = _normalize_amount(_first(r"C\s*GST\s*(?:\d{1,2}\.?\d*%?)?\s*[^\d\n]{0,5}([\d,]+\.\d{2})", u))
    sgst = _normalize_amount(_last(r"SGST\s*(?:\d{1,2}\.?\d*%?)?\s*[^\d\n]{0,10}([\d,]+\.\d{2})", u))
    if not sgst:
        sgst = _normalize_amount(_first(r"S\s*GST\s*(?:\d{1,2}\.?\d*%?)?\s*[^\d\n]{0,5}([\d,]+\.\d{2})", u))
    igst = _normalize_amount(_last(r"IGST\s*(?:\d{1,2}\.?\d*%?)?\s*[^\d\n]{0,10}([\d,]+\.\d{2})", u))
    # Backfill total_gst from cgst+sgst
    if cgst and sgst and not total_gst:
        total_gst = round(cgst + sgst, 2)
    # Backfill both cgst and sgst from total_gst
    if total_gst and not cgst and not sgst and not igst:
        half = round(total_gst / 2, 2)
        cgst = half
        sgst = round(total_gst - half, 2)
    if igst and not total_gst:
        total_gst = igst

    # ── Service Tax ───────────────────────────────────────────────────────────
    # "Service Tax   18.00%   99.00" → skip the rate, get the last decimal amount
    svc_tax = None
    m = re.search(r"SERVICE\s*TAX[^\n]*?\b(\d{2,}\.\d{2})\s*$", u, re.MULTILINE)
    if m:
        svc_tax = _normalize_amount(m.group(1))
    if not svc_tax:
        # Fallback: "Service Tax  @18%  ... 99.00"
        m = re.search(r"SERVICE\s*TAX\s*(?:@?\d{1,2}%)?[^\d\n]*([\d,]+\.\d{2})", u)
        if m:
            svc_tax = _normalize_amount(m.group(1))

    return {
        "parts_total": pt,
        "labour_charges": lc,
        "others_charges": others,
        "service_tax": svc_tax,
        "cgst": cgst,
        "sgst": sgst,
        "igst": igst,
        "total_gst": total_gst,
        "grand_total": gt,
        "amount_in_words": _first(
            r"(?:TOTAL\s+AMOUNT\s+)?(?:FIGURE[S]?\s+IN\s+RS\.?|IN\s+WORDS)[:\s]*([A-Za-z\s]+(?:ONLY|RUPEES)[A-Za-z\s]*)",
            text, re.IGNORECASE
        )
    }


def _build_designated_columns(parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    sc  = parsed.get("service_center") or {}
    cus = parsed.get("customer") or {}
    dev = parsed.get("device") or {}
    doc = parsed.get("document_info") or {}
    tot = parsed.get("totals") or {}
    return [
        {"document_type":           doc.get("document_type")},
        {"document_number":         doc.get("document_number")},
        {"job_no":                  doc.get("job_no")},
        {"bill_no":                 doc.get("bill_no")},
        {"claim_no":                doc.get("claim_no")},
        {"complaint_no":            doc.get("complaint_no")},
        {"crn":                     doc.get("crn")},
        {"reg_no":                  doc.get("reg_no")},
        {"date":                    doc.get("date")},
        {"date_of_purchase":        doc.get("date_of_purchase")},
        {"service_center_name":     sc.get("name")},
        {"service_center_address":  sc.get("address")},
        {"service_center_phone":    sc.get("phone")},
        {"service_center_gstin":    sc.get("gstin")},
        {"service_center_pan":      sc.get("pan")},
        {"customer_name":           cus.get("name")},
        {"customer_address":        cus.get("address")},
        {"customer_phone":          cus.get("phone")},
        {"model_number":            dev.get("model_number")},
        {"serial_number":           dev.get("serial_number")},
        {"imei":                    dev.get("imei")},
        {"parts_total":             tot.get("parts_total")},
        {"labour_charges":          tot.get("labour_charges")},
        {"others_charges":          tot.get("others_charges")},
        {"service_tax":             tot.get("service_tax")},
        {"cgst":                    tot.get("cgst")},
        {"sgst":                    tot.get("sgst")},
        {"igst":                    tot.get("igst")},
        {"total_gst":               tot.get("total_gst")},
        {"grand_total":             tot.get("grand_total")},
        {"amount_in_words":         tot.get("amount_in_words")},
    ]


def parse_samsung_repair_estimate(file_path: str) -> Dict[str, Any]:
    try:
        raw_text = _ocr_extract(file_path)
    except ValueError:
        from PIL import Image as _PILImage
        raw_text = _ocr_extract(_PILImage.open(file_path))

    if not raw_text or not raw_text.strip():
        return _nullify_blanks({"detected": False, "reason": "Empty OCR output"})
        
    u = raw_text.upper()
    valid_keywords = ["SAMSUNG", "CLAIM", "REPAIR", "ESTIMATE", "TOTAL AMO", "AMOVE", "I WAVE", "EST FORM", "AUTHORISED SERVICE", "AUTHORIZED SERVICE"]
    if not any(k in u for k in valid_keywords):
        # Gracefully reject documents that lack generic electronics repair/Samsung keywords
        return _nullify_blanks({"detected": False, "reason": "Not recognized as a Samsung Estimate"})

    template = _identify_shop(raw_text)

    bill_no      = _extract_bill_no(raw_text, template)
    job_no       = _extract_job_no(raw_text, template)
    complaint_no = _extract_complaint_no(raw_text, template)
    claim_no     = _extract_claim_no(raw_text)
    crn          = _extract_crn(raw_text)
    reg_no       = _extract_reg_no(raw_text)
    dop          = _extract_dop(raw_text)

    # Device info
    device = {
        "model_number": _extract_model(raw_text, template) or _extract_model_fuzzy(raw_text),
        "serial_number": _extract_serial(raw_text, template),
        "imei": _extract_imei(raw_text, template)
    }

    device["complaint_no"] = complaint_no

    items = _items_fallback_keyword(raw_text)
    totals = _extract_totals(raw_text, template)

    # Backfill labour charges from items if missing or clearly wrong
    item_labour = sum(float(it["total_amount"]) for it in items if any(k in it.get("description", "").upper() for k in ["LAB", "SERVICE", "CHARGES"]) and it.get("total_amount"))
    if item_labour > 0:
        if totals.get("labour_charges") is None or totals.get("labour_charges") > 10000:
            totals["labour_charges"] = round(item_labour, 2)

    # Backfill grand total from item sum if still missing or suspiciously low/high compared to item sum
    item_sum = round(sum(float(it["total_amount"]) for it in items if it.get("total_amount")), 2)
    if items:
        # If extracted total is null OR item sum is significantly higher (handles misread 5263 -> 350)
        if totals.get("grand_total") is None or (item_sum > totals.get("grand_total") * 1.5):
             totals["grand_total"] = item_sum
             
    # Backfill parts_total from grand only when labour/tax are absent (pure parts invoice)
    if totals.get("parts_total") is None and items:
        totals["parts_total"] = item_sum

    # Backfill parts_total from grand_total minus known charges when items=0
    if totals.get("parts_total") is None and totals.get("grand_total") and not items:
        lc_v = totals.get("labour_charges") or 0
        gst_v = totals.get("total_gst") or 0
        oth_v = totals.get("others_charges") or 0
        stax_v = totals.get("service_tax") or 0
        parts_estimate = round(totals["grand_total"] - lc_v - gst_v - oth_v - stax_v, 2)
        if parts_estimate > 50:
            totals["parts_total"] = parts_estimate

    # Backfill total_gst from CGST+SGST+IGST if not extracted
    if totals.get("total_gst") is None:
        c = totals.get("cgst") or 0
        s = totals.get("sgst") or 0
        i = totals.get("igst") or 0
        if c + s + i > 0:
            totals["total_gst"] = round(c + s + i, 2)

    document_info = {
        "document_type"  : "Repair Estimate",
        "document_number": bill_no or job_no or claim_no or complaint_no,
        "bill_no"        : bill_no,
        "job_no"         : job_no,
        "claim_no"       : claim_no,
        "complaint_no"   : complaint_no,
        "crn"            : crn,
        "reg_no"         : reg_no,
        "date_of_purchase": dop,
        "date"           : _extract_date(raw_text, template),
    }

    # Heuristic Total Check:
    # If generic missing total but items found, sum the items
    if not totals["grand_total"] and items:
        # Summing total_amounts
        valid_items_totals = [it["total_amount"] for it in items if it.get("total_amount")]
        if valid_items_totals:
            totals["grand_total"] = sum(valid_items_totals)
    
    # Generic Row Items Heuristic:
    # If the user has extremely noisy OCR, searching for 'GH82' pattern might fail
    # We can salvage items by looking for numeric arrays at the end of lines
    if not items:
        salvaged_items = []
        for line in raw_text.splitlines():
            # Looks for: (Description) (1) (price) (tax) (total)
            nums = re.findall(r'(?<![A-Za-z0-9])(\d{1,6}(?:,\d{3})*(?:\.\d{1,2})?)(?!\s*%|[A-Za-z0-9])', line)
            if len(nums) >= 3:
                # Plausible row
                try:
                    price = float(nums[-3].replace(",", ""))
                    tax = float(nums[-2].replace(",", ""))
                    tot = float(nums[-1].replace(",", ""))
                    if price > 50 and tot > price:
                        desc = re.sub(r"[\d,.]+", "", line).strip()
                        if len(desc) > 5 and not "TOTAL" in desc.upper():
                            salvaged_items.append({
                                "sno": len(salvaged_items) + 1,
                                "part_code": None,
                                "description": desc,
                                "quantity": 1,
                                "unit_price": price,
                                "tax_amount": tax,
                                "total_amount": tot
                            })
                except:
                    pass
        if salvaged_items:
            items = salvaged_items
            logger.info("Items salvaged purely natively via row heuristic!")

    result = {
        "detected"           : True,
        "brand"              : "Samsung",
        "document_info"      : document_info,
        "service_center"     : _extract_service_center(raw_text, template),
        "customer"           : _extract_customer(raw_text, template),
        "device"             : device,
        "items"              : items,
        "totals"             : totals,
    }
    result["designated_columns"] = _build_designated_columns(result)

    return _nullify_blanks(result)
