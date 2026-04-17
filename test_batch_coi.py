import sys
import json
import traceback
from app.main import download_file, run_ocr, normalize_ocr_lines, safe_remove, extract_pdf_text_lines, pdf_to_images
from app.certificates.certificate_of_insaurance import parse_coi

urls = [
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167492_CoI_M2816672_ARGMO0119700_158614052.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167485_CoI_M2816672_ARGMO0120889_158741305.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167484_CoI_M2816672_ARGMO0144786_160180362.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167481_CoI_M2816672_ARGMO0116821_158364765__1_.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167476_CoI_M2816672_ARGMO0120078_158691482__1_.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167472_CoI_M2816672_ARGMO0113366_158255773.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167470_CoI_M2816658_ARGMO0040744_158326922.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167460_CoI_M2816658_ARGMO0042763_158629184.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167457_CoI_M2816672_ARGMO0143174_160135207.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167467_CoI_M2816672_ARGMO0115893_158457634.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167465_CoI_M2816672_ARGMO0137658_159849944.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167453_CoI_M2816672_ARGMO0120358_158702270.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/August/082025167430_CoI_M2816672_ARGMO0114274_158404329.pdf"
]

def summary():
    all_results = []
    
    for idx, url in enumerate(urls):
        print(f"\n--- Processing {idx+1}/{len(urls)}: {url} ---")
        try:
            filename = download_file(url)
            lines = extract_pdf_text_lines(filename)
            if not lines or len(lines) < 5:
                print("PDF text extraction empty. Falling back to OCR...")
                lines = []
                temp_images = pdf_to_images(filename, dpi=300)
                for img_path in temp_images:
                    ocr_data = run_ocr(img_path)
                    if isinstance(ocr_data, list):
                        lines.extend(ocr_data)
                    safe_remove(img_path)
            
            lines = normalize_ocr_lines(lines)
            res = parse_coi(lines)
            safe_remove(filename)
            
            # Check for missing non-empty fields
            missing = []
            if not res.get("gst_no"): missing.append("gst_no")
            if not res.get("master_policy_number"): missing.append("master_policy_number")
            if not res.get("insured_address"): missing.append("insured_address")
            if not res.get("uin_number"): missing.append("uin_number")
            if not res.get("risk_details", {}).get("make_and_model"): missing.append("rd_make_and_model")
            if not res.get("risk_details", {}).get("sum_insured"): missing.append("rd_sum_insured")
            
            if missing:
                print(f"  [!] Missing fields: {', '.join(missing)}")
            else:
                print(f"  [+] All check fields extracted successfully.")
            
            print(f"  GST: {res.get('gst_no')}")
            print(f"  Make: {res.get('risk_details', {}).get('make_and_model')}")
            print(f"  Sum: {res.get('risk_details', {}).get('sum_insured')}")
            print(f"  UIN: {res.get('uin_number')}")
            all_results.append(res)
            
        except Exception as e:
            print(f"  [ERROR] {e}")
            traceback.print_exc()

if __name__ == "__main__":
    summary()
