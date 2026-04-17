from transformers import TrOCRProcessor, VisionEncoderDecoderModel
from PIL import Image

print("Loading model...")
processor = TrOCRProcessor.from_pretrained("microsoft/trocr-base-printed")
model = VisionEncoderDecoderModel.from_pretrained("microsoft/trocr-base-printed")

print("Loading image...")
img = Image.open("temp_5059958aeb8343e69988696b82c38643.jpg").convert("RGB")

print("Running OCR...")
pixel_values = processor(images=img, return_tensors="pt").pixel_values
ids = model.generate(pixel_values, max_length=256)
text = processor.batch_decode(ids, skip_special_tokens=True)[0]

print("\nOCR OUTPUT:")
print(text)
