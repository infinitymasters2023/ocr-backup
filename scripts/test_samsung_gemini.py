import os
import json
import sys
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate

def test_extraction(image_path, api_key=None):
    if api_key:
        os.environ["GEMINI_API_KEY"] = api_key
        print(f"\n--- Testing WITH Gemini AI Fallback (Key: {api_key[:4]}...) ---")
    else:
        if "GEMINI_API_KEY" in os.environ: del os.environ["GEMINI_API_KEY"]
        print("\n--- Testing WITHOUT AI (Regex/Template Only) ---")
    
    try:
        result = parse_samsung_repair_estimate(image_path)
        print(json.dumps(result, indent=2))
        return result
    except Exception as e:
        print(f"Error during extraction: {e}")
        return None

if __name__ == "__main__":
    # Path to one of the provided images
    # media__1775285450692.jpg is the "Mobile Planet" sideways one
    test_img = r"C:/Users/techm/.gemini/antigravity/brain/efee0b52-0b0e-4627-8ab5-485012850a59/media__1775285450692.jpg"
    
    # 1. Test standard (Regex only)
    test_extraction(test_img)
    
    # 2. To test with AI, run:
    # python scripts/test_samsung_gemini.py YOUR_API_KEY
    if len(sys.argv) > 1:
        test_extraction(test_img, sys.argv[1])
    else:
        print("\n[TIP] To test Gemini AI, run: python scripts/test_samsung_gemini.py <YOUR_GEMINI_API_KEY>")
