# app/document_classifier.py

import re

def detect_document_type(text: str):
    """
    Detects document type from OCR text
    Returns: (doc_type, side)
    """

    text = text.upper()

    # -------------------------
    # 🏦 BANKS
    # -------------------------
    if "STATE BANK OF INDIA" in text or "SBI" in text:
        return "BANK_SBI", "UNKNOWN"

    if "CENTRAL BANK OF INDIA" in text:
        return "BANK_CBI", "UNKNOWN"

    if "BANK" in text:
        return "BANK", "UNKNOWN"

    # -------------------------
    # 🪪 PAN CARD
    # -------------------------
    if "INCOME TAX DEPARTMENT" in text:
        return "PAN", "FRONT"

    # -------------------------
    # 🪪 AADHAAR (IMPROVED)
    # -------------------------
    aadhaar_keywords = [
        "AADHAAR",
        "UIDAI",
        "GOVERNMENT OF INDIA",
        "UNIQUE IDENTIFICATION",
        "आधार",
        "भारत सरकार"
    ]

    if any(k in text for k in aadhaar_keywords):

        # BACK SIDE detection
        if (
            "ADDRESS" in text
            or "S/O" in text
            or "D/O" in text
            or "W/O" in text
            or re.search(r"\b\d{6}\b", text)  # pincode
        ):
            return "AADHAAR", "BACK"

        return "AADHAAR", "FRONT"

    # -------------------------
    # 🚗 DRIVING LICENSE
    # -------------------------
    if (
        "DRIVING LICENCE" in text
        or "DRIVING LICENSE" in text
        or "DL NO" in text
        or "LICENCE NO" in text
    ):
        return "DL", "FRONT"

    # -------------------------
    # 🛂 PASSPORT
    # -------------------------
    if "PASSPORT" in text and "INDIA" in text:
        return "PASSPORT", "FRONT"

    return "UNKNOWN", "UNKNOWN"
