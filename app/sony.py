import re
from typing import Any, Dict, List

def _ocr_extract(file_path) -> str:
    from app.ocr_engine import extract_text
    path_str = str(file_path)
    if path_str.lower().endswith(".pdf"):
        try:
            import fitz
            doc = fitz.open(path_str)
            text_lines = []
            for page in doc:
                blocks = page.get_text("blocks")
                blocks = [b for b in blocks if b[6] == 0]
                blocks.sort(key=lambda b: (round(b[1] / 10), b[0]))
                for b in blocks:
                    t = b[4].strip()
                    if t:
                        text_lines.append(t)
            doc.close()
            if text_lines:
                return "\n".join(text_lines)
        except Exception as e:
            print(f"fitz block extract failed: {e}")
            pass
    return extract_text(file_path, force_deskew=False)
from app.vivo_invoice import (
    extract_invoice_header,
    extract_invoice_items,
    extract_invoice_totals,
    extract_hsn_tax_table,
    extract_invoice_footer,
)

def _safe_first(pattern: str, text: str, flags: int = 0) -> str | None:
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None

def _extract_imei_list(text: str) -> List[str]:
    seen: List[str] = []
    for m in re.findall(r"\b(\d{15})\b", text):
        if m not in seen:
            seen.append(m)
    return seen

def _extract_serials(text: str) -> List[str]:
    serials: List[str] = []
    for pat in [
        r"(?:SERIAL\s*NO\.?|S\/N|SL\s*NO\.?|IMEI\/BATCH)\s*[:\-]?\s*([A-Z0-9]{6,20})",
        r"IMEI\/S\.?N\.?\s*[:\-]?\s*([A-Z0-9]{6,20})",
    ]:
        for m in re.finditer(pat, text, re.IGNORECASE):
            val = re.sub(r"[^A-Z0-9]", "", m.group(1).upper())
            if 6 <= len(val) <= 20 and val not in serials and any(c.isdigit() for c in val):
                serials.append(val)

    for line in text.splitlines():
        u = line.upper()
        tokens = re.findall(r"\b[A-Z0-9]+\b", u)
        for t in tokens:
            if re.match(r"^[SK]\d{12,15}$", t) or re.match(r"^\d{7}$", t):
                if t not in serials:
                    serials.append(t)

    return list(set(serials))

def _extract_model(text: str) -> str | None:
    upper = text.upper().replace("\r", "")
    m = re.search(r"\b(KD[-0-9A-Z]{3,}|XR[-0-9A-Z]{3,}|KLV[-0-9A-Z]{3,})\b", upper)
    if m: return m.group(1)

    for line in upper.splitlines():
        if "SONY" not in line and "BRAVIA" not in line: continue
        m = re.search(r"\b(KD[-0-9A-Z]{3,}|XR[-0-9A-Z]{3,}|KLV[-0-9A-Z]{3,})\b", line)
        if m: return m.group(1)
    return None

def _extract_customer_name(text: str) -> str | None:
    upper = text.upper().replace("\r", "")
    for pat in [
        r"\bBILLED\s+TO\s*[:\-]?\s*([A-Z\s\.]+)",
        r"\bBILL\s+TO\s*(?:ADDRESS)?\s*[:\-]?\s*([A-Z\s\.]+)",
        r"\bINVOICED\s+TO\s*[:\-]?\s*([A-Z\s\.]+)", 
        r"\bCUSTOMER\s+NAME\s*[:\-]?\s*([A-Z\s\.]+)",
        r"\bHIRER\s*[:\-]?\s*([A-Z\s\.]+)",
        r"\bNAME\s*[:\-]?\s*([A-Z\s\.]+)",
        r"\bTO\s+([A-Z\s\.]+)\bGSTIN",  
    ]:
        m = re.search(pat, upper)
        if m:
            name = re.sub(r"[^\w\s\.\-]", " ", m.group(1)).strip()
            name = re.split(r"\b(ADDRESS|ADD\.?|GSTIN|STATE|TEL|MOB|PH\.?|PIN|DETAILS|INVOICE)\b", name)[0].strip()
            if 3 <= len(name) <= 80:
                return name.title()
    return None

