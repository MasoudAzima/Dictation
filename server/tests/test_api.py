import pytest
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from app import main, db, auth

client = TestClient(main.app)
WAV = b"RIFF" + b"\x00" * 100


@pytest.fixture(autouse=True)
def fake_engine(monkeypatch):
    monkeypatch.setattr(main, "probe_duration", lambda p: 5.0)
    monkeypatch.setattr(main, "run_transcribe",
                        lambda p, lang: ("بیمار آموکسی سیلین مصرف کرد", 5.0, "fa"))


@pytest.fixture(scope="module")
def key():
    return db.create_key("tests")[1]


def post(key=None, data=WAV, **form):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return client.post("/v1/transcribe", files={"file": ("a.wav", data)}, data=form, headers=headers)


def test_health():
    r = client.get("/v1/health")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ok"
    # Additive device fields: configured is always reported; active stays
    # null until a model is loaded (never inferred from configuration).
    assert {"device", "device_configured", "device_active", "device_reason",
            "compute_type", "engine", "model_loaded"} <= body.keys()
    assert body["device"] == body["device_configured"]
    assert body["model_loaded"] is False and body["device_active"] is None
    assert "X-Request-Id" in r.headers


def test_requires_key():
    r = post()
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
    assert post(key="sk_stt_wrong").status_code == 401


def test_success_with_corrections(key):
    r = post(key)
    assert r.status_code == 200
    j = r.json()
    assert "Amoxicillin" in j["text"] and "آموکسی سیلین" in j["raw_text"]
    assert j["request_id"] and j["duration_sec"] == 5.0


def test_corrections_can_be_disabled(key):
    j = post(key, apply_corrections="false").json()
    assert j["text"] == j["raw_text"]


def test_no_detected_speech_returns_empty_text_without_changing_the_success_contract(key, monkeypatch):
    monkeypatch.setattr(main, "run_transcribe", lambda *args: ("", 5.0, "fa"))
    response = post(key)
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == body["raw_text"] == ""
    assert body["language"] == "fa"
    assert body["duration_sec"] == 5.0
    assert body["request_id"] == response.headers["X-Request-Id"]


def test_english_language_is_forwarded_to_engine(key, monkeypatch):
    languages = []

    def english(path, language):
        languages.append(language)
        return "This is an English speech test.", 5.0, "en"

    monkeypatch.setattr(main, "run_transcribe", english)
    response = post(key, language="en", apply_corrections="false")
    assert response.status_code == 200
    assert response.json()["language"] == "en"
    assert response.json()["text"] == "This is an English speech test."
    assert languages == ["en"]


def test_too_large(key):
    r = post(key, data=b"\x00" * (1024 * 1024 + 10))
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


