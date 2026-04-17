import os
import re
import cv2
import numpy as np
from PIL import Image
from openpyxl import load_workbook
from io import BytesIO
import time

from app.ocr_engine import extract_text


# ══════════════════════════════════════════════════════════════
# PREPROCESSING — 1.5x only, faster than 2x
# ══════════════════════════════════════════════════════════════

def preprocess_image(pil_img):
    img = np.array(pil_img.convert("RGB"))
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_LINEAR)
    return Image.fromarray(gray).convert("RGB")


# ══════════════════════════════════════════════════════════════
# SINGLE OCR CALL — split result by line, no re-runs
# ══════════════════════════════════════════════════════════════

def safe_ocr(pil_img):
    try:
        text = extract_text(preprocess_image(pil_img))
        return text.strip() if text else ""
    except Exception:
        return ""


def split_text_by_region(full_text, header_line_count=12):
    lines        = [l.strip() for l in full_text.splitlines() if l.strip()]
    header_lines = lines[:header_line_count]
    items_lines  = lines[header_line_count:]
    return "\n".join(header_lines), "\n".join(items_lines)


# ══════════════════════════════════════════════════════════════
# PARSE HEADER
# ══════════════════════════════════════════════════════════════

def parse_header_data(text, fallback_order_id=None):
    data = {}

    # Always set from fallback first — overwrite if OCR finds better value
    if fallback_order_id:
        data["order_id"] = fallback_order_id
        data["title"]    = f"FOFO DigiService Ord: {fallback_order_id}"

    if not text:
        return data

    lines = [l.strip() for l in text.splitlines() if l.strip()]
    full  = " ".join(lines)

    # Title + Order ID from window bar
    m = re.search(r"(FOFO\s+DigiService\s+Ord[\s:]*(\d{9,12}))", full, re.IGNORECASE)
    if m:
        data["title"]    = m.group(1).strip()
        data["order_id"] = m.group(2)
    else:
        m = re.search(r"\b(\d{10})\b", full)
        if m:
            data["order_id"] = m.group(1)
            data["title"]    = f"FOFO DigiService Ord: {m.group(1)}"

    # Manufacturing Serial Number
    for i, line in enumerate(lines):
        if re.search(r"Manufacturing\s*Serial", line, re.IGNORECASE):
            after = re.split(r":\s*", line, maxsplit=1)
            val   = after[1].strip() if len(after) > 1 else ""
            if not val and i + 1 < len(lines):
                nxt = lines[i + 1]
                if not re.search(r"Device|Voice|Customer", nxt, re.IGNORECASE):
                    val = nxt
            data["manufacturing_serial_number"] = val
            break

    # Device type
    m = re.search(
        r"Device\s*[Tt]ype[\s:]+(.+?)(?=\s*Voice\s*of|\s*Customer\s*Text|$)",
        full, re.IGNORECASE
    )
    if m:
        val = m.group(1).strip()
        if not re.search(r"Voice|Customer", val, re.IGNORECASE):
            data["device_type"] = val

    # Voice of customer
    m = re.search(
        r"Voice\s*of\s*[Cc]ustomer[\s:]+(.+?)(?=\s*Customer\s*Text|$)",
        full, re.IGNORECASE
    )
    if m:
        val = m.group(1).strip()
        if not re.search(r"Customer\s*Text", val, re.IGNORECASE):
            data["voice_of_customer"] = val

    # Customer Text
    m = re.search(r"Customer\s*[Tt]ext[\s:]+(.+)", full, re.IGNORECASE)
    if m:
        # Don't capture table UI labels
        val = m.group(1).strip()
        if not re.search(r"Items|Edit\s*List|Show", val, re.IGNORECASE):
            data["customer_text"] = val

    return data


# ══════════════════════════════════════════════════════════════
# PARSE ITEMS
# ══════════════════════════════════════════════════════════════

STATUS_WORDS = re.compile(
    r"^(Rele\.{0,3}|Released|Comp\.{0,3}|Completed|Open\.{0,3}|Pend\.{0,3}|Pending)$",
    re.IGNORECASE
)
ITEM_NO_RE = re.compile(r"^([1-9]\d?)0$")
PID_RE     = re.compile(r"^\d{9}$")
QTY_RE     = re.compile(r"^(\d{1,2})$")
UNIT_RE    = re.compile(r"^(EA|PC|NOS|SET)$", re.IGNORECASE)
SKIP_RE    = re.compile(
    r"^(Actions|Item\s*No\.?|Higher|Product\s*ID|Quantity|Unit|Product|"
    r"Item\s*C\w*|Net\s*V\w*|Curr\w*|Serial\w*|Status|Warranty|"
    r"Show|All\s*Items|Edit\s*List|►?\s*Items|FOF\w*|INR|"
    r"\d{1,2}\.\d{2}|Save|Cancel|New|Edit|Print\w*|More\w*|Back\w*).*",
    re.IGNORECASE
)

