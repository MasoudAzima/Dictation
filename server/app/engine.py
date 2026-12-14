"""Inference boundary: device resolution, engine lifecycle, transcription.

Three device notions are kept apart on purpose:
  configured  what the administrator asked for (cpu | cuda | auto)
  available   what hardware/CUDA actually offers (app.hardware)
  active      the device the loaded model really runs on (only after load)

Explicit cpu/cuda never falls back silently: an unusable request is a
configuration error at startup. Only `auto` may pick CPU, and it says why.
The existing faster-whisper model is preserved behind this interface; the
API layer talks to SpeechEngine, not to WhisperModel directly.
"""
import logging
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import config as _config
from . import hardware
from .gpu_dlls import ensure_gpu_dlls

log = logging.getLogger("stt.engine")

CPU_DEFAULT_COMPUTE = "int8"
GPU_DEFAULT_COMPUTE = "float16"
_DEVICES = ("cpu", "cuda", "auto")


class EngineConfigError(RuntimeError):
    """Bad device/compute/model settings. Raised before any model load."""


@dataclass(frozen=True)
class Resolution:
    configured: str
    device: str                 # device the model will run on once loaded
    compute_type: str
    reason: str
    cpu_threads: int
    cpu_workers: int
    gpu_index: int
    cuda: dict                  # probe result used for the decision
    cpu_compute_types: list


def normalize_device(value) -> str:
    device = str(value or "auto").strip().lower()
    return "cuda" if device == "gpu" else device or "auto"


def _pick_compute(device, supported, specific, legacy, default, *, adjust_legacy):
    chosen = specific or legacy
    if chosen and chosen in supported:
        return chosen, None
    if chosen and specific:
        raise EngineConfigError(
            f"Compute type '{chosen}' is not supported on {device} "
            f"(supported: {', '.join(supported) or 'none'})")
    if chosen and not adjust_legacy:
        raise EngineConfigError(
            f"WHISPER_COMPUTE='{chosen}' is not supported on {device} "
            f"(supported: {', '.join(supported) or 'none'}); "
            f"set WHISPER_{device.upper()}_COMPUTE or clear WHISPER_COMPUTE")
    if chosen:
        return default, (f"WHISPER_COMPUTE='{chosen}' is unsupported on {device}; "
                         f"using '{default}'")
    return default, None


def model_path_error(model_name):
    """Local model paths must exist; registry names (large-v3) are cache-managed."""
    name = str(model_name or "").strip()
    if not name:
        return "WHISPER_MODEL is empty"
    path = Path(name)
    looks_like_path = path.exists() or "/" in name or "\\" in name
    if not looks_like_path:
        return None
    if not path.exists():
        return f"WHISPER_MODEL path does not exist: {name}"
    if path.is_dir():
        missing = [f for f in ("model.bin", "config.json") if not (path / f).exists()]
        if missing:
            return f"WHISPER_MODEL directory {name} is missing: {', '.join(missing)}"
    return None


