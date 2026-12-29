"""Drive the Streamlit page against a real API server started on a free port."""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
from streamlit.testing.v1 import AppTest

import copilote.ui
from copilote.bootstrap import fill_alert_queue
from copilote.config import Settings
from copilote.service.api import create_app

APP = str(Path(copilote.ui.__file__).with_name("app.py"))


@pytest.fixture(scope="module")
def api_url(trained: Settings) -> Iterator[str]:
    fill_alert_queue(trained, days=3, per_day=3)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(trained), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def test_analyst_can_investigate_from_the_page(
    api_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COPILOTE_API_URL", api_url)
    monkeypatch.setenv("COPILOTE_ANALYST_KEY", "analyst-test")
    page = AppTest.from_file(APP, default_timeout=60).run()
    assert not page.exception and page.dataframe
    page.button[0].click().run()
    assert not page.exception
    assert any("MODÈLE SIMULÉ" in w.value for w in page.warning)
    assert any("Recommandation" in m.value for m in page.markdown)


def test_wrong_key_shows_an_error(api_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COPILOTE_API_URL", api_url)
    monkeypatch.setenv("COPILOTE_ANALYST_KEY", "wrong")
    page = AppTest.from_file(APP, default_timeout=60).run()
    assert "401" in page.error[0].value
