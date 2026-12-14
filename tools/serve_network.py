"""Run the authenticated API for LAN clients with a single GPU worker; no studio session routes."""
import argparse
import ipaddress
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="Server IPv4 address; specify the LAN address explicitly")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--create-key", metavar="CLIENT_NAME", help="Create a dedicated key and show it once")
    parser.add_argument("--certfile", type=Path)
    parser.add_argument("--keyfile", type=Path)
    args = parser.parse_args(argv)
    try:
        ipaddress.IPv4Address(args.host)
    except ipaddress.AddressValueError:
        parser.error("--host must be an IPv4 address")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if bool(args.certfile) != bool(args.keyfile):
        parser.error("--certfile and --keyfile must be supplied together")
    if any(path and not path.is_file() for path in (args.certfile, args.keyfile)):
        parser.error("A TLS certificate or key file was not found")
    return args


def configure_environment():
    from dotenv import load_dotenv
    load_dotenv(ROOT / "server/.env")
    db_path = Path(os.environ.get("DB_PATH", "stt.db"))
    terms_path = Path(os.environ.get("TERMS_FILE", "terms.txt"))
    os.environ["DB_PATH"] = str(db_path if db_path.is_absolute() else ROOT / "server" / db_path)
    os.environ["TERMS_FILE"] = str(terms_path if terms_path.is_absolute() else ROOT / "server" / terms_path)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("DO_NOT_TRACK", "1")


def main(argv=None):
    args = parse_arguments(argv)
    configure_environment()
    sys.path.insert(0, str(ROOT / "server"))
    from app import db, main as api
    import uvicorn

    if args.create_key:
        key_id, key = db.create_key(args.create_key, rate_per_min=60)
        print(f"Client key id: {key_id}\nAPI key (shown once; store in the Windows client):\n{key}", flush=True)

    temp_root = Path(os.environ["LOCALAPPDATA"]) / "Temp/opencode" if os.name == "nt" else Path(tempfile.gettempdir())
    temp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="his-stt-network-", dir=temp_root) as request_temp:
        previous_temp = tempfile.tempdir
        tempfile.tempdir = request_temp
        try:
            uvicorn.run(api.app, host=args.host, port=args.port, workers=1, access_log=False,
                        ssl_certfile=str(args.certfile) if args.certfile else None,
                        ssl_keyfile=str(args.keyfile) if args.keyfile else None)
        finally:
            tempfile.tempdir = previous_temp


if __name__ == "__main__":
    main()
