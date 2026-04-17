"""
Quick smoke-test of Samsung repair extractor using simulated OCR text blobs.
Run: python scripts/test_samsung_quick.py
"""
import sys, json, os, textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Disable AI fallback for tests (avoid slow HTTP calls)
os.environ.pop("GEMINI_API_KEY", None)

import app.repair_estimate.samsung_repair as _mod
from app.repair_estimate.samsung_repair import parse_samsung_repair_estimate

# Force-reload templates from the updated JSON file
_mod.SHOP_TEMPLATES = _mod._load_templates()
print(f"  Loaded {len(_mod.SHOP_TEMPLATES)} templates: {[t['id'] for t in _mod.SHOP_TEMPLATES]}")

_orig_ocr = _mod._ocr_extract

# ── Test 1: Non-Samsung image → should NOT detect ────────────────────────────
print("\n=== Test 1: Non-Samsung File (file existence check) ===")
print("  ⚠️  Skipping live OCR test for Test 1")


# ── Test 2: Simulate OCR text for SA Communication layout ────────────────────
print("\n=== Test 2: SA Communication Layout (simulated OCR text) ===")

SA_TEXT = textwrap.dedent("""\
    S A COMMUNICATION
    Authorized Service Center For Samsung India Electronics Pvt. Ltd.
    To
    SURAJ KUMAR
    GAYA
    MOB-7272902241    BILL NO: 4432472068    DATE: 28.03.2026
    Sub: Repair of your Handset Model No.-SM-A366EZKKINS, SL.NO-RZCY21GTXSW, IMEI NO.-356258192100935

    Sl  Part Code     Part Description  Part Unit Price  GST (In Rs)  Qty  Total Amount (in Rs.)
                                         (In Rs)          (In Rs)

    1 GH82-36841A    OCTA               7,308            1315.47       1    8824.88 (maybe 8824.47)
    2 GH98-49949A    B.G                1,133.13         203.96        1    1338.09
    3 GH81-27038A    KIT                109.62           19.73         1    130.35

    Total Part Price                                                        10093.10
    Labour Charge
    Others (Gas Chg+)                                                         460.00
    Service Tax @18%                                                           82.8
    Total Repair                                                            10635.90

    Samsung Authorized Service Center
""")

_mod._ocr_extract = lambda *a, **kw: SA_TEXT

r2 = parse_samsung_repair_estimate("fake_path.jpg")
print(json.dumps(r2, indent=2, ensure_ascii=False))

# Restore
_mod._ocr_extract = _orig_ocr

# Assertions
assert r2.get("detected") is True, "Should detect Samsung document!"
doc   = r2["document_info"]
cus   = r2["customer"]
dev   = r2["device"]
tot   = r2["totals"]
items = r2["items"]

assert doc.get("bill_no") == "4432472068",     f"bill_no: {doc.get('bill_no')}"
assert doc.get("date")    is not None,          f"date should not be None: {doc.get('date')}"
assert dev.get("model_number") == "SM-A366EZKKINS", f"model: {dev.get('model_number')}"
assert dev.get("imei") == "356258192100935",          f"imei: {dev.get('imei')}"
assert tot.get("grand_total") is not None, "grand_total missing"
assert tot.get("others_charges") is not None, f"others_charges: {tot.get('others_charges')}"

print("\n✅ All assertions passed for SA Communication layout!")


# ── Test 3: Mobile Planet layout (simulated) ─────────────────────────────────
print("\n=== Test 3: Mobile Planet Estimate Letter Layout ===")

