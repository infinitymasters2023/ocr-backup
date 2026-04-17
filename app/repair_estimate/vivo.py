import os
import re
import logging
import traceback
import cv2
import numpy as np
import pdfplumber
from paddleocr import PaddleOCR

# -----------------------
# INIT OCR ENGINE
# -----------------------
logging.getLogger("ppocr").setLevel(logging.ERROR)
_ocr_engine = PaddleOCR(lang="en", use_angle_cls=True)

def normalize_ocr_text(text: str) -> str:
    """Standardizes text and removes OCR artifacts."""
    text = text.replace("\r", "")
    text = re.sub(r"\(CID:\d+\)", "", text)
    text = re.sub(r"[|₹€©]", " ", text)
    text = re.sub(r"[ ]{2,}", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.upper().strip()

# -----------------------
# IMAGE PREPROCESS (Refined for Blurry Mobile Photos)
# -----------------------
def preprocess_image(image_path: str) -> str:
    """
    Enhanced preprocessing specifically for BLURRY photos.
    Adds Upscaling and Sharpening before Thresholding.
    """
    img = cv2.imread(image_path)
    if img is None: return image_path

    # 1. UPSCALING (2x Zoom): Sabse important step blurry images ke liye.
    # Ye OCR ko chhote/blurry text padhne mein madad karta hai.
    img = cv2.resize(img, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)

    # 2. Grayscale conversion
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # 2.5 CLAHE — adaptive contrast boost for faded handwriting & uneven lighting
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    gray = clahe.apply(gray)

    # 3. SHARPENING KERNEL: Ye dhundhle text ko sharp (teekha) karta hai.
    kernel = np.array([[0, -1, 0],
                       [-1, 5,-1],
                       [0, -1, 0]])
    sharpened = cv2.filter2D(gray, -1, kernel)

    # 4. Contrast boost (Halka sa contrast badhayenge)
    sharpened = cv2.convertScaleAbs(sharpened, alpha=1.2, beta=0)

    # 5. Adaptive Threshold (Shadows aur background dark spots hatane ke liye)
    # Block size 15 aur C value 4 rakhi hai taaki text tute nahi
    thresh = cv2.adaptiveThreshold(
        sharpened, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 15, 4
    )

    temp_path = image_path + "_processed.jpg"
    cv2.imwrite(temp_path, thresh)
    return temp_path

_VIVO_KEYWORDS = {
    "INVOICE", "ESTIMATE", "REPAIR", "VIVO", "IQOO", "IMEI", "MODEL",
    "TOTAL", "AMOUNT", "SERVICE", "GSTIN", "TAX", "DISPLAY", "BATTERY",
    "CAMERA", "MAINBOARD", "PCB", "DATE", "CUSTOMER", "BUYER", "NAME",
}


def _vivo_text_score(text: str) -> int:
    if not text: return 0
    up = text.upper()
    return sum(c.isalnum() for c in text) + sum(15 for kw in _VIVO_KEYWORDS if kw in up)


def ocr_image(image_path: str) -> str:
    """Dual-pass strategy + smart rotation for maximum extraction accuracy."""
    processed = preprocess_image(image_path)
    lines = []
    try:
        res1 = _ocr_engine.ocr(processed)
        for page in (res1 or []):
            for line in (page or []): lines.append(line[1][0])
        res2 = _ocr_engine.ocr(image_path)
        for page in (res2 or []):
            for line in (page or []): lines.append(line[1][0])
        best_text = "\n".join(list(dict.fromkeys(lines)))

        # Smart rotation: if initial OCR output is poor, try other orientations
        if _vivo_text_score(best_text) < 80:
            from PIL import Image as _PILImage
            pil_img = _PILImage.open(image_path)
            best_score = _vivo_text_score(best_text)
            for angle in (90, 270, 180):
                rotated = pil_img.rotate(angle, expand=True, fillcolor=(255, 255, 255))
                rot_arr = np.array(rotated.convert("RGB"))
                rot_lines = []
                try:
                    rot_res = _ocr_engine.ocr(rot_arr)
                    for page in (rot_res or []):
                        for line in (page or []): rot_lines.append(line[1][0])
                except Exception:
                    continue
                rot_text = "\n".join(rot_lines)
                rot_score = _vivo_text_score(rot_text)
                if rot_score > best_score:
                    best_text = rot_text
                    best_score = rot_score
        return best_text
    finally:
        if os.path.exists(processed) and processed != image_path:
            os.remove(processed)

def ocr_pdf(pdf_path: str) -> str:
    """Handles scanned PDFs by rendering them to high-res images."""
    text_lines = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):
            txt = page.extract_text()
            if txt and len(txt.strip()) > 100:
                text_lines.append(txt)
                continue
            img = page.to_image(resolution=300)
            img_np = np.array(img.original)
            temp_p = f"temp_page_{i}.jpg"
            cv2.imwrite(temp_p, cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR))
            text_lines.append(ocr_image(temp_p))
            os.remove(temp_p)
    return "\n".join(text_lines)

