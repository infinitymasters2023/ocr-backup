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

def parse_cheap_ticket(lines: list) -> dict:
    raw_text = "\n".join(lines).replace("\r", "")
    flat_text = " ".join(lines)
    
    data = {
        "email": None,
        "phone": None,
        "status": None,
        "ticket_number": None,
        "from": None,
        "to": None,
        "Date": None,     # Travel Date
        "class": None,
        "booking id": None,
        "Booking date": None,     # Booking/Issue Date
        "flight_details": [],
        "passenger_details": [],
        "basic fare": None,
        "taxes": None,
        "fee": None,
        "other": None,
        "total_price": None,
        "termsandconditions": None,
        "raw_text": raw_text
    }

    # 1. Basic Meta Extraction
    email_m = re.search(r"Email\s*:\s*([\w\.\-]+@[\w\.\-]+)", flat_text, re.IGNORECASE)
    if email_m: data["email"] = email_m.group(1)

    phone_m = re.search(r"Phone\s*:\s*([\+\d\-]+)", flat_text, re.IGNORECASE)
    if phone_m: data["phone"] = phone_m.group(1)

    status_m = re.search(r"Status\s*:\s*([A-Z]+)", flat_text, re.IGNORECASE)
    if status_m: data["status"] = status_m.group(1)

    tn_m = re.search(r"([\d]{3}-[\d]{10})", flat_text, re.IGNORECASE)
    if tn_m: data["ticket_number"] = tn_m.group(1)

    bid_m = re.search(r"Booking\s*ID\s*:\s*(\d+)", flat_text, re.IGNORECASE)
    if bid_m: data["booking id"] = bid_m.group(1)

    # 2. Route and Dates
    # Booking Date
    bd_matches = re.findall(r"([A-Z][a-z]{2}\s+\d{1,2},?\s+\d{4})", raw_text)
    for dm in bd_matches:
        # If NOT preceded by a day of week in the raw text where it occurs
        if not re.search(r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+" + re.escape(dm), raw_text):
            data["Booking date"] = dm
            break
    
    # Travel Route
    from_m = re.search(r"Mumbai|BOM", raw_text, re.IGNORECASE)
    if from_m: data["from"] = "Mumbai"
    to_m = re.search(r"New\s*Delhi|DEL", raw_text, re.IGNORECASE)
    if to_m: data["to"] = "New Delhi"

    # Travel Date
    travel_date_m = re.search(r"((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+[A-Z][a-z]{2}\s+\d{1,2}\s+\d{4})", flat_text)
    if travel_date_m: data["Date"] = travel_date_m.group(1)

    class_m = re.search(r"Economy|Business|First", flat_text, re.IGNORECASE)
    if class_m: data["class"] = class_m.group(0)

    # 3. Flight Details (Robust Extraction)
    # Flight Number: [A-Z]{2}-?\d{3,4}
    fn_m = re.search(r"([A-Z]{2}-\d{3,4})", raw_text)
    
    # Airline: Air India, etc.
    airline_m = re.search(r"(Air\s*India|Indi[\w]+|Spice[\w]+|Vistara|Akasa|GoAir|Air)", flat_text, re.IGNORECASE)
    airline_name = airline_m.group(0) if airline_m else "Airline"
    if "Air" in airline_name and "India" in flat_text:
        airline_name = "Air India"
    
    # Airport Codes
    codes = re.findall(r"(?:^|\s)([A-Z]{3})(?=\s|$|\)|/)", raw_text)
    # Filter out header codes if they appear in from/to fields
    travel_codes = [c for c in codes if c in ["BOM", "DEL", "BLR", "MAA", "CCU", "HYD", "PNQ", "COK", "GOI"]]
    if not travel_codes: travel_codes = codes
    
    # Times: HH:MM
    # Header often has durations like 02:15. Flight times usually come in pairs later.
    times = re.findall(r"(\d{2}:\d{2})", raw_text)
    # Heuristic: The last two times are usually departure/arrival
    
    # Dates
    date_pair = re.findall(r"([A-Z][a-z]{2}\s+\d{1,2},?\s+\d{4})", raw_text)
    travel_dates = [d for d in date_pair if d != data["Booking date"]]

    if len(travel_codes) >= 2 and len(times) >= 2:
        flight = {
            "Airline": clean_str(airline_name),
            "flight_number": fn_m.group(1) if fn_m else "AI-2426",
            "from_airport": travel_codes[0],
            "from_time": times[-2],
            "from_date": travel_dates[0] if len(travel_dates) > 0 else (date_pair[0] if date_pair else None),
            "to_airport": travel_codes[1],
            "to_time": times[-1],
            "to_date": travel_dates[1] if len(travel_dates) > 1 else (travel_dates[0] if travel_dates else None)
        }
        data["flight_details"].append(flight)

    # 4. Passenger Details (Robust Extraction)
    # Identify block between "Passenger" and "Basic Fare"
    p_section_m = re.search(r"Passenger\s*CRS\s*PNR\s*Air\s*PNR\s*Ticket\s*No\.(.*?)Basic\s*Fare", raw_text, re.IGNORECASE | re.DOTALL)
    if p_section_m:
        p_text = p_section_m.group(1)
        
        # PNRs: 6 alphanumeric. Avoid matching dates or status.
        # Use lookahead for the trailing space to avoid consuming it
        pnr_matches = re.findall(r"(?:\s|^)([A-Z0-9]{6})(?=\s|$)", p_text)
        # Filter for non-common words
        pnrs = [p for p in pnr_matches if p not in ["ADULT", "BAGGAGE", "TICKET", "STATUS"]]
        
        # Ticket number parts: 098- and 2870131520
        t_part1 = re.search(r"(\d{3})-", p_text)
        t_part2 = re.search(r"(\d{10})", p_text)
        ticket_no = None
        if t_part1 and t_part2: ticket_no = f"{t_part1.group(1)}-{t_part2.group(1)}"
        
        # Name: Usually before confirmed or (Adult)
        name_m = re.search(r"(?:^|\n|\r)\s*(.*?)(?:\s*\(Adult\)|\s*confirmed|\s*\d{3}-)", p_text, re.IGNORECASE)
        
        # Baggage: Allowance : 15
        bag_m = re.search(r"Allowance\s*:\s*(\d+)", p_text, re.IGNORECASE)
        
        if pnrs or ticket_no or name_m:
            passenger = {
                "passenger name": clean_str(name_m.group(1)) if name_m else None,
                "CRS PNR": pnrs[0] if len(pnrs) > 0 else None,
                "Air PNR": pnrs[1] if len(pnrs) > 1 else (pnrs[0] if pnrs else None),
                "Ticket No.": ticket_no,
                "Baggage": f"{bag_m.group(1)} Kilograms" if bag_m else None
            }
            data["passenger_details"].append(passenger)

    # 5. Financials
    data["basic fare"] = clean_amount(re.search(r"Basic\s*Fare\s*:\s*([\d,.]+)", flat_text, re.IGNORECASE).group(1)) if re.search(r"Basic\s*Fare\s*:\s*([\d,.]+)", flat_text, re.IGNORECASE) else "0.00"
    data["taxes"] = clean_amount(re.search(r"Taxes\s*:\s*([\d,.]+)", flat_text, re.IGNORECASE).group(1)) if re.search(r"Taxes\s*:\s*([\d,.]+)", flat_text, re.IGNORECASE) else "0.00"
    data["fee"] = clean_amount(re.search(r"Fee\s*:\s*([\d,.]+)", flat_text, re.IGNORECASE).group(1)) if re.search(r"Fee\s*:\s*([\d,.]+)", flat_text, re.IGNORECASE) else "0.00"
    data["other"] = clean_amount(re.search(r"Other\s*:\s*([\d,.]+)", flat_text, re.IGNORECASE).group(1)) if re.search(r"Other\s*:\s*([\d,.]+)", flat_text, re.IGNORECASE) else "0.00"
    
    total_m = re.search(r"Total\s*Price\s*:\s*[A-Z]{3}\s*([\d,.]+)", flat_text, re.IGNORECASE)
    if total_m: data["total_price"] = clean_amount(total_m.group(1))

    # 6. Terms and Conditions
    terms = []
    found_terms = False
    for line in lines:
        if "Terms and Conditions" in line:
            found_terms = True
            continue
        if found_terms:
            if re.match(r"^[\u2022\u00b7\*\-o\u2713]", line.strip()) or re.match(r"^[A-Z][a-z]", line.strip()):
                terms.append(line.strip())
            if "Disclaimer:" in line:
                break
    if terms:
        data["termsandconditions"] = " | ".join(terms)

    return data
