import re
from typing import Any, Optional, Dict, List
import difflib

class SmartExtractor:
    """
    Centralized utility for cleaning OCR "garbage" and mapping it to designated fields.
    Focuses on fuzzy label matching, decimal healing, and mathematical validation.
    """

    # Common OCR Typos for Labels
    LABEL_ALIASES = {
        "job_no": ["job no", "job no:", "job na", "j0b no", "job no|"],
        "serial_no": ["serial no", "serial na", "serial", "seridl no", "seridl na", "serial na:", "seral no"],
        "model_no": ["model no", "model na", "model na.", "modet no", "model no."],
        "ccd_id": ["ccd id", "ccid", "ccow", "ccow:", "ccd:id"],
        "customer_name": ["customer name", "cust name", "customer", "customer name:"],
        "place_of_supply": ["place of supply", "place of supply:", "place os supply"],
        "cgst": ["cgst", "cast", "c.gst", "cgst%"],
        "sgst": ["sgst", "scst", "scsT", "sastt", "sastT", "s.gst", "sgst%"],
        "igst": ["igst", "i.gst", "igst%"],
        "utgst": ["utgst", "u.tgst", "utgst%"],
        "mobile": ["mobile", "mobde", "mob", "mobile:", "mobde:"],
        "phone": ["phone", "phone numbers", "off:", "off", "phone numbers:"],
        "admin": ["admin", "adin", "adm"],
        "verified": ["verified", "venked", "verified by"],
        "sc_name": ["sc name", "sc name.", "sc name:", "sc name ."],
    }

    @staticmethod
    def fuzzy_find_label(lines: List[str], target_key: str, threshold: float = 0.7) -> Optional[int]:
        """Find the index of a line that most closely matches a label alias."""
        aliases = SmartExtractor.LABEL_ALIASES.get(target_key, [target_key])
        
        for i, line in enumerate(lines):
            line_clean = line.lower().strip()
            for alias in aliases:
                # Check for direct inclusion or high similarity
                if alias in line_clean:
                    return i
                
                # Levenshtein fallback for short strings
                ratio = difflib.SequenceMatcher(None, alias, line_clean).ratio()
                if ratio > threshold:
                    return i
        return None

    @staticmethod
    def solve_decimal(text: str) -> float:
        """
        Heuristic to fix cases where OCR uses a space instead of a decimal point.
        Example: "2514 69" -> 2514.69
        """
        if not text:
            return 0.0
        
        clean = re.sub(r"[^0-9\s.]", "", text).strip()
        
        # Match pattern: "Digits [space] 2-digits" at the end (e.g., 2514 69)
        space_decimal = re.search(r"(\d+)\s+(\d{2})$", clean)
        if space_decimal:
            clean = f"{space_decimal.group(1)}.{space_decimal.group(2)}"
        
        # Heuristic: If it's a long number ending in 0 and looks like an estimate value (e.g. 344840)
        # Sony estimates often look like this when decimal is missed.
        if "." not in clean and len(clean) >= 5 and clean.endswith("0"):
             clean = clean[:-1] + "." + clean[-1:]

        # Heuristic: Multi-segment zeros (e.g. "000 00" -> "0.0")
        if re.match(r"^0+\s+0+$", clean.strip()):
            return 0.0

        # Standard cleaning
        clean = clean.replace(" ", "")
        try:
            return float(clean)
        except ValueError:
            return 0.0

    @staticmethod
    def clean_text(text: str, remove_junk: bool = True) -> str:
        """Remove common OCR garbage characters."""
        if not text:
            return ""
        
        # Remove Stray symbols often found at line starts/ends
        text = re.sub(r"^[‘'\"|:;,.<>{}]+", "", text)
        text = re.sub(r"[‘'\"|:;,.<>{}]+$", "", text)
        
        if remove_junk:
            # Common garbage artifacts
            text = text.replace("‘", "").replace("’", "").replace("“", "").replace("”", "")
        
        return text.strip()

    @staticmethod
    def normalize_state(raw_state: str) -> str:
        """Map garbled state names to standard ones."""
        raw_up = raw_state.upper()
        if "TAMA" in raw_up or "TAMI" in raw_up:
            return "Tamil Nadu"
        if "KARNA" in raw_up:
            return "Karnataka"
        if "MAHA" in raw_up:
            return "Maharashtra"
        if "DELHI" in raw_up:
            return "Delhi"
        return raw_state.strip()

    @staticmethod
    def validate_gstin(gstin: str) -> bool:
        """Basic format validation for GSTIN."""
        if not gstin or len(gstin) != 15:
            return False
        return bool(re.match(r"\d{2}[A-Z]{5}\d{4}[A-Z]{1}[A-Z\d]{1}[Z]{1}[A-Z\d]{1}", gstin))

    @staticmethod
    def audit_math(parts: List[Dict], fees: Dict, total: float) -> List[str]:
        """Perform mathematical checks and return warnings."""
        warnings = []
        
        # Check line items
        for i, item in enumerate(parts):
            qty = item.get("qty", 1)
            up = item.get("unit_price", 0.0)
            amt = item.get("amount", 0.0)
            if abs((qty * up) - amt) > 1.0:
                warnings.append(f"Line {i+1}: Qty ({qty}) * UnitPrice ({up}) != Amount ({amt})")
        
        # Check total (Summary)
        # Note: This is an example, real logic would sum all parts + fees + taxes
        return warnings

    @staticmethod
    def get_designated_fields(data: Dict[str, Any]) -> Dict[str, Any]:
        """Standardize the output into a 'Designated Fields' schema."""
        # Deep get for common nested patterns
        job_info = data.get("job_info", {})
        product = data.get("product", {})
        device = data.get("device", {})
        customer = data.get("customer", {})
        service_center = data.get("service_centre", data.get("service_center", {}))

        return {
            "job_number": job_info.get("job_no", data.get("job_no", "N/A")),
            "serial_number": product.get("serial_no", device.get("serial_number", "N/A")),
            "model_number": product.get("model_no", device.get("model_number", "N/A")),
            "customer_name": customer.get("name", "N/A"),
            "date": job_info.get("job_date", data.get("date", "N/A")),
            "service_center": service_center.get("name", "N/A"),
            "grand_total": data.get("estimate_value", 0.0)
        }

    @staticmethod
    def sanitize_table_text(text: str) -> str:
        """
        Sanitize raw OCR text specifically for table regex matching.
        Fixes broken decimals like '000 00' -> '0.00' and '9 00%' -> '9.00%'.
        """
        # Fix 'digits [space] 00' at the end of a value string
        # e.g. "27723 000 00 27723" -> "27723 0.00 27723" ? No, that's complex.
        # Let's target the exact pattern observed: zeroes separated by space
        text = re.sub(r"\b0{2,}\s+00\b", "0.00", text)
        
        # Fix 'digits [space] 00%' -> '.00%'
        text = re.sub(r"(\d+)\s+(00(?=%| |\b))", r"\1.\2", text)
        
        # Collapse multiple spaces between digits if they look like hidden decimals
        # But only if they are not HSN/Qty boundaries. 
        # For Sony, prices/amounts are usually large, Qty is small.
        
        return text