MP_TEXT = textwrap.dedent("""\
    SAMSUNG
    Authorized Service Center
    Name & Address of the Supplier
    Mobile Planet
    1ST FLOOR, DS COMPLEX, THANA CHOWK BESIDE AXIS BANK
    RAMGARH-829122
    Contact no : Tel-91-7051065950
    GSTIN - 20BVKP6802A1ZU
    PAN - BVKP6802A

    ESTIMATE LETTER
    Invoice date  02-04-2025

    Name & Address of the Buyer
    PARMESHWAR MUNDA
    RAMGARH
    Contact No - 6207640119

    Nature of Transaction    Supply of Goods and Services
    State Code & Name        20-Jharkhand

    JOB NO-  4432754976
    Model No-  SM-S931B2S8INS
    Serial No-
    IMEI No-  358284570317319

    Details of Services
    PART NO              HSN CODE  QTY  RATE       CGST19%(A)  CGST19%(B)  TOTAL TAX AMT  TOTAL AMT
    GH98-36324B          85177960   1   2,942.06   264.79      264.79      529.57         3,471.63
    GH82-36324A          85249220   1   2,300.49   207.04      207.04      414.09         2,714.57
    GH94-0987A           85177960   1  27,601.07  2,484.09    2,484.09   4,968.19        32,569.26
    GH98-36403A          85248800   1   4,106.03   369.50      369.50      739.09         4,845.12
    GH96-15574           38190020   1     140.73    12.67       12.67       25.33           166.06

    LABOUR COST                        550                                                   650

    TOTAL AMOUNT =  52733
    Samsung Authorized Service Center
    Mobile Planet
""")

_mod._ocr_extract = lambda *a, **kw: MP_TEXT
r3 = parse_samsung_repair_estimate("fake2.jpg")
_mod._ocr_extract = _orig_ocr

mp_dev = r3["device"]
mp_tot = r3["totals"]
mp_sc  = r3["service_center"]
mp_cus = r3["customer"]

print(f"  detected      : {r3.get('detected')}")
print(f"  doc_type      : {r3['document_info'].get('document_type')}")
print(f"  job_no        : {r3['document_info'].get('job_no')}")
print(f"  model         : {mp_dev.get('model_number')}")
print(f"  imei          : {mp_dev.get('imei')}")
print(f"  customer      : {mp_cus.get('name')}")
print(f"  customer_mob  : {mp_cus.get('phone')}")
print(f"  sc_gstin      : {mp_sc.get('gstin')}")
print(f"  sc_pan        : {mp_sc.get('pan')}")
print(f"  items count   : {len(r3['items'])}")
print(f"  grand_total   : ₹{mp_tot.get('grand_total')}")
print(f"  labour        : ₹{mp_tot.get('labour_charges')}")

assert r3.get("detected") is True
assert mp_dev.get("model_number") == "SM-S931B2S8INS", f"model: {mp_dev.get('model_number')}"
assert mp_dev.get("imei") == "358284570317319",          f"imei: {mp_dev.get('imei')}"
assert mp_sc.get("gstin") == "20BVKP6802A1ZU",           f"gstin: {mp_sc.get('gstin')}"
assert mp_cus.get("phone") == "6207640119",               f"phone: {mp_cus.get('phone')}"

print("\n✅ All assertions passed for Mobile Planet layout!")


# ── Test 4: Xcell Mobile Care (simulated from Image 1) ───────────────────────
print("\n=== Test 4: Xcell Mobile Care Estimate ===")

XCELL_TEXT = textwrap.dedent("""\
    SAMSUNG SERVICE CENTER
    Xcell Mobile Care
    Vadakkeputrath Business Mall
    Manjeri Road, Malappuram
    Tel +91 9656372471

    ESTIMATE

    Estimation for repairing the below mentioned Samsung product:

    Customer Name        Ahamed chelli        Claim No.
    Address              Valiyora,vengara      Date       07.03.2026
    Phone No.            8606797166            CRN

    Model No.            SM-E176BLVBINS
    Serial No.           RZGYB0BW2JW,352822572433226

    S. No.  Part Number      Description                    Qty  Rate     SGST-9%  CGST-9%  Amount
    1       GH82-38489A      SVC PBA-MAIN(SVC/COMM),SM-     1    6,804.70 612.423  612.423  8,029.55
    2       GH82-38045A      SVC ASSY SMT-OCTA(SVC/E/ZK),SM-  1  3,905.60 351.504  351.504  4,608.61
    3       GH02-27537A      TAPE DOUBLE FACE-BATTERY;      1    28.77    2.5893   2.5893   33.95
    4       GH81-27932A      A/S-TAPE BACK COVER;           1    89.17    8.0253   8.0253   105.22
                                                                                            12,777.32

                             Tottal Parts                                           12777.32
                             Labour Charge                                          425.00
                             GST labour                    18.00%                   76.50
                             Transportation Charge
                             GRAND TOTAL                                            13278.82
    (Parts+Labour & Gas Charging+Taxes+Transportation)

    Terms & Conditions:
""")

