import os
import re
import pdfplumber
import logging
import difflib
from paddleocr import PaddleOCR

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

print("--- Starting Local OCR System ---")
try:
    ocr_engine = PaddleOCR(use_angle_cls=True, lang='en')
    print("PaddleOCR Engine Loaded Successfully!")
except Exception as e:
    print(f"CRITICAL ERROR: PaddleOCR failed to load: {e}")
    ocr_engine = None

def extract_text(file_path: str) -> str:
    """Extracts raw text using PDFPlumber or PaddleOCR."""
    full_text = ""
    if file_path.lower().endswith('.pdf'):
        try:
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text: full_text += text + "\n"
            if full_text.strip(): return full_text
        except Exception as e:
            return f"DEBUG_ERROR: PDF reading failed -> {str(e)}"

    try:
        if not os.path.exists(file_path):
            return "DEBUG_ERROR: Image file not found."

        if ocr_engine is None:
            return "DEBUG_ERROR: OCR Engine is offline."

        result = ocr_engine.ocr(file_path)
        if not result or result == [None] or not result[0]:
            return "DEBUG_ERROR: OCR found no text."

        for line in result[0]:
            full_text += line[1][0] + "\n"
    except Exception as e:
        return f"DEBUG_ERROR: PaddleOCR crashed -> {str(e)}"

    return full_text

def parse_purchase_bill(file_path: str) -> dict:
    """Cleans and extracts meaningful data from messy OCR text."""
    raw_text = extract_text(file_path)
    if raw_text.startswith("DEBUG_ERROR:"): return {"error": raw_text}

    lines = [line.strip() for line in raw_text.split('\n') if line.strip()]
    
    data = {
        "shop_name": "", "customer_name": "", "gstin": "", "pan_number": "",
        "date": "", "invoice_number": "", "model_name": "", "imei_numbers": [], "total_amount": ""
    }

    # 1. GSTIN & PAN
    gstin_match = re.search(r'[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1}', raw_text.upper())
    if gstin_match: 
        data["gstin"] = gstin_match.group(0)
        data["pan_number"] = data["gstin"][2:12]

    # 2. Date (Fixes "24092025.")
    date_match = re.search(r'\b(\d{2})[./-]?(\d{2})[./-]?(\d{4})\b', raw_text.replace('.', ' '))
    if date_match:
        data["date"] = f"{date_match.group(1)}/{date_match.group(2)}/{date_match.group(3)}"

    # 3. Invoice Number (Fixes "No.294")
    inv_match = re.search(r'(?:No\.|Inv\.|Bill)[\s:-]*(\d+)', raw_text, re.IGNORECASE)
    if inv_match:
        data["invoice_number"] = inv_match.group(1)

    # 4. Total Amount (Extracts the correct '22999')
    amounts = re.findall(r'\b(\d{4,6})\b', raw_text)
    valid_amounts = [int(a) for a in amounts if 1000 < int(a) < 900000]
    if valid_amounts:
        # Picks the most frequently appearing valid amount
        data["total_amount"] = str(max(set(valid_amounts), key=valid_amounts.count))

    # 5. Shop Name
    for l in lines:
        if "BROTHERS" in l.upper() or "STORE" in l.upper() or "ENTERPRISE" in l.upper():
            data["shop_name"] = l
            break

    # 6. Customer Name (Auto-Corrects "Md 1shgd a/9m" -> "Md Ishgd A Am")
    name_idx = -1
    for i, l in enumerate(lines):
        if l == "Name":
            name_idx = i
            break
            
    if name_idx != -1:
        cust_name_parts = []
        if name_idx >= 2: cust_name_parts.append(lines[name_idx-2])
        if name_idx >= 1: cust_name_parts.append(lines[name_idx-1])
        
        raw_name = " ".join(cust_name_parts)
        # Convert common number misreads to letters
        clean_name = raw_name.replace('1', 'I').replace('9', 'a').replace('0', 'o').replace('/', ' ')
        clean_name = re.sub(r'[^A-Za-z\s]', '', clean_name).strip().title()
        data["customer_name"] = clean_name

    # 7. Model Name (Fuzzy matching to fix "Motoovle")
    # You can add more phone models to this list later!
    KNOWN_MODELS = [
        "Motorola Edge 50 Fusion", "Motorola Edge 40", "Samsung Galaxy S24", 
        "Samsung Galaxy A54", "Apple iPhone 15", "Vivo V30", "Oppo Reno 10", "OnePlus 12"
    ]
    
    start_idx, end_idx = -1, -1
    for i, l in enumerate(lines):
        if "Model No." in l: start_idx = i
        if "Total" in l and start_idx != -1: end_idx = i; break
            
    if start_idx != -1 and end_idx != -1:
        model_words = []
        for j in range(start_idx + 1, end_idx):
            word = lines[j]
            # Ignore numbers, single characters, and IMEI-like strings
            if not re.match(r'^\d+$', word) and len(word) > 2 and word not in ["Amount", "Rs.", "Rate"]:
                if not re.match(r'^[a-zA-Z0-9]{10,15}$', word.replace(' ', '')):
                    model_words.append(word)
        
        raw_model = " ".join(model_words) # "Motoovle edge coFusions"
        
        # Match the messy text to a real phone name
        matches = difflib.get_close_matches(raw_model.lower(), [m.lower() for m in KNOWN_MODELS], n=1, cutoff=0.25)
        if matches:
            for m in KNOWN_MODELS:
                if m.lower() == matches[0]:
                    data["model_name"] = m
                    break
        else:
            data["model_name"] = raw_model # Fallback if not in list

    # 8. IMEI Numbers (Finds alphanumeric codes)
    for word in lines:
        word_clean = re.sub(r'[^A-Za-z0-9]', '', word)
        if 10 <= len(word_clean) <= 15 and sum(c.isdigit() for c in word_clean) >= 6:
            if word_clean.upper() not in data.get("gstin", ""):
                data["imei_numbers"].append(word_clean)
                
    data["imei_numbers"] = list(set(data["imei_numbers"]))

    return {
        "extracted_data": data
    }
    