import os
import json
import time
import logging
import requests
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

# Ordered by preference: fastest/cheapest free-tier models first
_MODEL_CHAIN = [
    "gemini-2.0-flash-lite",
    "gemini-2.0-flash",
    "gemini-1.5-flash",
    "gemini-1.5-flash-8b",
    "gemini-1.5-flash-latest",
]

_SYSTEM_INSTRUCTION = """You are an Expert Samsung Repair Invoice Analyst.

Your MISSION is to extract EVERY possible field from messy OCR text with maximum precision.

SAMSUNG-SPECIFIC KNOWLEDGE:
- Part Codes: Alpha-numeric codes starting with 'GH' (e.g. GH97-25914A), 'BN', or 'AD' followed by digits and a dash.
- Device Models: Always start with 'SM-' (e.g. SM-G998B, SM-A525F, SM-E1766L).
- IMEI: Exactly 15 digits, usually starts with 35 or 86.
- Serial Number: Usually 11 characters starting with 'R' (e.g. R58N30ABCDE).
- GSTIN: 15-character alphanumeric (e.g. 29ABCDE1234F1Z5).
- Phone Numbers (India): 10 digits starting with 6, 7, 8, or 9.

OCR NOISE HANDLING:
- OCR text is messy. Ignore stray characters like |, _, ..., /, \\, and random symbols.
- Lines may be out of order or fragmented. Reconstruct logically.
- If a field appears partially corrupted, use your best judgement to recover the correct value.
- Dates may appear as DD.MM.YYYY, DD/MM/YYYY, or DD-MM-YYYY.

EXTRACTION RULES:
1. Extract ALL fields. Never leave a field null if ANY evidence exists in the text.
2. For 'items': Find every repair part/component. Each item needs part_code, description, quantity, and total_amount.
3. For 'totals': grand_total should be the final payable amount. Cross-verify with sum of items if possible.
4. For 'customer': Look for patterns like "Customer Name", "To,", "Buyer", "Mr/Ms" followed by a name.
5. For 'service_center': Look for the shop/center name at the top of the document, along with its phone, address, and GSTIN.
6. For 'template_suggestion': Generate Python-compatible regex patterns and unique keywords that could identify this specific shop format in the future.

RETURN ONLY VALID JSON. No markdown, no explanation, no code fences."""

_JSON_SCHEMA = """{
    "document_info": { "bill_no": null, "date": null, "job_no": null, "complaint_no": null },
    "service_center": { "name": null, "phone": null, "gstin": null, "address": null },
    "customer": { "name": null, "phone": null, "address": null },
    "device": { "model_number": null, "serial_number": null, "imei": null },
    "items": [
        { "part_code": null, "description": null, "quantity": 1, "total_amount": 0.0 }
    ],
    "totals": { "parts_total": null, "labour_charges": null, "grand_total": null },
    "template_suggestion": {
        "id": "SHOP_NAME_UPPERCASE",
        "keywords": ["unique_keyword_1", "unique_keyword_2"],
        "service_center_name": "Shop Name",
        "customer_name_regex": "regex_pattern",
        "grand_total_regex": "regex_pattern"
    }
}"""


def extract_samsung_data_with_ai(text: str) -> Optional[Dict[str, Any]]:
    """
    Uses Google Gemini REST API to extract structured data from raw OCR text.
    Tries multiple models in sequence. Returns parsed JSON or None.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        logger.warning("GEMINI_API_KEY not found. Skipping AI fallback.")
        return None

    prompt = f"""{_SYSTEM_INSTRUCTION}

RAW OCR TEXT:
---
{text}
---

Extract all data and RETURN ONLY JSON matching this schema:
{_JSON_SCHEMA}"""

    headers = {'Content-Type': 'application/json'}
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "response_mime_type": "application/json",
            "temperature": 0.1
        }
    }

    for model in _MODEL_CHAIN:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        try:
            logger.info(f"Trying Gemini model: {model}")
            response = requests.post(url, headers=headers, json=payload, timeout=30)

            if response.status_code == 200:
                data = response.json()
                # Safety: check candidates exist and are not blocked
                candidates = data.get("candidates", [])
                if not candidates:
                    logger.warning(f"Model {model} returned empty candidates.")
                    continue

                # Check for blocked content
                finish_reason = candidates[0].get("finishReason", "")
                if finish_reason == "SAFETY":
                    logger.warning(f"Model {model} blocked by safety filters.")
                    continue

                parts = candidates[0].get("content", {}).get("parts", [])
                if not parts:
                    logger.warning(f"Model {model} returned empty parts.")
                    continue

                raw_json = parts[0].get("text", "").strip()
                if not raw_json:
                    continue

                # Clean potential markdown fences from response
                if raw_json.startswith("```"):
                    raw_json = raw_json.split("\n", 1)[-1]
                if raw_json.endswith("```"):
                    raw_json = raw_json.rsplit("```", 1)[0]
                raw_json = raw_json.strip()

                parsed = json.loads(raw_json)
                logger.info(f"Gemini extraction successful via {model}")
                return parsed

            elif response.status_code == 429:
                # Quota exhausted for this model, try the next one
                logger.warning(f"Model {model}: Quota exhausted (429). Trying next model...")
                continue

            elif response.status_code == 404:
                # Model not found, try the next one
                logger.warning(f"Model {model}: Not found (404). Trying next model...")
                continue

            else:
                logger.error(f"Model {model}: Unexpected error {response.status_code}")
                continue

        except json.JSONDecodeError as e:
            logger.error(f"Model {model}: JSON parsing failed: {e}")
            continue
        except requests.exceptions.Timeout:
            logger.error(f"Model {model}: Request timed out.")
            continue
        except Exception as e:
            logger.error(f"Model {model}: Unexpected error: {e}")
            continue

    logger.error("All Gemini models exhausted. AI fallback failed.")
    return None
