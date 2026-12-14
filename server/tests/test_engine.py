"""CPU/GPU/AUTO device resolution and engine lifecycle (hardware is faked)."""
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import engine as engine_mod
from app.engine import EngineConfigError, FasterWhisperEngine, resolve_device

SERVER = Path(__file__).resolve().parents[1]
CPU_TYPES = ["float32", "int8", "int8_float32"]


def settings(**overrides):
    base = dict(DEVICE="cpu", MODEL_NAME="large-v3", COMPUTE=None,
                CPU_COMPUTE=None, GPU_COMPUTE=None, CPU_THREADS=0,
                CPU_WORKERS=1, GPU_DEVICE_INDEX=0, LANGUAGE="fa",
                INITIAL_PROMPT="", HOTWORDS=None)
    base.update(overrides)
    return SimpleNamespace(**base)


def cuda_info(available=True, count=1, types=("float16", "int8_float16")):
    return {"available": available, "device_count": count if available else 0,
            "compute_types": list(types) if available else [],
            "reason": "CUDA ready" if available else "no CUDA device"}


class FakeHardware:
    def __init__(self, cuda_result=None, cuda_raises=False):
        self.cuda_result = cuda_result or cuda_info()
        self.cuda_raises = cuda_raises
        self.cuda_calls = 0

    def cuda(self):
        self.cuda_calls += 1
        if self.cuda_raises:
            raise AssertionError("CUDA must not be probed in CPU mode")
        return self.cuda_result

    def cpu_compute_types(self):
        return list(CPU_TYPES)

    def cpu_threads_default(self):
        return 8

    def summary(self):
        return {"cpu": {"model": "fake", "cores": 16},
                "memory": {"total_mb": 32000, "available_mb": 16000}, "gpu": None}


def make_engine(hw=None, factory=None, **overrides):
    calls = []
    if factory is None:
        def factory(name, **kwargs):
            calls.append((name, kwargs))
            return SimpleNamespace(transcribe=lambda *a, **k: ([], SimpleNamespace(duration=1.0, language="fa")))
    eng = FasterWhisperEngine(settings=settings(**overrides),
                              hardware_module=hw or FakeHardware(),
                              model_factory=factory)
    return eng, calls


# -- pure resolution ------------------------------------------------------

def test_explicit_cpu_uses_int8_and_configured_threads():
    res = resolve_device(settings(DEVICE="cpu", CPU_THREADS=4, CPU_WORKERS=2),
                         cuda_info(), CPU_TYPES, default_threads=8)
    assert (res.device, res.compute_type) == ("cpu", "int8")
    assert (res.cpu_threads, res.cpu_workers) == (4, 2)
    assert res.configured == "cpu"


def test_explicit_cpu_rejects_unsupported_legacy_compute():
    with pytest.raises(EngineConfigError, match="WHISPER_COMPUTE"):
        resolve_device(settings(DEVICE="cpu", COMPUTE="float16"),
                       cuda_info(), CPU_TYPES, default_threads=8)


def test_explicit_cpu_specific_compute_is_validated():
    res = resolve_device(settings(DEVICE="cpu", CPU_COMPUTE="int8_float32"),
                         cuda_info(), CPU_TYPES, default_threads=8)
    assert res.compute_type == "int8_float32"
    with pytest.raises(EngineConfigError, match="not supported on cpu"):
        resolve_device(settings(DEVICE="cpu", CPU_COMPUTE="float16"),
                       cuda_info(), CPU_TYPES, default_threads=8)


@pytest.mark.parametrize("device", ["cuda", "gpu"])
def test_explicit_gpu_uses_index_and_float16(device):
    res = resolve_device(settings(DEVICE=device, GPU_DEVICE_INDEX=1),
                         cuda_info(count=2), CPU_TYPES, default_threads=8)
    assert (res.configured, res.device, res.compute_type) == ("cuda", "cuda", "float16")
    assert res.gpu_index == 1 and res.cpu_workers == 1


def test_explicit_gpu_unavailable_is_an_error_not_a_fallback():
    with pytest.raises(EngineConfigError, match="will not silently fall back"):
        resolve_device(settings(DEVICE="cuda"), cuda_info(available=False),
                       CPU_TYPES, default_threads=8)


def test_explicit_gpu_index_out_of_range_is_an_error():
    with pytest.raises(EngineConfigError, match="out of range"):
        resolve_device(settings(DEVICE="cuda", GPU_DEVICE_INDEX=3),
                       cuda_info(count=1), CPU_TYPES, default_threads=8)


def test_auto_selects_verified_gpu():
    res = resolve_device(settings(DEVICE="auto"), cuda_info(), CPU_TYPES, default_threads=8)
    assert res.device == "cuda" and res.compute_type == "float16"
    assert "AUTO selected CUDA" in res.reason


@pytest.mark.parametrize("info", [cuda_info(available=False),
                                  cuda_info(count=1)])
def test_auto_falls_back_to_cpu_with_reason(info):
    over = {"GPU_DEVICE_INDEX": 5} if info["available"] else {}
    res = resolve_device(settings(DEVICE="auto", **over), info, CPU_TYPES, default_threads=8)
    assert res.device == "cpu" and res.compute_type == "int8"
    assert "AUTO fell back to CPU" in res.reason


def test_auto_adjusts_unsupported_legacy_compute_on_cpu():
    res = resolve_device(settings(DEVICE="auto", COMPUTE="float16"),
                         cuda_info(available=False), CPU_TYPES, default_threads=8)
    assert (res.device, res.compute_type) == ("cpu", "int8")
    assert "unsupported on cpu" in res.reason


@pytest.mark.parametrize("overrides", [dict(DEVICE="tpu"), dict(CPU_WORKERS=0),
                                       dict(GPU_DEVICE_INDEX=-1), dict(CPU_THREADS=-2)])