def resolve_device(settings, cuda_info, cpu_types, default_threads=None) -> Resolution:
    """Pure decision: configured + available -> device to load. Raises on bad config."""
    configured = normalize_device(getattr(settings, "DEVICE", "auto"))
    if configured not in _DEVICES:
        raise EngineConfigError(
            f"WHISPER_DEVICE must be cpu, cuda or auto (got '{configured}')")

    def _setting_int(name, default):
        value = getattr(settings, name, default)
        return default if value is None else int(value)

    threads = _setting_int("CPU_THREADS", 0)
    workers = _setting_int("CPU_WORKERS", 1)
    gpu_index = _setting_int("GPU_DEVICE_INDEX", 0)
    errors = []
    if threads < 0:
        errors.append("WHISPER_CPU_THREADS must be >= 0 (0 = auto)")
    if workers < 1:
        errors.append("WHISPER_CPU_WORKERS must be >= 1")
    if gpu_index < 0:
        errors.append("WHISPER_GPU_DEVICE_INDEX must be >= 0")
    if errors:
        raise EngineConfigError("; ".join(errors))

    legacy = getattr(settings, "COMPUTE", None) or None
    cpu_specific = getattr(settings, "CPU_COMPUTE", None) or None
    gpu_specific = getattr(settings, "GPU_COMPUTE", None) or None
    cpu_supported = list(cpu_types) or [CPU_DEFAULT_COMPUTE, "float32"]
    effective_threads = threads or (default_threads if default_threads is not None
                                     else hardware.cpu_threads_default())

    def cpu_resolution(reason):
        compute, note = _pick_compute("cpu", cpu_supported, cpu_specific, legacy,
                                      CPU_DEFAULT_COMPUTE, adjust_legacy=False)
        text = reason + (f"; {note}" if note else "")
        return Resolution(configured, "cpu", compute, text, effective_threads,
                          workers, gpu_index, cuda_info, cpu_supported)

    def cpu_resolution_auto(reason):
        compute, note = _pick_compute("cpu", cpu_supported, cpu_specific, legacy,
                                      CPU_DEFAULT_COMPUTE, adjust_legacy=True)
        text = reason + (f"; {note}" if note else "")
        return Resolution(configured, "cpu", compute, text, effective_threads,
                          workers, gpu_index, cuda_info, cpu_supported)

    def gpu_resolution(reason, *, adjust):
        supported = list(cuda_info.get("compute_types") or [])
        compute, note = _pick_compute("cuda", supported, gpu_specific, legacy,
                                      GPU_DEFAULT_COMPUTE, adjust_legacy=adjust)
        text = reason + (f"; {note}" if note else "")
        return Resolution(configured, "cuda", compute, text, 0, 1,
                          gpu_index, cuda_info, cpu_supported)

    if configured == "cpu":
        # Never touch CUDA in CPU mode: report availability as not probed.
        return cpu_resolution("CPU requested explicitly")

    cuda_reason = cuda_info.get("reason", "CUDA not probed")
    if configured == "cuda":
        if not cuda_info.get("available"):
            raise EngineConfigError(
                f"WHISPER_DEVICE=cuda requested but CUDA is unusable: {cuda_reason}. "
                "Install the GPU wheels/driver or select cpu/auto; "
                "the service will not silently fall back to CPU.")
        if gpu_index >= int(cuda_info.get("device_count") or 0):
            raise EngineConfigError(
                f"WHISPER_GPU_DEVICE_INDEX={gpu_index} out of range "
                f"({cuda_info.get('device_count')} CUDA device(s) detected)")
        return gpu_resolution("GPU requested explicitly", adjust=False)

    # auto: GPU only when the whole CUDA path checks out, otherwise CPU.
    if cuda_info.get("available") and gpu_index < int(cuda_info.get("device_count") or 0):
        return gpu_resolution(f"AUTO selected CUDA ({cuda_reason})", adjust=True)
    if cuda_info.get("available"):
        return cpu_resolution_auto(
            f"AUTO fell back to CPU: GPU index {gpu_index} out of range")
    return cpu_resolution_auto(f"AUTO fell back to CPU: {cuda_reason}")


class SpeechEngine(ABC):
    @abstractmethod
    def initialize(self):
        """Load the model (idempotent)."""

    @abstractmethod
    def transcribe(self, path, language=None):
        """Return (text, duration_sec, detected_language)."""

    @abstractmethod
    def get_device_info(self) -> dict:
        """Configured vs available vs active device facts (no probing)."""

    @abstractmethod
    def health_check(self) -> dict:
        """Loaded-model health without transcript/audio content."""

    @abstractmethod
    def shutdown(self):
        """Drop the loaded model so a restart picks up new settings."""


