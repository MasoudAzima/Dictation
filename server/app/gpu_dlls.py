"""Make the CUDA/cuDNN DLLs shipped by pip wheels visible to ctranslate2 on Windows.

`pip install nvidia-cublas-cu12 nvidia-cudnn-cu12` drops the DLLs inside
site-packages/nvidia/<lib>/bin, which Windows does not search by default.
On Linux this is a no-op (the wheels install into the normal loader path).
"""
import os
import site
import sys


_dll_handles = {}


def _candidate_dirs():
    try:
        roots = site.getsitepackages() + [site.getusersitepackages()]
    except Exception:  # pragma: no cover - defensive
        roots = []
    # venv layouts: <venv>/Lib/site-packages is already covered by getsitepackages()
    for root in roots:
        nvidia = os.path.join(root, "nvidia")
        if not os.path.isdir(nvidia):
            continue
        for lib in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc"):
            for sub in ("bin", "lib"):
                d = os.path.join(nvidia, lib, sub)
                if os.path.isdir(d):
                    yield d


def ensure_gpu_dlls() -> None:
    """Add pip-provided CUDA DLL directories to the search path (Windows only)."""
    if sys.platform != "win32":
        return
    added = []
    for d in _candidate_dirs():
        if d in added:
            continue
        added.append(d)
        try:
            if d not in _dll_handles:
                # Closing this handle removes the directory from the DLL search path.
                _dll_handles[d] = os.add_dll_directory(d)
        except (OSError, AttributeError):  # pragma: no cover - old Python
            pass
    if added:
        current = os.environ.get("PATH", "").split(os.pathsep)
        os.environ["PATH"] = os.pathsep.join(added + [d for d in current if d not in added])
