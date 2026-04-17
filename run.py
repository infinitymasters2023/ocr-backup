import os
import sys

# Show logs immediately in terminal / Cursor (no silent multi-minute gap)
os.environ.setdefault("PYTHONUNBUFFERED", "1")
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except Exception:
        pass

# -----------------------------------------------
# Must be set BEFORE any paddle/paddleocr import
# -----------------------------------------------
# os.environ["FLAGS_use_mkldnn"]        = "0"
os.environ["FLAGS_call_stack_level"]  = "2"   # cleaner paddle error traces
os.environ["PYTHONIOENCODING"]        = "utf-8"
# Faster startup: skip Paddle "checking connectivity to model hosters" delay
os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

# -----------------------------------------------
# Ensure project root is always on the path
# -----------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# -----------------------------------------------
# Server (do NOT `import app.main` here — that loads PaddleOCR twice)
# -----------------------------------------------
import socket

import uvicorn


def _port_is_free(host: str, port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


def _resolve_port(host: str) -> int | None:
    """
    Prefer API_PORT / PORT if set AND free; otherwise scan 5084, 5085, 5086, 8000.
    (Avoid exiting when env repeats a busy default like 5084.)
    """
    env_port = os.environ.get("API_PORT") or os.environ.get("PORT")
    if env_port is not None and str(env_port).strip():
        p = int(env_port)
        if _port_is_free(host, p):
            return p
    for p in (
        5084, 5085, 5086, 5087, 5088, 5089,
        8000, 8001, 8080, 8888, 3000, 5000,
    ):
        if _port_is_free(host, p):
            return p
    return None


# -----------------------------------------------
# Entry point
# -----------------------------------------------
if __name__ == "__main__":
    _host = os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1"
    _port = _resolve_port(_host)
    if _port is None:
        print(
            "\n>>> ERROR: No free port found (tried 5084–5089, 8000, 8001, 8080, …).\n"
            ">>> Close other servers or set API_PORT to a free port.\n",
            flush=True,
        )
        sys.exit(1)
    if not _port_is_free(_host, _port):
        print(
            f"\n>>> ERROR: Port {_port} is already in use on {_host}.\n"
            ">>> Run free_port_5084.bat or set API_PORT to another port.\n",
            flush=True,
        )
        sys.exit(1)

    print(
        "\n>>> Starting API…\n"
        f">>> Swagger UI: http://{_host}:{_port}/docs\n"
        f">>> Using host={_host!r} port={_port}\n",
        flush=True,
    )
    print(
        ">>> Next: uvicorn loads app.main (PaddleOCR + models). "
        "This often takes 1–3 minutes with little or no output — not frozen.\n",
        flush=True,
    )
    uvicorn.run(
        "app.main:app",       # string form works better with uvicorn internals
        host=_host,
        port=_port,
        reload=False,         # keep False — reload breaks PaddleOCR singleton
        workers=1,            # keep 1 — PaddleOCR is not multiprocess-safe
        log_level="info",
    )