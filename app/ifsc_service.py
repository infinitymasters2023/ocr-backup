import requests

RAZORPAY_IFSC_URL = "https://ifsc.razorpay.com/"

def get_ifsc_details(ifsc: str):
    """
    Fetch bank details from Razorpay IFSC API
    """
    try:
        url = f"{RAZORPAY_IFSC_URL}{ifsc}"

        response = requests.get(url, timeout=5)

        if response.status_code != 200:
            return None

        data = response.json()

        return {
            "bank": data.get("BANK"),
            "branch": data.get("BRANCH"),
            "address": data.get("ADDRESS"),
            "city": data.get("CITY"),
            "state": data.get("STATE"),
            "micr": data.get("MICR")
        }

    except Exception as e:
        print("IFSC API error:", e)
        return None