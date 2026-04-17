from pydantic import BaseModel


class OcrRequest(BaseModel):
    fileUrl: str
