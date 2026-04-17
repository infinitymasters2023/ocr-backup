"""
name_extractor.py
─────────────────
Finds person names in Indian cheque OCR by scanning the BOTTOM HALF
of raw_text for lines containing trigger words (honorifics, common
Indian surnames, title prefixes).

Key fixes in this version:
  - Single-word names after honorific NOW ACCEPTED: "Mrs. SAROJA" → "Saroja"
  - Honorific-only lines with 1 name word are valid (common in South India)
  - _is_valid_candidate now allows 1 word IF an honorific prefix is present
  - Word count range relaxed: 1–6 words (was 2–6)

No API key. No paid service. Works with zero extra libraries installed.
Optional: pip install spacy nltk transformers torch
"""

import re
from typing import List, Optional, Tuple


# ─────────────────────────────────────────────────────────────────────────────
# TRIGGER WORDS
# ─────────────────────────────────────────────────────────────────────────────

_HONORIFIC_TRIGGERS = {
    "MR", "MRS", "MISS", "MS", "DR", "PROF", "ADV",
    "SHRI", "SHRIMAN", "SMT", "SRIMATI", "KU", "KUMARI",
    "SRI", "KM", "MAJOR", "CAPT", "COL", "LT",
}

_SURNAME_TRIGGERS = {
    # Pan-India
    "KUMAR", "KUMARI", "SINGH", "SHARMA", "VERMA", "GUPTA", "MISHRA",
    "PANDEY", "TIWARI", "TRIVEDI", "SHUKLA", "DUBEY", "PATHAK",
    "YADAV", "RAJPUT", "THAKUR", "CHAUHAN", "JOSHI", "DIXIT",
    "SRIVASTAVA", "SAXENA", "MEHTA", "PATEL", "SHAH", "MODI",
    "DESAI", "DESHPANDE", "KULKARNI", "JAIN", "AGARWAL", "AGRAWAL",
    "BANSAL", "MITTAL", "GOYAL", "GOEL", "SINGHAL", "ARORA",
    "MALHOTRA", "CHOPRA", "KHANNA", "KAPOOR", "MEHRA", "ANAND",
    # South India
    "NAIR", "MENON", "PILLAI", "IYER", "IYENGAR", "NAIDU",
    "REDDY", "RAO", "VARMA", "MURTHY", "KRISHNAN", "RAJAN",
    "SHETTY", "KAMATH", "BHAT", "PAI", "HEGDE", "NAIK",
    "GOWDA", "SWAMY", "PRASAD", "SUBRAMANIAM",
    # East India
    "GHOSH", "MUKHERJEE", "BANERJEE", "CHATTERJEE", "BOSE",
    "DAS", "ROY", "SEN", "DUTTA", "CHAKRABORTY", "MONDAL",
    # West India
    "PATIL", "JADHAV", "SHINDE", "MORE", "KADAM", "KAMBLE",
    "SAWANT", "PAWAR", "MANE", "GAIKWAD", "KALE", "WAGH",
    # Muslim surnames
    "KHAN", "SHAIKH", "SHEIKH", "SIDDIQUI", "ANSARI", "QURESHI",
    "MIRZA", "HUSSAIN", "ALI", "AHMED", "SYED", "RIZVI",
    "BHADOURIA", "SIDHIQUE", "SIDDIQ", "FAROOQUI",
    # Punjabi/Sikh
    "KAUR", "GILL", "SIDHU", "GREWAL", "DHALIWAL", "SANDHU",
    "BRAR", "MANN", "VIRK", "DHILLON", "BAJWA", "CHEEMA",
    # Other
    "LAL", "DEVI", "BAI", "BHAI",
}

