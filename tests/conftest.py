"""Keep FastAPI lifespan tests independent of the user's desktop services."""
import pytest


@pytest.fixture(autouse=True)
def isolate_desktop_services(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMVIS_MANAGE_LLAMA", "0")
    monkeypatch.setenv("GEMVIS_AGENDA_WIDGET", "0")
    monkeypatch.setattr("gemvis.desktop_widget.SETTING", tmp_path / "agenda-widget")
