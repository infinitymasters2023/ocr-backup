import re

def extract_regex(pattern, source, group_num=1, default=""):
    m = re.search(pattern, source, re.IGNORECASE)
    if m:
        return m.group(group_num).strip()
    return default

def test_extraction(flat_text):
    print(f"Testing text: {flat_text[:100]}...")
    
    # 1. Standard (Name follows label) - most common
    standard_insured_name = extract_regex(r"Insured\s+Name\s*[:\-]?\s*([^:\n]+?)(?:Loan\s+Number|Address|Identification|Contact|Hypothecated|Intermediary|Risk|Schedule|\n|$)", flat_text)
    
    # 2. Grid Style (Name before label) - e.g. "ARGMO... [NAME] Insured Name"
    grid_name_before = extract_regex(r"(?:ARGMO|[A-Z]{3,5}\d{5,15})\s+([A-Z\s]{2,50})\s+Insured\s+Name", flat_text)
    
    # 3. Surname fragment (After Loan Number)
    # Often found in grid layouts like: "Loan Number 123456789 ANSARI"
    grid_surname_after = ""
    m_loan_plus = re.search(r"Loan\s+Number\s+\d{5,15}\s+([A-Z\s]{2,30})(?:\s+Identification|Insured\s+Address|Contact|Hypothecated|Risk|Schedule|\n|$)", flat_text, re.IGNORECASE)
    if m_loan_plus:
        cand_surname = m_loan_plus.group(1).strip()
        if not any(kw in cand_surname.upper() for kw in ["IDENTIFICATION", "ADDRESS", "CONTACT", "HYPOTHECATED", "INTERMEDIARY", "RISK"]):
            grid_surname_after = cand_surname

    # Stitching logic:
    if grid_name_before and len(grid_name_before.strip()) > 3:
        insured_name = grid_name_before.strip()
        if grid_surname_after and grid_surname_after.upper() not in insured_name.upper():
            insured_name = f"{insured_name} {grid_surname_after}"
    elif standard_insured_name and len(standard_insured_name.strip()) > 2:
        insured_name = standard_insured_name.strip()
        if grid_surname_after and grid_surname_after.upper() not in insured_name.upper():
            insured_name = f"{insured_name} {grid_surname_after}"
    else:
         insured_name = grid_name_before or standard_insured_name or grid_surname_after
         
    print(f"Result: {insured_name}")
    return insured_name

# Case 1: Standard (Shanthi S)
text1 = "FG All Risk - Certificate of Insurance Policy Issuing Office : Mumbai GSTN No : 27AABCF0191R2Z8 Master Policy Number M2500720 Period of Insurance 13/03/2024 To 12/03/2025 Proposer Name IDFC First Bank Limited Certificate Number ARGMO0373088 Insured Name SHANTHI S Loan Number 146980740 Identification number 865610073606113"
test_extraction(text1)

# Case 2: Grid (Abdul Kalam)
text2 = "FG All Risk - Certificate of Insurance ... Certificate Number ARGMO123456789 ABDUL KALAM ABDUL MATEEN Insured Name Loan Number 140001206 ANSARI Identification number ..."
test_extraction(text2)