_mod._ocr_extract = lambda *a, **kw: XCELL_TEXT
r4 = parse_samsung_repair_estimate("fake3.jpg")
_mod._ocr_extract = _orig_ocr

print(f"  detected      : {r4.get('detected')}")
print(f"  customer      : {r4['customer'].get('name')}")
print(f"  model         : {r4['device'].get('model_number')}")
print(f"  serial        : {r4['device'].get('serial_number')}")
print(f"  claim_no      : {r4['document_info'].get('claim_no')}")
print(f"  date          : {r4['document_info'].get('date')}")
print(f"  items count   : {len(r4['items'])}")
for it in r4['items']:
    print(f"    [{it['sno']}] {it['part_code']} → ₹{it['total_amount']} (cgst={it['cgst_amount']}, sgst={it['sgst_amount']})")
print(f"  parts_total   : ₹{r4['totals'].get('parts_total')}")
print(f"  labour        : ₹{r4['totals'].get('labour_charges')}")
print(f"  total_gst     : ₹{r4['totals'].get('total_gst')}")
print(f"  grand_total   : ₹{r4['totals'].get('grand_total')}")

assert r4.get("detected") is True
assert r4["device"].get("model_number") == "SM-E176BLVBINS", f"model: {r4['device'].get('model_number')}"
assert len(r4["items"]) == 4, f"Expected 4 items, got {len(r4['items'])}"
assert r4["totals"].get("grand_total") == 13278.82, f"grand_total: {r4['totals'].get('grand_total')}"
assert r4["totals"].get("labour_charges") == 425.0, f"labour: {r4['totals'].get('labour_charges')}"
assert r4["totals"].get("parts_total") == 12777.32, f"parts_total: {r4['totals'].get('parts_total')}"
assert r4["customer"].get("name") is not None, "customer name missing"

print("\n✅ All assertions passed for Xcell Mobile Care layout!")


# ── Test 5: SOFYX Technologies (simulated from Image 2) ──────────────────────
print("\n=== Test 5: SOFYX Technologies Estimate ===")

SOFYX_TEXT = textwrap.dedent("""\
    SAMSUNG CUSTOMER SERVICE
    SOFYX TECHNOLOGIES
    SAMSUNG MSC
    First Floor,14/166,JP Towers
    VCSB Road,Near Court Bridge
    Mullackal,Alappuzha,
    Kerala,688011
    PH: 9947 555 123

    ESTIMATE

    Estimation for repairing the below mentioned Samsung product:

    Customer Name   KIRAN S              Claim No.  4431922050
    Address         KALVOOR KRISHNAKRIPA  Date       18.03.2026
    Phone No.       9037920124           Reg. No.   5966707

    Model No.       SM-S931BLBCINS       Product    HHP
    Serial No.      RZCY41E46BX          D.O.P.     24.06.2025
    IMEI            358410181577908

    S. No.  Part Number      Description              Qty   Rate        Amount
    1       GH98-49857C      ASSY GLASS COVER-OPEN_LB  1    2,300.49    2300.49

                             Parts Total                                2300.49
                             GST                       18.00%           414.09
                             Labour Charge (L2)                         550.00
                                                                        0.00
                             Service Tax               18.00%            99.00

                             GRAND TOTAL                                3363.58

    Terms & Conditions:
""")

_mod._ocr_extract = lambda *a, **kw: SOFYX_TEXT
r5 = parse_samsung_repair_estimate("fake4.jpg")
_mod._ocr_extract = _orig_ocr

