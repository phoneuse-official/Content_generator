from fastapi.testclient import TestClient

from content_factory.api import create_app
from content_factory.providers import MockProvider


def test_operator_ui_and_api_are_served(settings):
    client = TestClient(create_app(settings, MockProvider()))
    status = client.get("/api/status")
    assert status.status_code == 200
    assert status.json()["provider"] == "mock"
    home = client.get("/")
    assert home.status_code == 200
    assert "Content Factory" in home.text
    assert client.get("/app.js").status_code == 200
    assert client.get("/styles.css").status_code == 200
    assert client.get("/font.ttf").headers["content-type"].startswith("font/ttf")
