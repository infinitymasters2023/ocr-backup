from fastapi import APIRouter, UploadFile, File, HTTPException, Query
import os
import shutil
import traceback
import uuid
import subprocess
import asyncio
from concurrent.futures import ThreadPoolExecutor

from app.whisper_service import whisper_model

router = APIRouter()
executor = ThreadPoolExecutor(max_workers=2)


def transcribe_audio(path: str, lang: str):
    """Get original language text"""
    segs, info = whisper_model.transcribe(
        path,
        language=lang if lang else None,
        task="transcribe",
        beam_size=1,
        vad_filter=True,
        without_timestamps=True,
        condition_on_previous_text=False,
    )
    return " ".join([s.text for s in segs]).strip(), info


def translate_audio(path: str, lang: str):
    """Get English translated text"""
    segs, _ = whisper_model.transcribe(
        path,
        language=lang if lang else None,
        task="translate",
        beam_size=1,
        vad_filter=True,
        without_timestamps=True,
        condition_on_previous_text=False,
    )
    return " ".join([s.text for s in segs]).strip()


def process_audio(path: str, lang: str):
    """Run both tasks in parallel"""
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_original = pool.submit(transcribe_audio, path, lang)
        f_english  = pool.submit(translate_audio, path, lang)
        original_text, info = f_original.result()
        english_text        = f_english.result()
    return original_text, english_text, info


@router.post("/audio/translate")
async def read_audio(
    file: UploadFile = File(...),
    lang: str = Query(None)
):
    temp_path = None
    converted_path = None

    try:
        # Save uploaded file
        temp_path = f"temp_{uuid.uuid4()}"
        with open(temp_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # Convert to clean 16khz mono wav
        converted_path = f"conv_{uuid.uuid4()}.wav"
        subprocess.run([
            "ffmpeg",
            "-i", temp_path,
            "-ar", "16000",
            "-ac", "1",
            "-threads", "4",  # 🔥 faster ffmpeg conversion
            "-y",
            converted_path
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        if not os.path.exists(converted_path):
            raise HTTPException(status_code=500, detail="Audio conversion failed")

        # Run transcribe + translate in parallel (non-blocking)
        loop = asyncio.get_event_loop()
        original_text, english_text, info = await loop.run_in_executor(
            executor, process_audio, converted_path, lang
        )

        if not original_text and not english_text:
            raise HTTPException(status_code=400, detail="No speech detected")

        # If already English, no need to run translation sepa
        is_english = info.language == "en"

        return {
            "status": "success",
            "detected_language": info.language,
            "original_text": original_text,
            "english_text": original_text if is_english else english_text,
        }

    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

    finally:
        for path in [temp_path, converted_path]:
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass