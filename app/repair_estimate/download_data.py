import pandas as pd
import requests
import os

# 1. Folder banayein jahan files save hongi
download_folder = "downloaded_files"
if not os.path.exists(download_folder):
    os.makedirs(download_folder)

# 2. CSV file read karein
try:
    print("Reading data_vivo.csv...")
    df = pd.read_csv('data_vivo.csv')
    
    # 'DocPath' column se unique links nikalna
    links = df['DocPath'].dropna().unique()
    total_files = len(links)
    print(f"Total {total_files} unique files found. Starting download...\n")

    # 3. Download loop
    for i, url in enumerate(links, 1):
        try:
            file_name = url.split('/')[-1]
            file_path = os.path.join(download_folder, file_name)
            
            if not os.path.exists(file_path):
                print(f"[{i}/{total_files}] Downloading: {file_name}")
                response = requests.get(url, timeout=20)
                if response.status_code == 200:
                    with open(file_path, 'wb') as f:
                        f.write(response.content)
                else:
                    print(f"    -> Skipped (Status {response.status_code})")
            else:
                print(f"[{i}/{total_files}] Already exists: {file_name}")
                
        except Exception as e:
            print(f"    -> Error downloading {url}: {e}")

    print("\n✅ Process Complete! Check 'downloaded_files' folder.")

except Exception as e:
    print(f"❌ Error: {e}")