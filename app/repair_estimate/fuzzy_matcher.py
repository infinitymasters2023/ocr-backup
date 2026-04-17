"""
Fuzzy matching dictionaries and helpers for Samsung repair estimates.
Designed to correct broken OCR output natively on CPU.
"""
from typing import Optional
try:
    from rapidfuzz import process, fuzz
except ImportError:
    process = None
    fuzz = None

# A significantly expanded list of Samsung models to ensure better remapping for blurred files
SAMSUNG_MODELS = [
    # S Series
    "SM-S901", "SM-S906", "SM-S908", "SM-S911", "SM-S916", "SM-S918", "SM-S921", "SM-S926", "SM-S928", "SM-S938", "SM-S948", "SM-S958",
    "SM-G991", "SM-G996", "SM-G998", "SM-G980", "SM-G981", "SM-G985", "SM-G988", "SM-G970", "SM-G973", "SM-G975",
    # A Series
    "SM-A035", "SM-A045", "SM-A055", "SM-A135", "SM-A145", "SM-A146", "SM-A155", "SM-A156", "SM-A165", "SM-A166",
    "SM-A235", "SM-A245", "SM-A256", "SM-A336", "SM-A346", "SM-A356", "SM-A525", "SM-A526", "SM-A536", "SM-A546", "SM-A556",
    "SM-A736", "SM-A725", "SM-A715",
    # Z Series (Fold/Flip)
    "SM-F711", "SM-F721", "SM-F731", "SM-F741", "SM-F926", "SM-F936", "SM-F946", "SM-F956",
    # M/E/F Series
    "SM-M135", "SM-M146", "SM-M336", "SM-M346", "SM-M536", "SM-M546", "SM-F146", "SM-E146", "SM-M045",
    # Newer 2024+ prefixes
    "SM-A166", "SM-S928", "SM-F741", "SM-F956"
]

def fuzzy_correct_model(ocr_text: str, threshold: int = 80) -> Optional[str]:
    """Scans all contiguous text tokens, looks for pseudo-models, checks fuzzy distance."""
    if not process or not ocr_text:
        return None
        
    # We clean the text and split into words
    u = ocr_text.upper().replace("\n", " ").replace(":", " ").replace("-", " ").split()
    
    # We look for words that look like they could be models (including those where prefix is missed)
    # Some models are 7 chars (SM-A123), some are 15+ (SM-A166PZKBINS)
    candidates = [w for w in u if 4 <= len(w) <= 25]
    
    best_match: Optional[str] = None
    best_score: float = 0
    original_word: Optional[str] = None
    
    # Special check for 'Galaxy' or 'Moor' (Model) prefix if SM/8M missing
    if any(k in ocr_text.upper() for k in ["GALAXY", "MOOR"]):
        words = ocr_text.upper().replace("\n", " ").split()
        for i, word in enumerate(words):
            if word in ["GALAXY", "MOOR"] and i + 1 < len(words):
                next_word = words[i+1]
                # If next word is 'A14' or 'S24', try to map it
                res = process.extractOne(next_word, SAMSUNG_MODELS, scorer=fuzz.partial_ratio)
                if res and res[1] >= 85:
                    return res[0]

    # PASS 2: Try single words and then adjacent pairs (to catch 'A 14')
    words = ocr_text.upper().replace("\n", " ").replace(":", " ").replace("-", " ").split()
    candidates = words.copy()
    for i in range(len(words)-1):
        candidates.append(words[i] + words[i+1])
        
    for cand in candidates:
        if len(cand) < 4 or len(cand) > 25: continue
        
        # Use partial_ratio to find the base model (e.g., SM-A156) inside a noisy string
        res = process.extractOne(cand, SAMSUNG_MODELS, scorer=fuzz.partial_ratio)
        if res:
            match_str, score, _ = res
            # We want high confidence for internal repairs
            if score > best_score and score >= threshold:
                best_score = score
                best_match = match_str
                original_word = cand
                
    if best_match and original_word:
        # Try to clean the original word to look like a model
        # Replace common OCR misreads in the candidate
        cleaned = original_word.replace("8M-", "SM-").replace("5M-", "SM-").replace("ZM-", "SM-")
        
        # If it doesn't have a prefix and it's just 'A145', add 'SM-'
        if not any(prefix in cleaned for prefix in ["SM-", "GALAXY"]):
             # check if best match has SM- and add it if missing from cleaned
             if best_match.startswith("SM-") and not cleaned.startswith("SM"):
                 cleaned = "SM-" + cleaned
             
        return cleaned
    
    return None

def fuzzy_correct_parts(ocr_text: str) -> None:
    # Not strictly replacing the regex, but can be used later
    pass

