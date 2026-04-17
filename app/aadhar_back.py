from typing import Any
import re


def _to_lines(ocr_lines: Any) -> list[str]:
    if not ocr_lines:
        return []
    out: list[str] = []
    if isinstance(ocr_lines, str):
        return [ln.strip() for ln in ocr_lines.splitlines() if ln.strip()]
    for it in ocr_lines:
        if isinstance(it, dict):
            t = str(it.get("text", "")).strip()
        else:
            t = str(it).strip()
        if t:
            out.append(t)
    return out


def extract_aadhaar_back_from_image(image_path: str) -> dict:
    """
    Aadhaar back-side extractor (address + aadhaar + pincode).
    Uses the same light Paddle OCR architecture as PAN/Aadhaar-front.
    """
    from PIL import Image
    from app.paddle_ocr_engine import extract_text_paddle_light

    pil = Image.open(image_path).convert("RGB")
    ocr = extract_text_paddle_light(pil)
    lines = _to_lines(ocr)

    parsed = _parse_aadhaar_back_strict(lines)

    # Strip raw text to keep API output clean.
    if isinstance(parsed, dict) and "raw_text" in parsed:
        parsed.pop("raw_text", None)

    # Ensure stable output keys.
    return {
        "aadhaar": parsed.get("aadhaar"),
        "address": parsed.get("address"),
        "pincode": parsed.get("pincode"),
        "name": parsed.get("name"),
        "dob": parsed.get("dob"),
        "gender": parsed.get("gender"),
    }


def _parse_aadhaar_back_strict(lines: list[str]) -> dict:
    """
    Aadhaar BACK parser:
    - Extract Aadhaar number, pincode, address.
    - Does NOT run the "front misclassified as back" shortcut present in
      `app/kyc_parser.py::parse_aadhaar_back()`.
    """
    full_text = " ".join(lines or [])

    # Extract Aadhaar number
    aadhaar = None
    aadhaar_match = re.search(r"\b(\d{4})\s+(\d{4})\s+(\d{4})\b", full_text)
    if aadhaar_match:
        aadhaar = f"{aadhaar_match.group(1)} {aadhaar_match.group(2)} {aadhaar_match.group(3)}"

    # Extract PIN code
    pincode = None
    pin_match = re.search(r"\b(\d{6})\b", full_text)
    if pin_match:
        pincode = pin_match.group(1)

    address = None

    # Prefer "Address:" anchor
    for line in lines:
        if "Address:" in line:
            address_match = re.search(r"Address:\s*(.+)", line)
            if address_match:
                address = address_match.group(1).strip()
                # Append likely continuation lines
                idx = (lines or []).index(line)
                for next_idx in range(idx + 1, len(lines)):
                    next_line = (lines[next_idx] or "").strip()
                    if not next_line:
                        continue
                    # Stop at aadhaar / website / email / year-ish
                    if re.match(r"\d{4}\s+\d{4}\s+\d{4}", next_line):
                        break
                    if "www." in next_line or "@" in next_line:
                        break
                    if re.match(r"^\d{4}$", next_line):
                        break
                    if len(next_line) > 3:
                        address += " " + next_line
                break

    # Fallback: address from lines without anchors
    if not address:
        address_lines: list[str] = []
        skip_patterns = [
            r"^(HRART|Pafeloz|SUT|Unique|Identification|Authority|AADHAAR)$",
            r"^\d{4}\s+\d{4}\s+\d{4}$",
            r"^\d{4}$",
            r"^(help|www)\S+",
            r"^[A-Z]{2,3}$",
        ]

        for line in lines:
            line = (line or "").strip()
            if not line or len(line) <= 5:
                continue
            if any(re.search(pattern, line, re.IGNORECASE) for pattern in skip_patterns):
                continue
            if "Unique" in line or "Identification" in line or "Authority" in line:
                continue
            if "Address:" in line:
                line = re.sub(r"Address:\s*", "", line, flags=re.I)
            address_lines.append(line)

        address = " ".join(address_lines)

    # Clean up address
    if address:
        address = re.sub(r"[\\$}{]+", "", address)
        address = re.sub(r"\s+", " ", address).strip()
        # Remove aadhaar from address if present
        address = re.sub(r"\b\d{4}\s+\d{4}\s+\d{4}\b", "", address)
        address = re.sub(r"\S+@\S+", "", address)
        address = re.sub(r"www\.\S+", "", address)
        address = re.sub(r"\s+\d{4}\s*$", "", address)
        address = re.sub(r"\s+", " ", address).strip()

    return {
        "aadhaar": aadhaar,
        "address": address,
        "pincode": pincode,
        # For output schema consistency; back may not reliably contain these.
        "name": None,
        "dob": None,
        "gender": None,
    }

