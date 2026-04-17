import json
import re
import sys
import urllib.request
import tempfile
from pathlib import Path
from typing import Any, Dict, List


URLS: List[str] = [
    "https://doc.infyshield.com/Documents/FGI/2025/June/052025164489_RepairEstt_New_Doc_06_06_2025_12_46.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/June/052025164489_RepairEstt_New_Doc_06_03_2025_15_11.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/April/032025162358_RepairEstt_WhatsApp_Image_2025_04_12_at_13_15_34.jpeg",
    "https://doc.infyshield.com/Documents/FGI/2025/April/032025162358_RepairEstt_estmate.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/March/032025161093_RepairEstt_estimate_letter.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/March/022025160340_RepairEstt_ESTIMATE_LETTER__SARAVANA_KANNAPPAN_.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/March/022025160340_RepairEstt_022025160340_JobSheet_WhatsAppImage20250219at9.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/March/022025160531_RepairEstt_WhatsApp_Image_2025_03_08_at_11_15_48.jpeg",
    "https://doc.infyshield.com/Documents/FGI/2025/March/022025160531_RepairEstt_WhatsApp_Image_2025_03_07_at_20_19_19__2_.jpeg",
    "https://doc.infyshield.com/Documents/FGI/2025/March/022025160531_RepairEstt_ESTIMATION_LETTER__1_.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/February/022025160013_RepairEstt_estimate_letter.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/February/022025160340_RepairEstt_SARAVANANESTIMATELETTER_page0001.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/January/122024156863_RepairEstt_IMG-20250106-WA0003.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/January/112024153580_RepairEstt_estimation_letter.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/December/122024155412_RepairEstt_WhatsApp_Image_2024_12_26_at_13_15_37.jpeg",
    "https://doc.infyshield.com/Documents/FGI/2024/December/112024154178_RepairEstt_ESTIMATE_COPY.jpg",
    "https://doc.infyshield.com/Documents/FGI/2024/October/102024149491_RepairEstt_Screenshot_20241020_145420_Drive.jpg",
    "https://doc.infyshield.com/Documents/FGI/2024/September/092024147910_RepairEstt_Santosh_sahoo__1_.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/September/072024143188_RepairEstt_Untitled__2_.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/September/082024146413_RepairEstt_imran_32js660_panel_.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/September/082024145696_RepairEstt_ETIMATION_LETTER__1_.jpeg",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024144775_RepairEstt_Adobe_Scan_30_Aug_2024__2_.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024145696_RepairEstt_ETIMATION_LETTER.jpeg",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024144430_RepairEstt_Adobe_Scan_29_Aug_2024.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024144430_RepairEstt_Adobe_Scan_28-Aug-2024.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024144430_RepairEstt_WhatsApp_Image_2024-08-28_at_11.57.02_AM.jpeg",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024144430_RepairEstt_Adobe_Scan_26_Aug_2024.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024144430_RepairEstt_Adobe_Scan_23_Aug_2024.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024144430_RepairEstt_1.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/August/072024143295_RepairEstt_IMG20240822155950.jpg",
    "https://doc.infyshield.com/Documents/FGI/2024/August/072024143482_RepairEstt_PDFGallery_20240810_121345.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/August/082024144430_RepairEstt_1RNP240820018273.pdf",
    "https://doc.infyshield.com/Documents/FGI/2024/August/072024143482_RepairEstt_6c6eea38c45041e8ba8dd076431c4d9a.jpeg",
    "https://doc.infyshield.com/Documents/FGI/2024/August/072024143482_RepairEstt_IMG-20240410-WA0005.jpg",
]


def sanitize_name(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", s)
    return s[:80].strip("_")


def main() -> None:
    from app.panasonic_repairestimate import parse_panasonic_repair_estimate

    work = Path(tempfile.gettempdir()) / "panasonic_repair_estt_batch2"
    download_dir = work / "downloads"
    out_dir = work / "results"
    download_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    supported_exts = {".jpg", ".jpeg", ".png", ".pdf"}
    summary: Dict[str, Any] = {}

    for idx, url in enumerate(URLS, start=1):
        fname = url.split("/")[-1]
        ext = Path(fname).suffix.lower()
        local_path = download_dir / fname

        print(f"[{idx}/{len(URLS)}] {fname}", flush=True)

        if not local_path.exists():
            if ext not in supported_exts:
                summary[url] = {"file": fname, "skipped": f"unsupported_ext: {ext or '(no_ext)'}"}
                continue
            try:
                print("  downloading...", flush=True)
                urllib.request.urlretrieve(url, str(local_path))
            except Exception as e:
                summary[url] = {"file": fname, "error": f"download_failed: {e}"}
                continue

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
                "raw_preview": res.get("raw_preview", ""),
            }

            out_file = out_dir / f"{idx:02d}__{sanitize_name(fname)}.json"
            out_file.write_text(json.dumps(summary[url], ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            summary[url] = {
                "file": fname,
                "error": f"parse_failed: {e}",
                "trace": str(e),
            }

    out = out_dir / "batch_summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE:", str(out))


if __name__ == "__main__":
    # Ensure repo root is on sys.path when running from `python scripts/...`.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()