def test_empty_and_missing_file(key):
    assert post(key, data=b"").status_code == 400
    r = client.post("/v1/transcribe", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"


def test_unsupported_audio(key, monkeypatch):
    def boom(p): raise ValueError("bad")
    monkeypatch.setattr(main, "probe_duration", boom)
    assert post(key).status_code == 415


def test_audio_too_long(key, monkeypatch):
    monkeypatch.setattr(main, "probe_duration", lambda p: 9999.0)
    assert post(key).status_code == 422


def test_server_busy(key, monkeypatch):
    monkeypatch.setattr(main, "_inflight", main.config.MAX_QUEUE)
    r = post(key)
    assert r.status_code == 503 and r.headers["Retry-After"]


def test_queue_limit_health_count_and_cleanup(key, monkeypatch, tmp_path, caplog):
    limit = main.config.MAX_QUEUE
    entered = threading.Event()
    release = threading.Event()
    sentinel = "TRANSCRIPT_QUEUE_PRIVACY_SENTINEL"
    monkeypatch.setattr(main, "_inflight", 0)
    monkeypatch.setattr(main, "_active", False)
    monkeypatch.setattr(main.tempfile, "tempdir", str(tmp_path))

    # Hold the request inside the engine (past its inference semaphore), so
    # health's waiting count reflects the real engine active count.
    from types import SimpleNamespace

    class HeldModel:
        def transcribe(self, path, **options):
            entered.set()
            if not release.wait(timeout=10):
                raise TimeoutError("test release was not signalled")
            return ([SimpleNamespace(text=sentinel)],
                    SimpleNamespace(duration=5.0, language="fa"))

    monkeypatch.setattr(main.engine, "_model", HeldModel())
    monkeypatch.setattr(main.engine, "_loaded", True)
    # Override the autouse fake so requests go through the real engine semaphore.
    monkeypatch.setattr(main, "run_transcribe",
                        lambda path, language=None: main.engine.transcribe(path, language))

    def send_one():
        with TestClient(main.app) as threaded_client:
            return threaded_client.post(
                "/v1/transcribe",
                files={"file": ("a.wav", WAV)},
                headers={"Authorization": f"Bearer {key}"},
            )

    responses = []
    executor = ThreadPoolExecutor(max_workers=limit)
    try:
        futures = [executor.submit(send_one) for _ in range(limit)]
        assert entered.wait(timeout=5), "no request reached the GPU lock"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and main._inflight < limit:
            time.sleep(0.01)

        assert main._inflight == limit
        assert client.get("/v1/health").json()["queue"] == limit - 1

        overloaded = post(key)
        assert overloaded.status_code == 503
        assert overloaded.headers["Retry-After"] == "5"
        assert overloaded.json()["error"]["code"] == "server_busy"

        release.set()
        responses = [future.result(timeout=15) for future in futures]
        assert all(response.status_code == 200 for response in responses)
        request_ids = {response.json()["request_id"] for response in responses}
        assert len(request_ids) == limit
        assert client.get("/v1/health").json()["queue"] == 0
        assert main._inflight == 0
        assert list(tmp_path.glob("*.audio")) == []
        assert sentinel not in caplog.text

        rows = db._get().execute(
            "SELECT status, bytes FROM usage WHERE key_id=? ORDER BY id DESC LIMIT ?",
            (db.find_active_key(db.hash_key(key))["id"], limit + 1),
        ).fetchall()
        assert len(rows) == limit + 1
        assert [row["status"] for row in rows].count(503) == 1
        assert all(row["bytes"] == len(WAV) for row in rows)
        assert "text" not in [row.keys() for row in rows][0]
    finally:
        release.set()
        executor.shutdown(wait=True, cancel_futures=True)
        monkeypatch.setattr(main, "_inflight", 0)
        monkeypatch.setattr(main, "_active", False)


def test_revoked_key():
    kid, k = db.create_key("temp")
    assert post(k).status_code == 200
    db.revoke_key(kid)
    assert post(k).status_code == 401


def test_rate_limit():
    kid, k = db.create_key("limited", rate_per_min=2)
    assert post(k).status_code == 200
    assert post(k).status_code == 200
    r = post(k)
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_usage_has_no_content(key):
    rows = db.usage_summary(1)
    assert rows and all("text" not in r for r in rows)


@pytest.mark.parametrize("failure", ["decode", "inference"])
def test_failure_does_not_leak_content_or_leave_audio(key, monkeypatch, tmp_path, caplog, failure):
    sentinel = "PRIVATE_CONTENT_MUST_NOT_APPEAR"
    monkeypatch.setattr(main.tempfile, "tempdir", str(tmp_path))

    def fail(*args):
        raise RuntimeError(sentinel)

    monkeypatch.setattr(main, "probe_duration" if failure == "decode" else "run_transcribe", fail)
    response = post(key)
    assert response.status_code == (415 if failure == "decode" else 500)
    assert sentinel not in response.text
    assert sentinel not in caplog.text
    assert response.headers["Cache-Control"] == "no-store"
    assert not list(tmp_path.glob("*.audio"))
    assert main._inflight == 0 and not main._active
    assert client.get("/v1/health").json()["queue"] == 0
    monkeypatch.setattr(main, "run_transcribe", lambda *args: ("recovered", 5.0, "fa"))
    monkeypatch.setattr(main, "probe_duration", lambda *args: 5.0)
    assert post(key).status_code == 200
