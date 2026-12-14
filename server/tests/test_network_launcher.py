from pathlib import Path

import pytest


@pytest.fixture
def launcher(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    import serve_network
    return serve_network


def test_network_api_requires_an_explicit_lan_bind_address(launcher):
    assert launcher.parse_arguments([]).host == "127.0.0.1"
    args = launcher.parse_arguments(["--host", "192.168.89.20", "--port", "8000"])
    assert (args.host, args.port) == ("192.168.89.20", 8000)
    assert args.create_key is None


@pytest.mark.parametrize("arguments", [
    ["--host", "invalid"], ["--port", "0"], ["--port", "65536"],
    ["--certfile", "missing.crt"], ["--certfile", "missing.crt", "--keyfile", "missing.key"],
])
def test_invalid_network_or_tls_settings_do_not_start_a_server(launcher, arguments):
    with pytest.raises(SystemExit):
        launcher.parse_arguments(arguments)