def _extract_sony_specific(text: str) -> Dict[str, Any]:
    upper = text.upper().replace("\r", "")
    retailer_name = None
    first_lines = [l.strip() for l in upper.splitlines() if l.strip()]
    
    if first_lines:
        for l in first_lines[:8]:
            if any(k in l for k in ["ELECTRONICS", "AGENCIES", "INDIA PVT", "PVT LTD", "MYG", "SATHYA", "BAJAJ", "KHOSLA", "ANIL", "SONOVISION", "LULU", "CONNECT"]):
                clean_name = re.sub(r"[^A-Z\s\.\&]", "", l).strip()
                if "KHOSLA" in clean_name: clean_name = "Khosla Electronics Pvt. Ltd."
                if "LULU" in clean_name or "CONNECT" in clean_name: clean_name = "LuLu Connect"
                if len(clean_name) >= 5:
                    retailer_name = clean_name.title()
                    break

    model = _extract_model(upper)
    serials = _extract_serials(upper)
    imeis = _extract_imei_list(upper)
    customer = _extract_customer_name(upper)
    warranty = _safe_first(r"\bWARRANTY\s*[:\-]?\s*([A-Z0-9\s]+)", upper)
    gstin_any = re.findall(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", upper.replace(" ", ""))

    return {
        "brand": "SONY",
        "retailerName": retailer_name,
        "productModel": model,
        "serialNumbers": serials,
        "imeiList": imeis,
        "customerName": customer,
        "warrantyText": warranty,
        "allGstinFound": list(dict.fromkeys(gstin_any)),
    }

# ─────────────────────────────────────────────────────────────────
#  ENHANCED HELPERS — additive only, existing code untouched
# ─────────────────────────────────────────────────────────────────

def _extract_inv_number_enhanced(text: str) -> str | None:
    """Better invoice number extraction.
    Handles: standalone 8-digit number at top, label+next-line, etc."""
    upper = text.upper().replace("\r", "")
    lines = [l.strip() for l in upper.splitlines() if l.strip()]

    # Standalone pure-numeric 6-10 digit near top (e.g. "02431095")
    for l in lines[:18]:
        m = re.match(r"^(\d{6,10})$", l)
        if m:
            return m.group(1)

    # "INVOICE NO." or "INV NO" label, then number on same or next line
    for i, line in enumerate(lines):
        if re.search(r"\bINVOICE\s*NO\.?\b", line):
            # Same line after label
            m = re.search(r"INVOICE\s*NO\.?\s*[:\-.]?\s*([A-Z0-9][\dA-Z\-/]{3,20})", line)
            if m:
                candidate = m.group(1).strip()
                if candidate not in ("DATE", "NULL", "NO", ""):
                    return candidate
            # Next line as standalone number
            if i + 1 < len(lines):
                nxt = lines[i + 1].strip()
                if re.match(r"^[A-Z0-9\-/]{4,20}$", nxt) and nxt not in ("DATE", "TO", "NULL"):
                    return nxt

    return None


def _extract_date_enhanced(text: str) -> str | None:
    """Prefer DD-MM-YYYY or DD/MM/YYYY (4-digit year) over short/ambiguous formats."""
    upper = text.upper()
    # DD-MM-YYYY or DD/MM/YYYY with 4-digit year (most reliable)
    for m in re.finditer(r"\b(\d{2}[-/]\d{2}[-/]\d{4})\b", upper):
        return m.group(1)
    # DD-Mon-YYYY
    for m in re.finditer(r"\b(\d{1,2}[-\s][A-Z]{3,9}[-\s]\d{4})\b", upper):
        return m.group(1)
    return None


def _extract_customer_enhanced(text: str) -> str | None:
    """Handle 'To' on its own line followed by customer name on next line."""
    upper = text.upper().replace("\r", "")
    lines = [l.strip() for l in upper.splitlines() if l.strip()]

    for i, line in enumerate(lines):
        if line in ("TO", "TO:") or re.match(r"^TO\s*[:\-]?\s*$", line):
            for j in range(i + 1, min(i + 5, len(lines))):
                candidate = lines[j]
                # Skip address/phone/GSTIN lines
                if re.search(r"\d{10}|GSTIN|PH\.|MOB|PHONE|GSTN|ALT\s*NAME|ADD|FLAT|DOOR|PLOT", candidate):
                    continue
                # Skip if starts with digit (likely address/invoice#)
                if re.match(r"^\d", candidate):
                    continue
                if 3 <= len(candidate) <= 60:
                    return candidate.title()
    return None


def _extract_model_enhanced(text: str) -> str | None:
    """Handle OCR variants like '(D-65X82L' for 'KD-65X82L', and bare model numbers."""
    upper = text.upper().replace("\r", "")

    # OCR reads '(' instead of 'K' in 'KD-...' → '(D-65X82L' → fix to 'KD-65X82L'
    # Check this FIRST before broad pattern matching to avoid false positives
    m = re.search(r"\(D[-\s]*(\d{2,3}[A-Z0-9]{2,})\b", upper)
    if m:
        return "KD-" + m.group(1)

    # Standard Sony prefixes — W-series must start with digit (W600D, W800D), not plain words
    m = re.search(r"\b(KD[-0-9A-Z]{3,}|XR[-0-9A-Z]{3,}|KLV[-0-9A-Z]{3,}|W\d[-0-9A-Z]{3,})\b", upper)
    if m:
        return m.group(1)

    # SONY followed by model on same line: "SONY 43X70L", "SONY LED 43X70L", "SONY BRAVIA 55X90K"
    for line in upper.splitlines():
        if "SONY" in line:
            m = re.search(r"\b(\d{2,3}[A-Z]\d{2,3}[A-Z0-9]{0,5})\b", line)
            if m:
                return m.group(1)

    # Bare model number near SONY context (within 200 chars)
    for m in re.finditer(r"\b(\d{2,3}[A-Z]\d{2,3}[A-Z0-9]{0,5})\b", upper):
        ctx = upper[max(0, m.start() - 200): m.end() + 80]
        if "SONY" in ctx or "BRAVIA" in ctx or "LED" in ctx:
            return m.group(1)

    return None


def _extract_retailer_enhanced(text: str) -> str | None:
    """Multi-line retailer extraction: handles BAJAJ on one line, ELECTRONICS on next."""
    upper = text.upper().replace("\r", "")
    lines = [l.strip() for l in upper.splitlines() if l.strip()]

    RETAIL_KEYWORDS = [
        "BAJAJ", "ELECTRONICS", "AGENCIES", "INDIA PVT", "PVT LTD",
        "MYG", "SATHYA", "KHOSLA", "SONOVISION", "LULU", "CONNECT",
        "MART", "DIGITAL", "CROMA", "RELIANCE", "JIOMART",
    ]

    # 1. Check for "Regd. Office:" pattern anywhere in text — most authoritative
    regd = re.search(r"REGD\.?\s*OFFICE\s*[:\-]?\s*([A-Z][A-Z\s\.\&,]+?)(?:,|\d)", upper)
    if regd:
        name = regd.group(1).strip().rstrip(",").strip()
        if len(name) > 5:
            return name.title()

    # 2. Collect ALL lines within first 15 that contain retail keywords
    keyword_lines = [(i, l) for i, l in enumerate(lines[:15]) if any(k in l for k in RETAIL_KEYWORDS)]

    if len(keyword_lines) >= 2:
        # Multiple keyword lines found — combine the first two (e.g. "BAJAJ" + "ELECTRONICS")
        combined = " ".join(l for _, l in keyword_lines[:2])
        clean = re.sub(r"[^A-Z\s\.\&]", "", combined).strip()
        clean = re.sub(r"\s{2,}", " ", clean).strip()
        if "KHOSLA" in clean:
            return "Khosla Electronics Pvt. Ltd."
        if "LULU" in clean or "CONNECT" in clean:
            return "LuLu Connect"
        if len(clean) > 4:
            return clean.title()

    # 3. Single keyword line — try combining with adjacent lines
    for i, l in keyword_lines:
        parts = [l]
        if i + 1 < len(lines) and any(k in lines[i + 1] for k in RETAIL_KEYWORDS):
            parts.append(lines[i + 1])
        if i > 0 and any(k in lines[i - 1] for k in RETAIL_KEYWORDS):
            parts = [lines[i - 1]] + parts

        combined = " ".join(parts)
        clean = re.sub(r"[^A-Z\s\.\&]", "", combined).strip()
        clean = re.sub(r"\s{2,}", " ", clean).strip()

        if "KHOSLA" in clean:
            return "Khosla Electronics Pvt. Ltd."
        if "LULU" in clean or "CONNECT" in clean:
            return "LuLu Connect"
        if len(clean) >= 5:
            return clean.title()

    return None


def _extract_serials_clean(text: str) -> List[str]:
    """Return serial numbers, explicitly excluding Approval Codes and POS Auth codes."""
    upper = text.upper()

    # Collect approval/auth codes to exclude
    exclusions: set = set()
    for m in re.finditer(r"(?:APPROVAL\s*CODE|AUTH(?:ORIZATION)?\s*CODE|POS\s*CODE)\s*[:\-]?\s*([A-Z0-9]+)", upper):
        exclusions.add(re.sub(r"[^A-Z0-9]", "", m.group(1).upper()))

    # Explicit IMEI/SL NO patterns — high priority
    found: List[str] = []
    for pat in [
        r"(?:IMEI|IMEI\/SL\.?\s*NO\.?|SL\.?\s*NO\.?|SERIAL\s*NO\.?|S\/N|IMEI\/BATCH)\s*[:\-]?\s*([A-Z0-9]{6,20})",
        r"IMEI\/S\.?N\.?\s*[:\-]?\s*([A-Z0-9]{6,20})",
    ]:
        for m in re.finditer(pat, upper, re.IGNORECASE):
            val = re.sub(r"[^A-Z0-9]", "", m.group(1).upper())
            if 6 <= len(val) <= 20 and val not in exclusions and val not in found:
                found.append(val)

    # IMEI 15-digit numbers
    for m in re.findall(r"\b(\d{15})\b", upper):
        if m not in exclusions and m not in found:
            found.append(m)

    # S/K-prefix serials (device box style)
    for line in upper.splitlines():
        for t in re.findall(r"\b[A-Z0-9]+\b", line):
            if re.match(r"^[SK]\d{12,15}$", t):
                if t not in exclusions and t not in found:
                    found.append(t)

    # Only keep 7-digit if NOT an exclusion (Approval Code)
    for line in upper.splitlines():
        for t in re.findall(r"\b\d{7}\b", line):
            if t not in exclusions and t not in found:
                found.append(t)

    return found


def _extract_amount_in_words(text: str) -> str | None:
    """Extract 'One Lakh...' style amount-in-words line."""
    for line in text.splitlines():
        u = line.upper().strip()
        if any(w in u for w in ["LAKH", "THOUSAND", "HUNDRED", "RUPEES IN WORDS", "ONLY"]):
            cleaned = line.strip()
            if len(cleaned) > 10:
                return cleaned
    return None


def _fallback_sony_items(text: str, model: str | None) -> List[Dict[str, Any]]:
    upper = text.upper()
    lines = [l.strip() for l in upper.splitlines() if l.strip()]
    description = None
    rate = 0.0
    hsn_sac = None

    for idx, line in enumerate(lines):
        if (model and model in line) or ("SONY" in line and ("LED" in line or "TV" in line or "PANEL" in line)):
            context = " ".join(lines[idx:min(idx+10, len(lines))])
            description = f"{model} SONY TV" if model else "SONY TV"
            
            amts = re.findall(r"([\d,]+\.\d{2})", context.replace(",", ""))
            if not amts:
                amts = re.findall(r"\b(\d{4,6})\b", context.replace(",", ""))
            
            # 🚀 FIX: Ignore taxes (<8000) and pick the LAST value in the sequence (Total Column)
            valid_amts = [float(a) for a in amts if float(a) > 8000]
            if valid_amts:
                rate = valid_amts[-1] 
            
            hsn_m = re.search(r"\b(8528\d{2,4})\b", context)
            if hsn_m: hsn_sac = hsn_m.group(1)
            break

    if not hsn_sac:
        hsn_raw = _safe_first(r"\b(\d{4}\.\d{2}\.\d{2}|\d{6,8})\b", upper)
        hsn_sac = hsn_raw.replace(".", "") if hsn_raw else None

    if not rate: return []

    return [{
        "slNo": 1,
        "description": description[:100],
        "partCode": None,
        "hsnSac": hsn_sac,
        "quantity": 1.0,
        "unit": "NOS",
        "rate": rate,
        "amount": rate,
        "imei": None,
    }]

def parse_sony_invoice(file_path: str) -> Dict[str, Any]:
    raw_text = _ocr_extract(file_path)
    if not raw_text or not raw_text.strip():
        return {"detected": False, "reason": "Empty OCR output"}

    upper_text = raw_text.upper()
    looks_like_invoice = any(kw in upper_text for kw in ["INVOICE", "TAX INVOICE", "BILL TO", "CHALLAN"])

    header = extract_invoice_header(raw_text)
    items = extract_invoice_items(raw_text)
    totals = extract_invoice_totals(raw_text)
    tax_table = extract_hsn_tax_table(raw_text)
    footer = extract_invoice_footer(raw_text)
    sony_extra = _extract_sony_specific(raw_text)

    if not header.get("invoiceNumber"):
        inv_ll = re.search(r"(?:POS/INVOICE NO|INVOICE NO|DOC NO)[\s\.:]*([\dA-Z]+\s*/\s*[\dA-Z]+)", upper_text)
        if inv_ll: header["invoiceNumber"] = inv_ll.group(1).replace(" ", "")

    if not header.get("invoiceNumber"):
        inv_match = re.search(r"\b(K\d{9}/\d{5})\b", upper_text)
        if inv_match: header["invoiceNumber"] = inv_match.group(1)
        
    if not header.get("invoiceNumber"):
        inv_sv = re.search(r"(?:INVOICE NO|TAX INVOICE NO)[\s\.:]*([A-Z]{2,4}\s+\d{4,6})", upper_text)
        if inv_sv: header["invoiceNumber"] = inv_sv.group(1).strip()

    if not header.get("invoiceDate"):
        d_match = re.search(r"(?:DATE|DATED|TIME)[\s\.:]*(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})", upper_text)
        if d_match: header["invoiceDate"] = d_match.group(1)
        
    if not header.get("invoiceDate"):
        d_match_alpha = re.search(r"(?:DATE|DATED|TIME)[\s\.:]*(\d{1,2}[-/\s]+[A-Z]{3,}[-/\s]+\d{2,4})", upper_text)
        if d_match_alpha: header["invoiceDate"] = d_match_alpha.group(1).replace(" ", "")

    if not items or items[0].get("amount") == 0:
        items = _fallback_sony_items(raw_text, sony_extra.get("productModel"))

    grand_total = totals.get("grandTotal")

    # 🚀 FIX: Inherit Grand Total directly from the perfectly calculated Item Amount
    if not grand_total and items and items[0].get("amount") and items[0].get("amount") > 8000:
        grand_total = items[0]["amount"]

    # Backup max() fallback ONLY if everything else fails
    if not grand_total:
        all_amts = re.findall(r"(\d+[\.]\d{2})", raw_text.replace(",", ""))
        if not all_amts:
            all_amts = re.findall(r"\b(\d{4,6})\b", raw_text.replace(",", ""))
        valid_totals = [float(a) for a in all_amts if float(a) > 8000]
        if valid_totals: grand_total = max(valid_totals)

    # Sync single item amount if missed
    if items and grand_total and items[0].get("amount") == 0:
         items[0]["amount"] = grand_total
         items[0]["rate"] = grand_total

    # ── ENHANCED OVERRIDES (additive — do not remove above code) ──────────

    # 1. Invoice number: fix "DATE" / None with standalone numeric near top
    current_inv = header.get("invoiceNumber")
    if not current_inv or str(current_inv).upper() in ("DATE", "NULL", "NO", ""):
        enh_inv = _extract_inv_number_enhanced(raw_text)
        if enh_inv:
            header["invoiceNumber"] = enh_inv

    # 2. Date: prefer DD-MM-YYYY (4-digit year) over short/ambiguous match
    current_date = header.get("invoiceDate") or ""
    # If current date looks truncated (e.g. '23/5-3094') replace it
    if not re.match(r"\d{2}[-/]\d{2}[-/]\d{4}", str(current_date)):
        enh_date = _extract_date_enhanced(raw_text)
        if enh_date:
            header["invoiceDate"] = enh_date

    # 3. Customer name: handle multiline "To\n<name>"
    if not sony_extra.get("customerName"):
        enh_cust = _extract_customer_enhanced(raw_text)
        if enh_cust:
            sony_extra["customerName"] = enh_cust

    # 4. Product model: handle OCR variants like '(D-65X82L' → 'KD-65X82L'
    if not sony_extra.get("productModel"):
        enh_model = _extract_model_enhanced(raw_text)
        if enh_model:
            sony_extra["productModel"] = enh_model
            # Back-fill item description with found model
            if items:
                for it in items:
                    if it.get("description") in ("SONY TV", None, ""):
                        it["description"] = f"{enh_model} SONY TV"

    # 5. Retailer name: full multi-line name (e.g. "BAJAJ" + "ELECTRONICS")
    enh_retailer = _extract_retailer_enhanced(raw_text)
    if enh_retailer and len(enh_retailer) > len(sony_extra.get("retailerName") or ""):
        sony_extra["retailerName"] = enh_retailer

    # 6. Serials: re-run with Approval Code excluded
    enh_serials = _extract_serials_clean(raw_text)
    if enh_serials is not None:
        sony_extra["serialNumbers"] = enh_serials

    # 7. Amount in words
    enh_words = _extract_amount_in_words(raw_text)
    if enh_words and not totals.get("amountInWords"):
        totals["amountInWords"] = enh_words

    # ── seller dict ───────────────────────────────────────────────────────
    seller_dict = header.get("seller") or {}
    if sony_extra.get("retailerName"):
         seller_dict["name"] = sony_extra.get("retailerName")

    return {
        "detected": bool(items) or looks_like_invoice,
        "brand": sony_extra.get("brand", "SONY"),
        "invoiceNumber": header.get("invoiceNumber"),
        "invoiceDate": header.get("invoiceDate"),
        "deliveryNote": header.get("deliveryNote"),
        "modeOfPayment": header.get("modeOfPayment"),
        "referenceNoAndDate": header.get("referenceNoAndDate"),
        "buyerOrderNo": header.get("buyerOrderNo"),
        "dispatchDocNo": header.get("dispatchDocNo"),
        "dispatchedThrough": header.get("dispatchedThrough"),
        "destination": header.get("destination"),
        "termsOfDelivery": header.get("termsOfDelivery"),
        "placeOfSupply": header.get("placeOfSupply"),
        "reverseCharge": header.get("reverseCharge"),
        "seller": seller_dict,
        "consignee": header.get("consignee"),
        "buyer": header.get("buyer"),
        "items": items,
        "subTotal": totals.get("subTotal"),
        "taxAmount": totals.get("taxAmount"),
        "grandTotal": grand_total,
        "amountInWords": totals.get("amountInWords"),
        "taxAmountInWords": totals.get("taxAmountInWords"),
        "taxTable": tax_table,
        "pan": footer.get("pan"),
        "bankDetails": footer.get("bankDetails"),
        "remarks": footer.get("remarks"),
        "declaration": footer.get("declaration"),
        "retailerName": sony_extra.get("retailerName"),
        "productModel": sony_extra.get("productModel"),
        "serialNumbers": sony_extra.get("serialNumbers"),
        "imeiList": sony_extra.get("imeiList"),
        "customerName": sony_extra.get("customerName"),
        "warrantyText": sony_extra.get("warrantyText"),
        "allGstinFound": sony_extra.get("allGstinFound"),
        "rawPreview": raw_text[:1000],
    }
    #work