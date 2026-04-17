import fitz  # PyMuPDF
from PIL import Image
from app.paddle_ocr_engine import extract_text_paddle


def extract_text_from_pdf(pdf_path):
    """
    Convert PDF pages to images and run PaddleOCR
    Returns:
        lines (list[str])
        full_text (str)
    """

    lines = []
    full_text = ""

    try:
        doc = fitz.open(pdf_path)

        for page in doc:
            # Render page to image (high DPI = better OCR)
            pix = page.get_pixmap(dpi=300)

            img = Image.frombytes(
                "RGB",
                [pix.width, pix.height],
                pix.samples
            )

            # OCR
            ocr_data = extract_text_paddle(img)

            page_lines = [
                x["text"].upper().strip()
                for x in ocr_data if x.get("text")
            ]

            lines.extend(page_lines)

        full_text = "\n".join(lines)

    except Exception as e:
        print("PDF OCR Error:", e)

    return lines, full_text