def extract_text(file_path: str) -> str:
    text = ocr_pdf(file_path) if file_path.lower().endswith(".pdf") else ocr_image(file_path)
    if not text.strip(): raise Exception("Empty OCR Output")
    return normalize_ocr_text(text)

# -----------------------
# UPDATED PARSER LOGIC
# -----------------------
def parse_vivo_invoice(file_path: str) -> dict:
    try:
        raw_text = extract_text(file_path)
        flat_text = re.sub(r'\s+', ' ', raw_text)
        lines = raw_text.split('\n')
        
        data = {
            "document_type": "Estimate Receipt" if "ESTIMATE" in raw_text else "Tax Invoice",
            "brand": "Vivo/iQOO",
            "document_info": {
                "document_number": None,
                "repair_work_order": None,
                "date": None
            },
            "party_details": {
                "customer_or_buyer_name": "INFINITY ASSURANCE SOLUTIONS PRIVATE LIMITED" if "INFINITY" in flat_text else "",
                "biller_gstin": None
            },
            "device_details": {
                "model_name": "", "imei": ""
            },
            "financials": {
                "grand_total": "0.00",
                "taxes": {"igst": "0.00"}
            },
            "repair_parts_and_services": []
        }

        # 1. Identifiers
        rwo_m = re.search(r"(MWIN[A-Z0-9]+)", flat_text)
        if rwo_m: data["document_info"]["repair_work_order"] = rwo_m.group(1)
        
        inv_m = re.search(r"\b((?:HE/JH|AMCPL|H/|SB|SB\d+)[A-Z0-9/\-]+)\b", flat_text)
        if inv_m: data["document_info"]["document_number"] = inv_m.group(1)

        date_m = re.search(r"(\d{4}-\d{2}-\d{2}|\d{2}-\d{2}-\d{4}|\d{2}-\d{2}-\d{2})", flat_text)
        if date_m: data["document_info"]["date"] = date_m.group(1)

        # 2. Device Details
        model_m = re.search(r"\b((?:V|Y|X|T|IQOO)\d{2,3}[A-Z0-9\s]*(?:PRO|5G|E|LITE|PEARL|SAPPHIRE)?)\b", flat_text)
        if model_m: data["device_details"]["model_name"] = model_m.group(1).strip()
        
        imei_m = re.search(r"\b(86\d{13}|86\d{2}[\*\s]{2,}\d{4}|86\d{2}\s\d{4}\b|86\d{10,})\b", flat_text)
        if imei_m: data["device_details"]["imei"] = imei_m.group(1).replace(" ", "")

        # 3. REPAIR PARTS EXTRACTION (With 10-Line Lookahead)
        seen_codes = set()
        KEYWORDS = ["DISPLAY", "BATTERY", "CAMERA", "COMPONENT", "COVER", "FRAME", "MAINBOARD", "PCB", "SPEAKER"]
        
        for i, line in enumerate(lines):
            # Check for 7-digit part code or a part keyword
            part_code_match = re.search(r"\b(\d{7})\b", line)
            is_labor = "LABOR" in line or "SERVICE CHARGE" in line
            
            if (part_code_match or any(k in line for k in KEYWORDS) or is_labor) and "GSTIN" not in line:
                part_code = part_code_match.group(1) if part_code_match else "N/A"
                
                # If we've already processed this code, skip to avoid duplicates from Dual-Pass OCR
                if part_code != "N/A" and part_code in seen_codes:
                    continue

                # --- 10-LINE LOOKAHEAD LOGIC ---
                found_amount = None
                # Scan current line and next 10 lines for a valid price
                for j in range(i, min(i + 11, len(lines))):
                    # Find all currency patterns (e.g., 7000.00 or 250.00)
                    potential_prices = re.findall(r"(\d+[\.]\d{2})", lines[j].replace(",", ""))
                    # Filter out noise (exclude 18.00 tax rate and small quantities like 1.00)
                    valid_prices = [p for p in potential_prices if float(p) > 100]
                    
                    if valid_prices:
                        found_amount = valid_prices[-1] # Take the last amount found in the line
                        break
                
                if found_amount:
                    description = re.sub(r"^\d+|REPAIR|PEPAIR|\b\d{7}\b|PCS|SET|NOS", "", line).strip()
                    if is_labor: description = "LABOR / SERVICE COST"
                    
                    data["repair_parts_and_services"].append({
                        "description": f"{description} ({part_code})" if part_code != "N/A" else description,
                        "amount": found_amount
                    })
                    if part_code != "N/A": seen_codes.add(part_code)

        # 4. Financials
        total_m = re.search(r"(?:TOTAL|GRAND TOTAL|CHARGEABLE)[:\s₹]*([\d,]+\.\d{2})", flat_text)
        if total_m:
            data["financials"]["grand_total"] = total_m.group(1).replace(",", "")
        else:
            all_amts = re.findall(r"(\d+[\.]\d{2})", raw_text.replace(",", ""))
            valid = [float(a) for a in all_amts if float(a) > 500 and float(a) != 18.00]
            if valid: data["financials"]["grand_total"] = f"{max(valid):.2f}"

        return data

    except Exception as e:
        traceback.print_exc()
        return {"error": str(e)}