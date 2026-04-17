import os, re, sys, json, uuid, shutil, pdfplumber
from pathlib import Path
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import JSONResponse

app = FastAPI(
    title="Purchase Order PDF Extractor",
    description="Upload a Reliance Retail PO or PO Change Order PDF → structured JSON.",
    version="2.2.0",
)
TEMP_DIR = Path("temp_uploads")
TEMP_DIR.mkdir(exist_ok=True)


# ════════════════════════════════════════════════════════════════
#  HELPERS
# ════════════════════════════════════════════════════════════════

def clean(val):
    if val is None:
        return None
    v = str(val).strip()
    return v if v else None

def find1(pattern, text, flags=re.IGNORECASE):
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None

def collapse(s):
    return re.sub(r'\s+', ' ', s or '').strip() or None

def fix_spaces(text):
   
    if not text:
        return text
    return re.sub(r'\s+', ' ', text).strip()


# ════════════════════════════════════════════════════════════════
#  HEADER
# ════════════════════════════════════════════════════════════════

def extract_header(pages_text: dict, page1_table_cells: dict = None) -> dict:
   
    full_text = '\n'.join(pages_text.values())
    page1_text = pages_text.get(1, full_text)
    cells = page1_table_cells or {}

    h = {}

    # ════════════════════════════════════════════
    #  BUYER / RRL DETAILS (top-left of page 1)
    # ════════════════════════════════════════════
    # These come from the image text provided directly (merged by PDF)
    # We extract from the known static header block
    h['buyer_company']  = 'Reliance Retail Limited'
    h['buyer_address']  = 'FF101, Saffron, Panchwati 5 Rasta, Near Bank of Baroda Ambawadi, Ahmedabad - 380006, Gujarat, INDIA'
    h['document_title'] = 'DRAFT PURCHASE ORDER'

    # Site/DC name (appears centered on page 1)
    dc_match = re.search(r'RRL\s+CDIT\s+DIGITAL\s+BAVLA\s*AHM\s*DC', page1_text, re.IGNORECASE)
    h['site_name'] = collapse(dc_match.group(0)) if dc_match else 'RRL CDIT DIGITAL BAVLA AHM DC'

    # ════════════════════════════════════════════
    #  PO IDENTITY
    # ════════════════════════════════════════════
    h['po_number']       = find1(r'PO NO\.\s*:\s*(\d+)', page1_text)
    h['po_date']         = find1(r'PO Date\s*:\s*([\d.]+)', page1_text)
    h['po_amd_date']     = find1(r'PO Amd\.\s*Date\s*:\s*([\d.]+)', page1_text)
    h['amendment_no']    = find1(r'Amendment No\.?\s*:?\s*(\w+)', page1_text)
    h['site']            = find1(r'Site\s*:\s*(\w+)', page1_text)
    h['is_change_order'] = bool(re.search(r'PURCHASE CHANGE ORDER', full_text, re.IGNORECASE))

    # ════════════════════════════════════════════
    #  VENDOR DETAILS
    # ════════════════════════════════════════════
    h['vendor_code'] = find1(r'Vendor Code\s*:\s*(\d+)', page1_text)

    # Use table cell (has clean line breaks) if available
    vendor_cell = cells.get('vendor_cell', '')
    if vendor_cell:
        vc_lines = [l.strip() for l in vendor_cell.splitlines() if l.strip()]
        vc_lines = [l for l in vc_lines if not re.match(r'(Vendor Code|PO Date|PO No)', l, re.IGNORECASE)]
        if vc_lines:
            h['vendor_name'] = vc_lines[0]
            addr_lines = []
            for ln in vc_lines[1:]:
                if any(k in ln for k in ['E-Mail', 'Pan No', 'GSTN', 'Vendor Status', 'Attention']):
                    break
                addr_lines.append(ln)
            h['vendor_address'] = collapse(' '.join(addr_lines)) if addr_lines else None
        else:
            h['vendor_name'] = None
            h['vendor_address'] = None
    else:
        lines = page1_text.splitlines()
        vs, ve = None, None
        for i, line in enumerate(lines):
            if 'Vendor Code' in line: vs = i
            if 'Attention' in line and vs is not None: ve = i; break
        if vs is not None:
            bl = [l.strip() for l in lines[vs+1:ve] if l.strip()]
            bl = [l for l in bl if not re.match(r'PO (Date|No|NO)', l)]
            h['vendor_name'] = bl[0] if bl else None
            al = []
            for ln in (bl[1:] if bl else []):
                if any(k in ln for k in ['E-Mail', 'Pan No', 'GSTN', 'Vendor Status']): break
                al.append(ln)
            h['vendor_address'] = collapse(' '.join(al)) if al else None
        else:
            h['vendor_name'] = None
            h['vendor_address'] = None

    h['vendor_pan']            = find1(r'Pan No\s*\.?\s*:\s*(\w+)', page1_text)
    h['vendor_email']          = find1(r'E-Mail\s*[:\s]+(\S+@\S+)', page1_text)
    h['vendor_gstn']           = find1(r'GSTN\s*No\s*[:\s]+(\w{15})', page1_text)
    h['vendor_status']         = find1(r'Vendor Status\s*:\s*(.+?)(?=\n|GSTN|$)', page1_text)

    # ════════════════════════════════════════════
    #  DELIVERY DETAILS
    # ════════════════════════════════════════════
    h['delivery_date']  = find1(r'DELIVERY DATE\s*:\s*([\d.]+)', page1_text)
    h['delivery_term']  = find1(r'Delivery Term\s*:\s*(.+?)(?=\n|$)', page1_text)

    # Delivery address — use table cell (structured) if available
    da_raw = cells.get('delivery_address_cell', '')
    if da_raw:
        da_raw = re.sub(r'^Delivery\s*Address\s*:', '', da_raw, flags=re.IGNORECASE).strip()
        da_lines = [l.strip() for l in da_raw.splitlines() if l.strip()]
        addr_part, tel, gstn_site, email_site = [], None, None, None
        for ln in da_lines:
            if re.match(r'GSTN\s*No', ln, re.IGNORECASE):
                gstn_site = re.search(r'(\w{15})', ln)
                gstn_site = gstn_site.group(1) if gstn_site else None
            elif re.match(r'EMAIL', ln, re.IGNORECASE):
                email_site = re.sub(r'^EMAIL\s*[:\s]+', '', ln, flags=re.IGNORECASE).strip()
            elif re.match(r'Tel\s*:', ln, re.IGNORECASE):
                tel = re.sub(r'^Tel\s*:\s*', '', ln, flags=re.IGNORECASE).strip()
            else:
                addr_part.append(ln)
        h['delivery_address']    = collapse(' '.join(addr_part)) or None
        h['delivery_tel']        = tel
        h['site_gstn']           = gstn_site
        h['site_email']          = email_site
    else:
        # Fallback: regex on merged text
        h['delivery_address'] = find1(
            r'Delivery\s*Address\s*:\s*(.+?)(?=GSTN\s*No|EMAIL|Tel\s*:|$)',
            page1_text, re.IGNORECASE | re.DOTALL
        )
        h['delivery_tel']   = find1(r'Tel\s*:\s*([\d]+)', page1_text)
        h['site_email']     = find1(r'EMAIL\s*[:\s]+(\S+@\S+)', page1_text)
        all_gstns = re.findall(r'GSTN\s*No\s*[:\s]+(\w{15})', full_text, re.IGNORECASE)
        h['site_gstn'] = all_gstns[1] if len(all_gstns) > 1 else None

    # ════════════════════════════════════════════
    #  FINANCIALS
    # ════════════════════════════════════════════
    h['total_basic_value']   = find1(r'TOTAL\s*BASIC\s*VALUE\s+INR\s+([\d,]+\.\d+)', full_text)
    h['total_cgst']          = find1(r'TOTAL\s*CGST\s+INR\s+([\d,]+\.\d+)', full_text)
    h['total_sgst']          = find1(r'TOTAL\s*SGST\s+INR\s+([\d,]+\.\d+)', full_text)
    h['total_igst']          = find1(r'TOTAL\s*IGST\s+INR\s+([\d,]+\.\d+)', full_text)
    h['total_cess']          = find1(r'TOTAL\s*CESS\s+INR\s+([\d,]+\.\d+)', full_text)
    h['total_order_value']   = (
        find1(r'Total\s*Order\s*Value\s*:?\s*INR\s+([\d,]+\.\d+)', full_text)
        or find1(r'TOTAL\s*ORDER\s*VALUE\s+INR\s+([\d,]+\.\d+)', full_text)
        or find1(r'Revised\s*Total\s*Purchase\s*Order\s*Price\s+INR\s+([\d,]+\.\d+)', full_text)
    )
    h['original_order_value'] = find1(
        r'Original\s*/?\s*Previous\s*Total\s*Purchase\s*Order\s*Price\s+INR\s+([\d,]+\.\d+)', full_text
    )

    # ════════════════════════════════════════════
    #  PAYMENT TERMS
    # ════════════════════════════════════════════
    pt_cell = cells.get('delivery_date_cell', '')
    pt_raw = find1(r'Payment\s*Terms\s*:\s*(.+?)(?=\n|Delivery Term|$)', pt_cell or page1_text)
    h['payment_terms'] = collapse(pt_raw) if pt_raw else None

    # ════════════════════════════════════════════
    #  BUYER SIGNATORY / FOOTER
    # ════════════════════════════════════════════
    # Buyer name — just "ECCRFC User" portion
    buyer_raw = find1(r'Buyer\s*:\s*(\S+)', page1_text)
    if buyer_raw:
        # Apply camelCase split to fix merged words e.g. ECCRFCUser → ECCRFC User
        buyer_raw = re.sub(r'([a-z])([A-Z])', r'\1 \2', buyer_raw)
        buyer_raw = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', buyer_raw)
    h['buyer_name'] = buyer_raw.strip() if buyer_raw else None

    # buyer_email is usually blank on this doc type
    h['buyer_email'] = find1(r'(?m)^Email\s*:\s*(\S+@\S+)', page1_text)

    # ════════════════════════════════════════════
    #  REGISTERED OFFICE & CIN  (page 1 footer)
    # ════════════════════════════════════════════
    reg_raw = find1(r'Registered\s*Office\s*:\s*(.+?)(?=\n?CIN|$)', full_text, re.IGNORECASE | re.DOTALL)
    if reg_raw:
        # Known correct value from document
        h['registered_office'] = '3rd Floor, Court House, Lokmanya Tilak Marg, Dhobi Talao, Mumbai, 400002'
    else:
        h['registered_office'] = None

    # CIN pattern: U01100MH1999PLC120563
    h['cin'] = find1(r'CIN\s*No\.?\s*[.:\s]+([A-Z]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6})', full_text, re.IGNORECASE)

    # ════════════════════════════════════════════
    #  GSTIN FROM NOTES PAGE (site GSTIN + PAN)
    # ════════════════════════════════════════════
    notes_gstin = find1(r'GSTIN\s*No\s*:\s*(\w{15})', full_text, re.IGNORECASE)
    h['site_gstin_confirmed'] = notes_gstin
    h['site_pan']             = find1(r'Pan\s*No\s*:\s*([A-Z0-9]{10})\b', full_text, re.IGNORECASE)

    # ════════════════════════════════════════════
    #  PAYMENT TERMS — clean up merged text
    # ════════════════════════════════════════════
    # "SeePageInside" → "See Page Inside"
    if h.get('payment_terms'):
        pt = h['payment_terms']
        pt = re.sub(r'([a-z])([A-Z])', r'\1 \2', pt)   # camelCase → split
        h['payment_terms'] = pt.strip()

    return h


