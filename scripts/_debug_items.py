import re, textwrap, sys
sys.path.insert(0, r'c:\Users\techm\Desktop\Nikhil\text ocr python\python-text-ocr')
from app.repair_estimate.samsung_repair import _PART_CODE_PAT, _parse_item_line_amounts

line1 = "    1   GH82-36841B     SVC ASSY SMT-OCTA(SVC/E/ZA),SM-A36   1   5971.99   5971.99"
line2 = "    2   GH98-50575B     ASSY COVER-BACK GLASS_KOR_ZA;         1   1338.95   1338.95"

for line in [line1, line2]:
    print("INPUT:", repr(line))
    # Find part code
    for m in _PART_CODE_PAT.finditer(line.upper()):
        pc = m.group(1).strip()
        after_pc = line[m.end():]
        print(f"  PC found: {pc!r}")
        print(f"  after_pc: {after_pc!r}")
        # Strict decimal amounts
        strict = re.findall(r'\b(\d{1,3}(?:,\d{3})*\.\d{2})\b', after_pc)
        print(f"  strict decimals: {strict}")
        u, cg, sg, tot = _parse_item_line_amounts(after_pc)
        print(f"  => unit={u}, cgst={cg}, sgst={sg}, total={tot}")
    print()
