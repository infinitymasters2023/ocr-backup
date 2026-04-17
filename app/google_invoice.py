import re
import json

def clean_amount(amt_str):
    if not amt_str:
        return "0.00"
    # Remove currency symbols and commas
    cleaned = re.sub(r"[^\d.]", "", str(amt_str))
    try:
        if not cleaned: return "0.00"
        return "{:.2f}".format(float(cleaned))
    except ValueError:
        return "0.00"

def rectify_fragmented_text(text: str) -> str:
    """Ultra-aggressive rectification for character-fragmented lines."""
    if not text: return text
    
    # If the line is highly fragmented (lots of dots)
    if text.count(".") > 5:
        # Only preserve dots if they look like a currency decimal (digit.2digits)
        text = re.sub(r"(\d)\.(\d{2})\b", r"\1__DEC__\2", text)
        # Remove all other dots
        text = text.replace(".", "")
        # Restore true decimals
        text = text.replace("__DEC__", ".")
        
        # Join words shattered by spaces
        # Identify single characters or digits separated by exactly 1 space
        # We'll do this a few times to join sequences
        for _ in range(4):
            text = re.sub(r"\b(\w)\s+(\w)\b", r"\1\2", text)
            
    text = re.sub(r"\s+", " ", text).strip()
    return text

def clean_str(s):
    if not s:
        return None
    return re.sub(r"\s+", " ", str(s)).strip()

def parse_google_invoice(lines: list) -> dict:
    raw_text = "\n".join(lines).replace("\r", "")
    flat_text = " ".join(lines)
    
    data = {
        "address": None,
        "gstin": None,
        "pan": None,
        "invoice_number": None,
        "bill_to": {
            "address": None,
            "gstin": None,
            "pan": None,
            "place_of_supply/ state_code": None
        },
        "details": {
            "invoice_number": None,
            "invoice_date": None,
            "billing_ID": None,
            "Account_ID": None,
            "HSN": None
        },
        "total_in_USD": None,
        "summary_for": None,
        "subtotal_In_USD": None,
        "GST": None,
        "Total_In_USD": None,
        "raw_text": raw_text
    }

    # 1. Google Info (Top Right)
    google_m = re.search(r"Google\s*Asia\s*Pacific\s*Pte\.\s*Ltd\.\s*\n(.*?)(?=\s*GSTIN|$)", raw_text, re.DOTALL | re.IGNORECASE)
    if google_m: data["address"] = clean_str(google_m.group(1))

    ggst_m = re.search(r"GSTIN\s*[:\-]\s*([A-Z0-9]{15})", raw_text, re.IGNORECASE)
    if ggst_m: data["gstin"] = ggst_m.group(1)

    gpan_m = re.search(r"PAN\s*[:\-]\s*([A-Z]{5}\d{4}[A-Z])", raw_text, re.IGNORECASE)
    if gpan_m: data["pan"] = gpan_m.group(1)

    # 2. Global Invoice Number
    inv_m = re.search(r"Invoice\s*number\s*[:\-]\s*(\d{10})", raw_text, re.IGNORECASE)
    if inv_m: data["invoice_number"] = inv_m.group(1)

    # 3. Bill To
    bt_m = re.search(r"Bill\s*to\s*\n(.*?)(?=\s*GSTIN|$)", raw_text, re.DOTALL | re.IGNORECASE)
    if bt_m: data["bill_to"]["address"] = clean_str(bt_m.group(1))

    bgst_m = re.search(r"Bill\s*to.*?GSTIN\s*[:\-]\s*([A-Z0-9]{15})", raw_text, re.DOTALL | re.IGNORECASE)
    if not bgst_m:
        bgst_m = re.findall(r"GSTIN\s*[:\-]\s*([A-Z0-9]{15})", raw_text, re.IGNORECASE)
        if len(bgst_m) > 1: data["bill_to"]["gstin"] = bgst_m[1]
    else:
        data["bill_to"]["gstin"] = bgst_m.group(1)

    bpan_m = re.search(r"Bill\s*to.*?PAN\s*[:\-]\s*([A-Z]{5}\d{4}[A-Z])", raw_text, re.DOTALL | re.IGNORECASE)
    if not bpan_m:
        bpan_m = re.findall(r"PAN\s*[:\-]\s*([A-Z]{5}\d{4}[A-Z])", raw_text, re.IGNORECASE)
        if len(bpan_m) > 1: data["bill_to"]["pan"] = bpan_m[1]
    else:
        data["bill_to"]["pan"] = bpan_m.group(1)

    pos_m = re.search(r"Place\s*of\s*Supply/State\s*Code\s*[:\-]\s*(\d+)", raw_text, re.IGNORECASE)
    if pos_m: data["bill_to"]["place_of_supply/ state_code"] = pos_m.group(1)

    # Use rectified text for searching details which are often fragmented
    clean_raw = "\n".join([rectify_fragmented_text(line) for line in lines])

    # 4. Details Block
    # Try global invoice number first, then search in clean_raw
    inv_num_m = re.search(r"Invoices*numbers*[.:\s]*(\d{10})", clean_raw, re.IGNORECASE)
    data["details"]["invoice_number"] = inv_num_m.group(1) if inv_num_m else data["invoice_number"]

    idat_m = re.search(r"Invoice\s*date\s*[.:\s]*([A-Z][a-z]{2}\s*\d{1,2},?\s*\d{4})", clean_raw, re.IGNORECASE)
    if idat_m: data["details"]["invoice_date"] = idat_m.group(1)

    billid_m = re.search(r"Billing\s*ID\s*[.:\s]*([\d-]+)", clean_raw, re.IGNORECASE)
    if billid_m: data["details"]["billing_ID"] = billid_m.group(1).strip("-")

    accid_m = re.search(r"Account\s*ID\s*[.:\s]*([A-Z0-9-]+)", clean_raw, re.IGNORECASE)
    if accid_m: data["details"]["Account_ID"] = accid_m.group(1).strip("-")

    hsn_m = re.search(r"HSN\s*[.:\-]*\s*(\d+)", clean_raw, re.IGNORECASE)
    if hsn_m: data["details"]["HSN"] = hsn_m.group(1)

    # 5. Financials
    # Total in USD (Large bold amount)
    # Usually appears like "Total in USD $0.00"
    t_usd_m = re.search(r"Total\s*in\s*USD\s*\$\s*([\d,.]+)", raw_text, re.IGNORECASE)
    if t_usd_m: data["total_in_USD"] = clean_amount(t_usd_m.group(1))

    sum_m = re.search(r"Summary\s*for\s*([A-Z][a-z]{2}\s+\d{1,2},?\s+\d{4}\s*-\s*[A-Z][a-z]{2}\s+\d{1,2},?\s+\d{4})", raw_text, re.IGNORECASE)
    if sum_m: data["summary_for"] = sum_m.group(1)

    sub_m = re.search(r"Subtotal\s*in\s*USD\s*\$\s*([\d,.]+)", raw_text, re.IGNORECASE)
    if sub_m: data["subtotal_In_USD"] = clean_amount(sub_m.group(1))

    gst_v_m = re.search(r"GST\s*\(\d+%\)\s*\$\s*([\d,.]+)", raw_text, re.IGNORECASE)
    if gst_v_m: data["GST"] = clean_amount(gst_v_m.group(1))

    # Final Total line
    # Sometimes just "Total in USD" again at bottom
    total_final_m = re.findall(r"Total\s*in\s*USD\s*\$\s*([\d,.]+)", raw_text, re.IGNORECASE)
    if len(total_final_m) > 0:
        data["Total_In_USD"] = clean_amount(total_final_m[-1])

    return data
