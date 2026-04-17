<div align="center">
  <h1>🌟 Intelligent Invoice & Repair Estimate Parser 🌟</h1>
  <p><b>High-Performance, Zero-AI, Native Layout-Aware OCR Extraction Engine</b></p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.12-blue?style=for-the-badge&logo=python" alt="Python" />
    <img src="https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi" alt="FastAPI" />
    <img src="https://img.shields.io/badge/PaddleOCR-High%20Speed-red?style=for-the-badge" alt="PaddleOCR" />
    <img src="https://img.shields.io/badge/License-MIT-green?style=for-the-badge" alt="License" />
  </p>
</div>

<br/>

## 📖 Overview

The **Intelligent Extraction Engine** is an enterprise-grade document parser specifically architected to process and meticulously structure complex Indian electronic repair estimates (Samsung, Oppo, etc.) and COI certificates. 

Unlike conventional pipelines relying on high-latency cloud AI services, this system achieves **100% data fidelity** independently via a localized runtime. It seamlessly marries **PaddleOCR (v3/PP-OCRv5)** optimizations, exceptionally fast PDF abstraction via **PyMuPDF**, and sophisticated layout-geometry "salvage heuristics."

### ✨ Why this is different
When OCR engines fail to render tables correctly, this engine doesn't break. Through multi-pass spatial alignment, **C-optimized fuzzy matching (RapidFuzz)**, and dynamic fallback pipelines, it reliably pulls part line-items and exact integer/decimal values straight out of completely shattered, noisy text outputs.

---

## ⚡ Core Features

- 🏎️ **Zero-Latency Native Processing**: 100% local OCR & Regex pipeline totally disconnected from cloud AI models. Guarantees supreme data privacy and lightning-fast turnaround.
- 📐 **Geospatial Row Salvaging**: If conventional layout headers are corrupted by glare or blur, the engine spatially aligns decimals/integers with isolated part codes to recreate destroyed tables perfectly.
- 🎯 **Advanced Fuzzy Remapping**: Built-in intelligence seamlessly catches typical OCR hallucinations (e.g., *8M* instead of *SM*, *O* instead of *0* in GSTINs, or chopped *GH82-* part codes).
- 🧬 **Dynamic Component Extraction**: Intelligently harvests complex fields such as:
  - Sub-Total, CGST, SGST, IGST, Labour Charges, & Service Tax
  - Document Numbers / Job Nos / Bill Nos / Complaint Nos
  - Service Center & Customer Identity (Name, Address, phone matching logic)
  - IMEI, Model variants, and serials (RZ, R9Z, RZCY, etc.).

---

## 🏗️ Architecture Flow

```mermaid
graph TD;
    A[Upload Image/PDF] --> B{PyMuPDF PDF Stream?};
    B -- Yes --> C[Native Text Alignment Extraction];
    B -- No --> D[PaddleOCR PP-OCRv5 Inference];
    
    C --> E((Unified Text Block));
    D --> E;
    
    E --> F[Template Identification & Brand Routing];
    F --> G[Regex Phase 1: Direct Matching];
    F --> H[Fuzzy Matching & String Correction];
    
    G --> I[Table Resolution Engine];
    H --> I;
    
    I --> J[Geometric Row Salvage Pipeline];
    J --> K[JSON Response Assembly];
```

---

## 🚀 Quick Start Guide

### 1. Installation

Ensure you have **Python 3.10+** (3.12 recommended). Clone the repository and setup your environment.

```bash
# Clone repository
git clone https://github.com/infinitymasters2023/python-text-ocr.git
cd python-text-ocr

# Setup virtual environment
python -m venv venv
venv\Scripts\activate  # Windows
source venv/bin/activate # Linux/Mac

# Install high-performance dependencies
pip install -r requirements.txt
```

### 2. Booting the API

The runtime server operates natively on Uvicorn & FastAPI. Run the backend directly using our hot-load runner:

```bash
python run.py
```
> **Note:** On first boot, PaddleOCR will download and locally cache necessary `.paddlex` vision models. 

<br/>

The Server runs on: `http://127.0.0.1:5084`. 
Visit `http://127.0.0.1:5084/docs` to view the beautiful interactive Swagger UI.

---

## 💻 Working with the Heuristics Engine

### Modifying Samsung Handlers `(samsung_repair.py)`
The script employs three powerful **Salvage Passes** to capture highly unpredictable line-item tables:
1. **Pass 1 (Part Codes):** Directly targets known structural signatures like `GH82`, `AD`, `BN` and captures contiguous text.
2. **Pass 2 (3-Dimensional Numbers):** Seeks purely numeric geometries on identical rows mapping strictly to (Price, Tax, Total), sidestepping missing labels.
3. **Pass 3 (Sparse Format):** A robust scanner to adapt for "description + integer" style receipts lacking detailed `.00` invoice conventions.

### Extending Brand Templates `(samsung_templates.json)`
Because each partner shop utilizes different aesthetic layouts, new center templates can be instantly registered inside the JSON manifest without altering core application logic:
```json
{
    "id": "I_WAVE_SYSTEMS",
    "keywords": ["I WAVE SYSTEMS", "KAYAMKULAM", "EST Form No"],
    "service_center_name": "I WAVE SYSTEMS",
    "customer_name_regex": "(?:To,\n)\\s*([A-Z][A-Z\\s.]{2,40})\\n"
}
```

---

## 🧪 Testing

A suite of highly sophisticated batch-testing scripts are available in the `/scripts` directory to audit extraction precision natively across `/temp` folders.

```bash
# Test all Samsung images inside the temp/ directory
python scripts/test_samsung_repair.py

# Test overall OCR extraction parameters
python check_ocr.py
```

---

## 🛡️ Best Practices & Maintainability
- **Do NOT introduce Deep Learning LLMs** to the main critical path. Keep dependencies zero-latency focused via C-based Regex matching.
- Periodically check the `failed_ocr_dump.txt` to identify layout edge cases that slip past spatial salvaging.
- Update `fuzzy_matcher.py` manually when Samsung/Oppo release entirely new `SM-` or `CPH` model prefix conventions.

<br>

<div align="center">
<i>Built to precision. Engineered for scale.</i>
</div>
