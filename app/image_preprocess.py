import cv2
import numpy as np
from PIL import Image
from typing import Union
import requests
from io import BytesIO
import os

def extract_header_block(input_data):
    pil_img = _load_image(input_data)

    img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]

    # Crop top 40% of document
    header = img[0:int(h * 0.4), 0:w]

    # Preprocess header for OCR
    gray = cv2.cvtColor(header, cv2.COLOR_BGR2GRAY)
    thresh = cv2.adaptiveThreshold(
        gray, 255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY,
        31, 10
    )

    header_pil = Image.fromarray(thresh).convert("RGB")
    return header_pil

def _load_image(input_data):
    # If already PIL
    if isinstance(input_data, Image.Image):
        return input_data.convert("RGB")

    # URL
    if isinstance(input_data, str) and input_data.startswith(("http://", "https://")):
        resp = requests.get(input_data, timeout=10)
        resp.raise_for_status()
        return Image.open(BytesIO(resp.content)).convert("RGB")

    # Local file
    if isinstance(input_data, str) and os.path.exists(input_data):
        return Image.open(input_data).convert("RGB")

    raise ValueError(f"Unsupported input type: {type(input_data)} → {input_data}")


def extract_lines_opencv(input_data):

    # ✅ THIS IS THE CRITICAL FIX
    # If already list of PIL images, just return it
    if isinstance(input_data, list):
        return input_data

    pil_img = _load_image(input_data)

    img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    thresh = cv2.adaptiveThreshold(
        gray, 255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY_INV,
        25, 15
    )

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (60, 3))
    dilated = cv2.dilate(thresh, kernel, iterations=2)

    contours, _ = cv2.findContours(
        dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )

    line_images = []

    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)

        if h < 15 or w < 100:
            continue

        crop = img[y:y+h, x:x+w]
        pil_crop = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)).convert("RGB")

        line_images.append((y, pil_crop))

    line_images.sort(key=lambda x: x[0])

    return [img for _, img in line_images]


# def preprocess_image(input_data):
#     return extract_lines_opencv(input_data)
def preprocess_image(input_data):
    # Get header as one block
    header_img = extract_header_block(input_data)

    # Get normal line segments
    line_imgs = extract_lines_opencv(input_data)

    # IMPORTANT: header first
    return [header_img] + line_imgs
