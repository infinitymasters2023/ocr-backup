import requests
import tempfile
import os


def download_file(url: str) -> str:
    """
    Downloads a file from URL and returns local temp filename
    """

    response = requests.get(url, timeout=30)
    response.raise_for_status()

    # get extension if possible
    ext = os.path.splitext(url)[-1] 
    if len(ext) > 5 or not ext:
        ext = ".jpg"

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)

    tmp.write(response.content)
    tmp.close()

    return tmp.name
