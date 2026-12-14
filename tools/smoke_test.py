"""Test the real local GPU API. Keep keys and transcripts in memory only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import logging
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import wave


ROOT = Path(__file__).resolve().parents[1]


class SmokeFailure(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def phase2_checks(client, sample, key, api, db):
    """Real HTTP bursts and limits; return metadata and private in-memory checks."""
    import httpx
    private_texts = []

    def burst(count):
        barrier = threading.Barrier(count)

        def send():
            with httpx.Client(base_url=str(client.base_url), timeout=180, trust_env=False) as sender:
                with sample.open("rb") as audio:
                    barrier.wait(timeout=15)
                    started = time.perf_counter()
                    response = sender.post(
                        "/v1/transcribe", files={"file": (sample.name, audio, "audio/wav")},
                        headers={"Authorization": f"Bearer {key}"},
                    )
                    return response, round((time.perf_counter() - started) * 1000)

        peak = 0
        with ThreadPoolExecutor(max_workers=count) as pool:
            futures = [pool.submit(send) for _ in range(count)]
            while any(not future.done() for future in futures):
                peak = max(peak, client.get("/v1/health").json()["queue"])
                time.sleep(0.05)
            results = [future.result() for future in futures]
        for response, _ in results:
            if response.status_code == 200:
                body = response.json()
                require(body["language"] == "fa" and body["text"].strip(), "Concurrent transcription failed")
                private_texts.extend([body["text"], body["raw_text"]])
        return {
            "requests": count, "statuses": sorted(response.status_code for response, _ in results),
            "latency_ms": sorted(elapsed for _, elapsed in results), "peak_waiting": peak,
        }, results

    five, _ = burst(5)
    require(five["statuses"] == [200] * 5, "Five concurrent requests did not all succeed")
    overloaded, overload_results = burst(api.config.MAX_QUEUE + 1)
    require(overloaded["statuses"] == [200] * api.config.MAX_QUEUE + [503], "Queue capacity test failed")
    require(all(response.headers.get("Retry-After") == "5" for response, _ in overload_results if response.status_code == 503), "Busy response has no retry interval")
    require(client.get("/v1/health").json()["queue"] == 0, "Queue did not recover after burst")

    headers = {"Authorization": f"Bearer {key}"}
    limits = {}
    cases = [
        ("empty", b"", 400),
        ("unsupported_audio", b"not an audio file", 415),
        ("upload_size", b"\0" * (api.config.MAX_UPLOAD_BYTES + 1), 413),
    ]
    audio_bytes = io.BytesIO()
    with wave.open(audio_bytes, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\0\0" * (16000 * (api.config.MAX_AUDIO_SEC + 1)))
    cases.append(("duration", audio_bytes.getvalue(), 422))
    for name, content, expected in cases:
        response = client.post("/v1/transcribe", files={"file": ("limit.wav", content)}, headers=headers)
        require(response.status_code == expected, f"Limit check failed: {name}")
        require(response.headers.get("Cache-Control") == "no-store", "A response could be cached")
        limits[name] = response.status_code

    limited_id, limited_key = db.create_key("phase2-rate", rate_per_min=1)
    try:
        limited_headers = {"Authorization": f"Bearer {limited_key}"}
        first = client.post("/v1/transcribe", files={"file": ("empty.wav", b"")}, headers=limited_headers)
        require(first.status_code == 400, "Rate test did not authenticate first request")
        second = client.post("/v1/transcribe", files={"file": ("empty.wav", b"")}, headers=limited_headers)
        require(second.status_code == 429 and int(second.headers["Retry-After"]) > 0, "Rate limiting failed")
        limits["rate_limit"] = second.status_code
    finally:
        db.revoke_key(limited_id)
    return {"five_concurrent": five, "queue_overflow": overloaded, "limits": limits}, private_texts, 5 + api.config.MAX_QUEUE + 1 + len(cases) + 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=ROOT / "model-cache/faster-whisper-large-v3")
    parser.add_argument("--sample", type=Path, default=ROOT / "samples/fleurs_fa_dev_00000.wav")
    parser.add_argument("--phase2", action="store_true", help="Also test concurrent requests, overflow, and limits")
    args = parser.parse_args()
    model_dir = args.model.resolve()
    sample = args.sample.resolve()
    require(sample.is_file(), "Sample audio is missing")
    require((model_dir / "model.bin").is_file(), "Local model is missing")
    # Use the downloader to verify the hash before running this test.
    require((model_dir / "model.bin").stat().st_size == 3087284237, "Local model download is incomplete")

    approved_temp = Path(os.environ["LOCALAPPDATA"]) / "Temp/opencode" if os.name == "nt" else Path(tempfile.gettempdir())
    approved_temp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="his-stt-smoke-", dir=approved_temp) as run_dir:
        run_dir = Path(run_dir)
        audio_temp = run_dir / "request-audio"
        audio_temp.mkdir()
        os.environ.update({
            "WHISPER_MODEL": str(model_dir),
            "WHISPER_DEVICE": "cuda",
            "WHISPER_COMPUTE": "float16",
            "LANGUAGE": "fa",
            "DB_PATH": str(run_dir / "smoke.db"),
            "TERMS_FILE": str(ROOT / "server/terms.txt"),
            "PRELOAD_MODEL": "1",
            "MAX_UPLOAD_MB": "25",
            "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "DO_NOT_TRACK": "1",
        })
        previous_temp = tempfile.tempdir
        tempfile.tempdir = str(audio_temp)
        sys.path.insert(0, str(ROOT / "server"))
        from dotenv import load_dotenv
        load_dotenv(ROOT / "server/.env")
        from app import db, main as api
        import httpx
        import uvicorn

        captured_logs = io.StringIO()
        handler = logging.StreamHandler(captured_logs)
        root_logger = logging.getLogger()
        previous_handlers = root_logger.handlers[:]
        root_logger.handlers = [handler]
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(16)
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            api.app, host="127.0.0.1", port=port, workers=1,
            log_config=None, access_log=False,
        ))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        key_id = None
        result = {}
        started = time.perf_counter()
        try:
            worker.start()
            deadline = time.monotonic() + 180
            while not server.started and worker.is_alive() and time.monotonic() < deadline:
                time.sleep(0.1)
            require(server.started, "Local GPU server did not start")
            result["startup_sec"] = round(time.perf_counter() - started, 2)
            require(api.get_model().model.device == "cuda", "Model did not load on CUDA")
            key_id, key = db.create_key("phase2-smoke" if args.phase2 else "phase1-smoke", rate_per_min=60)
            expected_usage = 1
            private_texts = []
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=180, trust_env=False) as client:
                health = client.get("/v1/health")
                require(health.status_code == 200 and health.json()["device"] == "cuda", "Health check failed")
                result["health_status"] = health.status_code
                with sample.open("rb") as audio:
                    denied = client.post("/v1/transcribe", files={"file": (sample.name, audio, "audio/wav")})
                require(denied.status_code == 401, "Missing-key request was not rejected")
                require(denied.json()["error"]["code"] == "unauthorized", "Unexpected authorization error")
                result["missing_key_status"] = denied.status_code
                with sample.open("rb") as audio:
                    response = client.post(
                        "/v1/transcribe", files={"file": (sample.name, audio, "audio/wav")},
                        headers={"Authorization": f"Bearer {key}"}, data={"language": "fa"},
                    )
                require(response.status_code == 200, f"Transcription returned HTTP {response.status_code}")
                body = response.json()
                expected = {"text", "raw_text", "language", "duration_sec", "latency_ms", "request_id"}
                require(expected.issubset(body), "Transcription response fields are missing")
                require(body["text"].strip() and body["raw_text"].strip(), "Transcription was empty")
                require(body["language"] == "fa", "Transcription language was not Persian")
                require(body["request_id"] == response.headers.get("X-Request-Id"), "Request ID mismatch")
                require(client.get("/v1/health").json()["queue"] == 0, "Queue did not drain")
                if args.phase2:
                    result["phase2"], private_texts, additional_usage = phase2_checks(client, sample, key, api, db)
                    expected_usage += additional_usage

            logs = captured_logs.getvalue()
            require(key not in logs, "A key appeared in server logs")
            require(body["text"] not in logs and body["raw_text"] not in logs, "Transcript appeared in server logs")
            require(all(not text or text not in logs for text in private_texts), "A concurrent transcript appeared in logs")
            require(not list(audio_temp.iterdir()), "Request audio was not deleted")
            usage = db._get().execute("SELECT * FROM usage").fetchall()
            require(len(usage) == expected_usage, "Usage metadata count does not match requests")
            require(set(usage[0].keys()) == {"id", "ts", "key_id", "audio_sec", "bytes", "latency_ms", "status"}, "Unexpected usage columns")
            stored_key = db._get().execute("SELECT key_hash FROM api_keys WHERE id=?", (key_id,)).fetchone()
            require(stored_key["key_hash"] == db.hash_key(key), "Key was not stored as a hash")
            result.update({
                "sample": sample.name, "device": "cuda", "compute_type": "float16",
                "transcribe_status": response.status_code, "language": body["language"],
                "duration_sec": body["duration_sec"], "latency_ms": body["latency_ms"],
                "text_chars": len(body["text"]), "raw_text_chars": len(body["raw_text"]),
                "request_id_matches": True, "temporary_audio_deleted": True,
                "logs_contain_no_transcript_or_key": True, "usage_metadata_only": True,
            })
        finally:
            server.should_exit = True
            worker.join(timeout=15)
            listener.close()
            if key_id is not None:
                db.revoke_key(key_id)
            if db._db is not None:
                db._db.close()
                db._db = None
            tempfile.tempdir = previous_temp
            root_logger.handlers = previous_handlers
            handler.close()
        print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except SmokeFailure as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        # Keep exception details, response text, and keys out of command logs.
        print(f"GPU API smoke test failed ({type(exc).__name__}); no transcript or key was saved.", file=sys.stderr)
        sys.exit(1)
