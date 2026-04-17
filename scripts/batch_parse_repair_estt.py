import os
import json
import re
import sys
import urllib.request
import tempfile
import traceback
from pathlib import Path

URLS = [
    "https://doc.infyshield.com/Documents/FGI/2026/January/012026174535_RepairEstt_Screenshot_20260120_154810.jpg",
    "https://doc.infyshield.com/Documents/GCI/2026/January/122025173473_RepairEstt_Estimation.jpeg",
    "https://doc.infyshield.com/Documents/GCI/2025/December/122025172614_RepairEstt_CHALAM_ESTIMATE.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/November/112025170577_RepairEstt_2511124465Ms_Infinity_Assurance_Solutions_Pvt_.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/November/112025170578_RepairEstt_IMG_2399.jpeg",
    "https://doc.infyshield.com/Documents/GCI/2025/November/112025170578_RepairEstt_Sneha_quote.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/November/092025169461_RepairEstt_Ticket_No_092025169461_Allapurapu_Jayendar_Est.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/October/102025170269_RepairEstt_quotation_p.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/October/092025169325_RepairEstt_photo_2025_10_11_14_17_40__1_.jpg",
    "https://doc.infyshield.com/Documents/GCI/2025/October/092025169353_RepairEstt_LED_Panel_Esstimate_letter.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/October/092025169353_RepairEstt_PANEL_ESSTIMATE_LETTER.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/September/092025169353_RepairEstt_LED_PANEL_ESSTIMATE.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/September/082025167318_RepairEstt_SAINDA__1_.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/September/082025167318_RepairEstt_SAINDA__1_.docx",
    "https://doc.infyshield.com/Documents/GCI/2025/September/092025169284_RepairEstt_2509114450Ms_Infinity_Assurance_Solutions_Pvt_.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/September/082025167709_RepairEstt_Quotation_Aditya_Kumar.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/072025166806_RepairEstt_JOSE_KV__REVISED_ESTIMATION.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/July/072025166806_RepairEstt_IMG20250703WA00101.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/July/072025166728_RepairEstt_17524821195551536791979367119152.jpg",
]


def sanitize_name(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", s)
    return s[:80].strip("_")


def main() -> None:
    from app.panasonic_repairestimate import parse_panasonic_repair_estimate

    work = Path(tempfile.gettempdir()) / "panasonic_repair_estt_batch"
    download_dir = work / "downloads"
    out_dir = work / "results"
    download_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    supported_exts = {".jpg", ".jpeg", ".png", ".pdf"}
    summary: dict = {}

    for idx, url in enumerate(URLS, start=1):
        fname = url.split("/")[-1]
        ext = Path(fname).suffix.lower()
        local_path = download_dir / fname

        print(f"[{idx}/{len(URLS)}] {fname}")

        if not local_path.exists():
            if ext not in supported_exts:
                summary[url] = {"file": fname, "skipped": f"unsupported_ext: {ext or '(no_ext)'}"}
                continue
            try:
                print("  downloading...")
                urllib.request.urlretrieve(url, str(local_path))
            except Exception as e:
                summary[url] = {"file": fname, "error": f"download_failed: {e}"}
                continue

        # Parse
        try:
            res = parse_panasonic_repair_estimate(str(local_path))
            items = res.get("items") or []
            totals = res.get("totals") or {}

            summary[url] = {
                "file": fname,
                "detected": res.get("detected"),
                "doc_type": res.get("document_type"),
                "brand": res.get("brand"),
                "product_model": (res.get("product") or {}).get("model_number"),
                "serial_number": (res.get("product") or {}).get("serial_number"),
                "document_number": res.get("document_number"),
                "date": res.get("date"),
                "service_center": res.get("service_center"),
                "customer_name": (res.get("customer") or {}).get("name"),
                "customer_phone": (res.get("customer") or {}).get("phone"),
                "items_count": len(items),
                "items_sample": items[:2],
                "totals": totals,
                "amount_in_words": totals.get("amount_in_words"),
            }

            out_file = out_dir / f"{idx:02d}__{sanitize_name(fname)}.json"
            out_file.write_text(json.dumps(summary[url], ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            summary[url] = {
                "file": fname,
                "error": f"parse_failed: {e}",
                "trace": traceback.format_exc(),
            }

    (out_dir / "batch_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("DONE:", str(out_dir / "batch_summary.json"))


if __name__ == "__main__":
    # Allow running from repo root without installing as a package
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    main()

