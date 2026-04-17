from app.paddle_ocr_engine import extract_text_paddle
from PIL import Image
import re


class PurchaseDeviceReader:

    def read(self, image_path):

        pil_img = Image.open(image_path)
        ocr_data = extract_text_paddle(pil_img)
        text = " ".join([x["text"] for x in ocr_data]).upper()
        text = self._normalize_text(text)

        return {
            # ── Core device identity ──────────────────────────────────────
            "brand":                self._get_brand(text),
            "model":                self._get_model(text),
            "marketing_name":       self._get_marketing_name(text),
            "generic_name":         self._get_generic_name(text),
            "color":                self._get_color(text),
            "memory":               self._get_memory(text),
            "ram":                  self._get_ram(text),
            "rom":                  self._get_rom(text),
            "made_in":              self._get_made_in(text),
            "country_of_origin":    self._get_country_of_origin(text),
            "designed_by":          self._get_designed_by(text),

            # ── Hardware specs ────────────────────────────────────────────
            "chipset":              self._get_chipset(text),
            "display":              self._get_display(text),
            "battery_capacity":     self._get_battery_capacity(text),
            "waterproof_rating":    self._get_waterproof(text),
            "screen_size":          self._get_screen_size(text),
            "phone_dimensions":     self._get_phone_dimensions(text),

            # ── Network bands ─────────────────────────────────────────────
            "network_gsm":          self._get_network_gsm(text),
            "network_wcdma":        self._get_network_wcdma(text),
            "network_lte_fdd":      self._get_network_lte_fdd(text),
            "network_lte_tdd":      self._get_network_lte_tdd(text),
            "network_5g_nr":        self._get_network_5g(text),

            # ── Identifiers ───────────────────────────────────────────────
            "imei1":                self._get_imei1(text),
            "imei2":                self._get_imei2(text),
            "imei":                 self._get_imei(text),
            "serial_number":        self._get_sn(text),
            "checker_code":         self._get_checker(text),
            "manufacture_date":     self._get_date(text),
            "manufacture_month_year": self._get_manufacture_month_year(text),
            "model_number":         self._get_model_number(text),

            # ── Manufacturer / Importer info ──────────────────────────────
            "manufacturer_name":    self._get_manufacturer_name(text),
            "manufacturer_address": self._get_manufacturer_address(text),
            "importer_name":        self._get_importer_name(text),
            "importer_address":     self._get_importer_address(text),
            "customer_care_phone":  self._get_customer_care_phone(text),
            "customer_care_email":  self._get_customer_care_email(text),
            "customer_care_website":self._get_customer_care_website(text),
            "mrp":                  self._get_mrp(text),
            "net_quantity":         self._get_net_quantity(text),
            "in_box_items":         self._get_in_box_items(text),

            # ── BIS / Regulatory ──────────────────────────────────────────
            "bis_r_number":         self._get_bis_r_number(text),
            "bis_website":          self._get_bis_website(text),
            "bis_standard":         self._get_bis_standard(text),
            "battery_epr_no":       self._get_battery_epr(text),
            "sale_countries":       self._get_sale_countries(text),

            # ── SAR values ────────────────────────────────────────────────
            "sar_head":             self._get_sar_head(text),
            "sar_body":             self._get_sar_body(text),
            "sar_limit":            self._get_sar_limit(text),
            "sar_distance_mm":      self._get_sar_distance(text),

            # ── Barcode / retail ──────────────────────────────────────────
            "ean_barcode":          self._get_ean(text),
            "price":                self._get_price(text),

            # ── Disclaimer / policies ─────────────────────────────────────
            "product_disclaimer":   self._get_disclaimer(text),
            "return_policy":        self._get_return_policy(text),
            "storage_disclaimer":   self._get_storage_disclaimer(text),
            "tamper_warning":       self._get_tamper_warning(text),

            # ── Raw OCR ───────────────────────────────────────────────────
            "raw_text":             text,
        }

    # =========================================================
    # SMART NORMALIZATION
    # =========================================================
    def _normalize_text(self, text):
        fixes = {
            # Brand typos
            "REALIME":               "REALME",
            "MOBIE":                 "MOBILE",
            "PIONE":                 "PHONE",
            # Color typos
            "COTOR":                 "COLOR",
            "C0L0R":                 "COLOR",
            "COLOU R":               "COLOUR",
            "JEWELRED":              "JEWEL RED",
            "FREESTY LE":            "FREESTYLE",
            "SAPPHIR E":             "SAPPHIRE",
            # Memory typos
            "6G8":                   "6GB",
            "8G8":                   "8GB",
            "128G8":                 "128GB",
            "256G8":                 "256GB",
            " G8":                   "GB",
            # IMEI OCR double-I prefix
            "IIMEI1":                "IMEI1",
            "IIMEI2":                "IMEI2",
            "IIMEI":                 "IMEI",
            # SAR unit typos
            "W/KQ":                  "W/KG",
            "W/K6":                  "W/KG",
            # EPR label normalization
            "EPR NO.":               "EPR NO",
            "EPR CERT. NO.":         "EPR NO",
            "EPR CERT NO.":          "EPR NO",
            "EPR CERT. NO":          "EPR NO",
            "EPR REGISTRATION NO.:": "EPR NO",
            "EPR REGISTRATION NO:":  "EPR NO",
            # Samsung memory pipe separator → slash
            "4GB/ ":                 "4GB/",
            "6GB/ ":                 "6GB/",
            "8GB/ ":                 "8GB/",
            "12GB/ ":                "12GB/",
            # Samsung OCR IMEI label quirks: IME11 / IME12
            "IME11:":                "IMEI1:",
            "IME12:":                "IMEI2:",
            "IME11 ":                "IMEI1 ",
            "IME12 ":                "IMEI2 ",
            # BIS
            "WWW BIS":               "WWW.BIS",
            # Month name OCR fixes
            "MARGH":   "MARCH",
            "MARC H":  "MARCH",
            "JANURY":  "JANUARY",
            "FEBUARY": "FEBRUARY",
            "AUGST":   "AUGUST",
            # Misc
            "|":                     "/",
            "1G  SAR":               "1G SAR",
        }
        for wrong, right in fixes.items():
            text = text.replace(wrong, right)
        return text

    # =========================================================
    # BRAND
    # =========================================================
    def _get_brand(self, text):
        brands = [
            "OPPO", "VIVO", "SAMSUNG", "XIAOMI",
            "REALME", "APPLE", "MOTOROLA", "NOKIA",
            "ONEPLUS", "POCO", "IQOO",
        ]
        for b in brands:
            if b in text:
                return b
        if "SM-" in text:
            return "SAMSUNG"
        return None

    # =========================================================
    # MODEL  (internal model code)
    # =========================================================
    def _get_model(self, text):
        # Realme  RMX####
        m = re.search(r"\b(RMX\d{4,5})\b", text)
        if m:
            return m.group(1)

        # OPPO  CPH####
        m = re.search(r"\b(CPH\d{4,5})\b", text)
        if m:
            return m.group(1)

        # Motorola  XT####
        m = re.search(r"\b(XT\d{4,5}-?\d?)\b", text)
        if m:
            return m.group(1)

        # Samsung  SM-…
        m = re.search(r"\b(SM-[A-Z0-9/]+)\b", text)
        if m:
            return m.group(1)

        # Vivo  V#### / Y#### / T####
        m = re.search(r"\b(V\d{4,5}|Y\d{3,4}|T\d{3,4})\b", text)
        if m:
            return m.group(1)

        # Generic MODEL: label — skip "NUMBER" (Realme OCR quirk)
        m = re.search(r"\bMODEL[:\s]+([A-Z0-9\-]{4,20})", text)
        if m and m.group(1).strip() != "NUMBER":
            return m.group(1).strip()

        return None

    # =========================================================
    # MARKETING NAME  (e.g. "realme 14T 5G")
    # =========================================================
    def _get_marketing_name(self, text):
        m = re.search(
            r"\b(REALME\s+\d+[A-Z0-9]?\s*(?:5G|4G|PRO|ULTRA)?|"
            r"VIVO\s+[VYT]\d+[A-Z0-9 ]*|"
            r"SAMSUNG\s+GALAXY\s+[A-Z0-9 ]+|"
            r"REDMI\s+[A-Z0-9 ]+|"
            r"POCO\s+[A-Z0-9 ]+|"
            r"ONEPLUS\s+\d+[A-Z0-9 ]*)\b",
            text
        )
        if m:
            name = m.group(1).strip()
            for stop in ["RAM", "ROM", "COLOR", "IMEI", "CHECKER", "DATE"]:
                idx = name.find(stop)
                if idx != -1:
                    name = name[:idx].strip()
            return name or None
        return None

    # =========================================================
    # COLOR
    # =========================================================
    # Known Samsung color names (no "COLOR:" label on box)
    SAMSUNG_COLORS = [
        "VIBING BLUE", "AWESOME BLACK", "AWESOME WHITE", "AWESOME VIOLET",
        "AWESOME GRAPHITE", "AWESOME BLUE", "AWESOME MINT", "AWESOME PEACH",
        "AWESOME SILVER", "AWESOME NAVY", "AWESOME LIME", "AWESOME RED",
        "LIGHT BLUE", "DARK RED", "LIGHT GREEN", "DARK BLUE",
        "ICY BLUE", "GOLD", "SILVER", "BLACK", "WHITE", "BLUE", "GREEN",
        "LAVENDER", "GRAPHITE", "PHANTOM BLACK", "PHANTOM WHITE",
        "CREAM", "BORA PURPLE", "LIME", "PINK", "ORANGE",
    ]

    def _get_color(self, text):
        # Standard labelled format: "COLOR: Lightning Purple"
        m = re.search(r"COLOU?R[:\s]*([A-Z][A-Z ]+)", text)
        if m:
            color = m.group(1).strip()
            for stop in ["IMEI", "RAM", "ROM", "MODEL", "SN", "IS",
                         "MADE", "HEAD", "BODY", "INDIA", "CHECKER", "DATE",
                         "AVAILABLE", "SAR", "EPR", "FOR", "THE",
                          "WWW", "R-", "BATTERY"]:
                if stop in color:
                    color = color.split(stop)[0].strip()
            return color or None

        # Samsung unlabelled color — scan for known color names
        for color in self.SAMSUNG_COLORS:
            if color in text:
                return color.title()

        return None

    # =========================================================
    # MEMORY
    # =========================================================
    def _get_memory(self, text):
        m = re.search(r"(\d+\s*GB\s*/\s*\d+\s*GB)", text)
        if m:
            return m.group(1).replace(" ", "")
        m = re.search(r"(\d+)\+(\d+)GB", text)
        if m:
            return f"{m.group(1)}GB/{m.group(2)}GB"
        ram = self._get_ram(text)
        rom = self._get_rom(text)
        if ram and rom:
            return f"{ram}/{rom}"
        return None

    def _get_ram(self, text):
        # Labelled: RAM: 8GB
        m = re.search(r"RAM[:\s]*(\d+\s*GB)", text)
        if m:
            return m.group(1).replace(" ", "")
        # Unlabelled pipe/slash: "4GB/128GB" or "4GB | 128GB" → first value is RAM
        m = re.search(r"\b(\d+GB)\s*/\s*\d+GB\b", text)
        if m:
            return m.group(1)
        return None

    def _get_rom(self, text):
        # Labelled: ROM: 128GB
        m = re.search(r"ROM[:\s]*(\d+\s*GB)", text)
        if m:
            return m.group(1).replace(" ", "")
        # Unlabelled pipe/slash: "4GB/128GB" → second value is ROM
        m = re.search(r"\b\d+GB\s*/\s*(\d+GB)\b", text)
        if m:
            return m.group(1)
        return None

    # =========================================================
    # HARDWARE SPECS
    # =========================================================
    def _get_chipset(self, text):
        m = re.search(
            r"(DIMENSITY\s+\d+[A-Z0-9 ]*(?:5G)?|"
            r"SNAPDRAGON\s+\d+[A-Z0-9 ]*|"
            r"HELIO\s+[A-Z0-9]+|"
            r"EXYNOS\s+\d+[A-Z0-9 ]*)",
            text
        )
        return m.group(1).strip() if m else None

    def _get_display(self, text):
        m = re.search(
            r"(\d+HZ\s+(?:AMOLED|LCD|OLED|IPS)[A-Z0-9 ]*(?:DISPLAY|SCREEN)?)",
            text
        )
        return m.group(1).strip() if m else None

    def _get_battery_capacity(self, text):
        m = re.search(r"(\d{3,5}\s*MAH)", text)
        return m.group(1).replace(" ", "") if m else None

    def _get_waterproof(self, text):
        m = re.search(r"\b(IP\d{2,3}[A-Z]?)\b", text)
        return m.group(1) if m else None

    # =========================================================
    # NETWORK BANDS
    # =========================================================
    def _get_network_gsm(self, text):
        m = re.search(r"GSM[:\s]*([\d/,MHZ\s]+)", text)
        return m.group(1).strip() if m else None

    def _get_network_wcdma(self, text):
        m = re.search(r"WCDMA[:\s]*BANDS?\s*([\d/,\s]+)", text)
        return m.group(1).strip() if m else None

    def _get_network_lte_fdd(self, text):
        m = re.search(r"LTE\s+FDD[:\s]*BANDS?\s*([\d/,B\s]+)", text)
        return m.group(1).strip() if m else None

    def _get_network_lte_tdd(self, text):
        m = re.search(r"LTE\s+TDD[:\s]*BANDS?\s*([\d/,\s]+)", text)
        return m.group(1).strip() if m else None

    def _get_network_5g(self, text):
        m = re.search(r"5G\s+NR[:\s]*(N[\d/,N\s]+)", text)
        if m:
            val = m.group(1).strip()
            for stop in ["MODEL", "IS ", "R-", "DESIGNED"]:
                idx = val.find(stop)
                if idx != -1:
                    val = val[:idx].strip()
            return val or None
        return None

    # =========================================================
    # IMEI
    # =========================================================
    def _get_imei1(self, text):
        m = re.search(r"IMEI\s*1[:\s]*(\d{15})", text)
        if m and self._valid_imei(m.group(1)):
            return m.group(1)
        all_imeis = self._get_imei(text)
        return all_imeis[0] if all_imeis else None

    def _get_imei2(self, text):
        m = re.search(r"IMEI\s*2[:\s]*(\d{15})", text)
        if m and self._valid_imei(m.group(1)):
            return m.group(1)
        all_imeis = self._get_imei(text)
        return all_imeis[1] if len(all_imeis) >= 2 else None

    def _get_imei(self, text):
        imeis = re.findall(r"\b(\d{15})\b", text)
        seen = []
        for i in imeis:
            if self._valid_imei(i) and i not in seen:
                seen.append(i)
        return seen

    # =========================================================
    # SERIAL NUMBER
    # =========================================================
    def _get_sn(self, text):
        m = re.search(r"S/?N[:\s\-]*([A-Z0-9]{8,25})", text)
        return m.group(1) if m else None

    # =========================================================
    # CHECKER CODE  (e.g. CGDP03D)
    # =========================================================
    def _get_checker(self, text):
        m = re.search(r"CHECKER[:\s]*([A-Z0-9]{5,12})", text)
        return m.group(1) if m else None

    # =========================================================
    # MANUFACTURE DATE  (e.g. 2025.05.22)
    # =========================================================
    def _get_date(self, text):
        m = re.search(r"DATE[:\s]*(\d{4}[.\-/]\d{2}[.\-/]\d{2})", text)
        return m.group(1) if m else None

    # =========================================================
    # MODEL NUMBER  (retail numeric code, e.g. 130010737392)
    # =========================================================
    def _get_model_number(self, text):
        m = re.search(r"MODEL\s+NUMBER[:\s]*(\d{8,15})", text)
        return m.group(1) if m else None

    # =========================================================
    # BIS / REGULATORY
    # =========================================================
    def _get_bis_r_number(self, text):
        m = re.search(r"\bR[-\s](\d{7,10})\b", text)
        return f"R-{m.group(1)}" if m else None

    def _get_bis_website(self, text):
        m = re.search(r"((?:WWW\.)?BIS\.GOV\.IN)", text)
        return m.group(1).lower() if m else None

    def _get_bis_standard(self, text):
        standards = re.findall(
            r"(IS\s+\d{4,5}\s*\([^)]+\)\s*(?:/\s*IEC\s+[\d\-]+)?)",
            text
        )
        return [s.strip() for s in standards] if standards else None

    def _get_battery_epr(self, text):
        m = re.search(r"EPR\s*(?:REGISTRATION\s*)?NO[.:\s]*([A-Z0-9]{10,25})", text)
        if m:
            return m.group(1)
        candidates = re.findall(r"\b(\d{16,20})\b", text)
        return candidates[0] if candidates else None

    def _get_made_in(self, text):
        m = re.search(r"MADE\s+IN\s+([A-Z]+)", text)
        return m.group(1).title() if m else None

    def _get_designed_by(self, text):
        m = re.search(r"DESIGNED\s+BY\s+([A-Z]+)", text)
        return m.group(1).title() if m else None

    def _get_sale_countries(self, text):
        m = re.search(
            r"(?:FOR\s+SALE\s+AND\s+USE\s+IN|SOLD\s+IN)\s+"
            r"((?:[A-Z]+(?:,\s*|\s+AND\s+))*[A-Z]+)\s+ONLY",
            text
        )
        if m:
            countries_str = m.group(1)
            countries = re.split(r",\s*|\s+AND\s+", countries_str)
            return [c.strip().title() for c in countries if c.strip()]
        return None

    # =========================================================
    # SAR VALUES  — handles BOTH label formats:
    #   Vivo style:   "HEAD: 0.895 W/KG (15MM DISTANCE)"
    #   Realme style: "SAR: 1.170W/KG(HEAD) 0.829W/KG(BODY)"
    # =========================================================
    def _get_sar_head(self, text):
        # Realme inline: 1.170W/KG(HEAD)
        m = re.search(r"(\d+\.?\d*)\s*W/KG\s*\(HEAD\)", text)
        if not m:
            # Vivo label: HEAD: 0.895 W/KG
            m = re.search(r"HEAD[:\s]+(\d+\.?\d*)\s*W/KG", text)
        return f"{m.group(1)} W/Kg" if m else None

    def _get_sar_body(self, text):
        # Realme inline: 0.829W/KG(BODY)
        m = re.search(r"(\d+\.?\d*)\s*W/KG\s*\(BODY(?:[- ]?WORN)?\)", text)
        if not m:
            m = re.search(r"BODY[- ]?WORN[:\s]+(\d+\.?\d*)\s*W/KG", text)
        if not m:
            m = re.search(r"BODY[:\s]+(\d+\.?\d*)\s*W/KG", text)
        return f"{m.group(1)} W/Kg" if m else None

    def _get_sar_limit(self, text):
        # Vivo/standard: "1g SAR limit: 1.6 W/KG"
        m = re.search(r"(?:1G\s*)?SAR\s*LIMIT[:\s]*(\d+\.?\d*)\s*W/KG", text)
        if m:
            return f"{m.group(1)} W/Kg"
        # Samsung: "SAR VALUE < 1.6 W/KG(1G)"
        m = re.search(r"SAR\s*VALUE\s*[<:]\s*(\d+\.?\d*)\s*W/KG", text)
        if m:
            return f"{m.group(1)} W/Kg"
        return None

    def _get_sar_distance(self, text):
        m = re.search(r"\((\d+)\s*MM\s*DISTANCE\)", text)
        return f"{m.group(1)} mm" if m else None

    # =========================================================
    # EAN BARCODE  — handles spaced groups:
    #   "6 941764 460713"  (2-group, Realme)
    #   "8 806097 202325"  (3-group, Samsung)
    # =========================================================
    def _get_ean(self, text):
        # Collapse ALL adjacent digit-space-digit sequences (3 passes for safety)
        condensed = text
        for _ in range(4):
            condensed = re.sub(r"(\d) (\d)", r"\1\2", condensed)
        candidates = re.findall(r"\b(\d{13})\b", condensed)
        for c in candidates:
            if not self._valid_imei(c):
                return c
        return None

    # =========================================================
    # PRICE
    # =========================================================
    def _get_price(self, text):
        m = re.search(r"(?:RS\.?|₹)\s?(\d{4,7})", text)
        return m.group(1) if m else None

    # =========================================================
    # PRODUCT DISCLAIMER
    # =========================================================
    def _get_disclaimer(self, text):
        # Vivo / Samsung style
        m = re.search(
            r"(PRODUCT\s+IMAGE\s+SHOWN\s+FOR\s+REPRESENTATIONAL\s+PURPOSE[^.]*\.?)",
            text
        )
        if m:
            return m.group(1).strip().title()
        # Realme style
        m = re.search(r"(ACTUAL\s+PRODUCT\s+MAY\s+VARY[^.]*\.?)", text)
        if m:
            return m.group(1).strip().title()
        return None

    # =========================================================
    # GENERIC NAME  (e.g. "Mobile Phone")
    # =========================================================
    def _get_generic_name(self, text):
        m = re.search(r"GENERIC\s+NAME[:\s]*([A-Z ]+)", text)
        if m:
            val = m.group(1).strip()
            for stop in ["SCREEN", "MODEL", "IMEI", "COLOR", "MONTH", "NET"]:
                if stop in val:
                    val = val.split(stop)[0].strip()
            return val.title() or None
        return None

    # =========================================================
    # COUNTRY OF ORIGIN
    # =========================================================
    def _get_country_of_origin(self, text):
        m = re.search(r"COUNTRY\s+OF\s+ORIGIN[:\s]*([A-Z]+)", text)
        return m.group(1).title() if m else None

    # =========================================================
    # SCREEN SIZE  (e.g. "6.78 inches")
    # =========================================================
    def _get_screen_size(self, text):
        m = re.search(r"SCREEN\s+(?:SIZE|DIMENSION)[:\s]*([\d.]+\s*(?:INCH(?:ES)?|CM|MM))", text)
        return m.group(1).strip() if m else None

    # =========================================================
    # PHONE DIMENSIONS  (e.g. "16.236cm x 7.595cm x 0.849cm")
    # =========================================================
    def _get_phone_dimensions(self, text):
        m = re.search(
            r"(?:PHONE\s+)?DIMENSIONS?[:\s]*([\d.]+\s*CM\s*[X×]\s*[\d.]+\s*CM\s*[X×]\s*[\d.]+\s*CM)",
            text
        )
        return m.group(1).strip() if m else None

    # =========================================================
    # MANUFACTURE MONTH/YEAR  (e.g. "March 2025")
    # =========================================================
    def _get_manufacture_month_year(self, text):
        months = (
            "JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|"
            "JULY|AUGUST|SEPTEMBER|OCTOBER|NOVEMBER|DECEMBER"
        )
        m = re.search(
            rf"(?:MONTH\s+AND\s+YEAR\s+OF\s+MAN(?:UFACTURING)?[:\s]*)?"
            rf"({months})\s+(\d{{4}})",
            text
        )
        if m:
            return f"{m.group(1).title()} {m.group(2)}"
        return None

    # =========================================================
    # MANUFACTURER NAME & ADDRESS
    # =========================================================
    def _get_manufacturer_name(self, text):
        m = re.search(r"(?:NAME\s+OF\s+(?:THE\s+)?MANUFACTURER|MANUFACTURED\s+BY)[:\s]*([A-Z ]+(?:LIMITED|LTD|PVT\.?\s*LTD\.?|LLC|INC)?)", text)
        if m:
            val = m.group(1).strip()
            for stop in ["ADDRESS", "PLOT", "PHONE", "TEL", "EMAIL", "CONTACT"]:
                if stop in val:
                    val = val.split(stop)[0].strip()
            return val.title() or None
        return None

    def _get_manufacturer_address(self, text):
        m = re.search(
            r"ADDRESS\s+OF\s+(?:THE\s+)?MANUFACTURER[:\s]*(.+?)(?=ADDRESS\s+OF\s+(?:THE\s+)?(?:IMPORTER|MARKETER)|CUSTOMER\s+CARE|TELEPHONE|EMAIL|$)",
            text, re.DOTALL
        )
        if m:
            addr = re.sub(r"\s+", " ", m.group(1)).strip()
            return addr[:300] or None
        return None

    # =========================================================
    # IMPORTER / MARKETER NAME & ADDRESS
    # =========================================================
    def _get_importer_name(self, text):
        m = re.search(
            r"(?:IMPORTER|MARKETER)[:\s]*([A-Z ]+(?:LIMITED|LTD|PVT\.?\s*LTD\.?|LLC|INC)?)",
            text
        )
        if m:
            val = m.group(1).strip()
            for stop in ["ADDRESS", "PLOT", "PHONE", "TEL", "EMAIL", "CONTACT", "FLOOR"]:
                if stop in val:
                    val = val.split(stop)[0].strip()
            return val.title() or None
        # Fallback: known importer patterns
        for brand, importer in {
            "VIVO":    "Vivo Mobile India Private Limited",
            "REALME":  "Madhav Tech Private Limited",
            "OPPO":    "Oppo Mobiles India Private Limited",
            "SAMSUNG": "Samsung India Electronics Private Limited",
        }.items():
            if brand in text:
                return importer
        return None

    def _get_importer_address(self, text):
        m = re.search(
            r"(?:MAXIMUM\s+RETAIL\s+PRICE|MRP|ADDRESS\s+OF\s+(?:IMPORTER|MARKETER))[:\s]*(.+?)(?=CUSTOMER\s+CARE|TELEPHONE|EMAIL|E-MAIL|COUNTRY\s+OF|$)",
            text, re.DOTALL
        )
        if m:
            addr = re.sub(r"\s+", " ", m.group(1)).strip()
            # strip out the price itself if MRP triggered the match
            addr = re.sub(r"^(?:RS\.?|₹)?\s*\d[\d,]*\s*/?\-?\s*", "", addr).strip()
            return addr[:300] or None
        return None

    # =========================================================
    # CUSTOMER CARE CONTACT DETAILS
    # =========================================================
    def _get_customer_care_phone(self, text):
        """All toll-free / customer care numbers."""
        numbers = re.findall(r"\b((?:1800|0800)[-\s]?\d{3}[-\s]?\d{4})\b", text)
        return numbers if numbers else None

    def _get_customer_care_email(self, text):
        m = re.search(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", text)
        return m.group(0).lower() if m else None

    def _get_customer_care_website(self, text):
        # Exclude bis.gov.in (already captured separately)
        m = re.search(r"(?:WEBSITE|WWW)[:\s]*((?:WWW\.)?(?!BIS)[A-Z0-9.\-]+\.[A-Z]{2,})", text)
        return m.group(1).lower() if m else None

    # =========================================================
    # MRP  (Maximum Retail Price — printed on Indian boxes)
    # =========================================================
    def _get_mrp(self, text):
        m = re.search(
            r"(?:MAXIMUM\s+RETAIL\s+PRICE|MRP)[:\s]*(?:RS\.?|₹)?\s*([\d,]+(?:\.\d{1,2})?)\s*(?:/-)?",
            text
        )
        return m.group(1).replace(",", "") if m else None

    # =========================================================
    # NET QUANTITY
    # =========================================================
    def _get_net_quantity(self, text):
        m = re.search(r"NET\s+QUANTITY[:\s]*(\d+\s*N(?:\s+\w+)?)", text)
        return m.group(1).strip() if m else None

    # =========================================================
    # IN-BOX ITEMS  (everything listed after "Net Quantity:")
    # =========================================================
    def _get_in_box_items(self, text):
        """
        Parses list like:
        '1 N Phone, 1 N Ejector tool, 1 N Charger, 1 N USB cable,
         1 N Quick start guide, 1 N Warranty card'
        """
        m = re.search(
            r"(?:NET\s+QUANTITY|IN\s+THE\s+BOX|WHAT'?S?\s+IN\s+(?:THE\s+)?BOX)[:\s]*(.+?)(?=MONTH|GENERIC|ADDRESS|MANUFACTURED|WARRANTY\s+CARD\s+[A-Z]|$)",
            text, re.DOTALL
        )
        if m:
            raw = re.sub(r"\s+", " ", m.group(1)).strip()
            # split on comma or semicolon
            items = [i.strip() for i in re.split(r"[,;]", raw) if i.strip()]
            return items if items else None
        return None

    # =========================================================
    # TAMPER WARNING  (seal sticker text)
    # =========================================================
    def _get_tamper_warning(self, text):
        m = re.search(
            r"((?:IF\s+SEAL\s+IS|DO\s+NOT\s+ACCEPT)[^.]*(?:TAMPERED|BROKEN|DAMAGED)[^.]*\.?)",
            text
        )
        return m.group(1).strip().capitalize() if m else None

    # =========================================================
    # RETURN POLICY  (Samsung style)
    # =========================================================
    def _get_return_policy(self, text):
        """e.g. Return allowed within 14 days of purchase, only in case of product failure."""
        m = re.search(
            r"(RETURN\s+ALLOWED[^.]*\.?(?:\s*T&C\s+APPLY)?)",
            text
        )
        return m.group(1).strip().capitalize() if m else None

    # =========================================================
    # STORAGE DISCLAIMER
    # =========================================================
    def _get_storage_disclaimer(self, text):
        """Available storage capacity is subject to preloaded software."""
        m = re.search(
            r"(AVAILABLE\s+STORAGE\s+CAPACITY[^.]*\.)",
            text
        )
        return m.group(1).strip().capitalize() if m else None

    # =========================================================
    # Luhn IMEI validation
    # =========================================================
    def _valid_imei(self, value):
        if len(value) != 15 or not value.isdigit():
            return False
        digits = [int(d) for d in value]
        checksum = 0
        for i in range(14):
            d = digits[i]
            if i % 2 == 1:
                d *= 2
                if d > 9:
                    d -= 9
            checksum += d
        return (10 - checksum % 10) % 10 == digits[-1]
