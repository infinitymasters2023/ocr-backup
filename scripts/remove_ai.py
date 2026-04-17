"""Remove AI fallback block from samsung_repair.py"""
import re
from pathlib import Path

path = Path(r'c:\Users\techm\Desktop\Nikhil\text ocr python\python-text-ocr\app\repair_estimate\samsung_repair.py')
content = path.read_text(encoding='utf-8')

# Remove the AI fallback section (handles both \r\n and \n)
pattern = re.compile(
    r'(\s*# [──\-]+ AI Fallback.*?'
    r'logger\.warning.*?\)\s*\n)',
    re.DOTALL
)

new_content, n = pattern.subn('', content)
if n > 0:
    path.write_text(new_content, encoding='utf-8')
    print(f'Removed {n} AI fallback block(s)')
else:
    # Try simpler removal: everything between result dict and designated_columns
    start_marker = '    # ── AI Fallback'
    end_marker = '    result["designated_columns"]'
    
    if start_marker in new_content:
        start_idx = new_content.index(start_marker)
        end_idx = new_content.index(end_marker)
        new_content = new_content[:start_idx] + '\n' + new_content[end_idx:]
        path.write_text(new_content, encoding='utf-8')
        print('Removed AI block (method 2)')
    else:
        print('AI block not found (may already be removed)')

# Verify
if 'extract_samsung_data_with_ai' in path.read_text(encoding='utf-8'):
    print('WARNING: AI reference still in file!')
else:
    print('Clean - no AI references in file')
