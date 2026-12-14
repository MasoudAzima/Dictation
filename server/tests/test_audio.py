import wave
import io
from types import SimpleNamespace

import av
import numpy as np
import pytest
from faster_whisper.audio import decode_audio

from app.main import probe_duration


def test_real_decoder_accepts_wav_with_installed_pyav(tmp_path):
    """Catch incompatible PyAV upgrades before requests reach GPU inference."""
    path = tmp_path / "synthetic.wav"
    pcm = np.full(3200, 8192, dtype="<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(pcm.tobytes())

    decoded = decode_audio(str(path))
    assert decoded.dtype == np.float32
    assert decoded.shape == (3200,)
    np.testing.assert_allclose(decoded, 0.25)
    assert probe_duration(str(path)) == pytest.approx(0.2)


def test_duration_is_checked_when_container_has_no_duration(monkeypatch):
    class Container:
        duration = None
        streams = SimpleNamespace(audio=[object()])

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def decode(self, **kwargs):
            for _ in range(5):
                yield SimpleNamespace(samples=16000, sample_rate=16000)

    from app import main
    monkeypatch.setattr(av, "open", lambda *args: Container())
    monkeypatch.setattr(main.config, "MAX_AUDIO_SEC", 2)
    assert probe_duration("not-opened-on-disk") == 3
