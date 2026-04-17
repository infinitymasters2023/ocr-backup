import json
import os
from pathlib import Path

file_path = str(Path(__file__).resolve().parents[1] / "app" / "repair_estimate" / "samsung_templates.json")

with open(file_path, "r", encoding="utf-8") as f:
    templates = json.load(f)

new_templates = [
    {
        "id": "GALAXY_WORD",
        "keywords": ["GALAXY WORD", "TIMAT E NEER REPORT"],
        "service_center_name": "SAMSUNG AUTHORISED SERVICE CENTRE",
        "customer_name_regex": "DATE:[\\d-]+\\n([A-Z\\s]+)PH:",
        "model_regex": "Mode[lI]\\s*N[Oo][\\s.,]*([A-Z0-9-]{5,20})",
        "serial_regex": "Sena\\s*N[il]\\s*([A-Z0-9]{9,15})"
    },
    {
        "id": "INFINITY_ASSURANCE",
        "keywords": ["INFINITY ASSURANCE", "Infinity Assycance Solubans", "INFINITY ASSYCANCE SOLUBANS", "OTAADC147008"],
        "service_center_name": "Infinity Assurance Solutions",
        "grand_total_regex": "Teta[il]\\s*Arsen.*?\\s([\\d,]+(?:\\.\\d{2})?)[\\s]|Total\\s*Amount.*?([\\d,]+(?:\\.\\d{2})?)"
    }
]

existing_ids = {t["id"] for t in templates}

for nt in new_templates:
    if nt["id"] not in existing_ids:
        templates.append(nt)

with open(file_path, "w", encoding="utf-8") as f:
    json.dump(templates, f, indent=4)

print(f"Added {len([nt for nt in new_templates if nt['id'] not in existing_ids])} new templates to {file_path}")
