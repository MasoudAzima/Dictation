import os
import sys

from app import engine as engine_mod, gpu_dlls, main


def test_candidate_dirs_never_raises():
    dirs = list(gpu_dlls._candidate_dirs())
    assert all(os.path.isabs(d) for d in dirs)


def test_ensure_gpu_dlls_is_safe_to_call_twice():
    gpu_dlls.ensure_gpu_dlls()
    gpu_dlls.ensure_gpu_dlls()


def test_nvrtc_directory_is_discovered(tmp_path, monkeypatch):
    nvrtc = tmp_path / "nvidia" / "cuda_nvrtc" / "bin"
    nvrtc.mkdir(parents=True)
    monkeypatch.setattr(gpu_dlls.site, "getsitepackages", lambda: [str(tmp_path)])
    monkeypatch.setattr(gpu_dlls.site, "getusersitepackages", lambda: str(tmp_path))
    assert str(nvrtc) in gpu_dlls._candidate_dirs()


def test_dll_directory_handles_are_retained_and_path_is_stable(tmp_path, monkeypatch):
    directory = str(tmp_path)
    calls = []
    handle = object()

    def register(path):
        calls.append(path)
        return handle

    monkeypatch.setattr(gpu_dlls.sys, "platform", "win32")
    monkeypatch.setattr(gpu_dlls, "_candidate_dirs", lambda: [directory, directory])
    monkeypatch.setattr(gpu_dlls, "_dll_handles", {})
    monkeypatch.setattr(gpu_dlls.os, "add_dll_directory", register, raising=False)
    monkeypatch.setenv("PATH", "existing")
    gpu_dlls.ensure_gpu_dlls()
    gpu_dlls.ensure_gpu_dlls()
    assert calls == [directory]
    assert gpu_dlls._dll_handles[directory] is handle
    assert os.environ["PATH"].split(os.pathsep) == [directory, "existing"]


def test_get_model_prepares_gpu_dlls_first(monkeypatch):
    """The CUDA DLL directories must be registered before ctranslate2 loads."""
    calls = []

    monkeypatch.setattr(engine_mod, "ensure_gpu_dlls", lambda: calls.append("dlls"))

    class FakeModel:
        def __init__(self, name, device=None, compute_type=None, **kwargs):
            calls.append(("model", name, device, compute_type, kwargs))

    import types

    fake_module = types.SimpleNamespace(WhisperModel=FakeModel)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)
    monkeypatch.setattr(main.engine, "_model", None)
    monkeypatch.setattr(main.engine, "_loaded", False)
    monkeypatch.setattr(main.engine, "_resolution", None)
    monkeypatch.setattr(main.config, "DEVICE", "cuda")
    monkeypatch.setattr(main.config, "MODEL_NAME", "large-v3")
    monkeypatch.setattr(main.config, "COMPUTE", None)
    monkeypatch.setattr(main.config, "GPU_COMPUTE", None)
    monkeypatch.setattr(engine_mod.hardware, "cuda", lambda: {
        "available": True, "device_count": 1, "compute_types": ["float16"],
        "reason": "CUDA ready on 1 device(s)"})

    model = main.get_model()

    assert isinstance(model, FakeModel)
    assert calls[0] == "dlls"
    assert calls[1][1] == "large-v3"
    assert calls[1][2] == "cuda" and calls[1][3] == "float16"
    assert calls[1][4]["device_index"] == 0
    main.engine.shutdown()
