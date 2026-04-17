"""
debug_samsung.py
-----------------
Run this directly on your server to see EXACTLY what pdfplumber
extracts from your Samsung invoice PDF.

Usage:
    python debug_samsung.py <path_to_samsung_invoice.pdf>

It will print:
  1. Every raw text line (numbered) from pdfplumber
  2. Every table found on each page
  3. JSON of what the current parser produces

This output will show exactly why supplier/services/spares are wrong.
"""

import sys
import json
import pdfplumber
import re

def run_debug(pdf_path: str):
    print("\n" + "=" * 70)
    print(f"  PDF: {pdf_path}")
    print("=" * 70)

    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages, 1):
            print(f"\n{'─'*70}")
            print(f"  PAGE {page_num}  —  RAW TEXT LINES (extract_text)")
            print(f"{'─'*70}")

            text = page.extract_text() or ""
            lines = text.splitlines()
            for i, line in enumerate(lines):
                print(f"  {i:3}: {repr(line)}")

            print(f"\n{'─'*70}")
            print(f"  PAGE {page_num}  —  TABLES (extract_tables)")
            print(f"{'─'*70}")

            tables = page.extract_tables()
            if not tables:
                print("  (no tables found)")
            for t_idx, table in enumerate(tables):
                print(f"\n  Table {t_idx + 1}:")
                for r_idx, row in enumerate(table):
                    print(f"    row {r_idx:2}: {row}")

    print("\n" + "=" * 70)
    print("  PARSER OUTPUT")
    print("=" * 70)

    # Import the real parser
    try:
        from app.samsung_invoice import extract_samsung_invoice
        result = extract_samsung_invoice(pdf_path)
        data   = {k: v for k, v in result.items() if k != "raw_text"}
        print(json.dumps(data, indent=2, ensure_ascii=False))
    except Exception as e:
        import traceback
        print(f"Parser error: {e}")
        traceback.print_exc()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python debug_samsung.py <path_to_pdf>")
        sys.exit(1)
    run_debug(sys.argv[1])
