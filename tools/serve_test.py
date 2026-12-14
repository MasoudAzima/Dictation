"""Run the local web test studio and the real API in one GPU process."""
import argparse
from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))


def create_app(allowed_hosts=None):
    from fastapi import FastAPI, Request
    from fastapi.responses import FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from app import config, db, main as api

    # Loopback hosts are always allowed (local studio + tests). Extra hosts
    # are added only when the caller opts in (--host/--allowed-hosts) for LAN demos.
    hosts = list(allowed_hosts or [])
    for host in ("127.0.0.1", "localhost", "testserver"):
        if host not in hosts:
            hosts.append(host)
    issued_keys = []

    @asynccontextmanager
    async def lifespan(app):
        async with api.lifespan(app):
            try:
                yield
            finally:
                for key_id in issued_keys:
                    db.revoke_key(key_id)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.middleware("http")
    async def privacy_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "microphone=(self), camera=()",
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "font-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
                "connect-src 'self'; object-src 'none'; base-uri 'self'; "
                "frame-ancestors 'none'; form-action 'self'"
            ),
        })
        return response

    @app.get("/")
    def index():
        return FileResponse(ROOT / "web/index.html")

    @app.get("/test/config")
    def test_config():
        return {
            "max_upload_bytes": config.MAX_UPLOAD_BYTES,
            "max_audio_sec": config.MAX_AUDIO_SEC,
            "model": Path(config.MODEL_NAME).name,
            "device": config.DEVICE,
            "device_active": api.engine.get_device_info()["device_active"],
            "compute_type": api.engine.get_device_info()["compute_type"],
            "version": config.API_VERSION,
        }

    @app.post("/test/session")
    def session(request: Request):
        origin = request.headers.get("origin")
        expected_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
        if (request.client.host not in {"127.0.0.1", "::1", "testclient"}
                or request.headers.get("x-studio-test") != "1"
                or (origin and origin != expected_origin)
                or request.headers.get("sec-fetch-site", "same-origin") not in {"same-origin", "none"}):
            return JSONResponse({"error": "Local studio access only"}, status_code=403)
        key_id, key = db.create_key("web-test", rate_per_min=60)
        issued_keys.append(key_id)
        # Returned exactly once, held by the page in memory, never embedded in HTML.
        return {"key": key}

    @app.get("/test/sample")
    def sample():
        return FileResponse(ROOT / "samples/fleurs_fa_dev_00000.wav", media_type="audio/wav")

    app.mount("/assets", StaticFiles(directory=ROOT / "web"), name="studio-assets")
    app.mount("/", api.app)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address; use 0.0.0.0 for LAN demos (auto key stays loopback-only)")
    parser.add_argument("--allowed-hosts", default="",
                        help="extra Host values to trust, comma-separated (e.g. the server LAN IP)")
    parser.add_argument("--certfile", default="",
                        help="TLS certificate file (with --keyfile; needed for browser mic on LAN)")
    parser.add_argument("--keyfile", default="",
                        help="TLS private key file (with --certfile)")
    args = parser.parse_args()
    if bool(args.certfile) != bool(args.keyfile):
        parser.error("--certfile and --keyfile must be supplied together")
    os.environ.setdefault("DB_PATH", str(ROOT / "server/web-test.db"))
    os.environ.setdefault("TERMS_FILE", str(ROOT / "server/terms.txt"))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("DO_NOT_TRACK", "1")
    temp_root = Path(os.environ["LOCALAPPDATA"]) / "Temp/opencode" if os.name == "nt" else Path(tempfile.gettempdir())
    temp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="his-stt-web-", dir=temp_root) as request_temp:
        tempfile.tempdir = request_temp
        import uvicorn
        allowed = [h.strip() for h in args.allowed_hosts.split(",") if h.strip()]
        if args.host not in ("0.0.0.0", "::") and args.host not in allowed:
            allowed.append(args.host)
        uvicorn.run(create_app(allowed_hosts=allowed or None), host=args.host,
                    port=args.port, workers=1, access_log=False,
                    ssl_certfile=args.certfile or None, ssl_keyfile=args.keyfile or None)


if __name__ == "__main__":
    main()
