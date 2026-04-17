import re
import json

def clean_amount(amt_str):
    if not amt_str:
        return "0.00"
    # Remove currency codes, symbols and commas
    cleaned = re.sub(r"[A-Z]{3}|[^\d.]", "", str(amt_str))
    try:
        if not cleaned: return "0.00"
        return "{:.2f}".format(float(cleaned))
    except ValueError:
        return "0.00"

def clean_str(s):
    if not s:
        return None
    return re.sub(r"\s+", " ", str(s)).strip()

def parse_rapido_invoice(lines: list) -> dict:
    raw_text = "\n".join(lines).replace("\r", "")
    flat_text = " ".join(lines)
    
    data = {
        "ride_id": None,
        "time_of-ride": None,
        "total": None,
        "pickup": None,
        "drop": None,
        "bill_details": {
            "ride_Charge": None,
            "booking_fees_convenience_charge": None,
            "total_amount": None,
            "paid_using": None
        },
        "invoice_no.": None,
        "invoice_date": None,
        "state": None,
        "tax_catagory": None,
        "place_of_supply": None,
        "GST_number": None,
        "Vehicle_number": None,
        "captain_name": None,
        "customer_name": None,
        "customer_pickup_address": None,
        "tax_bill_details": { # Second bill_details block in user request
            "captain_fee": None,
            "cgst": None,
            "sgst": None,
            "igst": None,
            "ride_charge": None
        },
        "raw_text": raw_text
    }

    # 1. Ride Summary
    rid_m = re.search(r"(?:Ride|Booking)\s*ID\s*[:\-]?\s*([A-Z0-9]+)", raw_text, re.IGNORECASE)
    if rid_m: data["ride_id"] = rid_m.group(1)

    time_m = re.search(r"(\d{1,2}:\d{2}\s*[AP]M)", flat_text, re.IGNORECASE)
    if time_m: data["time_of-ride"] = time_m.group(1)

    total_m = re.search(r"Total\s*Amount\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if total_m: data["total"] = clean_amount(total_m.group(1))

    # Addresses
    pickup_m = re.search(r"Pickup\s*[:\-]?\s*(.*?)(?:\n|Drop|$|Destination)", raw_text, re.IGNORECASE | re.DOTALL)
    if pickup_m: data["pickup"] = clean_str(pickup_m.group(1))
    
    drop_m = re.search(r"Drop\s*[:\-]?\s*(.*?)(?:\n|Bill|$|Fare|Details)", raw_text, re.IGNORECASE | re.DOTALL)
    if drop_m: data["drop"] = clean_str(drop_m.group(1))

    # 2. Bill Details (First Block)
    ride_charge_m = re.search(r"Ride\s*Charge\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if ride_charge_m: data["bill_details"]["ride_Charge"] = clean_amount(ride_charge_m.group(1))
    
    bf_m = re.search(r"(?:Booking\s*Fee|Convenience\s*Charges)\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if bf_m: data["bill_details"]["booking_fees_convenience_charge"] = clean_amount(bf_m.group(1))
    
    data["bill_details"]["total_amount"] = data["total"]
    
    paid_m = re.search(r"Paid\s*using\s*[:\-]?\s*(.*?)(?:\n|Place|$)", raw_text, re.IGNORECASE)
    if paid_m: data["bill_details"]["paid_using"] = clean_str(paid_m.group(1))

    # 3. Tax Invoice Header
    ino_m = re.search(r"Invoice\s*No[^\w]*([A-Z0-9]+)", raw_text, re.IGNORECASE)
    if ino_m: data["invoice_no."] = ino_m.group(1)

    idat_m = re.search(r"(?:Invoice\s*)?Date\s*[:\-]?\s*([A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?\s+\d{4}|\d{2}[-/\s]\d{2}[-/\s]\d{4})", raw_text, re.IGNORECASE)
    if idat_m: data["invoice_date"] = idat_m.group(1)

    state_m = re.search(r"State\s*[:\-]?\s*(.*?)(?:\n|GSTIN|$)", raw_text, re.IGNORECASE)
    if state_m: data["state"] = clean_str(state_m.group(1))

    cat_m = re.search(r"Tax\s*Category\s*[:\-]?\s*([^|\n]+)", raw_text, re.IGNORECASE)
    if cat_m: data["tax_catagory"] = clean_str(cat_m.group(1))

    pos_m = re.search(r"Place\s*of\s*Supply\s*[:\-]?\s*(.*?)(?:\n|State|$)", raw_text, re.IGNORECASE)
    if pos_m: data["place_of_supply"] = clean_str(pos_m.group(1))

    gst_m = re.search(r"GST\s*(?:Number|IN)?\s*[:\-]?\s*([A-Z0-9]{15})", raw_text, re.IGNORECASE)
    if gst_m: data["GST_number"] = gst_m.group(1)

    # 4. Captain and Vehicle
    vno_m = re.search(r"([A-Z]{2}\d{2}[A-Z]{1,2}\d{4})", raw_text)
    if vno_m: data["Vehicle_number"] = vno_m.group(1)

    cap_m = re.search(r"(?:Captain|Driver)\s*Name\s*[:\-]?\s*(.*?)(?:\n|Vehicle|$)", raw_text, re.IGNORECASE)
    if cap_m: data["captain_name"] = clean_str(cap_m.group(1))

    cust_m = re.search(r"Customer\s*Name\s*[:\-]?\s*(.*?)(?:\n|Captain|$)", raw_text, re.IGNORECASE)
    if cust_m: data["customer_name"] = clean_str(cust_m.group(1))

    # Customer Pickup Address (often same as pickup)
    data["customer_pickup_address"] = data["pickup"]

    # 5. Tax Bill Details (Second Block)
    cap_fee_m = re.search(r"Captain\s*Fee\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if cap_fee_m: data["tax_bill_details"]["captain_fee"] = clean_amount(cap_fee_m.group(1))
    
    cgst_m = re.search(r"CGST\s*(?:\([^)]*\))?\s*[:\-]?\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if cgst_m: data["tax_bill_details"]["cgst"] = clean_amount(cgst_m.group(1))

    sgst_m = re.search(r"SGST\s*(?:\([^)]*\))?\s*[:\-]?\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if sgst_m: data["tax_bill_details"]["sgst"] = clean_amount(sgst_m.group(1))

    igst_m = re.search(r"IGST\s*(?:\([^)]*\))?\s*[:\-]?\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if igst_m: data["tax_bill_details"]["igst"] = clean_amount(igst_m.group(1))

    data["tax_bill_details"]["ride_charge"] = data["bill_details"]["ride_Charge"]

    return data
