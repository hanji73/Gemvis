from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from gemvis import local_tools
from scripts import server_port


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "NOTE", tmp_path / "memo.txt")
    for module in (local_tools, server_port):
        monkeypatch.setattr(module, "PORT_FILE", tmp_path / "server-port")
    monkeypatch.setattr(local_tools, "startup", lambda enabled=None, port=8000: {
        "enabled": bool(enabled), "supported": True,
    })
    app = FastAPI()
    app.include_router(local_tools.router)
    return TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 3333),
                      headers={"x-gemvis-local": "1"})


def test_note(client):
    url = "/api/local/memo"
    assert client.get(url).json() == {"text": ""}
    body = {"text": "메모\n두 번째 줄"}
    assert client.put(url, json=body).json() == body
    assert local_tools.NOTE.stat().st_mode & 0o777 == 0o600
    assert client.get(url).json() == body
    assert client.put(url, json={"text": ""}).json() == {"text": ""}
    assert not local_tools.NOTE.exists()


def test_local_access(client):
    assert client.get("/api/local/memo", headers={"host": "other.example"}).status_code == 403
    assert client.get("/api/local/memo", headers={"x-gemvis-local": ""}).status_code == 403
    assert client.put("/api/local/startup", headers={"origin": "http://other.example"},
                      json={"enabled": True, "port": 9000}).status_code == 403


def test_port(client, monkeypatch):
    monkeypatch.delenv("BACKEND_PORT", raising=False)
    url = "/api/local/startup"
    assert client.get(url).json()["port"] == 8000
    assert client.put(url, json={"enabled": True, "port": 70000}).status_code == 422
    assert client.put(url, json={"enabled": True, "port": 18099}).json()["enabled"]
    assert server_port.server_port() == 18099
    monkeypatch.setenv("BACKEND_PORT", "18001")
    assert server_port.server_port() == 18001


def test_widget_lifecycle(client, monkeypatch, tmp_path):
    from io import BytesIO
    from unittest.mock import Mock
    from gemvis import desktop_widget

    controller = desktop_widget.DesktopWidget()
    monkeypatch.setattr(local_tools, "widget", controller)
    monkeypatch.setattr(desktop_widget, "SETTING", tmp_path / "widget")
    monkeypatch.setenv("GEMVIS_AGENDA_WIDGET", "1")
    launch = Mock(side_effect=lambda *a, **kw: Mock(
        stdout=BytesIO(b"ready\n"), stdin=BytesIO(), **{"poll.return_value": None}))
    monkeypatch.setattr(desktop_widget.subprocess, "Popen", launch)
    url = "/api/local/widget"
    controller.restore()
    assert client.get(url).json() == {"enabled": True, "running": True}
    assert client.put(url, json={"enabled": True}).json()["running"]
    assert launch.call_count == 1
    controller._child.poll.return_value = 0
    assert client.get(url).json() == {"enabled": True, "running": False}
    assert client.put(url, json={"enabled": True}).json()["running"]
    assert launch.call_count == 2
    controller.shutdown()
    controller.restore()
    assert launch.call_count == 3
    assert client.put(url, json={"enabled": False}).json() == {"enabled": False, "running": False}
    controller.restore()
    assert launch.call_count == 3
    launch.side_effect = OSError("no display")
    assert client.put(url, json={"enabled": True}).status_code == 503
    assert not client.get(url).json()["enabled"]