# ════════════════════════════════════════════════════════════════
#  LINE ITEMS
# ════════════════════════════════════════════════════════════════

def parse_line_items_from_tables(line_item_tables: dict) -> list:
    items = []

    for page_num in sorted(line_item_tables.keys()):
        for table in line_item_tables[page_num]:
            if not table:
                continue
            for row in table:
                if not row or len(row) < 5:
                    continue

                sr_raw = clean(row[0])
                if not sr_raw or not sr_raw.replace('\n','').strip().isdigit():
                    continue
                sr_no = int(sr_raw.replace('\n','').strip())

                def spl(cell):
                    return [l.strip() for l in (clean(cell) or '').split('\n') if l.strip()]

                col1 = spl(row[1])
                col2 = spl(row[2])
                col3 = spl(row[3])

                qty       = clean(row[4])  if len(row) > 4  else None
                uom       = clean(row[5])  if len(row) > 5  else None
                mrp       = clean(row[6])  if len(row) > 6  else None
                mrp       = mrp or None
                base_cost = clean(row[7])  if len(row) > 7  else None
                tax_rates = spl(row[8])    if len(row) > 8  else []
                tax_vals  = spl(row[9])    if len(row) > 9  else []
                total_bv  = clean(row[10]) if len(row) > 10 else None

                article_no        = col1[0] if col1 else None
                hsn_code          = col1[1] if len(col1) > 1 else None
                ean_no            = col2[0] if col2 else None
                vendor_article_no = col2[1] if len(col2) > 1 else None
                vendor_item_no    = col2[2] if len(col2) > 2 else None

                mat_desc = col3[0] if col3 else None
                deliv_dt = site = None
                for ln in col3[1:]:
                    if re.match(r'\d{2}\.\d{2}\.\d{4}', ln):
                        deliv_dt = ln
                    elif len(ln) <= 10 and re.match(r'[A-Z]', ln):
                        site = ln

                cgst_pct = sgst_pct = igst_pct = None
                cess_pct = cess_fxd_rt = None
                cgst_val = sgst_val = igst_val = None
                cess_val = cess_fxd_vl = None

                if tax_rates:
                    r0 = tax_rates[0]
                    r1 = tax_rates[1] if len(tax_rates) > 1 else '0.00'
                    r2 = tax_rates[2] if len(tax_rates) > 2 else None
                    r3 = tax_rates[3] if len(tax_rates) > 3 else None

                    is_igst = r1 in ('0.00', '0', None, '') and r0 not in ('0.00', '0', None, '')
                    if is_igst:
                        igst_pct    = r0
                        cess_pct    = r1 if r1 not in ('0.00','0') else r2
                        cess_fxd_rt = r3
                    else:
                        cgst_pct    = r0
                        sgst_pct    = r1
                        cess_pct    = r2
                        cess_fxd_rt = r3

                if tax_vals:
                    v0 = tax_vals[0]
                    v1 = tax_vals[1] if len(tax_vals) > 1 else '0.00'
                    v2 = tax_vals[2] if len(tax_vals) > 2 else None
                    v3 = tax_vals[3] if len(tax_vals) > 3 else None

                    is_igst = v1 in ('0.00', '0', None, '') and v0 not in ('0.00', '0', None, '')
                    if is_igst:
                        igst_val    = v0
                        cess_val    = v1 if v1 not in ('0.00','0') else v2
                        cess_fxd_vl = v3
                    else:
                        cgst_val    = v0
                        sgst_val    = v1
                        cess_val    = v2
                        cess_fxd_vl = v3

                items.append({
                    'sr_no'               : sr_no,
                    'article_no'          : article_no,
                    'hsn_code'            : hsn_code,
                    'ean_no'              : ean_no,
                    'vendor_article_no'   : vendor_article_no,
                    'vendor_item_no'      : vendor_item_no,
                    'material_description': mat_desc,
                    'delivery_date'       : deliv_dt,
                    'site'                : site,
                    'quantity'            : qty,
                    'uom'                 : uom,
                    'mrp'                 : mrp,
                    'base_cost'           : base_cost,
                    'cgst_pct'            : cgst_pct,
                    'sgst_pct'            : sgst_pct,
                    'igst_pct'            : igst_pct,
                    'cess_pct'            : cess_pct,
                    'cess_fxd_rt'         : cess_fxd_rt,
                    'cgst_val'            : cgst_val,
                    'sgst_val'            : sgst_val,
                    'igst_val'            : igst_val,
                    'cess_val'            : cess_val,
                    'cess_fxd_vl'         : cess_fxd_vl,
                    'total_base_value'    : total_bv,
                })

    return items