print(f"  detected      : {r5.get('detected')}")
print(f"  customer      : {r5['customer'].get('name')}")
print(f"  model         : {r5['device'].get('model_number')}")
print(f"  serial        : {r5['device'].get('serial_number')}")
print(f"  imei          : {r5['device'].get('imei')}")
print(f"  claim_no      : {r5['document_info'].get('claim_no')}")
print(f"  reg_no        : {r5['document_info'].get('reg_no')}")
print(f"  dop           : {r5['document_info'].get('date_of_purchase')}")
print(f"  items count   : {len(r5['items'])}")
print(f"  parts_total   : ₹{r5['totals'].get('parts_total')}")
print(f"  total_gst     : ₹{r5['totals'].get('total_gst')}")
print(f"  labour        : ₹{r5['totals'].get('labour_charges')}")
print(f"  service_tax   : ₹{r5['totals'].get('service_tax')}")
print(f"  grand_total   : ₹{r5['totals'].get('grand_total')}")

assert r5.get("detected") is True
assert r5["device"].get("model_number") == "SM-S931BLBCINS", f"model: {r5['device'].get('model_number')}"
assert r5["device"].get("serial_number") == "RZCY41E46BX", f"serial: {r5['device'].get('serial_number')}"
assert r5["device"].get("imei") == "358410181577908", f"imei: {r5['device'].get('imei')}"
assert r5["totals"].get("grand_total") == 3363.58, f"grand_total: {r5['totals'].get('grand_total')}"
assert r5["totals"].get("labour_charges") == 550.0, f"labour: {r5['totals'].get('labour_charges')}"
assert r5["totals"].get("parts_total") == 2300.49, f"parts_total: {r5['totals'].get('parts_total')}"
assert r5["totals"].get("service_tax") == 99.0, f"service_tax: {r5['totals'].get('service_tax')}"
assert r5["document_info"].get("claim_no") == "4431922050", f"claim_no: {r5['document_info'].get('claim_no')}"

print("\n✅ All assertions passed for SOFYX Technologies layout!")


# ── Test 6: Dot Com Systems (simulated from Image 5) ─────────────────────────
print("\n=== Test 6: Dot Com Systems Estimate ===")

DOTCOM_TEXT = textwrap.dedent("""\
    SAMSUNG
    DOT COM SYSTEMS
    SAMSUNG AUTHORISED SERVICE CENTRE
    STAR JUNCTION, ADAM TOWER
    KOTTAYAM - 686001
    Mob:91 9447058185
    Date:2-4-2026

    To, Mr / Ms
    SHIJU SHIJU
    MOB:8891052559

    Sir / Madam
    This is with reference to our Job No.4432475560 , Dated: 2-04-2026,  For your Samsung
    Model No.SM-A176BZBNINU , IMEI NO :356276611758067,Serial No RZCY92DF50A
    In order to rectify the unit, Please find the Approximate Estimation for your reference.

    Sl.  Part No.       Part Discription   Part     CGST  SGST  CGST   SGST   Total in
    1    GH82-38045A    OCTA               3,905.60  9%    9%   352    352    4609
    2    GH81-27932A    TAPE               89.17     9%    9%   8      8      105
    3                   COVER              513.87    9%    9%   46     46     606
    4                   LAB                360       9%    9%   32     32     425
    5                                                9%    9%   32     32      64
    6                                                9%    9%   0      0       0

                        Grand Total                                          5809

    Total Amount figures in Rs.    5809
""")

_mod._ocr_extract = lambda *a, **kw: DOTCOM_TEXT
r6 = parse_samsung_repair_estimate("fake5.jpg")
_mod._ocr_extract = _orig_ocr

print(f"  detected      : {r6.get('detected')}")
print(f"  customer      : {r6['customer'].get('name')}")
print(f"  model         : {r6['device'].get('model_number')}")
print(f"  serial        : {r6['device'].get('serial_number')}")
print(f"  imei          : {r6['device'].get('imei')}")
print(f"  job_no        : {r6['document_info'].get('job_no')}")
print(f"  items count   : {len(r6['items'])}")
for it in r6['items']:
    print(f"    [{it['sno']}] {it['part_code']} → ₹{it['total_amount']}")
