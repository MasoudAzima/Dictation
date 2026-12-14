"""Exercise the PowerShell downloader against a local server; no internet needed."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import sys
import threading

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "resume_downloads.ps1"
POWERSHELL = shutil.which("powershell.exe")
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not POWERSHELL,
    reason="Windows downloader requires PowerShell and curl.exe",
)
PAYLOAD = bytes(range(256)) * 256


@pytest.fixture
def download_server():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            offset = int(self.headers.get("Range", "bytes=0-").split("=")[1].split("-")[0])
            requests.append((self.path, offset))
            if self.path == "/missing":
                self.send_error(404)
                return
            remaining = PAYLOAD[offset:]
            self.send_response(206 if offset else 200)
            self.send_header("Content-Length", str(len(remaining)))
            if offset:
                self.send_header("Content-Range", f"bytes {offset}-{len(PAYLOAD) - 1}/{len(PAYLOAD)}")
            self.end_headers()
            # First response disconnects mid-transfer to require another Range request.
            if self.path == "/interrupt" and len(requests) == 1:
                remaining = remaining[:16384]
                self.close_connection = True
            self.wfile.write(remaining)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def save_file(directory, url, attempts=2):
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"

    digest = hashlib.sha256(PAYLOAD).hexdigest()
    command = (
        "$ErrorActionPreference = 'Stop'\n"
        f". {quote(SCRIPT)} -MaxAttempts {attempts}\n"
        f"$item = @{{ name = 'artifact.bin'; url = {quote(url)}; "
        f"size = {len(PAYLOAD)}; sha256 = '{digest}' }}\n"
        f"Save-File $item {quote(directory)} | Out-Null\n"
    )
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=30,
    )


def test_download_resumes_again_after_disconnect(tmp_path, download_server):
    base, requests = download_server
    destination = tmp_path / "artifact.bin"
    destination.write_bytes(PAYLOAD[:4096])
    result = save_file(tmp_path, base + "/interrupt")
    assert result.returncode == 0, result.stderr
    assert destination.read_bytes() == PAYLOAD
    assert requests == [("/interrupt", 4096), ("/interrupt", 20480)]


def test_complete_file_with_wrong_digest_is_rejected(tmp_path, download_server):
    base, requests = download_server
    destination = tmp_path / "artifact.bin"
    corrupt = b"x" * len(PAYLOAD)
    destination.write_bytes(corrupt)
    result = save_file(tmp_path, base + "/complete")
    assert result.returncode != 0
    assert "SHA-256 mismatch" in result.stderr
    assert destination.read_bytes() == corrupt
    assert not requests


def test_http_error_keeps_partial_file(tmp_path, download_server):
    base, requests = download_server
    destination = tmp_path / "artifact.bin"
    prefix = PAYLOAD[:4096]
    destination.write_bytes(prefix)
    result = save_file(tmp_path, base + "/missing", attempts=1)
    assert result.returncode != 0
    assert "Download incomplete" in result.stderr
    assert destination.read_bytes() == prefix
    assert requests == [("/missing", 4096)]