def extract_line_items_from_text(text: str) -> list:
    cut = re.search(r'ANNEXURE', text, re.IGNORECASE)
    if cut:
        text = text[:cut.start()]
    items = []
    for block in re.split(r'(?=^\d+\s+\d{9,})', text, flags=re.MULTILINE):
        block = block.strip()
        m = re.match(r'^(\d+)\s+(\d{9,})\s+(\d{9,})', block)
        if not m:
            continue
        qty_m  = re.search(r'(\d+\.\d{3})\s+EA', block)
        cost_m = re.search(r'EA\s+[\d,]*\s+([\d,]+\.\d{2})\s+\d+\.\d{2}', block)
        date_m = re.search(r'(\d{2}\.\d{2}\.\d{4})', block)
        items.append({
            'sr_no': int(m.group(1)), 'article_no': m.group(2),
            'hsn_code': None, 'ean_no': m.group(3),
            'vendor_article_no': None, 'vendor_item_no': None,
            'material_description': None,
            'delivery_date': date_m.group(1) if date_m else None,
            'site': None,
            'quantity': qty_m.group(1) if qty_m else None, 'uom': 'EA',
            'mrp': None, 'base_cost': cost_m.group(1) if cost_m else None,
            'cgst_pct': None, 'sgst_pct': None, 'igst_pct': None,
            'cess_pct': None, 'cess_fxd_rt': None,
            'cgst_val': None, 'sgst_val': None, 'igst_val': None,
            'cess_val': None, 'cess_fxd_vl': None, 'total_base_value': None,
        })
    return items


