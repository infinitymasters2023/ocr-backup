from pydantic import BaseModel, HttpUrl

class OcrRequest(BaseModel):
    fileUrl: HttpUrl


# from pydantic import BaseModel, HttpUrl, validator
# from typing import Optional

# class OcrRequest(BaseModel):
#     fileUrl: HttpUrl
#     ticketno: str
#     documentname: Optional[str] = None

#     @validator("documentname")
#     def validate_documentname(cls, v):
#         if v is None:
#             return v  # allow missing

#         allowed = {"cheque", "barcode", "invoice"}
#         if v.lower() not in allowed:
#             raise ValueError(f"documentname must be one of {allowed}")
#         return v.lower()

#     @validator("ticketno")
#     def validate_ticketno(cls, v):
#         if not v or len(v.strip()) < 5:
#             raise ValueError("ticketno looks invalid")
#         return v.strip()