def is_product_desc(line):
    if len(line) < 5:                          return False
    if re.match(r"^\d+$", line):              return False
    if STATUS_WORDS.match(line):              return False
    if UNIT_RE.match(line):                   return False
    if PID_RE.match(line):                    return False
    if ITEM_NO_RE.match(line):                return False
    if SKIP_RE.match(line):                   return False
    if not re.search(r"[A-Za-z]{2,}", line): return False
    return True


def parse_items_data(text):
    if not text:
        return []

    lines = [l.strip() for l in text.splitlines() if l.strip()]

    # Pass 1: full structured row match
    structured = []
    for line in lines:
        m = re.match(
            r"(\d{1,3})\s+(\d{9})\s+(\d+)\s+(EA|PC|NOS|SET)\s+(.+?)\s+(Rele\w*|Comp\w*|Open\w*|Pend\w*)",
            line, re.IGNORECASE
        )
        if m:
            structured.append({
                "item_no":    m.group(1),
                "product_id": m.group(2),
                "quantity":   m.group(3),
                "unit":       m.group(4),
                "product":    m.group(5).strip(),
                "status":     m.group(6),
            })
    if structured:
        return structured

    # Pass 2: classify lines into columns, then zip
    item_nos = []; product_ids = []; quantities = []
    units    = []; products    = []; statuses   = []

    for line in lines:
        if SKIP_RE.match(line):       continue
        if STATUS_WORDS.match(line):  statuses.append(line)
        elif PID_RE.match(line):      product_ids.append(line)
        elif ITEM_NO_RE.match(line):  item_nos.append(line)
        elif UNIT_RE.match(line):     units.append(line.upper())
        elif QTY_RE.match(line):      quantities.append(line)
        elif is_product_desc(line):   products.append(line)

    count = max(len(product_ids), len(products))
    if count == 0:
        return []

    items = []
    for i in range(count):
        row = {
            "item_no":    item_nos[i]    if i < len(item_nos)    else str((i + 1) * 10),
            "product_id": product_ids[i] if i < len(product_ids) else "",
            "quantity":   quantities[i]  if i < len(quantities)  else "1",
            "unit":       units[i]       if i < len(units)       else "EA",
            "product":    products[i]    if i < len(products)    else "",
            "status":     statuses[i]    if i < len(statuses)    else "",
        }
        if row["product_id"] or row["product"]:
            items.append(row)

    return items


# ══════════════════════════════════════════════════════════════
# EXTRACT IMAGES — stay in RAM, no disk writes
# ══════════════════════════════════════════════════════════════

def extract_images_from_excel(file_path):
    wb = load_workbook(file_path)
    results = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        for idx, image in enumerate(ws._images):
            try:
                pil_img = Image.open(BytesIO(image._data())).convert("RGB")
                results.append({"order_id": sheet_name, "image": pil_img})
                print(f"✅ Loaded: {sheet_name} | Size: {pil_img.size}")
            except Exception as e:
                print(f"❌ Sheet {sheet_name} idx {idx}: {e}")
    return results


# ══════════════════════════════════════════════════════════════
# MAIN — sequential (PaddleOCR is NOT thread-safe)
# ══════════════════════════════════════════════════════════════

def process_excel_smart(excel_path):
    extracted = extract_images_from_excel(excel_path)

    if not extracted:
        print("⚠️ No images found!")
        return []

    print(f"✅ Found {len(extracted)} images — processing sequentially...")

    results  = []
    total_t0 = time.time()

    for item in extracted:
        t0       = time.time()
        order_id = item["order_id"]
        pil_img  = item["image"]

        try:
            # ✅ ONE OCR call per image
            full_text = safe_ocr(pil_img)

            if not full_text.strip():
                print(f"⚠️ {order_id}: OCR empty — check ocr_engine or image quality")
                results.append({
                    "order_id": order_id,
                    "status":   "failed",
                    "error":    "OCR returned empty text"
                })
                continue

            header_text, items_text = split_text_by_region(full_text, header_line_count=12)

            print(f"\n[{order_id}] HEADER TEXT:\n{header_text}")
            print(f"[{order_id}] ITEMS TEXT:\n{items_text}")

            header_data = parse_header_data(header_text, fallback_order_id=order_id)
            items_data  = parse_items_data(items_text)

            if not items_data:
                items_data = parse_items_data(full_text)

            elapsed = time.time() - t0
            print(f"✅ {order_id} → {elapsed:.1f}s | items={len(items_data)}")

            results.append({
                "order_id": order_id,
                "status":   "success",
                "data": {
                    "header": header_data,
                    "items":  items_data
                }
            })

        except Exception as e:
            import traceback
            print(f"❌ {order_id}: {traceback.format_exc()}")
            results.append({
                "order_id": order_id,
                "status":   "failed",
                "error":    str(e)
            })

    print(f"\n⏱ Total: {time.time() - total_t0:.1f}s for {len(extracted)} images")
    return results


if __name__ == "__main__":
    import json
    print(json.dumps(process_excel_smart("test.xlsx"), indent=2))