def test_invalid_device_settings_are_rejected(overrides):
    with pytest.raises(EngineConfigError):
        resolve_device(settings(**overrides), cuda_info(), CPU_TYPES, default_threads=8)


# -- engine lifecycle -------------------------------------------------------

def test_cpu_mode_never_probes_cuda_or_loads_gpu_dlls(monkeypatch):
    dll_calls = []
    monkeypatch.setattr(engine_mod, "ensure_gpu_dlls", lambda: dll_calls.append(1))
    hw = FakeHardware(cuda_raises=True)
    eng, calls = make_engine(hw, DEVICE="cpu", CPU_WORKERS=2)
    eng.get_model()
    assert hw.cuda_calls == 0 and dll_calls == []
    assert calls[0][1]["device"] == "cpu" and calls[0][1]["compute_type"] == "int8"
    assert calls[0][1]["cpu_threads"] == 8 and calls[0][1]["num_workers"] == 2
    info = eng.get_device_info()
    assert info["device_active"] == "cpu" and info["cuda_available"] is None
    eng.shutdown()
    assert eng.get_device_info()["device_active"] is None


def test_explicit_gpu_failure_happens_before_factory():
    eng, calls = make_engine(FakeHardware(cuda_info(available=False)), DEVICE="cuda")
    with pytest.raises(EngineConfigError, match="CUDA is unusable"):
        eng.get_model()
    assert calls == []
    assert eng.get_device_info()["device_active"] is None
    assert eng.health_check() == {"ok": False, "loaded": False, "error_type": "EngineConfigError"}


def test_gpu_load_registers_dlls_first(monkeypatch):
    order = []
    monkeypatch.setattr(engine_mod, "ensure_gpu_dlls", lambda: order.append("dlls"))

    def factory(name, **kwargs):
        order.append(("model", kwargs))
        return SimpleNamespace()

    eng, _ = make_engine(factory=factory, DEVICE="cuda")
    eng.get_model()
    assert order[0] == "dlls"
    assert order[1][1]["device_index"] == 0
    assert eng.get_device_info()["device_active"] == "cuda"


def test_gpu_load_failure_never_retries_on_cpu():
    attempts = []

    def factory(name, **kwargs):
        attempts.append(kwargs["device"])
        raise RuntimeError("out of memory")

    eng, _ = make_engine(factory=factory, DEVICE="cuda")
    with pytest.raises(EngineConfigError, match="will not fall back"):
        eng.get_model()
    assert attempts == ["cuda"]
    assert eng.health_check()["error_type"] == "RuntimeError"


def test_missing_local_model_path_fails_before_factory(tmp_path):
    eng, calls = make_engine(MODEL_NAME=str(tmp_path / "missing-model"))
    with pytest.raises(EngineConfigError, match="does not exist"):
        eng.get_model()
    assert calls == []


def test_device_info_before_load_reports_configured_only():
    eng, _ = make_engine(DEVICE="auto")
    info = eng.get_device_info()
    assert info["device_configured"] == "auto"
    assert info["device_active"] is None and info["model_loaded"] is False
    assert info["model"] == "large-v3"


def test_describe_is_preflight_without_loading():
    eng, calls = make_engine(DEVICE="auto")
    info = eng.describe()
    assert calls == [] and info["loaded"] is False
    assert info["intended_device"] == "cuda" and info["active_device"] is None
    assert info["hardware"]["memory"]["total_mb"] == 32000


# -- admin CLI ------------------------------------------------------------

def _run_manage(*argv, env_extra):
    env = {**os.environ, **env_extra}
    return subprocess.run([sys.executable, str(SERVER / "manage.py"), *argv],
                          cwd=SERVER, env=env, capture_output=True, text=True, timeout=120)


def test_manage_status_reports_cpu_preflight():
    proc = _run_manage("status", env_extra={
        "WHISPER_DEVICE": "cpu", "WHISPER_MODEL": "large-v3",
        "WHISPER_COMPUTE": "", "WHISPER_CPU_COMPUTE": "int8"})
    assert proc.returncode == 0, proc.stderr
    assert "configured_device=cpu" in proc.stdout
    assert "intended_device=cpu" in proc.stdout
    assert "validation=ok" in proc.stdout


def test_manage_set_device_cpu_preserves_env_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("WHISPER_DEVICE=cuda\nOTHER_SETTING=keep-me\n", encoding="utf-8")
    proc = _run_manage("set-device", "cpu", "--env-file", str(env_file), env_extra={
        "WHISPER_MODEL": "large-v3", "WHISPER_COMPUTE": "",
        "WHISPER_CPU_COMPUTE": "int8", "WHISPER_CPU_WORKERS": "1"})
    assert proc.returncode == 0, proc.stderr
    text = env_file.read_text(encoding="utf-8")
    assert "WHISPER_DEVICE=cpu" in text and "OTHER_SETTING=keep-me" in text
    assert "restart the service" in proc.stdout


def test_engine_forwards_benchmark_options_and_rejects_unknown():
    seen = {}

    class FakeModel:
        def transcribe(self, path, **kwargs):
            seen.update(kwargs)
            return [SimpleNamespace(text="hi")], SimpleNamespace(duration=1.0, language="en")

    eng, _ = make_engine(factory=lambda name, **kw: FakeModel(), DEVICE="cpu")
    eng.get_model()
    assert eng.transcribe("x.audio", "en", beam_size=1, vad_filter=False)[0] == "hi"
    assert seen["beam_size"] == 1 and seen["vad_filter"] is False
    assert seen["condition_on_previous_text"] is False  # production default kept
    with pytest.raises(TypeError, match="Unsupported transcribe option"):
        eng.transcribe("x.audio", "en", bogus_option=True)
