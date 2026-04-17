# EasyOCR & Light Mode Documentation

This project now supports multiple OCR engines to ensure stability on systems where **PaddleOCR** causes performance issues.

## OCR Engines Comparison

| Engine | Weight | Accuracy | Setup |
| :--- | :--- | :--- | :--- |
| **Tesseract** | 🟢 Lightest | Medium | Requires `tesseract.exe` installation. |
| **EasyOCR** | 🟡 Medium | High | Pure Python (pip install), downloads models (~100MB). |
| **PaddleOCR** | 🔴 Heavy | Highest | Requires PaddlePaddle, heavy CPU/RAM usage. |

## How to Configure

You can switch engines using the `OCR_ENGINE` environment variable.

### 1. Using EasyOCR (Recommended for Reliability)
To use EasyOCR as your primary algorithm, set:
```bash
set OCR_ENGINE=easyocr
```
*Note: The first run will download models. This is normal.*

### 2. Using Tesseract (Fastest/Lightest)
To use Tesseract, ensure it's installed and set:
```bash
set OCR_ENGINE=tesseract
```

### 3. Avoiding PaddleOCR Entirely
If you want to ensure PaddleOCR is never even attempted (to prevent hangs), set:
```bash
set OCR_SKIP_HEAVY=1
```

## Implementation Details

The dispatch logic in `app/ocr_engine.py` follows this priority by default:
1.  **Tesseract**: Quick pass to check quality.
2.  **EasyOCR**: Full extraction if Tesseract fails quality gate.
3.  **PaddleOCR**: Last resort (skipped if `OCR_SKIP_HEAVY=1`).

## Troubleshooting

### EasyOCR hangs on first run
EasyOCR needs to download language models on its first execution. This usually takes 1-2 minutes depending on your internet speed. Subsequent runs will be fast.

### Tesseract not found
Ensure Tesseract is installed at `C:\Program Files\Tesseract-OCR\tesseract.exe` or added to your System PATH.
