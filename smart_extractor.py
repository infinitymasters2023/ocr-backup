import os
import json
import logging
import google.generativeai as genai
from dotenv import load_dotenv

# 1. Professional Logging Setup
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 2. API Key Secure Load
load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if not GEMINI_API_KEY:
    logger.error("GEMINI_API_KEY environment variable is missing. Please check your .env file.")
else:
    genai.configure(api_key=GEMINI_API_KEY)

def extract_any_invoice(file_path: str) -> dict:
    """
    Extracts structured JSON data from any invoice/receipt using Gemini 1.5 Pro.
    """
    uploaded_file = None
    try:
        # 3. Using the Heavy-Duty Pro Model
        model = genai.GenerativeModel('gemini-1.5-pro')
        
        # 4. Upload file to Google's servers for processing
        logger.info(f"Uploading file to Gemini AI for extraction: {file_path}")
        uploaded_file = genai.upload_file(path=file_path)
        
        # 5. Strict Prompt for 100% Accuracy
        prompt = """
        You are a highly precise data extraction AI. Extract the required details from this invoice/receipt.
        Map the data EXACTLY to the JSON structure provided below. 
        - If a value is missing or unreadable, return an empty string "".
        - Ensure total_amount, taxable_value are extracted as strings (e.g., "47500.00").
        - IRN must be a continuous 64-character string without spaces or hyphens.
        - Pay extreme attention to 15-digit IMEIs, alphanumeric Serial Numbers, and Bank Details.

        Required JSON Structure:
        {
            "seller_info": {"name": "", "gstin": "", "pan": ""},
            "buyer_info": {"name": "", "gstin": "", "email": ""},
            "invoice_details": {"invoice_number": "", "invoice_date": "", "irn": "", "ack_no": ""},
            "device_details": {"imei": "", "serial_no": "", "device_model": ""},
            "billing_details": {"hsn_code": "", "taxable_value": "", "total_amount": ""},
            "bank_details": {"bank_name": "", "account_no": "", "ifsc_code": ""}
        }
        """

        # 6. Force JSON output
        response = model.generate_content(
            [uploaded_file, prompt],
            generation_config={"response_mime_type": "application/json"}
        )

        logger.info("AI Extraction successful!")
        return json.loads(response.text)

    except Exception as e:
        logger.error(f"AI Extraction Error: {str(e)}")
        return {}
        
    finally:
        # 7. Cleanup: Always delete the file from Google's servers for security
        if uploaded_file:
            try:
                genai.delete_file(uploaded_file.name)
                logger.info("Temporary file deleted from Gemini servers.")
            except Exception as cleanup_error:
                logger.warning(f"Failed to delete file from Gemini: {cleanup_error}")