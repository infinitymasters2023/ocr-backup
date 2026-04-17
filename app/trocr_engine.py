from transformers import TrOCRProcessor, VisionEncoderDecoderModel
from PIL import Image
import torch
import cv2
import numpy as np

processor = TrOCRProcessor.from_pretrained(
    "microsoft/trocr-small-printed",
    use_fast=False
)

model = VisionEncoderDecoderModel.from_pretrained("microsoft/trocr-small-printed")
device = "cuda" if torch.cuda.is_available() else "cpu"
model.to(device)

def preprocess_pil(img: Image.Image):
    cv_img = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    cv_img = cv2.resize(cv_img, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)

    gray = cv2.cvtColor(cv_img, cv2.COLOR_BGR2GRAY)

    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)

    return Image.fromarray(enhanced)

def run_trocr(img: Image.Image):
    pixel_values = processor(images=img, return_tensors="pt").pixel_values.to(device)

    ids = model.generate(
        pixel_values,
        num_beams=2,
        max_length=128
    )

    return processor.batch_decode(ids, skip_special_tokens=True)[0]
