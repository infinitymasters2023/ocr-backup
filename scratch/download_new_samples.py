import os
import requests
import urllib.parse

urls = [
    "https://doc.infyshield.com/Documents/GCI/2025/September/092025168803_ProdPurchaseInvoice_Chhandashreedas.pdf",
    "https://doc.infyshield.com/Documents/GCI/2025/September/092025168803_ProdPurchaseInvoice_unnamed.jpg",
    "https://doc.infyshield.com/Documents/GCI/2025/September/092025168803_ProdPurchaseInvoice_1000197314.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/July/072025167053_ProdPurchaseInvoice_IMG20250725WA00091.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/July/072025166746_ProdPurchaseInvoice_17525540240736199730490384103440.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/July/072025166420_ProdPurchaseInvoice_IMG_20250704_185755.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/July/072025166420_ProdPurchaseInvoice_IMG_20250702_141239.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/June/062025165835_ProdPurchaseInvoice_ROYV.pdf",
    "https://doc.infyshield.com/Documents/FGI/2025/June/062025165923_ProdPurchaseInvoice_17502304055933469750406066587177.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/June/062025165923_ProdPurchaseInvoice_17502282937208949759799089560100.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/June/062025165923_ProdPurchaseInvoice_17502269684665727676693255525193.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/May/052025164507_ProdPurchaseInvoice_inv.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/April/042025162726_ProdPurchaseInvoice_IMG_20250404_185023.jpg",
    "https://doc.infyshield.com/Documents/FGI/2025/April/042025162726_ProdPurchaseInvoice_IMG_20250404_185010.jpg"
]

out_dir = "temp_new_samples"
os.makedirs(out_dir, exist_ok=True)

print(f"Starting download of {len(urls)} samples...")

for i, url in enumerate(urls):
    filename = os.path.basename(urllib.parse.urlparse(url).path)
    file_path = os.path.join(out_dir, f"{i+1:02d}_{filename}")
    
    if os.path.exists(file_path):
        print(f"Skipping {filename}, already exists.")
        continue
        
    print(f"Downloading {filename}...")
    try:
        response = requests.get(url, stream=True, timeout=30)
        response.raise_for_status()
        with open(file_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
    except Exception as e:
        print(f"Error downloading {filename}: {e}")

print("All downloads processed.")