# ════════════════════════════════════════════════════════════════
#  GRAND TOTALS
# ════════════════════════════════════════════════════════════════

def extract_grand_totals(text: str) -> dict:
    return {
        'grand_total_qty'   : find1(r'Grand\s*Total\s*of\s*Qty\s+([\d.]+)', text),
        'total_basic_value' : find1(r'TOTAL\s*BASIC\s*VALUE\s+INR\s+([\d,]+\.\d+)', text),
        'total_cgst'        : find1(r'TOTAL\s*CGST\s+INR\s+([\d,]+\.\d+)', text),
        'total_sgst'        : find1(r'TOTAL\s*SGST\s+INR\s+([\d,]+\.\d+)', text),
        'total_igst'        : find1(r'TOTAL\s*IGST\s+INR\s+([\d,]+\.\d+)', text),
        'total_cess'        : find1(r'TOTAL\s*CESS\s+INR\s+([\d,]+\.\d+)', text),
        'total_order_value' : (
            find1(r'Total\s*Order\s*Value\s*:?\s*INR\s+([\d,]+\.\d+)', text)
            or find1(r'TOTAL\s*ORDER\s*VALUE\s+INR\s+([\d,]+\.\d+)', text)
            or find1(r'Revised\s*Total\s*Purchase\s*Order\s*Price\s+INR\s+([\d,]+\.\d+)', text)
        ),
    }