print(f"  grand_total   : ₹{r6['totals'].get('grand_total')}")

assert r6.get("detected") is True
assert r6["device"].get("model_number") == "SM-A176BZBNINU", f"model: {r6['device'].get('model_number')}"
assert r6["device"].get("imei") == "356276611758067", f"imei: {r6['device'].get('imei')}"
assert r6["device"].get("serial_number") == "RZCY92DF50A", f"serial: {r6['device'].get('serial_number')}"
assert r6["totals"].get("grand_total") == 5809.0, f"grand_total: {r6['totals'].get('grand_total')}"
assert len(r6["items"]) >= 2, f"Expected at least 2 items, got {len(r6['items'])}"

print("\n✅ All assertions passed for Dot Com Systems layout!")

# ── Test 7: Kerala SC — single-amount items, CGST/SGST separate rows ─────────
print("\n=== Test 7: Kerala SC Layout (Vishnu / VADAKARA style) ===")

KERALA_TEXT = textwrap.dedent("""\
    SAMSUNG AUTHORISED SERVICE CENTRE
    GALAXY WORD
    Perinthalmanna, Malappuram, Kerala
    Ph: 9946035665
    GSTIN: 32DDFPP9875P1ZJ

    DATE: 30.03.2026

    To
    VISHNU
    VADAKARA
    MOB: 9946035665

    Sub: Repair of your Handset Model No. SM-A366EZAJINS, Serial No. RZCY417HNQN, IMEI No. 357178223829535

    Claim No. 4432100001

    Sl  Part Code         Part Description         Amount (Rs.)
    1   GH82-38489A       DISPLAY ASSEMBLY          7,650.00
    2   GH81-27932A       ADHESIVE KIT                109.91

    Sub Total                                        7759.91
    CGST 9%                                           698.39
    SGST 9%                                           581.61
    Grand Total                                      9039.91
""")

_mod._ocr_extract = lambda *a, **kw: KERALA_TEXT
r7 = parse_samsung_repair_estimate("fake7.pdf")
_mod._ocr_extract = _orig_ocr

print(f"  detected      : {r7.get('detected')}")
print(f"  customer      : {r7['customer'].get('name')}")
print(f"  customer_addr : {r7['customer'].get('address')}")
print(f"  model         : {r7['device'].get('model_number')}")
print(f"  serial        : {r7['device'].get('serial_number')}")
print(f"  imei          : {r7['device'].get('imei')}")
print(f"  claim_no      : {r7['document_info'].get('claim_no')}")
print(f"  items count   : {len(r7['items'])}")
for it in r7['items']:
    print(f"    [{it['sno']}] {it.get('part_code')} → ₹{it['total_amount']}  | {it['description'][:30]}")
tot7 = r7['totals']
print(f"  parts_total   : ₹{tot7.get('parts_total')}")
print(f"  cgst          : ₹{tot7.get('cgst')}")
print(f"  sgst          : ₹{tot7.get('sgst')}")
print(f"  total_gst     : ₹{tot7.get('total_gst')}")
print(f"  grand_total   : ₹{tot7.get('grand_total')}")

assert r7.get("detected") is True
assert r7["device"].get("model_number") == "SM-A366EZAJINS", f"model: {r7['device'].get('model_number')}"
assert r7["device"].get("serial_number") == "RZCY417HNQN", f"serial: {r7['device'].get('serial_number')}"
assert r7["device"].get("imei") == "357178223829535", f"imei: {r7['device'].get('imei')}"
assert r7["customer"].get("name") == "VISHNU", f"customer: {r7['customer'].get('name')}"
assert r7["totals"].get("grand_total") == 9039.91, f"grand_total: {r7['totals'].get('grand_total')}"
assert len(r7["items"]) >= 1, f"Expected at least 1 item, got {len(r7['items'])}"
assert r7["totals"].get("parts_total") is not None, "parts_total should not be null"
assert r7["totals"].get("cgst") is not None, f"cgst should not be null"
assert r7["totals"].get("sgst") is not None, f"sgst should not be null"
sc_name7 = r7["service_center"].get("name", "")
print(f"  sc_name       : {sc_name7}")
assert sc_name7 != "SAMSUNG AUTHORISED SERVICE CENTRE", f"SC name still generic: {sc_name7}"

