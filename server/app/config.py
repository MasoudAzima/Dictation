import os
from dotenv import load_dotenv

load_dotenv()


def _int(name, default):
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"Invalid integer for {name}: {raw!r}") from None


def _norm_device(value):
    device = str(value or "auto").strip().lower()
    return "cuda" if device == "gpu" else device or "auto"


MODEL_NAME = os.getenv("WHISPER_MODEL", "large-v3").strip()
# cpu | cuda | auto (gpu is accepted as an alias for cuda). Default auto:
# a CPU-only host must not die on its first request with cuda/float16.
DEVICE = _norm_device(os.getenv("WHISPER_DEVICE", "auto"))
# Legacy single compute override (WHISPER_COMPUTE). Device-specific values
# win over it; in auto mode an unsupported legacy value is adjusted to the
# device default and reported, never silently kept. Empty = device default.
COMPUTE = os.getenv("WHISPER_COMPUTE", "").strip() or None
CPU_COMPUTE = os.getenv("WHISPER_CPU_COMPUTE", "").strip() or None
GPU_COMPUTE = os.getenv("WHISPER_GPU_COMPUTE", "").strip() or None
CPU_THREADS = _int("WHISPER_CPU_THREADS", 0)            # 0 = half the logical cores
CPU_WORKERS = _int("WHISPER_CPU_WORKERS", 1)
GPU_DEVICE_INDEX = _int("WHISPER_GPU_DEVICE_INDEX", 0)
LANGUAGE = os.getenv("LANGUAGE", "fa").strip()
INITIAL_PROMPT = os.getenv("INITIAL_PROMPT", "").strip()
HOTWORDS = os.getenv("HOTWORDS", "").strip() or None

MAX_UPLOAD_BYTES = _int("MAX_UPLOAD_MB", 25) * 1024 * 1024
MAX_AUDIO_SEC = _int("MAX_AUDIO_SEC", 120)
MAX_QUEUE = _int("MAX_QUEUE", 8)                 # admitted requests: active + waiting
DEFAULT_RATE_PER_MIN = _int("DEFAULT_RATE_PER_MIN", 30)

DB_PATH = os.getenv("DB_PATH", "stt.db").strip()
TERMS_FILE = os.getenv("TERMS_FILE", "terms.txt").strip()
PRELOAD_MODEL = os.getenv("PRELOAD_MODEL", "1").strip() == "1"
API_VERSION = "1.0.0"