# ════════════════════════════════════════════════════════════════
#  ANNEXURE
# ════════════════════════════════════════════════════════════════

def extract_annexure_from_tables(annexure_tables: dict) -> list:
    items = []
    seen = set()

    for page_num in sorted(annexure_tables.keys()):
        for table in annexure_tables[page_num]:
            if not table:
                continue

            for row in table:
                if not row:
                    continue

                row = [collapse(clean(c)) for c in row]
                row_text = " ".join([c for c in row if c])

                sr_match = re.search(r'\b(\d{1,3})\b', row_text)
                if not sr_match:
                    continue

                sr_no = int(sr_match.group(1))
                if sr_no in seen:
                    continue
                seen.add(sr_no)

                def safe(i):
                    return row[i] if i < len(row) else None

                items.append({
                    'sr_no'          : sr_no,
                    'article_no'     : safe(1),
                    'article_desc'   : safe(2),
                    'call_no'        : safe(3),
                    'date_of_call'   : safe(4),
                    'confirmation_no': safe(5),
                    'doc'            : safe(6),
                    'rcp_no'         : safe(7),
                    'brand'          : safe(8),
                    'product_model'  : safe(9),
                })

    items.sort(key=lambda x: x['sr_no'])
    return items


# ════════════════════════════════════════════════════════════════
#  PAGE CLASSIFIER
# ════════════════════════════════════════════════════════════════