print("\n✅ All assertions passed for Kerala SC layout!")


# ── Test 8: SVC ASSY SMT-OCTA columnar format (user-reported failure) ─────────
print("\n=== Test 8: SVC ASSY SMT-OCTA Columnar Table Format ===")

SVC_ASSY_TEXT = textwrap.dedent("""\
    SAMSUNG AUTHORISED SERVICE CENTRE
    XCELL MOBILE CARE
    VADAKKEPUTRATH BLDG, NH BYPASS, MALAPPURAM
    GSTIN: 32BQFPM4123K1ZU   PH: 9946035665

    DATE: 07.04.2026

    To
    ARUN KUMAR
    KOZHIKODE
    MOB: 9876543210

    Sub: Repair of SM-A366EZAJINS SL.NO RZCY417HNQN IMEI 357178223829535

    Claim No. 4432200001

    No  Part Code       Qty  Price     Total Amount
    1   GH82-36841B     SVC ASSY SMT-OCTA(SVC/E/ZA),SM-A36   1   5971.99   5971.99
    2   GH98-50575B     ASSY COVER-BACK GLASS_KOR_ZA;         1   1338.95   1338.95

    Parts Total                                               7310.94
    Labour Charge                                               550.00
    CGST 9%                                                     348.82
    SGST 9%                                                     348.82
    Grand Total                                               8558.58
""")

_mod._ocr_extract = lambda *a, **kw: SVC_ASSY_TEXT
r8 = parse_samsung_repair_estimate("fake8.pdf")
_mod._ocr_extract = _orig_ocr

print(f"  detected      : {r8.get('detected')}")
print(f"  model         : {r8['device'].get('model_number')}")
print(f"  serial        : {r8['device'].get('serial_number')}")
print(f"  imei          : {r8['device'].get('imei')}")
print(f"  items count   : {len(r8['items'])}")
for it in r8['items']:
    print(f"    [{it['sno']}] {it.get('part_code')} → ₹{it['total_amount']} | {it['description'][:40]}")
tot8 = r8['totals']
print(f"  parts_total   : ₹{tot8.get('parts_total')}")
print(f"  labour        : ₹{tot8.get('labour_charges')}")
print(f"  cgst          : ₹{tot8.get('cgst')}")
print(f"  sgst          : ₹{tot8.get('sgst')}")
print(f"  grand_total   : ₹{tot8.get('grand_total')}")

assert r8.get("detected") is True
assert r8["device"].get("serial_number") == "RZCY417HNQN", f"serial: {r8['device'].get('serial_number')}"
assert len(r8["items"]) >= 2, f"Expected ≥2 items, got {len(r8['items'])}"
pc_codes = [it.get("part_code") for it in r8["items"]]
assert "GH82-36841B" in pc_codes, f"GH82-36841B not found in items: {pc_codes}"
assert "GH98-50575B" in pc_codes, f"GH98-50575B not found in items: {pc_codes}"
# Total amounts must be right
totals_found = {it["part_code"]: it["total_amount"] for it in r8["items"] if it.get("part_code")}
assert totals_found.get("GH82-36841B") == 5971.99, f"GH82-36841B total: {totals_found.get('GH82-36841B')}"
assert totals_found.get("GH98-50575B") == 1338.95, f"GH98-50575B total: {totals_found.get('GH98-50575B')}"
assert tot8.get("grand_total") == 8558.58, f"grand_total: {tot8.get('grand_total')}"
assert tot8.get("cgst") is not None, "cgst should not be null"

print("\n✅ All assertions passed for SVC ASSY SMT-OCTA format!")


print("\n" + "="*50)
print("  ALL TESTS PASSED ✅")
print("="*50)