class FasterWhisperEngine(SpeechEngine):
    def __init__(self, settings=None, hardware_module=None, model_factory=None):
        self.settings = settings or _config
        self.hardware = hardware_module or hardware
        self._factory = model_factory
        self._model = None
        self._resolution = None
        self._loaded = False
        self._load_error = None
        self._load_seconds = None
        self._lock = threading.Lock()
        self._semaphore = threading.BoundedSemaphore(1)
        self._count_lock = threading.Lock()
        self._active_count = 0

    @property
    def active_count(self) -> int:
        with self._count_lock:
            return self._active_count

    # -- resolution ------------------------------------------------------
    def _resolve(self) -> Resolution:
        configured = normalize_device(getattr(self.settings, "DEVICE", "auto"))
        error = model_path_error(getattr(self.settings, "MODEL_NAME", ""))
        if error:
            raise EngineConfigError(error)
        if configured == "cpu":
            cuda_info = {"available": False, "device_count": 0, "compute_types": [],
                         "reason": "not probed (CPU mode)"}
        else:
            cuda_info = self.hardware.cuda()
        return resolve_device(self.settings, cuda_info,
                              self.hardware.cpu_compute_types(),
                              self.hardware.cpu_threads_default())

    def describe(self) -> dict:
        """Preflight for the admin CLI: probes hardware, loads nothing."""
        configured = normalize_device(getattr(self.settings, "DEVICE", "auto"))
        info = {"configured_device": configured, "device": configured,
                "active_device": None, "intended_device": None,
                "compute_type": None, "reason": None, "validation_errors": [],
                "model": getattr(self.settings, "MODEL_NAME", None),
                "loaded": False}
        try:
            resolution = self._resolve()
        except EngineConfigError as exc:
            info["validation_errors"].append(str(exc))
            info["cuda"] = ({"available": False, "device_count": 0, "compute_types": [],
                             "reason": "not probed (configuration invalid)"}
                            if configured == "cpu" else self.hardware.cuda())
            info["cpu_compute_types"] = self.hardware.cpu_compute_types()
            info["hardware"] = self.hardware.summary()
            return info
        info.update(intended_device=resolution.device, compute_type=resolution.compute_type,
                    reason=resolution.reason, cuda=resolution.cuda,
                    cpu_compute_types=resolution.cpu_compute_types,
                    cpu_threads=resolution.cpu_threads, cpu_workers=resolution.cpu_workers,
                    gpu_index=resolution.gpu_index, hardware=self.hardware.summary())
        return info

    # -- lifecycle -------------------------------------------------------
    def initialize(self):
        return self.get_model()

    def get_model(self):
        if self._loaded and self._model is not None:
            return self._model
        with self._lock:
            if self._loaded and self._model is not None:
                return self._model
            started = time.perf_counter()
            try:
                resolution = self._resolve()
                if resolution.device == "cuda":
                    ensure_gpu_dlls()  # before ctranslate2 loads (Windows wheels)
                factory = self._factory
                if factory is None:
                    from faster_whisper import WhisperModel
                    factory = WhisperModel
                kwargs = dict(device=resolution.device, compute_type=resolution.compute_type)
                if resolution.device == "cuda":
                    kwargs["device_index"] = resolution.gpu_index
                else:
                    kwargs.update(cpu_threads=resolution.cpu_threads,
                                  num_workers=resolution.cpu_workers)
                model = factory(self.settings.MODEL_NAME, **kwargs)
            except EngineConfigError:
                self._load_error = "EngineConfigError"
                raise
            except Exception as exc:  # driver/OOM/missing model: fail loudly, no fallback
                self._load_error = type(exc).__name__
                log.error("model load failed device=%s error_type=%s",
                          resolution.device if "resolution" in dir() else "unknown",
                          type(exc).__name__)
                raise EngineConfigError(
                    f"Model failed to load on {getattr(resolution, 'device', configured_device(self.settings))} "
                    f"({type(exc).__name__}); service will not fall back silently") from exc
            self._resolution = resolution
            self._model = model
            self._loaded = True
            self._load_error = None
            self._load_seconds = round(time.perf_counter() - started, 3)
            self._semaphore = threading.BoundedSemaphore(
                resolution.cpu_workers if resolution.device == "cpu" else 1)
            log.info("model loaded device=%s compute=%s load=%.1fs",
                     resolution.device, resolution.compute_type, self._load_seconds)
            return model

    def shutdown(self):
        with self._lock:
            self._model = None
            self._resolution = None
            self._loaded = False
            self._load_error = None
            self._load_seconds = None
            self._semaphore = threading.BoundedSemaphore(1)

    # -- inference -------------------------------------------------------
    def transcribe(self, path: str, language: Optional[str] = None, **options):
        model = self.get_model()
        # Benchmark-only overrides must stay explicit; production callers pass none.
        allowed = {"vad_filter", "beam_size", "condition_on_previous_text", "temperature"}
        unknown = set(options) - allowed
        if unknown:
            raise TypeError(f"Unsupported transcribe option(s): {', '.join(sorted(unknown))}")
        # Previous decoded text can reinforce hallucinations across windows.
        kwargs = dict(vad_filter=True,
                      language=language or self.settings.LANGUAGE,
                      condition_on_previous_text=False)
        kwargs.update(options)
        if self.settings.INITIAL_PROMPT:
            kwargs["initial_prompt"] = self.settings.INITIAL_PROMPT
        if self.settings.HOTWORDS:
            kwargs["hotwords"] = self.settings.HOTWORDS
        with self._semaphore:
            with self._count_lock:
                self._active_count += 1
            try:
                segments, info = model.transcribe(path, **kwargs)
                text = " ".join(s.text.strip() for s in segments).strip()
            finally:
                with self._count_lock:
                    self._active_count = max(0, self._active_count - 1)
        return text, info.duration, info.language

    # -- status ----------------------------------------------------------
    def get_device_info(self) -> dict:
        resolution = self._resolution
        model_name = str(getattr(self.settings, "MODEL_NAME", "") or "")
        return {
            "engine": "faster-whisper",
            # Basename only: a local path would leak server layout unauthenticated.
            "model": Path(model_name).name or model_name,
            "device_configured": normalize_device(getattr(self.settings, "DEVICE", "auto")),
            "device_active": resolution.device if (resolution and self._loaded) else None,
            "device_reason": (resolution.reason if resolution
                              else "inference model not loaded yet"),
            "compute_type": resolution.compute_type if resolution else None,
            "model_loaded": bool(self._loaded),
            "model_load_seconds": self._load_seconds,
            "cuda_available": (resolution.cuda.get("available")
                               if resolution and resolution.cuda.get("reason") != "not probed (CPU mode)"
                               else None),
        }

    def health_check(self) -> dict:
        return {"ok": self._load_error is None, "loaded": bool(self._loaded),
                "error_type": self._load_error}


def configured_device(settings) -> str:
    return normalize_device(getattr(settings, "DEVICE", "auto"))