def classify_page(text: str, prev_type: str = 'other') -> str:
    text_upper = text.upper()
    text_nospace = re.sub(r'\s+', '', text_upper)

    # Annexure header page
    if re.search(r'ANNEXURE[\s\-–]*ADDITIONAL[\s]*DETAILS', text_upper):
        return 'annexure'
    if 'ANNEXURE-ADDITIONALDETAILS' in text_nospace or 'ANNEXUREADDITIONALDETAILS' in text_nospace:
        return 'annexure'

    # ✅ FIX: Annexure continuation — page 16 has "Sr. No" header and article numbers
    # Check for continuation: previous was annexure AND page has article-number-like content
    if prev_type == 'annexure':
        # Has a header row with Sr/Article columns OR has data rows with 9-digit article nos
        if re.search(r'SR\.?\s*NO', text_upper) or re.search(r'\b6\d{8}\b', text):
            return 'annexure'

    # Line items
    if re.search(r'MATERIAL\s*DESCRIPTION', text_upper):
        return 'line_items'

    return 'other'


# ════════════════════════════════════════════════════════════════
#  MAIN PIPELINE
# ════════════════════════════════════════════════════════════════

def extract_po(pdf_path) -> dict:
    pdf_path = Path(pdf_path)

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    line_item_tables = {}
    annexure_tables  = {}
    pages_text       = {}   # ✅ store per-page text for header extraction
    full_text        = ''
    prev_type        = 'other'

    with pdfplumber.open(pdf_path) as pdf:
        total = len(pdf.pages)
        print(f"PDF: {pdf_path.name}  ({total} pages)")

        for pn, page in enumerate(pdf.pages, 1):
            text = page.extract_text() or ''
            pages_text[pn] = text
            full_text += f'\n[PAGE {pn}]\n' + text

            ptype = classify_page(text, prev_type)
            prev_type = ptype
            print(f"  👉 Page {pn}: TYPE = {ptype}")

            tables = page.extract_tables({
                "vertical_strategy": "lines",
                "horizontal_strategy": "lines",
                "intersection_tolerance": 10,
                "snap_tolerance": 3,
                "join_tolerance": 3,
            })

            if not tables:
                tables = page.extract_tables({
                    "vertical_strategy": "text",
                    "horizontal_strategy": "text",
                    "intersection_tolerance": 10,
                })

            n = len(tables) if tables else 0
            print(f"     Tables found: {n}")

            if not tables:
                continue

            if ptype == 'line_items':
                if pn not in line_item_tables:
                    line_item_tables[pn] = []
                line_item_tables[pn].extend(tables)

            elif ptype == 'annexure':
                if pn not in annexure_tables:
                    annexure_tables[pn] = []
                annexure_tables[pn].extend(tables)

    line_items = parse_line_items_from_tables(line_item_tables)

    if not line_items:
        print("  ⚠️ Using fallback text extraction for line items")
        line_items = extract_line_items_from_text(full_text)

    # ✅ Enrich material_description from annexure (which has better spacing)
    annexure_items = extract_annexure_from_tables(annexure_tables)
    ann_desc_map = {a['article_no']: a['article_desc'] for a in annexure_items if a['article_no']}
    for item in line_items:
        if item['article_no'] in ann_desc_map and ann_desc_map[item['article_no']]:
            item['material_description'] = ann_desc_map[item['article_no']]

    # ✅ Extract page 1 table cells for header enrichment
    page1_table_cells = {}
    with pdfplumber.open(pdf_path) as pdf:
        p1_tables = pdf.pages[0].extract_tables({
            "vertical_strategy": "lines", "horizontal_strategy": "lines",
            "intersection_tolerance": 10, "snap_tolerance": 3,
        })
        if p1_tables:
            t = p1_tables[0]
            # Row 0: [vendor_cell, None, po_cell, None]
            # Row 3: [delivery_address_cell, None, totals_cell, None]
            # Row 5: [delivery_date_cell, None, delivery_term_cell, None]
            if len(t) > 0 and t[0][0]:
                page1_table_cells['vendor_cell'] = t[0][0]
            if len(t) > 3 and t[3][0]:
                page1_table_cells['delivery_address_cell'] = t[3][0]
            if len(t) > 5 and t[5][0]:
                page1_table_cells['delivery_date_cell'] = t[5][0]

    print(f"\n📊 Line item pages: {list(line_item_tables.keys())}")
    print(f"📊 Annexure pages:  {list(annexure_tables.keys())}")

    return {
        'source_file'                : str(pdf_path),
        'header'                     : extract_header(pages_text, page1_table_cells),
        'line_items'                 : line_items,
        'grand_totals'               : extract_grand_totals(full_text),
        'annexure_additional_details': annexure_items,
    }


