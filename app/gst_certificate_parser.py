import re


def _clean(v: str) -> str:
    if not v:
        return ""
    return re.sub(r"\s+", " ", str(v)).strip(" :\t\r\n")


def _extract_first(patterns: list[str], text: str, flags=re.I | re.S) -> str:
    for p in patterns:
        m = re.search(p, text, flags)
        if m:
            return _clean(m.group(1))
    return ""


def _none_if_empty(v: str):
    return None if not v else v


def _sanitize_officer_value(v: str) -> str:
    """
    When OCR misses values, sometimes we capture the next table labels
    (e.g., Name -> Designation). Treat those as missing.
    """
    if not v:
        return ""

    u = re.sub(r"\s+", " ", str(v)).strip().upper()
    # Handle cases where OCR/JSON contains literal escape sequences like "\\n".
    u = u.replace("\\N", " ")
    u = u.replace("\\n", " ")
    u = u.replace("\\r", " ")
    u = u.replace("\\t", " ")

    invalid_exact = {
        "NAME",
        "DESIGNATION",
        "JURISDICTIONAL OFFICE",
        "SIGNATURE",
    }
    if u in invalid_exact:
        return ""

    if re.match(r"^\s*\d+\.\s*DATE\s+OF\s+ISSUE", u):
        return ""
    # Sometimes OCR captures only the table row index like "9.".
    if re.match(r"^\s*\d+\.\s*$", u) or re.match(r"^\s*\d+\.\s*", u):
        return ""
    if "DATE OF ISSUE OF CERTIFICATE" in u:
        return ""

    return _clean(v)


