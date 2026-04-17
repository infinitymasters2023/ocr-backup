# app/pdf_utils.py

import os
import uuid
import requests
import fitz  # PyMuPDF
import pdfplumber   # make sure this import exists at top

def download_file(url) -> str:
    # ✅ Convert HttpUrl → string
    url = str(url)

    # Extract extension safely
    ext = os.path.splitext(url.split("?")[0])[1].lower()
    if ext not in [".jpg", ".jpeg", ".png", ".pdf"]:
        ext = ".jpg"

    filename = f"temp_{uuid.uuid4().hex}{ext}"

    response = requests.get(url, timeout=30)
    response.raise_for_status()

    with open(filename, "wb") as f:
        f.write(response.content)

    return filename

def pdf_to_images(pdf_path: str, dpi: int = 250, max_pages: int = 1):
    """
    Convert PDF pages to images using PyMuPDF (no Poppler needed)
    """
    doc = fitz.open(pdf_path)

    image_paths = []
    zoom = dpi / 72
    mat = fitz.Matrix(zoom, zoom)

    total_pages = min(len(doc), max_pages)

    for page_num in range(total_pages):
        page = doc.load_page(page_num)
        pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)

        img_path = f"temp_{uuid.uuid4().hex}.png"
        pix.save(img_path)
        image_paths.append(img_path)

    return image_paths
def extract_pdf_text_lines(pdf_path: str):

    lines = []

    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()

                if not text:
                    continue

                for line in text.split("\n"):
                    line = line.strip()
                    if line:
                        lines.append({"text": line})

    except Exception as e:
        print("pdfplumber failed:", e)

    return lines


# ── Refinements (do not change extract_pdf_text_lines above) ────────────────


def _pdf_lines_char_count(lines: list) -> int:
    if not lines:
        return 0
    total = 0
    for item in lines:
        if isinstance(item, dict):
            total += len(str(item.get("text", "")))
        else:
            total += len(str(item).strip())
    return total


def pdf_digital_text_is_usable(
    lines: list,
    min_lines: int = 3,
    min_chars: int = 100,
) -> bool:
    """
    True if embedded PDF text is enough to parse — skip slow PaddleOCR.
    (Many invoices are 1–2 dense lines; old rule len(lines) < 5 forced OCR.)
    """
    if not lines:
        return False
    return len(lines) >= min_lines or _pdf_lines_char_count(lines) >= min_chars


def extract_pdf_text_via_fitz(pdf_path: str, max_pages: int = 8) -> list:
    """Fast embedded text via PyMuPDF (no OCR)."""
    out: list = []
    try:
        doc = fitz.open(pdf_path)
        n = min(len(doc), max_pages)
        for i in range(n):
            page = doc.load_page(i)
            text = page.get_text("text") or ""
            for line in text.split("\n"):
                line = line.strip()
                if line:
                    out.append({"text": line})
        doc.close()
    except Exception as e:
        print("fitz text extract failed:", e)
    return out

def extract_pdf_text_via_fitz_blocks(pdf_path: str) -> list:
    """Fast embedded text via PyMuPDF (fitz) reading blocks with coordinate sorting.
    Ideal for avoiding column bleed on two-column structured PDFs.
    """
    out: list = []
    try:
        doc = fitz.open(pdf_path)
        for page in doc:
            blocks = page.get_text("blocks")
            blocks = [b for b in blocks if b[6] == 0]
            # Sort top-to-bottom, then left-to-right
            blocks.sort(key=lambda b: (round(b[1] / 10), b[0]))
            for b in blocks:
                t = b[4].strip()
                if t:
                    for line in t.split("\n"):
                        if line.strip():
                            out.append({"text": line.strip()})
        doc.close()
    except Exception as e:
        print("fitz block extract failed:", e)
    return out


def extract_pdf_text_via_plumber_layout(pdf_path: str, max_pages: int = 8) -> list:
    """pdfplumber with layout=True — helps some digital invoices."""
    lines: list = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            n = min(len(pdf.pages), max_pages)
            for i in range(n):
                page = pdf.pages[i]
                text = page.extract_text(layout=True) or page.extract_text() or ""
                for line in text.split("\n"):
                    line = line.strip()
                    if line:
                        lines.append({"text": line})
    except Exception as e:
        print("pdfplumber layout extract failed:", e)
    return lines


def extract_pdf_text_lines_fast(pdf_path: str) -> list:
    """
    Best-effort digital text without OCR:
      1) existing pdfplumber extract_text()
      2) if weak → PyMuPDF get_text (often faster / different layout)
      3) if still weak → pdfplumber layout=True
    Returns the candidate with the largest character count.
    """
    a = extract_pdf_text_lines(pdf_path)
    if pdf_digital_text_is_usable(a):
        return a

    b = extract_pdf_text_via_fitz(pdf_path)
    c = extract_pdf_text_via_plumber_layout(pdf_path)

    best = a
    best_score = _pdf_lines_char_count(a)
    for cand in (b, c):
        s = _pdf_lines_char_count(cand)
        if s > best_score:
            best_score = s
            best = cand
    return best