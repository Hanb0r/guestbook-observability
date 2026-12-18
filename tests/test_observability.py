import logging

from fastapi.testclient import TestClient

from main import app, logger

client = TestClient(app)


def test_health_is_cheap_and_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_503_without_db():
    response = client.get("/ready")
    assert response.status_code == 503


def test_metrics_exposes_red():
    client.get("/health")
    body = client.get("/metrics").text
    assert "http_requests_total" in body
    assert "http_request_duration_seconds_bucket" in body


def test_webhook_logs_alert(caplog, monkeypatch):
    monkeypatch.setattr(logger, "propagate", True)
    payload = {
        "alerts": [
            {
                "status": "firing",
                "labels": {"alertname": "HighRequestRate", "severity": "warning"},
            }
        ]
    }
    with caplog.at_level(logging.WARNING, logger="guestbook"):
        assert client.post("/alerts/webhook", json=payload).status_code == 200
    record = next(r for r in caplog.records if r.getMessage() == "alert_received")
    assert record.fields["alertname"] == "HighRequestRate"
