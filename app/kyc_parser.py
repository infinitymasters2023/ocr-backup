# app/kyc_parser.py

import re
from app.document_classifier import detect_document_type


def parse_kyc(ocr_lines: list[str]):
    full_text = " ".join(ocr_lines)
    doc_type, side = detect_document_type(full_text)

    if doc_type == "PAN":
        data = parse_pan(ocr_lines)

    elif doc_type == "AADHAAR":
        if side == "FRONT":
            data = parse_aadhaar_front(ocr_lines)
        else:
            data = parse_aadhaar_back(ocr_lines)

    elif doc_type == "DL":
        data = parse_dl(ocr_lines)

    elif doc_type == "PASSPORT":
        data = parse_passport(ocr_lines)

    else:
        return {
            "status": "FAILED",
            "doc_type": "UNKNOWN",
            "message": "Unsupported document"
        }

    return {
        "status": "SUCCESS",
        "doc_type": doc_type,
        "side": side,
        "data": data
    }


# -------------------------
# PAN PARSER (IMPROVED)
# -------------------------
# -------------------------
# PAN PARSER (COMPLETELY REWRITTEN)
# -------------------------
def parse_pan(lines):
    data = {
        "name": None,
        "father_name": None,
        "dob": None,
        "pan": None,
        "raw_text": lines
    }

    full_text = " ".join(lines)
    
    # Extract PAN number - must be exactly 10 characters: 5 letters, 4 digits, 1 letter
    pan_match = re.search(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b", full_text)
    if pan_match:
        data["pan"] = pan_match.group(1)

    # Extract DOB - DD/MM/YYYY format
    dob_match = re.search(r"\b(\d{2}/\d{2}/\d{4})\b", full_text)
    if dob_match:
        data["dob"] = dob_match.group(1)

    # Define words to skip when looking for name
    skip_words = {
        "INCOME", "TAX", "DEPARTMENT", "GOVT", "GOVERNMENT", "OF", "INDIA",
        "PERMANENT", "ACCOUNT", "NUMBER", "CARD", "SIGNATURE", "DATE",
        "FATHER", "NAME", "BTTUR", "FAHTPT", "AIT", "HROOR", "ERANIA", "PARA",
        "ZITEMELUA", "KUMA"  # Common OCR errors in Hindi text
    }

    # Look for name - should be all caps, alphabetic, 2-4 words
    name_candidates = []
    
    for i, line in enumerate(lines):
        line = line.strip()
        
        # Skip lines with numbers, special keywords, or too short
        if (not line or 
            len(line) < 3 or
            re.search(r'\d', line) or
            any(skip in line.upper() for skip in skip_words)):
            continue
        
        # Check if line is mostly alphabetic (name-like)
        words = line.split()
        clean_words = []
        
        for word in words:
            # Remove non-alphabetic characters
            clean_word = re.sub(r'[^A-Za-z]', '', word)
            
            # Valid name word: 2+ letters, not a skip word
            if (len(clean_word) >= 2 and 
                clean_word.upper() not in skip_words and
                clean_word.isalpha()):
                clean_words.append(clean_word.upper())
        
        # If we found 2-4 valid name words, this could be a name
        if 2 <= len(clean_words) <= 4:
            candidate = " ".join(clean_words)
            # Prefer names that are 10-40 characters (typical name length)
            if 10 <= len(candidate) <= 40:
                name_candidates.append((i, candidate, len(clean_words)))
    
    # Extract name (first valid candidate found)
    if name_candidates:
        # Sort by: more words is better, then by position
        name_candidates.sort(key=lambda x: (-x[2], x[0]))
        data["name"] = name_candidates[0][1]
    
    # Extract father's name - usually comes after the name
    father_candidates = []
    
    for i, line in enumerate(lines):
        line = line.strip()
        
        # Skip lines with numbers, special keywords, or too short
        if (not line or 
            len(line) < 3 or
            re.search(r'\d', line) or
            any(skip in line.upper() for skip in ["INCOME", "TAX", "DEPARTMENT", "GOVT", "INDIA", "PERMANENT", "ACCOUNT", "NUMBER", "CARD", "SIGNATURE"])):
            continue
        
        # Skip the name line itself
        if data["name"] and line.upper() in data["name"]:
            continue
        
        # Check if line is mostly alphabetic
        words = line.split()
        clean_words = []
        
        for word in words:
            clean_word = re.sub(r'[^A-Za-z]', '', word)
            
            if (len(clean_word) >= 2 and 
                clean_word.upper() not in skip_words and
                clean_word.isalpha()):
                clean_words.append(clean_word.upper())
        
        # If we found 2-4 valid name words
        if 2 <= len(clean_words) <= 4:
            candidate = " ".join(clean_words)
            if 10 <= len(candidate) <= 40:
                father_candidates.append((i, candidate))
    
    # Get father's name (second valid candidate, or first if name wasn't found)
    if father_candidates:
        if len(father_candidates) >= 2:
            data["father_name"] = father_candidates[1][1]
        elif len(father_candidates) == 1 and not data["name"]:
            data["father_name"] = father_candidates[0][1]

    return data
# -------------------------
# AADHAAR FRONT (COMPLETELY REWRITTEN)
# -------------------------
def parse_aadhaar_front(lines):
    data = {
        "name": None,
        "dob": None,
        "gender": None,
        "aadhaar": None,
        "raw_text": lines
    }

    full_text = " ".join(lines)

    # Extract Aadhaar number - look for 4 groups of 4 digits
    aadhaar_match = re.search(r"\b(\d{4})\s+(\d{4})\s+(\d{4})\b", full_text)
    if aadhaar_match:
        data["aadhaar"] = f"{aadhaar_match.group(1)} {aadhaar_match.group(2)} {aadhaar_match.group(3)}"

    # Extract DOB - look for pattern with or without "DOB:"
    dob_match = re.search(r"DOB:\s*(\d{2}/\d{2}/\d{4})", full_text)
    if dob_match:
        data["dob"] = dob_match.group(1)
    else:
        dob_match = re.search(r"\b(\d{2}/\d{2}/\d{4})\b", full_text)
        if dob_match:
            data["dob"] = dob_match.group(1)

    # Extract Gender
    if re.search(r"/FEMALE|FEMALE/", full_text):
        data["gender"] = "FEMALE"
    elif re.search(r"/MALE|MALE/", full_text):
        data["gender"] = "MALE"

    # Extract Name - look for consecutive words that form a name
    name_candidates = []
    skip_words = {
        "GOVERNMENT", "OF", "INDIA", "HRG", "HRSATR", "HRE", "HRCER",
        "DOB", "MALE", "FEMALE", "ART", "AAT", "AADHAAR"
    }
    
    for i, line in enumerate(lines):
        words = line.strip().split()
        
        # Look for consecutive capitalized words that could be a name
        consecutive_name_words = []
        for word in words:
            # Clean word
            clean_word = re.sub(r'[^A-Za-z]', '', word)
            
            if (clean_word and 
                len(clean_word) > 1 and 
                clean_word.upper() not in skip_words and
                not re.search(r'\d', word) and  # No digits
                clean_word.isalpha()):  # Only letters
                consecutive_name_words.append(clean_word)
            else:
                # Break sequence if we hit non-name word
                if len(consecutive_name_words) >= 2:
                    name_candidates.append(" ".join(consecutive_name_words))
                consecutive_name_words = []
        
        # Check end of line too
        if len(consecutive_name_words) >= 2:
            name_candidates.append(" ".join(consecutive_name_words))

    # Pick the best name candidate (longest one, usually the actual name)
    if name_candidates:
        data["name"] = max(name_candidates, key=len)

    return data


# -------------------------
# AADHAAR BACK (IMPROVED ADDRESS EXTRACTION)
# -------------------------
# -------------------------
# AADHAAR BACK (IMPROVED WITH AADHAAR NUMBER)
# -------------------------
def parse_aadhaar_back(lines):
    full_text = " ".join(lines)
    
    # Check if this is actually a FRONT card misclassified as BACK
    # If it has name structure and DOB, treat it as FRONT
    has_dob = re.search(r"DOB:\s*\d{2}/\d{2}/\d{4}", full_text)
    has_aadhaar = re.search(r"\b\d{4}\s+\d{4}\s+\d{4}\b", full_text)
    has_gender = re.search(r"/(MALE|FEMALE)", full_text)
    
    if has_dob or (has_aadhaar and has_gender):
        # This is actually a FRONT card, parse it accordingly
        return parse_aadhaar_front(lines)
    
    # Extract Aadhaar number
    aadhaar = None
    aadhaar_match = re.search(r"\b(\d{4})\s+(\d{4})\s+(\d{4})\b", full_text)
    if aadhaar_match:
        aadhaar = f"{aadhaar_match.group(1)} {aadhaar_match.group(2)} {aadhaar_match.group(3)}"
    
    # Extract PIN code
    pin_match = re.search(r"\b(\d{6})\b", full_text)
    pincode = pin_match.group(1) if pin_match else None
    
    # Look for address line that starts with "Address:"
    address = None
    for line in lines:
        if "Address:" in line:
            # Extract everything after "Address:"
            address_match = re.search(r"Address:\s*(.+)", line)
            if address_match:
                address = address_match.group(1).strip()
                # Check if address continues on next lines
                idx = lines.index(line)
                for next_idx in range(idx + 1, len(lines)):
                    next_line = lines[next_idx].strip()
                    # Stop at Aadhaar number, website, email, or year
                    if (re.match(r"\d{4}\s+\d{4}\s+\d{4}", next_line) or
                        "www." in next_line or
                        "@" in next_line or
                        re.match(r"^\d{4}$", next_line)):
                        break
                    # Add this line to address
                    if next_line and len(next_line) > 3:
                        address += " " + next_line
                break
    
    # If no "Address:" found, try to extract address from lines
    if not address:
        address_lines = []
        skip_patterns = [
            r"^(HRART|Pafeloz|SUT|Unique|Identification|Authority|AADHAAR)$",
            r"^\d{4}\s+\d{4}\s+\d{4}$",  # Aadhaar number
            r"^\d{4}$",  # Year
            r"^(help|www)\S+",  # Email/website
            r"^[A-Z]{2,3}$",  # Short abbreviations
        ]
        
        for line in lines:
            line = line.strip()
            # Skip junk lines
            if any(re.search(pattern, line, re.IGNORECASE) for pattern in skip_patterns):
                continue
            # Skip lines with "Unique Identification Authority"
            if "Unique" in line or "Identification" in line or "Authority" in line:
                continue
            # Add valid address lines
            if line and len(line) > 5:
                # Check if it starts with Address:
                if "Address:" in line:
                    line = re.sub(r"Address:\s*", "", line)
                address_lines.append(line)
        
        address = " ".join(address_lines)
    
    # Clean up the address
    if address:
        # Remove special characters and extra spaces
        address = re.sub(r"[\\$}{]+", "", address)
        address = re.sub(r"\s+", " ", address).strip()
        
        # Remove Aadhaar number if present
        address = re.sub(r"\b\d{4}\s+\d{4}\s+\d{4}\b", "", address)
        
        # Remove email and website
        address = re.sub(r"\S+@\S+", "", address)
        address = re.sub(r"www\.\S+", "", address)
        
        # Remove year if at the end
        address = re.sub(r"\s+\d{4}\s*$", "", address)
        
        # Clean up again
        address = re.sub(r"\s+", " ", address).strip()
    
    return {
        "aadhaar": aadhaar,
        "address": address,
        "pincode": pincode,
        "raw_text": lines
    }

# -------------------------
# DL PARSER
# -------------------------
def parse_dl(lines):
    return {"raw_text": lines}


# -------------------------
# PASSPORT PARSER
# -------------------------
def parse_passport(lines):
    return {"raw_text": lines}