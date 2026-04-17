import re
from typing import Any


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _to_text_lines(ocr_lines: Any) -> list[str]:
    """
    Accepts:
      - list[{"text": "...", ...}]
      - list[str]
      - str
    Returns list[str] cleaned and non-empty.
    """
    if not ocr_lines:
        return []
    if isinstance(ocr_lines, str):
        return [ln.strip() for ln in ocr_lines.splitlines() if ln.strip()]
    out: list[str] = []
    for it in ocr_lines:
        if isinstance(it, dict):
            t = str(it.get("text", "")).strip()
        else:
            t = str(it).strip()
        if t:
            out.append(t)
    return out


def parse_aadhaar_front(ocr_lines: Any) -> dict:
    """
    Extract Aadhaar front key-values (no raw text):
      - aadhaar
      - name
      - dob
      - gender
    """
    lines = _to_text_lines(ocr_lines)
    full_text = " ".join(lines)
    up = full_text.upper()

    # Aadhaar: 4-4-4 digits
    aadhaar = ""
    m = re.search(r"\b(\d{4})\s+(\d{4})\s+(\d{4})\b", full_text)
    if m:
        aadhaar = f"{m.group(1)} {m.group(2)} {m.group(3)}"

    # DOB: prefer labelled, else dd/mm/yyyy-like even when glued to OCR text.
    dob = ""
    m2 = re.search(r"(?:DOB|DO\s*B)\s*[:\-]?\s*(\d{1,2}[\/\-.]\d{1,2}[\/\-.]\d{4})", up, re.I)
    if m2:
        dob = m2.group(1)
    else:
        # No word boundaries: OCR often outputs `...DO10/02/1994...`
        m3 = re.search(r"(\d{1,2}[\/\-.]\d{1,2}[\/\-.]\d{4})", up)
        if m3:
            dob = m3.group(1)

    # Some OCR outputs capture only year (e.g., "Year of Birth: 1995")
    if not dob:
        m_year = re.search(r"(?:YEAR\s*OF\s*BIRTH|OF\s*BIRTH)\s*[:\-]?\s*(\d{4})", up, re.I)
        if m_year:
            dob = m_year.group(1)

    # Strict DOB validation:
    # - For full dates: accept only real calendar dates.
    # - For year-only: accept only reasonable years.
    def _validate_dob_value(d: str) -> str:
        if not d:
            return ""
        d2 = (d or "").strip().replace(".", "/").replace("-", "/")
        # Year-only
        if re.fullmatch(r"\d{4}", d2):
            y = int(d2)
            return d2 if 1900 <= y <= 2100 else ""
        # Full date
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", d2)
        if not m:
            return d2
        day = int(m.group(1))
        month = int(m.group(2))
        year = int(m.group(3))
        if year < 1900 or year > 2100:
            return ""
        if month < 1 or month > 12:
            return ""
        # Validate day for month/year
        try:
            from datetime import datetime

            datetime(year, month, day)
        except Exception:
            return ""
        return f"{day:02d}/{month:02d}/{year:04d}"

    dob = _validate_dob_value(dob) if dob else ""

    # Gender
    gender = ""
    if re.search(r"/FEMALE|FEMALE/", up):
        gender = "FEMALE"
    elif re.search(r"/MALE|MALE/", up):
        gender = "MALE"
    else:
        # Some OCRs drop slashes.
        if re.search(r"\bFEMALE\b", up):
            gender = "FEMALE"
        elif re.search(r"\bMALE\b", up):
            gender = "MALE"

    # Name: consecutive alphabetic words excluding known noise labels.
    # Aadhaar templates contain multiple instruction/watermark lines that OCR
    # can mistake as "names", so we blacklist those tokens too.
    skip_words = {
        "GOVERNMENT",
        "OF",
        "INDIA",
        "INCOME",
        "TAX",
        "DEPARTMENT",
        "PERMANENT",
        "ACCOUNT",
        "AADHAAR",
        "PROOF",
        "IDENTITY",
        "CITIZENSHIP",
        "VERIFICATION",
        "AUTHENTICATION",
        "SCANNING",
        "OFFLINE",
        "ONLINE",
        "QR",
        "CODE",
        "HRG",
        "HRSATR",
        "HRE",
        "HRCER",
        "DOB",
        "BIRTH",
        "DATE",
        "MALE",
        "FEMALE",
        "SIGNATURE",
        "ART",
        "SHOULD",
        "USED",
        "WITH",
        "NOT",
        "OR",
    }

    name_candidates: list[str] = []
    for ln in lines:
        # Use words, not entire line; name is usually 2+ tokens
        words = ln.split()
        consecutive: list[str] = []
        for w in words:
            clean_w = re.sub(r"[^A-Za-z]", "", w).upper()
            if (
                clean_w
                and len(clean_w) > 1
                and clean_w not in skip_words
                and not re.search(r"\d", w)
                and clean_w.isalpha()
            ):
                consecutive.append(clean_w)
            else:
                # Keep only realistic name spans (avoid long instruction blocks)
                if 2 <= len(consecutive) <= 5:
                    name_candidates.append(" ".join(consecutive))
                elif len(consecutive) == 1:
                    # Aadhaar names are sometimes single-token (e.g., "PRAVEENA")
                    t0 = consecutive[0]
                    if len(t0) >= 4 and any(v in t0 for v in "AEIOU") and t0 not in skip_words:
                        name_candidates.append(t0)
                consecutive = []
        if 2 <= len(consecutive) <= 5:
            name_candidates.append(" ".join(consecutive))
        elif len(consecutive) == 1:
            t0 = consecutive[0]
            if len(t0) >= 4 and any(v in t0 for v in "AEIOU") and t0 not in skip_words:
                name_candidates.append(t0)

    # Prefer realistic person-name candidates:
    # - Aadhaar OCR often includes long instruction blocks; those have 4+ tokens.
    # - Real names are usually 2-3 tokens.
    # So we rank by closeness to 2 tokens, then prefer longer.
    def _name_rank(cand: str) -> tuple[int, int]:
        toks = cand.split()
        wc = len(toks)
        return (abs(wc - 2), -len(cand))

    name = sorted(name_candidates, key=_name_rank)[0] if name_candidates else ""

    return {
        "aadhaar": aadhaar if aadhaar else None,
        "name": name if name else None,
        "dob": dob.replace(".", "/").replace("-", "/") if dob else None,
        "gender": gender if gender else None,
    }


def extract_aadhaar_front_from_image(image_path: str) -> dict:
    """
    Single light PaddleOCR pass (PAN-like architecture) + parse.
    """
    from PIL import Image
    from app.paddle_ocr_engine import extract_text_paddle_light

    pil = Image.open(image_path).convert("RGB")

    # Fast first pass
    ocr_lines = extract_text_paddle_light(pil)
    parsed = parse_aadhaar_front(ocr_lines)

    # Conservative retry if critical fields are missing.
    # This avoids slowing down the majority of requests.
    if not parsed.get("aadhaar") or not parsed.get("dob"):
        try:
            ocr_lines2 = extract_text_paddle_light(pil, max_width=1100)
            parsed2 = parse_aadhaar_front(ocr_lines2)
            if parsed2.get("aadhaar") and parsed2.get("dob"):
                return parsed2
        except Exception:
            pass

    return parsed

