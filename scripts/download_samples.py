import os
import requests
import urllib.parse

urls = [
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177158_RepairEstt_inbound8174392128454763692.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/042026177357_RepairEstt_IMG_9091.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176684_RepairEstt_1_ESTIMATION__1_.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176876_RepairEstt_ESTI.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176967_RepairEstt_SUNIL_FLIP6.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/042026177251_lqgdxmzk_wamidHBgMOTE3NjY3NjM4ODE0FQIAEhggQUNEOERDNjYyNTE0RjBGRTA1MzlBREQ1NEMxNzhBRDcA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176922_RepairEstt_IMG-20260402-WA0102.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176936_jdepvzhs_wamidHBgMOTE3ODcwMDAwMTQzFQIAEhggQUNEMkRGNDQ2NEQ4N0JEMDc4ODM0OUIyRUQ1M0MxOEUA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/022026176095_RepairEstt_WhatsApp_Image_2026-04-01_at_11.36.20_AM_1.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177181_RepairEstt_IMG-20260402-WA0020.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177037_RepairEstt_RAJESH_PANDIT_A166_1.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176960_RepairEstt_WhatsApp_Image_2026-04-02_at_11.22.33.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/042026177265_RepairEstt_Noufal_A366_estimation_.pdf",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177123_yockezqo_wamidHBgMOTE2Mjk5Njg1OTQwFQIAEhggQUNBMDJGRkVEOUJBMjRFODAzQTI5OTIxRTAxMjgzRDQA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026176714_jtxdvxav_wamidHBgMOTE4ODc3NjYyODg4FQIAEhggQUNGREI2MkQyOENEREMxMTE3RTk4MkVDMDRENEIzMzMA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/042026177225_RepairEstt_77377938-cc02-48a1-a055-9309d9398008.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177163_RepairEstt_20260401_144105.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/April/032026177170_RepairEstt_IMG-20260328-WA0012.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177195_RepairEstt_WhatsApp_Image_2026-03-31_at_7.10.13_PM.jpeg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026176819_jqcyqpys_wamidHBgMOTE3OTc5ODUxMjExFQIAEhggQUNBQUZBQTRENjA1NThFOEE0MTUxOTQ1NUVBOEE2MDcA.jpg",
    "https://doc.infyshield.com/Documents/HDFC_ERGO/2026/March/032026177101_RepairEstt_mansoor.pdf"
]

out_dir = "sample_images"
os.makedirs(out_dir, exist_ok=True)

for i, url in enumerate(urls):
    filename = os.path.basename(urllib.parse.urlparse(url).path)
    file_path = os.path.join(out_dir, f"{i+1:02d}_{filename}")
    
    if os.path.exists(file_path):
        print(f"Skipping {filename}, already exists.")
        continue
        
    print(f"Downloading {filename}...")
    try:
        response = requests.get(url, stream=True)
        response.raise_for_status()
        with open(file_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
    except Exception as e:
        print(f"Error downloading {filename}: {e}")

print("All downloads processed.")