_FIRSTNAME_TRIGGERS = {
    "RAHUL", "ROHIT", "AMIT", "VIJAY", "AJAY", "RAVI", "SURESH",
    "RAMESH", "MAHESH", "DINESH", "GANESH", "RAJESH", "NARESH",
    "PRIYA", "POOJA", "ANJALI", "DEEPA", "SUNITA", "ANITA",
    "KRISHNA", "ARJUN", "KIRAN", "MOHAN", "SOHAN", "ROHAN",
    "AARAV", "ARUN", "VARUN", "TARUN", "NIKHIL", "SUNIL",
    "SANJAY", "MANOJ", "VINOD", "PRAMOD", "ALOK", "ASHOK",
    "DEEPAK", "VIVEK", "RAKESH", "MUKESH", "PRADEEP", "SANDEEP",
    "KULDEEP", "HARDEEP", "PARDEEP", "SIDHIQUE", "IMRAN", "SALMAN",
    "AAMIR", "FAISAL", "ZAID", "FATIMA", "AYESHA", "ZARA",
    "NOOR", "SANA", "HINA", "BALAJI", "VENKAT", "SENTHIL",
    "KARTHIK", "MURALI", "SRINIVAS",
    # Common single South Indian names (often appear alone)
    "SAROJA", "SAVITHA", "SUDHA", "USHA", "LATHA", "RADHA",
    "MEENA", "VANI", "GEETHA", "PUSHPA", "KAMALA", "LAKSHMI",
    "PADMA", "KAVITHA", "REKHA", "SHANTHA", "VIMALA", "SUMATHI",
    "NALINI", "MALATHI", "VASANTHA", "JAYAMMA", "RANGAMMA",
    "GIRIJA", "SHARADA", "SARASWATHI", "SHANTHI", "PARVATHI",
    "NAGAMMA", "RATHNAMMA", "DEVAMMA", "SIDDAMMA", "THAYAMMA",
}

_ALL_TRIGGERS = _HONORIFIC_TRIGGERS | _SURNAME_TRIGGERS | _FIRSTNAME_TRIGGERS

_DISQUALIFIERS = {
    "BANK", "BRANCH", "IFSC", "ACCOUNT", "RUPEES", "PAYABLE",
    "CHEQUE", "MULTI", "CITY", "BRANCHES", "SAVINGS", "CURRENT",
    "PLEASE", "VALID", "MONTHS", "ONLY", "BEARER", "SIGN",
    "TRANSACTION", "REFERENCE", "PAYMENT", "RECEIPT", "BALANCE",
    "PREFIX", "DEBIT", "CREDIT", "NEFT", "RTGS", "IMPS",
    "LACS", "NON", "HOME", "CASH", "ORDER", "ONLY",
}

_WATERMARK_RE = re.compile(
    r'^(STATE\s*BANK|BANK\s*OF\s*INDIA|HTEAY|ATEBAN|STATEB|BANKOF'
    r'|INDIA\s*STATE|ATEBANKOFINDIASTATE)',
    re.IGNORECASE,
)

# Honorific prefix regex — used in multiple places
_HONORIFIC_RE = re.compile(
    r'^(?:MR|MRS|MISS|MS|DR|PROF|ADV|SHRI|SHRIMAN|SMT|SRIMATI'
    r'|KU|KUMARI|SRI|KM|MAJOR|CAPT|COL|LT)\.?\s+',
    re.IGNORECASE,
)


# ─────────────────────────────────────────────────────────────────────────────
# Indian names database
# ─────────────────────────────────────────────────────────────────────────────

_INDIAN_NAMES_DB = (
    _HONORIFIC_TRIGGERS | _SURNAME_TRIGGERS | _FIRSTNAME_TRIGGERS | {
    "CHITTIREDDY", "VISHNU", "VARDHAN", "NAGARAJU", "VENKATESWARLU",
    "SUBRAMANIAN", "LAKSHMINARAYANA", "BALASUBRAMANIAM", "THIRUMALA",
    "SATYANARAYANA", "VENKATARAMANA", "ANNAMALAI", "PALANISWAMY",
    "SHANMUGAM", "MURUGESAN", "RAMASWAMY", "GOPALAKRISHNAN",
    "KRISHNAMURTHY", "VENKATARAMAN", "PARTHASARATHY",
    "PARAMASIVAM", "DHANDAPANI", "PERIYASAMY", "CHIDAMBARAM",
    "NATARAJAN", "SUNDARAM", "RAMAMURTHY", "VEERASAMY",
})


# ─────────────────────────────────────────────────────────────────────────────
# Safe optional ML imports
# ─────────────────────────────────────────────────────────────────────────────

_nlp = None
try:
    import spacy as _spacy
    try:
        _nlp = _spacy.load("en_core_web_trf")
    except Exception:
        try:
            _nlp = _spacy.load("en_core_web_sm")
        except Exception:
            _nlp = None
