import os
import requests

links = [
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176938_RepairEstt_IMG-20260403-WA0096.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176754_zxdlvmpi_wamidHBgMOTE3MzA1MTU3OTM3FQIAEhggQUNENTM2Qzk2MkZCNTgwMTdFNTJFN0E2MjlFNzNFNDIA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176439_RepairEstt_Oppo_Invoice_-1.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/042026177228_RepairEstt_IMG20260402170901.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177185_RepairEstt_image.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/042026177279_RepairEstt_WhatsApp_Image_2026-04-02_at_3.05.08_PM_1.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176962_RepairEstt_inbound2389263628101873135.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177156_jbexuzqr_wamidHBgMOTE5MTAyMTM2NTczFQIAEhggQUMwOUU1OUM2NjAzRjE4NTNDNEVBOUY1OUU1RDUxMTgA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176760_RepairEstt_IMG-20260401-WA0002.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176827_RepairEstt_IMG-20260401-WA0016.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177196_RepairEstt_inbound8026192704236969230.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177122_RepairEstt_IMG_20260401_120037.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177180_RepairEstt_IMG-20260401-WA0004.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177150_RepairEstt_Adobe_Scan_31_Mar_2026.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176828_jijnkyxr_wamidHBgMOTE4ODA5OTI0NTgyFQIAEhggQTVENDhDNjBEODY3OUJDQTQxMzZFODlERkE0RTQzRDYA.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177104_RepairEstt_IMG_20260331_141120.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176776_pxbpbzyq_wamidHBgMOTE2MjAxOTcyMjU1FQIAEhggQUMzMDYxNDZBMTM2MDI5MzBGNkMxNjAwREIzNjAwNEYA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176788_RepairEstt_IMG-20260331-WA0024.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176911_RepairEstt_Screenshot_2026-03-31-11-01-56-03_6012fa4d4ddec268fc5c7112cbb265e7.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176945_RepairEstt_WhatsApp_Image_2026-03-30_at_5.44.13_PM.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176943_RepairEstt_iii.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177176_RepairEstt_IMG-20260327-WA0060.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176436_RepairEstt_KARUPAGAVALLI_20.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177085_RepairEstt_WhatsApp_Image_2026-03-30_at_3.09.08_PM.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176576_bguvtduc_wamidHBgMOTE4NDA3MDczMDI4FQIAEhggQUMyMTY3NTc0QzkzQjk5QkEzQTZGMDQwRjhEOEE1QTEA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177109_JobSheet_IMG-20260330-WA0049.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177050_RepairEstt_IMG-20260325-WA0348.jpg"
]

target_dir = "test_oppo_images"

for link in links:
    filename = link.split("/")[-1]
    filepath = os.path.join(target_dir, filename)
    if os.path.exists(filepath):
        print(f"Skipping {filename}, already exists")
    else:
        try:
            print(f"Downloading {filename}")
            response = requests.get(link, timeout=15)
            response.raise_for_status()
            with open(filepath, "wb") as f:
                f.write(response.content)
        except Exception as e:
            print(f"Failed to download {link}: {e}")
