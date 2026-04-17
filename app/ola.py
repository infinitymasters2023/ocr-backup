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

def parse_ola_invoice(lines: list) -> dict:
    raw_text = "\n".join(lines).replace("\r", "")
    flat_text = " ".join(lines)
    
    data = {
        "Driver_name": None,
        "cab": None,
        "cab_number": None,
        "Operator State/UT:": None,
        "service tax catagory": None,
        "SAC_Code": None,
        "invoice_ID": None,
        "Invoice_date": None,
        "Customer_name": None,
        "Mobile_number": None,
        "Pickup Address": None,
        "Customer_ride_number": None,
        "ride-fee": None,
        "CGST": None,
        "SGST": None,
        "subtotal": None,
        "total": None,
        "raw_text": raw_text
    }

    # 1. Driver and Cab Details
    # Driver Name often comes after "Driver Trip Invoice" or at the start of the block
    driver_m = re.search(r"Driver\s*Trip\s*Invoice\s*\n\s*(.*?)(?:\n|$)", raw_text, re.IGNORECASE)
    if driver_m:
        data["Driver_name"] = clean_str(driver_m.group(1))
    else:
        # Fallback search for name-like pattern
        driver_m = re.search(r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+){2,})", raw_text)
        if driver_m: data["Driver_name"] = clean_str(driver_m.group(1))

    cab_m = re.search(r"(Ola\s*Mini\s*-\s*[^|\n]+|Mini\s*-\s*[^|\n]+)", raw_text, re.IGNORECASE)
    if cab_m: data["cab"] = clean_str(cab_m.group(1))

    # Cab Number: MH02GH6709 format
    cn_m = re.search(r"([A-Z]{2}\d{2}[A-Z]{1,2}\d{4})", raw_text)
    if cn_m: data["cab_number"] = cn_m.group(1)

    state_m = re.search(r"Operator\s*State/UT\s*[:\-]?\s*(.*?)(?:\n|Service\s*Tax|$)", raw_text, re.IGNORECASE)
    if state_m: data["Operator State/UT:"] = clean_str(state_m.group(1))

    # 2. Tax details
    cat_m = re.search(r"Service\s*Tax\s*Category\s*[:\-]?\s*([^|\n]+)", raw_text, re.IGNORECASE)
    if cat_m: data["service tax catagory"] = clean_str(cat_m.group(1))

    sac_m = re.search(r"SAC\s*Code\s*[:\-]?\s*(\d+)", raw_text, re.IGNORECASE)
    if sac_m: data["SAC_Code"] = sac_m.group(1)

    # 3. Invoice Header
    iid_m = re.search(r"Invoice\s*ID\s*[:\-]?\s*([A-Z0-9]+)", raw_text, re.IGNORECASE)
    if iid_m: data["invoice_ID"] = iid_m.group(1)

    id_m = re.search(r"Invoice\s*Date\s*[:\-]?\s*(\d{2}/\d{2}/\d{4})", raw_text, re.IGNORECASE)
    if id_m: data["Invoice_date"] = id_m.group(1)

    # 4. Customer Info
    cust_m = re.search(r"Customer\s*Name\s*[:\-]?\s*([A-Za-z\s]+?)(?:\s*Mobile|$)", raw_text, re.IGNORECASE)
    if cust_m: data["Customer_name"] = clean_str(cust_m.group(1))

    mob_m = re.search(r"Mobile\s*Number\s*[:\-]?\s*([\+\d]+)", raw_text, re.IGNORECASE)
    if mob_m: data["Mobile_number"] = mob_m.group(1)

    # Pickup Address is often a multi-line block after "Pickup Address"
    addr_m = re.search(r"Pickup\s*Address\s*(.*?)(?=\s*Description|Amount|$)", raw_text, re.IGNORECASE | re.DOTALL)
    if addr_m:
        data["Pickup Address"] = clean_str(addr_m.group(1))

    crn_m = re.search(r"Customer\s*Ride\s*Number\s*[:\-]\s*([A-Z0-9]+)", raw_text, re.IGNORECASE)
    if crn_m: data["Customer_ride_number"] = crn_m.group(1)

    # 5. Financials
    # Look for "Ride Fee", "CGST", "SGST", "Subtotal", "Total"
    fee_m = re.search(r"Ride\s*Fee\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if fee_m: data["ride-fee"] = clean_amount(fee_m.group(1))

    cgst_m = re.search(r"CGST\s*(?:\d\.?\d*%)?\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if cgst_m: data["CGST"] = clean_amount(cgst_m.group(1))

    sgst_m = re.search(r"SGST\s*(?:\d\.?\d*%)?\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if sgst_m: data["SGST"] = clean_amount(sgst_m.group(1))

    sub_m = re.search(r"Subtotal\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if sub_m: data["subtotal"] = clean_amount(sub_m.group(1))

    total_m = re.search(r"Total\s*[^\d]*([\d.,]+)", raw_text, re.IGNORECASE)
    if total_m: data["total"] = clean_amount(total_m.group(1))

    return data
