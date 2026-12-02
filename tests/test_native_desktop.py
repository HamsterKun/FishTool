"""Windows entry isolation and real loopback server ownership."""
import runpy
import socket
import subprocess
import sys
from types import ModuleType, SimpleNamespace

import pytest

import app
from desktop.native_backend import NativeBackend


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_native_entry_passes_port(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    calls = []
    module = ModuleType("desktop.native_window")
    module.run_native = lambda port: calls.append(port) or 0
    monkeypatch.setitem(sys.modules, "desktop.native_window", module)
    assert app.main(["native", "--port", "9001"]) == 0
    assert calls == [9001]


def test_native_entry_windows_only(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(SystemExit):
        app.build_parser().parse_args(["native"])


def test_native_entry_rejects_port_zero(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(SystemExit) as exc:
        app.main(["native", "--port", "0"])
    assert exc.value.code == 2


@pytest.mark.parametrize("target", [
    "BV1xx411c7mD",
    "https://www.bilibili.com/video/BV1xx411c7mD/?spm_id_from=333.337",
])
def test_comment_progress_queries_the_monitored_bvid(monkeypatch, target):
    # Exercise the request handlers on CI without loading a GUI toolkit.
    wx = ModuleType("wx")
    wx.Frame = object
    monkeypatch.setitem(sys.modules, "wx", wx)
    native_window = runpy.run_module("desktop.native_window")["NativeWindow"]
    calls = []
    window = SimpleNamespace(comment_monitor_bvid=None, submit=lambda *args: calls.append(args))

    native_window.start_comment_monitor(window, "start", "output", target)
    native_window.show_comment_progress(window, "progress", "output")

    assert calls == [
        ("start", "output", "POST", "/api/comment/monitor", {"bvid": "BV1xx411c7mD"}),
        ("progress", "output", "GET", "/api/comment/monitor/progress?bvid=BV1xx411c7mD"),
    ]


def test_import_backend_does_not_load_qt():
    subprocess.run([sys.executable, "-c", "import desktop.native_backend; import sys; assert not any(n.startswith('PySide6') for n in sys.modules)"], check=True)


def test_occupied_port_is_rejected():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        backend = NativeBackend(sock.getsockname()[1])
        with pytest.raises(OSError):
            backend.start()
        assert backend.sock is None


def test_server_stops_and_releases_port(monkeypatch):
    import uvicorn
    from fastapi import FastAPI
    api = FastAPI()
    @api.get("/health")
    def health():
        return {"ok": True}
    config = uvicorn.Config
    monkeypatch.setattr(uvicorn, "Config", lambda target, **kwargs: config(api, **kwargs))
    monkeypatch.setattr(app, "init_project", lambda: True)
    backend = NativeBackend(free_port())
    try:
        backend.start()
        assert backend.request("GET", "/health") == {"ok": True}
    finally:
        backend.stop()
    assert not backend.thread.is_alive()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", backend.port))
