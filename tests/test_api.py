import sqlite3
from contextlib import closing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from copilote.bootstrap import fill_alert_queue
from copilote.config import Settings
from copilote.data.store import Repository
from copilote.service.api import create_app

ANALYST = {"X-API-Key": "analyst-test"}
SCORING = {"X-API-Key": "score-test"}


@pytest.fixture(scope="module")
def client(trained: Settings) -> TestClient:
    assert fill_alert_queue(trained, days=5, per_day=5) == 25
    return TestClient(create_app(trained))


def _payment(**changes: Any) -> dict[str, Any]:
    base = {
        "transaction_id": "API-1", "customer_id": "C00001", "merchant_id": "M0001",
        "occurred_at": "2025-03-05T14:00:00", "amount": 25.5, "channel": "en_ligne",
        "device_id": "C00001-tel", "country": "CA", "lat": 45.5, "lon": -73.5,
    }  # fmt: skip
    return base | changes


def test_health_reports_the_simulated_model(client: TestClient) -> None:
    assert client.get("/health/live").status_code == 200
    ready = client.get("/health/ready").json()
    assert ready["status"] == "ok" and ready["simulated_llm"] is True


def test_keys_are_required_and_separate(client: TestClient) -> None:
    assert client.get("/v1/alerts").status_code == 401
    assert client.get("/v1/alerts", headers=SCORING).status_code == 401
    assert client.post("/v1/score", json=_payment(), headers=ANALYST).status_code == 401


def test_missing_server_key_fails_closed(trained: Settings) -> None:
    unconfigured = trained.model_copy(update={"analyst_key": Settings(analyst_key="").analyst_key})
    app = TestClient(create_app(unconfigured))
    assert app.get("/v1/alerts", headers={"X-API-Key": ""}).status_code == 503


def test_scoring_validates_input(client: TestClient) -> None:
    for bad in (
        _payment(amount=-1),
        _payment(channel="fax"),
        _payment(surprise=1),
        _payment(customer_id="x' OR 1=1"),
        _payment(customer_id="C99999"),
    ):
        assert client.post("/v1/score", json=bad, headers=SCORING).status_code == 422


def test_scoring_records_once(client: TestClient) -> None:
    first = client.post("/v1/score", json=_payment(), headers=SCORING)
    assert first.status_code == 200
    assert 0 <= first.json()["probability"] <= 1
    assert client.post("/v1/score", json=_payment(), headers=SCORING).status_code == 409


def test_offset_times_are_converted_to_utc(client: TestClient, trained: Settings) -> None:
    body = _payment(transaction_id="API-TZ", occurred_at="2025-03-05T09:00:00-05:00")
    assert client.post("/v1/score", json=body, headers=SCORING).status_code == 200
    stored = Repository(trained.analytics_db).transaction("API-TZ")
    assert stored and stored.occurred_at == "2025-03-05 14:00:00"


def test_analyst_flow_from_queue_to_decision(client: TestClient, trained: Settings) -> None:
    queue = client.get("/v1/alerts", headers=ANALYST).json()
    identifier = queue[0]["transaction_id"]
    detail = client.get(f"/v1/alerts/{identifier}", headers=ANALYST).json()
    assert detail["explanation"] and detail["investigation"] is None

    note = client.post(f"/v1/alerts/{identifier}/investigation", headers=ANALYST)
    assert note.status_code == 200 and note.json()["simulated"] is True
    # The agent never closes an alert by itself.
    detail = client.get(f"/v1/alerts/{identifier}", headers=ANALYST).json()
    assert detail["alert"]["status"] == "ouverte"

    decision = {"decision": "fraude_confirmee", "justification": "Client joint, achat non reconnu.",
                "analyst": "A. Tremblay"}  # fmt: skip
    response = client.post(f"/v1/alerts/{identifier}/decision", json=decision, headers=ANALYST)
    assert response.status_code == 200
    detail = client.get(f"/v1/alerts/{identifier}", headers=ANALYST).json()
    assert detail["alert"]["status"] == "fraude"
    assert detail["decisions"][0]["analyst"] == "A. Tremblay"
    with closing(sqlite3.connect(trained.app_db)) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM decisions")


def test_unknown_alert_and_metrics(client: TestClient) -> None:
    assert client.get("/v1/alerts/NOPE", headers=ANALYST).status_code == 404
    body = client.get("/metrics").text
    assert "http_requests_total" in body and 'route="/v1/alerts/{transaction_id}"' in body
