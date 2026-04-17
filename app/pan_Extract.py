"""
PAN card: one Paddle OCR pass → list[{text, confidence}] (same shape as xiomi invoice flow)
→ parse_pan_card() pulls pan_no / name / father_name / dob.
Uses paddle_ocr_engine.extract_text_paddle_light (no doc-orientation / unwarp pipeline).
"""
import re
from PIL import Image


def _clean(s: str) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


_SKIP_NOISE = {
    "INCOME", "TAX", "DEPARTMENT", "GOVT", "GOVERNMENT", "OF", "INDIA",
    "PERMANENT", "ACCOUNT", "NUMBER", "CARD", "SIGNATURE",
    "AADHAAR", "DOB", "DATE", "BIRTH",
}


def _normalize_pan_token(token: str) -> str:
    """PAN format: AAAAA9999A — fix common OCR confusions."""
    t = re.sub(r"[^A-Z0-9]", "", (token or "").upper())
    if len(t) != 10:
        return ""
    chars = list(t)
    for i in [0, 1, 2, 3, 4, 9]:
        if chars[i] == "0":
            chars[i] = "O"
        if chars[i] == "1":
            chars[i] = "I"
    for i in [5, 6, 7, 8]:
        if chars[i] in {"O", "D", "Q"}:
            chars[i] = "0"
        if chars[i] in {"I", "L"}:
            chars[i] = "1"
        if chars[i] == "S":
            chars[i] = "5"
        if chars[i] == "B":
            chars[i] = "8"
        if chars[i] == "Z":
            chars[i] = "2"
    return "".join(chars)


def _extract_pan(text: str) -> str:
    up = (text or "").upper()
    m = re.search(r"\b([A-Z]{5}\d{4}[A-Z])\b", up)
    if m:
        return m.group(1)
    for tok in set(re.findall(r"\b[A-Z0-9]{10}\b", up)):
        norm = _normalize_pan_token(tok)
        if norm and re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", norm):
            return norm
    spaced = re.sub(r"[^A-Z0-9]", " ", up)
    for c in spaced.split():
        if 6 <= len(c) <= 14:
            c2 = re.sub(r"\s+", "", c)
            if len(c2) == 10:
                norm = _normalize_pan_token(c2)
                if norm and re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", norm):
                    return norm
    return ""


def _extract_dob(text: str) -> str:
    up = (text or "").upper()
    m = re.search(
        r"(?:DATE\s*OF\s*BIRTH|DOB)\s*[:\-]?\s*([0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4})",
        up,
    )
    if m:
        return m.group(1).replace(".", "/").replace("-", "/")
    m2 = re.search(r"\b([0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{4})\b", up)
    if m2:
        return m2.group(1).replace(".", "/").replace("-", "/")
    return ""


def _line_value_same_or_next(lines: list[str], i: int) -> str:
    ln = lines[i]
    m = re.search(r"(?:[:\-])\s*([A-Z][A-Z\s\.]{2,})$", ln, re.I)
    if m:
        v = _clean(m.group(1))
        if len(v) >= 6 and len(v.split()) >= 2:
            return v
    stripped = re.sub(r"(NAME|FATHER'?S?\s*NAME|DATE\s*OF\s*BIRTH|DOB)", "", ln, flags=re.I)
    stripped = _clean(stripped)
    if stripped and len(stripped) >= 6 and len(stripped.split()) >= 2 and not re.search(r"\d", stripped):
        return stripped
    for j in range(i + 1, min(i + 4, len(lines))):
        cand = _clean(lines[j])
        if not cand or re.search(r"\d", cand):
            continue
        if any(k in cand.upper() for k in _SKIP_NOISE):
            continue
        return cand
    return ""


def _clean_name_line(line: str) -> str:
    s = _clean(line).upper()
    s = re.sub(r"[^A-Z\s\.]", " ", s)
    s = _clean(s)
    parts = [p for p in s.split() if len(p) >= 2]
    return " ".join(parts)


def parse_pan_card(ocr_lines) -> dict:
    """Same input style as parse_xiaomi_invoice: list of dicts with 'text' keys."""
    lines: list[str] = []
    for it in (ocr_lines or []):
        if isinstance(it, dict):
            t = str(it.get("text", "")).strip()
        else:
            t = str(it).strip()
        if t:
            lines.append(t)

    up_lines = [_clean(x).upper() for x in lines]
    full_text = "\n".join(up_lines)

    pan_no = _extract_pan(full_text)
    dob = _extract_dob(full_text)

    name = ""
    father_name = ""

    for idx, ln in enumerate(up_lines):
        if not name and re.search(r"\bNAME\b", ln) and "FATHER" not in ln:
            name = _clean_name_line(_line_value_same_or_next(up_lines, idx))
        if not father_name and re.search(r"\bFATHER", ln):
            father_name = _clean_name_line(_line_value_same_or_next(up_lines, idx))

    if not name or not father_name:
        candidates: list[tuple[int, str]] = []
        for i, ln in enumerate(up_lines):
            if not ln or len(ln) < 4 or re.search(r"\d", ln):
                continue
            if any(k in ln for k in _SKIP_NOISE):
                continue
            if re.fullmatch(r"(NAME|FATHER'?S?\s*NAME|DATE\s*OF\s*BIRTH|DOB)", ln.strip()):
                continue
            cleaned = _clean_name_line(ln)
            if 6 <= len(cleaned) <= 45 and len(cleaned.split()) >= 2:
                candidates.append((i, cleaned))
        seen = set()
        uniq = []
        for _, c in candidates:
            if c not in seen:
                seen.add(c)
                uniq.append(c)
        if not name and len(uniq) >= 1:
            name = uniq[0]
        if not father_name and len(uniq) >= 2:
            father_name = uniq[1]

    return {
        "pan_no": pan_no or None,
        "name": name or None,
        "father_name": father_name or None,
        "dob": dob if (dob and re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", dob)) else None,
    }


def extract_pan_from_image(image_path: str) -> dict:
    """Single Paddle OCR (light pipeline) → parse (xiomi-style ocr_lines)."""
    from app.paddle_ocr_engine import extract_text_paddle_light

    pil = Image.open(image_path).convert("RGB")
    ocr_lines = extract_text_paddle_light(pil)
    return parse_pan_card(ocr_lines)
