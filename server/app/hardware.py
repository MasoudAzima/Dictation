"""Host hardware facts, probed without importing the inference engine.

Every probe is defensive: no function here raises. "Unknown" is reported as
None, never guessed, so callers can distinguish "no GPU" from "not checked".
CUDA probes are only called when a GPU path is actually being evaluated.
"""
import logging
import os
import platform
import subprocess
import time

log = logging.getLogger("stt.hardware")

_nvidia_cache = {"at": 0.0, "value": None}
_NVIDIA_TTL_SEC = 5.0


def cuda() -> dict:
    """Probe CUDA usability. Initialises the CUDA driver check, so GPU paths only."""
    try:
        import ctranslate2
        count = int(ctranslate2.get_cuda_device_count())
    except Exception as exc:  # missing libs, driver mismatch, no wheel
        return {"available": False, "device_count": 0, "compute_types": [],
                "reason": f"CUDA unavailable ({type(exc).__name__})"}
    if count <= 0:
        return {"available": False, "device_count": 0, "compute_types": [],
                "reason": "CUDA reports no devices"}
    try:
        types = sorted(ctranslate2.get_supported_compute_types("cuda"))
    except Exception as exc:
        return {"available": False, "device_count": count, "compute_types": [],
                "reason": f"CUDA device found but compute types unavailable ({type(exc).__name__})"}
    if not types:
        return {"available": False, "device_count": count, "compute_types": [],
                "reason": "CUDA device found but no supported compute type"}
    return {"available": True, "device_count": count, "compute_types": types,
            "reason": f"CUDA ready on {count} device(s)"}


def cpu_compute_types() -> list:
    try:
        import ctranslate2
        return sorted(ctranslate2.get_supported_compute_types("cpu"))
    except Exception:
        return ["int8", "float32"]  # ctranslate2 baseline on any x86/ARM CPU


def cpu_threads_default() -> int:
    return max(1, (os.cpu_count() or 4) // 2)


def gpu_devices() -> list:
    """Per-GPU name/memory/utilisation from the driver CLI (no extra dependency)."""
    now = time.monotonic()
    if now - _nvidia_cache["at"] < _NVIDIA_TTL_SEC:
        return _nvidia_cache["value"]
    devices = None
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=index,name,memory.total,memory.used,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout
        devices = []
        for line in out.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 5:
                continue
            devices.append({
                "index": int(parts[0]), "name": parts[1],
                "memory_total_mb": _num(parts[2]), "memory_used_mb": _num(parts[3]),
                "utilization_pct": _num(parts[4]),
            })
    except Exception as exc:  # no driver, no permission, no binary
        log.debug("nvidia-smi unavailable: %s", type(exc).__name__)
    _nvidia_cache.update(at=now, value=devices)
    return devices


def _num(text):
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def memory() -> dict:
    """Total and available RAM in MB (no psutil)."""
    try:
        if os.name == "nt":
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _Status()
            status.dwLength = ctypes.sizeof(_Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return {"total_mb": status.ullTotalPhys // 1048576,
                        "available_mb": status.ullAvailPhys // 1048576}
        else:
            page = os.sysconf("SC_PAGE_SIZE")
            return {"total_mb": page * os.sysconf("SC_PHYS_PAGES") // 1048576,
                    "available_mb": page * os.sysconf("SC_AVPHYS_PAGES") // 1048576}
    except Exception:
        pass
    return {"total_mb": None, "available_mb": None}


def cpu() -> dict:
    model = platform.processor() or platform.machine()
    if os.name == "nt":
        try:  # ProcessorNameString has the brand; platform.processor() is generic.
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                model = winreg.QueryValueEx(key, "ProcessorNameString")[0]
        except Exception:
            model = os.environ.get("PROCESSOR_IDENTIFIER") or model
    return {"model": str(model).strip(), "cores": os.cpu_count()}


def summary() -> dict:
    """Host facts for the admin CLI. CUDA is probed separately (engine/hardware.cuda)."""
    return {"cpu": cpu(), "memory": memory(), "gpu": gpu_devices()}