except ImportError:
    _nlp = None

_hf_ner = None
try:
    from transformers import pipeline as _hf_pipeline
    _hf_ner = _hf_pipeline(
        "ner", model="dslim/bert-base-NER",
        aggregation_strategy="simple", device=-1,
    )
except Exception:
    _hf_ner = None

_nltk = None
try:
    import nltk as _nltk_lib
    _nltk = _nltk_lib
    for _pkg in ["maxent_ne_chunker", "words", "averaged_perceptron_tagger",
                 "averaged_perceptron_tagger_eng", "punkt", "punkt_tab"]:
        try:
            _nltk.data.find(
                f"chunkers/{_pkg}" if "chunker" in _pkg
                else f"taggers/{_pkg}" if "tagger" in _pkg
                else f"tokenizers/{_pkg}"
            )
        except LookupError:
            _nltk.download(_pkg, quiet=True)
except ImportError:
    _nltk = None


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _is_watermark(line: str) -> bool:
    s = line.strip()
    if len(s) < 3:
        return True
    if _WATERMARK_RE.match(s):
        return True
    alpha = sum(1 for c in s if c.isalpha())
    if len(s) > 3 and alpha / len(s) < 0.5:
        return True
    return False


def _has_honorific(s: str) -> bool:
    """Return True if line starts with a known honorific prefix."""
    return bool(_HONORIFIC_RE.match(s.strip()))


def _strip_honorific(s: str) -> str:
    return _HONORIFIC_RE.sub('', s.strip()).strip()


def _line_words(line: str) -> List[str]:
    return [re.sub(r'[^A-Z]', '', w.upper()) for w in line.split()
            if re.sub(r'[^A-Z]', '', w.upper())]


def _has_trigger(line: str) -> bool:
    words = set(_line_words(line))
    return bool(words & _ALL_TRIGGERS)


def _has_disqualifier(line: str) -> bool:
    words = set(_line_words(line))
    return bool(words & _DISQUALIFIERS)


def _is_valid_candidate(line: str) -> bool:
    """
    Structural check for a valid name candidate.

    KEY FIX: If line has an honorific prefix (MR/MRS/SMT/DR etc.),
    allow 1-word names — e.g. "Mrs. SAROJA" is valid even though
    SAROJA alone is only 1 word.
    Without honorific: still require 2–6 words.
    """
    raw = line.strip()
    has_honorific = _has_honorific(raw)
    s = _strip_honorific(raw)

    if not s or re.search(r'\d', s):
        return False

    words = s.split()

    # ── Word count check ──────────────────────────────────────────────────────
    # With honorific: 1 word is enough ("Mrs. Saroja")
    # Without honorific: need at least 2 words ("Alok Singh")
    min_words = 1 if has_honorific else 2
    if not (min_words <= len(words) <= 6):
        return False

    if len(s) < 3 or len(s) > 70:
        return False

    if re.search(r'[@#$%&*()_+=<>|/\\{}]', s):
        return False

    if _has_disqualifier(line):
        return False

    return True


def _score_name(line: str) -> int:
    """Score 0–100: confidence this line is an Indian person name."""
    score = 0
    s = line.strip()

    # Honorific prefix — very strong signal
    if _has_honorific(s):
        score += 50

    # Indian name word matches
    clean = _strip_honorific(s)
    words = _line_words(clean)
    matched = sum(1 for w in words if w in _INDIAN_NAMES_DB)
    score += min(matched * 10, 40)

    # All caps = printed name on cheque
    if clean.isupper() and clean.replace(' ', '').isalpha():
        score += 10

    # Word count sweet spot
    if 1 <= len(words) <= 4:
        score += 10

    # Disqualifier penalty
    if _has_disqualifier(s):
        score -= 30

    return max(score, 0)


def _normalise(raw: str) -> str:
    """Strip honorific, return Title Case."""
    return _strip_honorific(raw.strip()).title()


def _bottom_half(texts: List[str]) -> List[str]:
    """Return bottom 55% of lines — name is always here."""
    if not texts:
        return []
    return texts[max(0, int(len(texts) * 0.45)):]


