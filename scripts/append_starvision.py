import json
from pathlib import Path

file_path = str(Path(__file__).resolve().parents[1] / "app" / "repair_estimate" / "samsung_templates.json")

with open(file_path, "r", encoding="utf-8") as f:
    templates = json.load(f)

new_templates = [
    {
        "id": "STAR_VISION",
        "keywords": ["STAR VISION", "STAP VISION", "10AMDPA7797H225"],
        "service_center_name": "STAR VISION",
        "grand_total_regex": "repair\\s*cost.*?([\\d,\.]+)[\\s\\|]*$",
        "model_regex": "Sub;\\s*Estimate\\s+of\\s+repair\\s*:-\\s*([A-Z0-9-]+)|Modet\\s+No-\\s*([A-Z0-9-]+)"
    }
]

existing_ids = {t["id"] for t in templates}

for nt in new_templates:
    if nt["id"] not in existing_ids:
        templates.append(nt)

with open(file_path, "w", encoding="utf-8") as f:
    json.dump(templates, f, indent=4)

print("Appended STAR_VISION template.")
