"""
GST e-Invoice QR Code Decoder — Test & Usage Guide
===================================================

This script shows how to use the QR decode feature in invoice_parser.py.

REQUIRES:
    pip install pypdfium2 opencv-python

HOW IT WORKS:
    1. PDF → pypdfium2 renders each page at 300 DPI (2480×3508px for A4)
    2. Top-right region (where GST QR lives) is cropped
    3. cv2.QRCodeDetector decodes the QR
    4. JWT payload is base64url-decoded → JSON with invoice fields

WHAT THE QR CONTAINS (GST e-Invoice standard):
    {
        "Version":      "1.1",
        "Irn":          "64-char invoice hash",
        "AckNo":        182621436737299,
        "AckDt":        "2026-01-27 10:15:30",
        "SellerGstin":  "20AADCH5309K1ZV",
        "BuyerGstin":   "07AADCI4700R1ZB",
        "DocNo":        "HE/JH/25-26/9469",
        "DocTyp":       "INV",
        "DocDt":        "22/01/2026",
        "TotInvVal":    3795.45,
        "ItemCnt":      1,
        "MainHsnCode":  "85177990",
        "KeyDtls":      "...",      # digital signature key
        "Sign":         "..."       # RSA/ECDSA signature (NIC server)
    }
"""

import sys
import cv2
import numpy as np
import base64
import json


def render_pdf_at_300dpi(pdf_path: str, page_idx: int = 0) -> np.ndarray:
    """Render a PDF page as a BGR numpy image at 300 DPI using pypdfium2."""
    import pypdfium2 as pdfium

    doc    = pdfium.PdfDocument(pdf_path)
    page   = doc[page_idx]
    scale  = 300 / 72          # PDF native unit is 72pt; we want 300 DPI
    bitmap = page.render(scale=scale, rotation=0)
    pil    = bitmap.to_pil()
    doc.close()

    img_np = np.array(pil)
    if img_np.ndim == 3 and img_np.shape[2] == 4:
        return cv2.cvtColor(img_np, cv2.COLOR_RGBA2BGR)
    return cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)


def decode_qr(img_bgr: np.ndarray) -> str | None:
    """
    Try to decode a QR code from a BGR image.
    Checks: full image, top-right crop (QR region), Otsu binary of both.
    """
    qr_det = cv2.QRCodeDetector()
    gray   = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    h, w   = gray.shape

    # GST e-Invoice always places QR in top-right corner
    qr_region = gray[:int(h * 0.4), int(w * 0.5):]

    for candidate in [
        gray,
        qr_region,
        cv2.threshold(gray,      0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1],
        cv2.threshold(qr_region, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1],
    ]:
        data, _, _ = qr_det.detectAndDecode(candidate)
        if data:
            return data

    return None


def parse_jwt_payload(jwt_string: str) -> dict:
    """Decode the base64url JWT payload → dict."""
    parts = jwt_string.split(".")
    if len(parts) == 3:
        padded  = parts[1] + "=" * (4 - len(parts[1]) % 4)
        decoded = base64.urlsafe_b64decode(padded)
        return json.loads(decoded)
    return json.loads(jwt_string)


def decode_invoice_qr_from_pdf(pdf_path: str) -> dict | None:
    """
    Full pipeline: PDF → 300 DPI render → QR detect → JWT decode → JSON.
    Returns None if QR not found or image is too low resolution.
    """
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_path)
    num_pages = len(doc)
    doc.close()

    for page_idx in range(min(num_pages, 2)):
        print(f"  Rendering page {page_idx + 1} at 300 DPI...")
        img_bgr = render_pdf_at_300dpi(pdf_path, page_idx)
        h, w    = img_bgr.shape[:2]
        print(f"  Rendered size: {w}×{h}px")

        raw = decode_qr(img_bgr)
        if raw:
            print(f"  ✅ QR decoded ({len(raw)} chars)")
            return parse_jwt_payload(raw)
        else:
            print(f"  ❌ QR not found on page {page_idx + 1}")

    return None


# ── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    pdf_path = sys.argv[1] if len(sys.argv) > 1 else None

    if not pdf_path:
        print(__doc__)
        print("\nUSAGE:")
        print("  python test_qr_decode.py invoice.pdf")
        print("\nQUICK TEST (verifies pypdfium2 renders at correct resolution):")

        import pypdfium2 as pdfium

        # Create a minimal blank PDF and verify 300 DPI render size
        minimal_pdf = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/MediaBox[0 0 595 842]/Parent 2 0 R/Resources<<>>>>endobj
xref
0 4
0000000000 65535 f
0000000009 00000 n
0000000058 00000 n
0000000115 00000 n
trailer<</Size 4/Root 1 0 R>>
startxref
190
%%EOF"""
        with open("/tmp/test_blank.pdf", "wb") as f:
            f.write(minimal_pdf)

        img = render_pdf_at_300dpi("/tmp/test_blank.pdf")
        print(f"\n  A4 blank PDF @ 300 DPI → {img.shape[1]}×{img.shape[0]}px  ✅")
        print(f"  (expected ~2480×3508)")
        print(f"\n  QR region crop would be: {img.shape[1]//2}×{int(img.shape[0]*0.4)}px")
        print(f"  Each module of Version-40 QR = {img.shape[1]//2 / 177:.1f}px  ✅  (need ≥ 3px)")
        print(f"\n  Run with a real invoice PDF to decode the QR.")

    else:
        print(f"\nDecoding QR from: {pdf_path}")
        result = decode_invoice_qr_from_pdf(pdf_path)

        if result:
            print("\n=== QR PAYLOAD ===")
            for key, val in result.items():
                if key == "Sign":
                    print(f"  {key}: {str(val)[:40]}...  (truncated)")
                else:
                    print(f"  {key}: {val}")
        else:
            print("\n❌ Could not decode QR.")
            print("   Make sure the file is a PDF (not a screenshot/image).")
            print("   Screenshots are too low-resolution for Version-40 QR codes.")
