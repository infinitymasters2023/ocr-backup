import re

def parse_payment_proof(ocr_lines):

    texts = [x["text"] for x in ocr_lines if x.get("text")]
    raw = "\n".join(texts).upper()

    result = {
        "document_type": "PAYMENT_PROOF",
        "payment_status": "SUCCESS" if "SUCCESS" in raw else None,
        "transaction_type": "UPI",

        "reference_number": None,
        "transaction_date": None,
        "transaction_time": None,

        "payee_name": None,
        "payee_upi_id": None,

        "payer_account": None,
        "payer_upi_id": None,

        "amount": None,
        "currency": "INR",

        "remarks": None,
        "raw_text": texts
    }

    # ------------------ Reference
    m = re.search(r'REFERENCE\s*NUMBER\s*[:\-]?\s*(\d{10,20})', raw)
    if m:
        result["reference_number"] = m.group(1)

    # ------------------ Date / Time
    m = re.search(
        r'(\d{1,2}\s+[A-Z]+\s+\d{4})\s+AT\s+(\d{1,2}:\d{2}\s*[AP]M)',
        raw
    )
    if m:
        result["transaction_date"] = m.group(1).title()
        result["transaction_time"] = m.group(2)

    # ------------------ Amount (FIXED - handles amounts < 1000 correctly)
    result["amount"] = None

    for i, line in enumerate(texts):
        if "AMOUNT" in line.upper():

            # Match optional ₹ or unicode rupee, then the number
            m = re.search(r'[₹\u20b9]?\s*([\d,]+(?:\.\d+)?)', line)

            if not m and i + 1 < len(texts):
                m = re.search(r'[₹\u20b9]?\s*([\d,]+(?:\.\d+)?)', texts[i+1])

            if m:
                amt = m.group(1).replace(",", "").strip()

                # FIX 1: leading ₹ noise — ONLY strip if value is > 10000
                # (avoids mangling small amounts like 772 OCR'd as 2772)
                if len(amt) >= 5 and amt.startswith(("2", "3")):
                    test_val = int(float(amt))
                    if test_val > 10000:
                        amt = amt[1:]

                # FIX 2: trailing zero noise — ONLY for large amounts
                if len(amt) >= 5 and amt.endswith("0"):
                    test_val = int(float(amt))
                    if test_val % 10 == 0 and test_val > 10000:
                        amt = amt[:-1]

                val = float(amt)

                if val.is_integer():
                    val = int(val)

                if 1 <= val <= 100000:
                    result["amount"] = val
                    break

    # ------------------ Payer UPI ID
    for i, line in enumerate(texts):
        if line.strip().upper() == "FROM UPI ID" and i + 1 < len(texts):
            m = re.search(r'[a-z0-9.\-_]+@[a-z]{3,}', texts[i+1].lower())
            if m:
                result["payer_upi_id"] = m.group()
                break

    # ------------------ Account mask
    m = re.search(r'X{4,}\d{2,4}', raw)
    if m:
        result["payer_account"] = m.group(0)

    # ------------------ Payee Name
    for i, line in enumerate(texts):
        if line.strip().upper() == "TO" and i + 1 < len(texts):
            nxt = texts[i+1].strip()
            if nxt and "UPI" not in nxt.upper() and not re.search(r'@', nxt):
                result["payee_name"] = nxt.title()
                break

    # ------------------ Payee UPI ID (FIXED - also checks next line)
    for i, line in enumerate(texts):
        if "TO UPI ID" in line.upper():
            # Check same line first
            m = re.search(r'[a-z0-9.\-_]+@[a-z]{3,}', line.lower())
            if m:
                result["payee_upi_id"] = m.group()
                break
            # Fallback: check next line
            if i + 1 < len(texts):
                m = re.search(r'[a-z0-9.\-_]+@[a-z]{3,}', texts[i+1].lower())
                if m:
                    result["payee_upi_id"] = m.group()
                    break

    # Fallback payee
    if not result["payee_name"]:
        for line in texts:
            if line.isupper() and ("PRIVATE" in line or "LIMITED" in line):
                result["payee_name"] = line.title()
                break

    # ------------------ Remarks
    for i, line in enumerate(texts):
        if line.strip().upper() == "REMARKS" and i + 1 < len(texts):
            result["remarks"] = texts[i+1].title()
            break

    return result