# ─────────────────────────────────────────────────────────────────────────────
# STRATEGY 0 — Trigger word scan in bottom half  ★ MAIN STRATEGY ★
# ─────────────────────────────────────────────────────────────────────────────

def _extract_by_trigger_scan(texts: List[str]) -> Optional[str]:
    """
    Scan bottom 55% for trigger words. Score each match. Return best.

    Catches:
      "Mrs. SAROJA"          → MRS honorific → score 50+ → ✅
      "Mr. SIDHIQUE K P"     → MR + SIDHIQUE → score 60+
      "ALOK SINGH BHADOURIA" → SINGH         → score 30+
    """
    bottom = _bottom_half(texts)
    candidates: List[Tuple[str, int]] = []

    for line in bottom:
        s = line.strip()
        if not s or _is_watermark(s):
            continue
        if _has_trigger(s) and _is_valid_candidate(s):
            score = _score_name(s)
            if score > 0:
                candidates.append((s, score))

    if candidates:
        candidates.sort(key=lambda x: -x[1])
        best, best_score = candidates[0]
        if best_score >= 20:
            return _normalise(best)

    return None


# ─────────────────────────────────────────────────────────────────────────────
# STRATEGY 1 — "Please sign above" proximity
# ─────────────────────────────────────────────────────────────────────────────

def _extract_by_sign_above(texts: List[str]) -> Optional[str]:
    for i, line in enumerate(texts):
        if re.search(r'PLEASE\s+SIGN\s+ABOVE|SIGN\s+ABOVE', line, re.IGNORECASE):
            for j in range(i - 1, max(i - 7, -1), -1):
                candidate = texts[j].strip()
                if not candidate or _is_watermark(candidate):
                    continue
                if _is_valid_candidate(candidate):
                    return _normalise(candidate)
    return None


# ─────────────────────────────────────────────────────────────────────────────
# STRATEGY 2 — Anchor regex
# ─────────────────────────────────────────────────────────────────────────────

_ANCHOR_PATTERNS = [
    r'PAY\s+TO\s+(?:THE\s+ORDER\s+OF\s+)?',
    r'(?:A\s*/\s*C|ACCOUNT)\s+(?:HOLDER\s+)?(?:NAME\s*)?[:\-]?\s*',
    r'(?:CUSTOMER|ACCOUNT\s*HOLDER|BENEFICIARY|PAYEE|REMITTER)\s*(?:NAME)?\s*[:\-]\s*',
    r'NAME\s*[:\-]\s*',
    r'(?:MR|MRS|MISS|MS|DR|SHRI|SMT|SRI|KM|PROF|ADV|KU)\.?\s+',
]

def _extract_by_anchor(texts: List[str]) -> Optional[str]:
    clean_texts = [t for t in texts if not _is_watermark(t)]
    full_text = "\n".join(clean_texts)
    combined = '|'.join(f'(?:{p})' for p in _ANCHOR_PATTERNS)
    pattern = (
        r'(?:' + combined + r')'
        r'([A-Z][A-Z\s.\-\']{2,55}?)'    # ← min 2 chars (was 3) to catch "G" initials
        r'(?=\n|$|\d|IFSC|BRANCH|A\/C|ACCOUNT|SIGN|VALID|RUPEES)'
    )
    for m in re.finditer(pattern, full_text.upper(), re.IGNORECASE):
        raw = m.group(1).strip().rstrip('.,- ')
        words = [w for w in raw.split()
                 if w.upper() not in _DISQUALIFIERS and not re.search(r'\d', w)]
        name = " ".join(words)
        # allow 1-word if anchor was an honorific
        anchor_part = m.group(0)[:len(m.group(0)) - len(m.group(1))].upper()
        min_w = 1 if any(h in anchor_part for h in _HONORIFIC_TRIGGERS) else 2
        if name and len(name) >= 3 and len(words) >= min_w and not _has_disqualifier(name):
            return name.title()

    label_re = re.compile(
        r'^(ACCOUNT\s*HOLDER|A/?C\s*(?:HOLDER|NAME)|CUSTOMER\s*NAME|'
        r'NAME|BENEFICIARY|PAYEE|REMITTER|PAY\s*TO)$', re.IGNORECASE,
    )
    for i, line in enumerate(texts):
        if label_re.match(line.strip()) and i + 1 < len(texts):
            candidate = texts[i + 1].strip()
            if _is_valid_candidate(candidate):
                return _normalise(candidate)
    return None