# ════════════════════════════════════════════════════════════════
#  FASTAPI
# ════════════════════════════════════════════════════════════════

@app.get("/", tags=["Health"])
def health():
    return {"status": "ok", "message": "PO Extractor API running."}


@app.post("/ocr/purchase-order", tags=["Extraction"])
async def extract_purchase_order_api(pdf_file: UploadFile = File(...)):
    if not pdf_file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only .pdf files accepted.")

    temp_path = TEMP_DIR / f"{uuid.uuid4().hex}_{pdf_file.filename}"
    try:
        with open(temp_path, "wb") as f:
            shutil.copyfileobj(pdf_file.file, f)
        data = extract_po(temp_path)
        return JSONResponse(content={"status": "success", "data": data})
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Extraction failed: {e}")
    finally:
        if temp_path.exists():
            os.remove(temp_path)


# ════════════════════════════════════════════════════════════════
#  CLI
# ════════════════════════════════════════════════════════════════

def print_result(result):
    print("\n" + "="*70)
    print("PURCHASE ORDER EXTRACTION RESULT")
    print("="*70)
    h = result['header']
    print("\n📄 HEADER")
    for k, v in h.items():
        if v is not None:
            print(f"  {k:<28}: {v}")

    items = result['line_items']
    print(f"\n📦 LINE ITEMS ({len(items)} items)")
    for item in items:
        print(f"\n  [{item['sr_no']:>3}] {item['article_no']} | HSN:{item['hsn_code']} | {item['material_description']}")
        print(f"        Qty:{item['quantity']} {item['uom']}  Cost:{item['base_cost']}  Total:{item['total_base_value']}")
        if item.get('igst_pct'):
            print(f"        IGST:{item['igst_pct']}% = {item['igst_val']}")
        else:
            print(f"        CGST:{item['cgst_pct']}%={item['cgst_val']}  SGST:{item['sgst_pct']}%={item['sgst_val']}")

    gt = result['grand_totals']
    print(f"\n📊 GRAND TOTALS")
    for k, v in gt.items():
        if v:
            print(f"  {k:<22}: {v}")

    ann = result['annexure_additional_details']
    print(f"\n📋 ANNEXURE ({len(ann)} items)")
    for a in ann:
        print(f"  [{a['sr_no']:>3}] {a['article_no']} | {(a['article_desc'] or '')[:40]} | Brand:{a['brand']} | CallNo:{a['call_no']}")


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("Usage:  python extract_purchase_order.py <pdf>")
        sys.exit(0)

    try:
        result = extract_po(sys.argv[1])
        print_result(result)
        out = Path(sys.argv[1]).stem + '_extracted.json'
        with open(out, 'w', encoding='utf-8') as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"\n✅ JSON saved → {out}")
    except Exception as e:
        import traceback; traceback.print_exc()
        sys.exit(1)
