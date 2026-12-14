import os, time, uuid, tempfile, logging, threading
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import config, db
from .auth import authenticate
from .corrector import TermCorrector
from .engine import FasterWhisperEngine
from .errors import ApiError

# PRIVACY: log metadata only. NEVER log transcript text or audio.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("stt")

engine = FasterWhisperEngine()
_wlock = threading.Lock()
# Preserve the existing capacity limit (active + waiting requests).
_inflight = 0
_active = False
corrector = TermCorrector(config.TERMS_FILE)


def get_model():
    return engine.get_model()


def probe_duration(path: str):
    """Measure decoded audio, including recordings without container duration."""
    import av
    with av.open(path) as c:
        duration = 0.0
        if not c.streams.audio:
            raise ValueError("No audio stream")
        for frame in c.decode(audio=0):
            duration += frame.samples / frame.sample_rate
            if duration > config.MAX_AUDIO_SEC:
                return duration
        if duration == 0:
            raise ValueError("No decoded audio")
        return duration


def run_transcribe(path: str, language: Optional[str] = None):
    return engine.transcribe(path, language)


@asynccontextmanager
async def lifespan(app):
    try:
        if config.PRELOAD_MODEL:
            get_model()
        yield
    finally:
        engine.shutdown()


app = FastAPI(title="HIS Speech-to-Text API", version=config.API_VERSION, lifespan=lifespan)


@app.middleware("http")
async def request_id_mw(request: Request, call_next):
    request.state.request_id = uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers["X-Request-Id"] = request.state.request_id
    response.headers["Cache-Control"] = "no-store"
    return response


def _err(request, status, code, message, headers=None):
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message,
                           "request_id": getattr(request.state, "request_id", None)}},
        headers=headers or {},
    )


@app.exception_handler(ApiError)
async def api_error_handler(request, exc: ApiError):
    return _err(request, exc.status, exc.code, exc.message, exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_handler(request, exc):
    return _err(request, 400, "invalid_request", "Invalid request: send multipart/form-data with a 'file' field")


@app.get("/v1/health")
def health():
    with _wlock:
        waiting = max(0, _inflight - engine.active_count)
    info = engine.get_device_info()
    # `device` stays the configured value (existing contract); the additive
    # `device_active` field reports the device the model actually runs on.
    return {"status": "ok", "version": config.API_VERSION, "model": info["model"],
            "device": info["device_configured"], "device_configured": info["device_configured"],
            "device_active": info["device_active"], "device_reason": info["device_reason"],
            "compute_type": info["compute_type"], "engine": info["engine"],
            "model_loaded": info["model_loaded"], "queue": waiting}


@app.post("/v1/transcribe")
def transcribe(
    request: Request,
    file: UploadFile = File(...),
    language: Optional[str] = Form(None),
    apply_corrections: bool = Form(True),
    authorization: str = Header(default=""),
):
    global _inflight, _active
    t0 = time.time()
    key = authenticate(authorization)
    status, nbytes, dur, path = 200, 0, None, None
    try:
        data = file.file.read(config.MAX_UPLOAD_BYTES + 1)
        nbytes = len(data)
        if nbytes == 0:
            raise ApiError(400, "invalid_request", "Empty file")
        if nbytes > config.MAX_UPLOAD_BYTES:
            raise ApiError(413, "payload_too_large",
                           f"File exceeds {config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB")

        with tempfile.NamedTemporaryFile(delete=False, suffix=".audio") as tmp:
            path = tmp.name
            tmp.write(data)
        del data

        try:
            dur = probe_duration(path)
        except Exception:
            raise ApiError(415, "unsupported_audio", "Audio could not be decoded (use WAV 16kHz mono)")
        if dur and dur > config.MAX_AUDIO_SEC:
            raise ApiError(422, "audio_too_long",
                           f"Audio longer than {config.MAX_AUDIO_SEC}s; split it into smaller parts")

        with _wlock:
            if _inflight >= config.MAX_QUEUE:
                raise ApiError(503, "server_busy", "Server is busy, retry shortly",
                               headers={"Retry-After": "5"})
            _inflight += 1
        try:
            # Concurrency is bounded inside the engine (1 on GPU, WHISPER_CPU_WORKERS on CPU);
            # health reports the engine's active count, so waiting = admitted - active.
            raw, real_dur, lang = run_transcribe(path, language)
        finally:
            with _wlock:
                _inflight -= 1

        dur = real_dur or dur
        text = corrector.apply(raw) if apply_corrections else raw
        latency_ms = int((time.time() - t0) * 1000)
        log.info("ok key=%s audio=%.1fs bytes=%d latency=%dms", key["name"], dur or 0, nbytes, latency_ms)
        return {"text": text, "raw_text": raw, "language": lang,
                "duration_sec": round(dur or 0, 1), "latency_ms": latency_ms,
                "request_id": request.state.request_id}
    except ApiError as e:
        status = e.status
        raise
    except Exception as exc:
        status = 500
        # Exception messages may include decoded content or user-controlled input.
        log.error("transcribe failed error_type=%s", type(exc).__name__)
        raise ApiError(500, "internal_error", "Transcription failed")
    finally:
        if path and os.path.exists(path):
            os.remove(path)
        db.log_usage(key["id"], dur, nbytes, int((time.time() - t0) * 1000), status)