# ─────────────────────────────────────────────────────────────────────────────
# STRATEGY 3 — spaCy NER
# ─────────────────────────────────────────────────────────────────────────────

def _extract_by_spacy(texts: List[str]) -> Optional[str]:
    if _nlp is None:
        return None
    seen = set()
    for line in _bottom_half(texts) + texts:
        s = line.strip()
        if s in seen or not s or len(s) < 4 or re.search(r'\d{5,}', s) or _is_watermark(s):
            continue
        seen.add(s)
        try:
            doc = _nlp(s)
            for ent in doc.ents:
                if ent.label_ in ("PERSON", "ORG") and _is_valid_candidate(ent.text):
                    return _normalise(ent.text)
        except Exception:
            continue
    return None


# ─────────────────────────────────────────────────────────────────────────────
# STRATEGY 4 — HuggingFace BERT NER
# ─────────────────────────────────────────────────────────────────────────────

def _extract_by_huggingface(texts: List[str]) -> Optional[str]:
    if _hf_ner is None:
        return None
    for line in _bottom_half(texts) + texts:
        s = line.strip()
        if not s or len(s) < 4 or re.search(r'\d{5,}', s) or _is_watermark(s):
            continue
        try:
            entities = _hf_ner(s)
            name_parts = [
                ent["word"].replace("##", "").strip()
                for ent in entities if ent["entity_group"] == "PER"
            ]
            if name_parts:
                name = re.sub(r'\s+([.\'-])\s+', r'\1', " ".join(name_parts).strip())
                if _is_valid_candidate(name):
                    return _normalise(name)
        except Exception:
            continue
    return None


# ─────────────────────────────────────────────────────────────────────────────
# STRATEGY 5 — NLTK NE chunker
# ─────────────────────────────────────────────────────────────────────────────

def _extract_by_nltk(texts: List[str]) -> Optional[str]:
    if _nltk is None:
        return None
    for line in _bottom_half(texts) + texts:
        s = line.strip()
        if not s or len(s) < 4 or re.search(r'\d{5,}', s) or _is_watermark(s):
            continue
        try:
            tokens = _nltk.word_tokenize(s)
            tagged = _nltk.pos_tag(tokens)
            tree = _nltk.ne_chunk(tagged)
            for subtree in tree:
                if hasattr(subtree, "label") and subtree.label() == "PERSON":
                    name = " ".join(w for w, _ in subtree.leaves())
                    if _is_valid_candidate(name):
                        return _normalise(name)
        except Exception:
            continue
    return None


# ─────────────────────────────────────────────────────────────────────────────
# STRATEGY 6 — ALL-CAPS scan in bottom half
# ─────────────────────────────────────────────────────────────────────────────

def _extract_by_caps_scan(texts: List[str]) -> Optional[str]:
    for line in _bottom_half(texts):
        s = line.strip()
        if _is_watermark(s):
            continue
        words = s.split()
        if (2 <= len(words) <= 5
                and s.isupper()
                and len(s) >= 4
                and not re.search(r'\d', s)
                and not _has_disqualifier(s)):
            return s.title()
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def extract_name_free(texts: List[str]) -> Optional[str]:
    """
    Extract account holder name from OCR lines.

    Strategy order:
        0. Trigger word scan in bottom 55%  ← honorifics + Indian name words
        1. Sign-above proximity
        2. Anchor regex
        3. spaCy NER             (if installed)
        4. HuggingFace BERT NER  (if installed)
        5. NLTK chunker          (if installed)
        6. ALL-CAPS scan in bottom half
    """
    return (
        _extract_by_trigger_scan(texts)
        or _extract_by_sign_above(texts)
        or _extract_by_anchor(texts)
        or _extract_by_spacy(texts)
        or _extract_by_huggingface(texts)
        or _extract_by_nltk(texts)
        or _extract_by_caps_scan(texts)
    )


def extract_customer_name(
    lines: List[str],
    raw_text: str = "",
) -> Optional[str]:
    """Drop-in replacement. Same signature as all previous versions."""
    return extract_name_free(lines)