def parse_gst_certificate(ocr_lines) -> dict:
    lines = []
    for item in (ocr_lines or []):
        if isinstance(item, dict):
            t = str(item.get("text", "")).strip()
        else:
            t = str(item).strip()
        if t:
            lines.append(t)

    raw_text = "\n".join(lines)
    text = raw_text

    registration_number = _extract_first(
        [
            r"Registration\s*Number\s*[:\-]\s*([A-Z0-9]+)",
            r"Registration\s*Number\s*([A-Z0-9]+)",
        ],
        text,
    )

    legal_name = _extract_first(
        [
            r"(?:\b1\.?\s*)?Legal\s*Name\s*[:\-]?\s*([^\n]+)",
            r"Legal\s*Name\s*\n([^\n]+)",
        ],
        text,
    )

    trade_name = _extract_first(
        [
            r"(?:\b2\.?\s*)?Trade\s*Name(?:,\s*if\s*any)?\s*[:\-]?\s*([^\n]+)",
            r"Trade\s*Name(?:,\s*if\s*any)?\s*\n([^\n]+)",
        ],
        text,
    )

    constitution_of_business = _extract_first(
        [
            r"Constitution\s*of\s*Business\s*[:\-]?\s*([^\n]+)",
        ],
        text,
    )

    address_of_principal_place = _extract_first(
        [
            # Common OCR shapes: "4. Address ... 5. Date of Liability ..."
            r"(?:4\.\s*)?Address\s*of\s*Principal\s*Place\s*of\s*Business\s*[:\-]?\s*(.+?)\s*(?:\n\s*Date\s*of\s*Liability|\n\s*5\.\s*Date\s*of\s*Liability|Date\s*of\s*Liability)",
            r"Address\s*of\s*Principal\s*Place\s*of\s*Business\s*[:\-]?\s*(.+?)\s*(?:\n\s*Date\s*of\s*Liability|Date\s*of\s*Liability)",
            # OCR sometimes breaks label: "Address of Principal Place of" then address value,
            # with "Business" appearing only as part of the address.
            r"(?:4\.\s*)?Address\s*of\s*Principal\s*Place\s*of\s*[:\-]?\s*(.+?)\s*(?:\n\s*Date\s*of\s*Liability|\n\s*5\.\s*Date\s*of\s*Liability|Date\s*of\s*Liability)",
            r"Address\s*of\s*Principal\s*Place\s*of\s*[:\-]?\s*(.+?)\s*(?:\n\s*Date\s*of\s*Liability|Date\s*of\s*Liability)",
            r"Address\s*of\s*Principal\s*Place\s*of\s*Business\s*[:\-]?\s*([^\n]+)",
        ],
        text,
    )
    # Trim trailing table row markers (OCR boundary artifacts).
    if address_of_principal_place:
        address_of_principal_place = address_of_principal_place.replace("\\n", " ").replace("\\r", " ").strip()
        address_of_principal_place = re.sub(
            r"\s*(?:\n\s*)?\d+\.\s*$",
            "",
            address_of_principal_place,
        ).strip()

    date_of_liability = _extract_first(
        [
            # OCR may prepend stray letters like "s01/07/2017"
            r"Date\s*of\s*Liability\s*[:\-]?\s*[A-Z]*\s*([0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4})",
            r"(?:\b6\.\s*)?Date\s*of\s*Liability\s*[A-Z]*\s*([0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4})",
        ],
        text,
    )

    # Period of validity is often split across lines; extract in one shot if possible.
    period_of_validity = ""
    m_period = re.search(
        r"Period\s*of\s*Validity[\s\S]{0,80}?From\s*([0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4})\s*To\s*([^\n]+)",
        text,
        flags=re.I,
    )
    if m_period:
        period_of_validity = _clean(f"From {m_period.group(1)} To {m_period.group(2)}")

    # Fallback to split parsing.
    if not period_of_validity:
        validity_from = _extract_first([r"From\s*([0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4})"], text)
        validity_to = _extract_first([r"To\s*([A-Za-z0-9/\-]+)"], text)
        if validity_from or validity_to:
            period_of_validity = _clean(f"From {validity_from} To {validity_to}".strip())
        else:
            period_of_validity = _extract_first(
                [r"Date\s*of\s*Validity\s*[:\-]?\s*([^\n]+)"],
                text,
            )

    type_of_registration = _extract_first(
        [
            # OCR variants: "Type of oRegistration", missing colon, broken spacing
            r"Type\s*of\s*[A-Z]*\s*Registration\s*[:\-]?\s*([^\n]+)",
            r"Type\s*of\s*[A-Z]*\s*Registration\s*[:\-]?\s*\n\s*([^\n]+)",
            r"(?:\b8\.\s*)?Type\s*of\s*[A-Z]*\s*Registration\s*[:\-]?\s*([^\n]+)",
        ],
        text,
    )

    particulars_of_approving_authority = _extract_first(
        [
            # OCR variants: missing "Authority" word, line breaks after "Approving"
            r"Particulars\s*of\s*Approving\s*Authority\s*[:\-]?\s*([^\n]+)",
            r"Particulars\s*of\s*Approving\s*Authority\s*[:\-]?\s*\n\s*([^\n]+)",
            r"Particulars\s*of\s*Approving\s*[:\-]?\s*([^\n]+)",
            r"(?:\b9\.\s*)?Particulars\s*of\s*Approving\s*[:\-]?\s*([^\n]+)",
        ],
        text,
    )

    # Post-clean: fix common OCR spillover / truncation
    if type_of_registration:
        # Often captured as just "Regular" or "Regular o"; trim trailing single letters.
        type_of_registration = re.sub(r"\s+[A-Z]$", "", type_of_registration.strip(), flags=re.I)

    # Officer fields live in the "Particulars of Approving Authority" table block.
    # Restrict parsing to this block to avoid leaking values from Annexure B
    # ("Details of Proprietor" -> Designation/Status).
    approving_block = ""
    m_block = re.search(
        r"Particulars\s*of\s*Approving\s*Authority[\s\S]{0,1200}?(?:(?:\n|\r|\f|\v)*)?(Date\s*of\s*issue\s*of\s*Certificate|9\.\s*Date\s*of\s*issue\s*of\s*Certificate)",
        text,
        flags=re.I,
    )
    if m_block:
        approving_block = m_block.group(0)
        # Drop anything after the date-of-issue marker.
        approving_block = re.split(
            r"(?i)Date\s*of\s*issue\s*of\s*Certificate",
            approving_block,
            maxsplit=1,
        )[0]
    else:
        # Fallback: take window around signature.
        sig_idx = text.upper().find("SIGNATURE")
        if sig_idx != -1:
            approving_block = text[sig_idx:sig_idx + 800]

    officer_name = _extract_first(
        [
            r"\bName\s*[:\-]?\s*(?!(?:Designation|Jurisdictional\s*Office)\b)([^\n]+)",
        ],
        approving_block,
    )

    designation = _extract_first(
        [
            r"\bDesignation\s*[:\-]?\s*(?!(?:Jurisdictional\s*Office|Date\s*of\s*issue)\b)([^\n]+)",
        ],
        approving_block,
    )

    jurisdictional_office = _extract_first(
        [
            r"Jurisdictional\s*Office\s*[:\-]?\s*(?!(?:\d+\.\s*Date\s*of\s*issue)\b)([^\n]+)",
            r"Jurisdictional\s*Office\s*[:\-]?\s*([^\n]+)",
        ],
        approving_block,
    )
    date_of_issue = _extract_first(
        [r"Date\s*of\s*issue\s*of\s*Certificate\s*[:\-]?\s*([0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4})"],
        text,
    )

    gstin = _extract_first(
        [
            r"\bGSTIN\s*[:\-]?\s*([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]{3})",
            r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]{3})\b",
        ],
        text,
    )

    total_additional_places = _extract_first(
        [
            r"Total\s*Number\s*of\s*Additional\s*Places\s*of\s*Business\s*\(s\)\s*in\s*the\s*State\s*[:\-]?\s*([0-9]+)",
            r"Total\s*Number\s*of\s*Additional\s*Places\s*of\s*Business\s*in\s*the\s*State\s*[:\-]?\s*([0-9]+)",
            r"Total\s*Number\s*of\s*Additional\s*Places\s*of\s*Business(?:\(s\))?\s*in\s*the\s*State\s*([0-9]+)",
        ],
        text,
    )

    designation_status = _extract_first(
        [
            r"Designation\s*/\s*Status\s*[:\-]?\s*([^\n]+)",
            r"Designation\s*Status\s*[:\-]?\s*([^\n]+)",
        ],
        text,
    )

    resident_of_state = _extract_first(
        [
            r"Resident\s*of\s*State\s*[:\-]?\s*([^\n]+)",
        ],
        text,
    )

    officer_name = _sanitize_officer_value(officer_name)
    designation = _sanitize_officer_value(designation)
    jurisdictional_office = _sanitize_officer_value(jurisdictional_office)

    return {
        "registration number": _none_if_empty(registration_number),
        "legal name": _none_if_empty(legal_name),
        "trade name": _none_if_empty(trade_name),
        "Constitution of Business": _none_if_empty(constitution_of_business),
        "Address of Principal Place of Business": _none_if_empty(address_of_principal_place),
        "Date of Liability": _none_if_empty(date_of_liability),
        "Date of Validity /  Period of Validity": _none_if_empty(period_of_validity),
        "Type of Registration": _none_if_empty(type_of_registration),
        "Particulars of Approving Authority": _none_if_empty(particulars_of_approving_authority),
        "Name": _none_if_empty(officer_name),
        "Designation": _none_if_empty(designation),
        "Jurisdictional Office": _none_if_empty(jurisdictional_office),
        "Date of issue of Certificate": _none_if_empty(date_of_issue),
        "GSTIN": _none_if_empty(gstin),
        "Total Number of Additional Places of Business(s) in the State": _none_if_empty(total_additional_places),
        "Designation/Status": _none_if_empty(designation_status),
        "Resident of State": _none_if_empty(resident_of_state),
        "raw text": raw_text,
    }
