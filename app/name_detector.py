import re
import spacy
import stanza

# Load models once
nlp_spacy = spacy.load("en_core_web_sm")

stanza.download("en")
nlp_stanza = stanza.Pipeline("en")


# ----------------------------
# Regex Detection (Improved)
# ----------------------------
def detect_name_regex(lines):

    skip_words = {
        "BANK","VALID","MONTHS","ONLY","IFSC","BRANCH",
        "RTGS","NEFT","PAY","BEARER","RUPEES","ACCOUNT",
        "CURRENT","SAVINGS","DATE","AC","NO","PLEASE",
        "SIGN","ABOVE","ORDER","BUSINESS","BANKING"
    }

    candidates = []

    # scan from bottom → top (cheque names usually bottom)
    for line in reversed(lines):

        line = line.strip()

        if len(line) < 6:
            continue

        if not line.isupper():
            continue

        if re.search(r"\d", line):
            continue

        words = line.split()

        if len(words) < 2 or len(words) > 5:
            continue

        if any(w in skip_words for w in words):
            continue

        candidates.append(line)

    if candidates:
        # prefer longest name
        candidates.sort(key=lambda x: len(x.split()), reverse=True)
        return candidates[0].title()

    return None


# ----------------------------
# spaCy Detection
# ----------------------------
def detect_name_spacy(lines):

    text = " ".join(lines)

    doc = nlp_spacy(text)

    for ent in doc.ents:
        if ent.label_ == "PERSON":
            return ent.text

    return None


# ----------------------------
# Stanza Detection
# ----------------------------
def detect_name_stanza(lines):

    text = " ".join(lines)

    doc = nlp_stanza(text)

    for ent in doc.ents:
        if ent.type == "PERSON":
            return ent.text

    return None


# ----------------------------
# Main Detection Pipeline
# ----------------------------
def detect_account_holder_name(lines):

    # 1️⃣ Regex (fastest and best for cheques)
    name = detect_name_regex(lines)
    if name:
        return name

    # 2️⃣ spaCy fallback
    name = detect_name_spacy(lines)
    if name:
        return name

    # 3️⃣ Stanza fallback
    name = detect_name_stanza(lines)
    if name:
        return name

    return None