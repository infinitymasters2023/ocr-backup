import google.generativeai as genai

# APNI ASLI KEY YAHAN DALO (Testing ke liye)
api_key = "AIzaSyBDJVg8RJWl2wBx9qmRTdycJRS2uhzmZ2Y" 

print("--- Testing Start ---")
try:
    genai.configure(api_key=api_key)
    print("Checking models...")
    for m in genai.list_models():
        print(f"Model Mila: {m.name}")
    print("--- Testing Complete ---")
except Exception as e:
    print(f"ERROR: {e}")