"""Cuenta sobre FileStore: perfil, guardados, baja por POST y borrado."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api import account as account_api
from app.api import opportunities as opportunities_api
from app.main import app
from app.models.opportunity import Opportunity
from app.settings import settings
from app.store import FileStore


@pytest.fixture
def api(tmp_path, monkeypatch):
    store = FileStore(tmp_path / "opportunities.json")
    monkeypatch.setattr(settings, "allow_demo_auth", True)
    monkeypatch.setattr(settings, "resend_api_key", "")
    monkeypatch.setattr(settings, "email_alerts", True)
    monkeypatch.setattr(settings, "supabase_url", "")
    monkeypatch.setattr(account_api, "get_store", lambda: store)
    monkeypatch.setattr(opportunities_api, "get_store", lambda: store)
    monkeypatch.setattr("app.store.get_store", lambda: store)
    monkeypatch.setattr("app.main.get_store", lambda: store)
    monkeypatch.setattr(opportunities_api, "_CACHE", {"at": 0.0, "items": None})
    item = Opportunity(
        id="call-1",
        source_id="curated",
        external_id="call-1",
        url="https://example.test/call-1",
        title="Offshore wind call",
        title_en="Offshore wind call",
        deadline_at=datetime.now(UTC) + timedelta(days=20),
        subsectors=["offshore-wind"],
        created_at=datetime.now(UTC),
    )
    store.upsert_opportunities([item])
    client = TestClient(app)
    return client, store


def _user(name="ada"):
    return {"X-Demo-User": name}


def test_profile_validation_and_saved_roundtrip(api):
    client, store = api
    bad = client.put("/me/profile", headers=_user(), json={"name": "Ada", "subsectors": ["nope"], "country": "ES"})
    assert bad.status_code == 400
    ok = client.put(
        "/me/profile",
        headers=_user(),
        json={"name": "Ada Foundation", "country": "ES", "entity_type": "foundation", "subsectors": ["offshore-wind"], "trl": 6},
    )
    assert ok.status_code == 200
    assert ok.json()["country"] == "ES"
    saved = client.post("/saved/call-1", headers=_user())
    assert saved.status_code == 200
    patched = client.patch("/saved/call-1", headers=_user(), json={"status": "preparing", "note": "Talk to ports"})
    assert patched.json()["status"] == "preparing"
    listed = client.get("/saved", headers=_user()).json()["items"]
    assert listed[0]["title"] == "Offshore wind call"
    assert listed[0]["note"] == "Talk to ports"
    exported = client.get("/me/export", headers=_user()).json()
    assert exported["profile"]["name"] == "Ada Foundation"
    assert exported["saved"]
    deleted = client.delete("/me", headers=_user())
    assert deleted.status_code == 200
    assert store.organization_for("ada") is None
    assert store.saved_rows("ada") == []


def test_get_does_not_unsubscribe_and_post_does(api):
    client, store = api
    created = client.post(
        "/alerts",
        headers=_user(),
        json={"email": "ada@example.org", "cadence": "weekly", "filters": {"subsector": ["offshore-wind"]}},
    )
    body = created.json()
    fetched = client.get("/alerts/unsubscribe", params={"id": body["id"], "token": store.get_alert(body["id"])["unsubscribe_token"]})
    assert fetched.status_code == 200
    assert store.get_alert(body["id"])["paused"] is False
    token = store.get_alert(body["id"])["unsubscribe_token"]
    posted = client.post(f"/alerts/unsubscribe?id={body['id']}&token={token}")
    assert posted.status_code == 200
    assert store.suppressions()


def test_dismiss_and_reactivate_clears_suppression(api):
    client, store = api
    assert client.post("/opportunities/call-1/dismiss", headers=_user(), json={"reason": "too_big"}).status_code == 200
    assert "call-1" in store.dismissed_ids("ada")
    created = client.post("/alerts", headers=_user(), json={"email": "ada@example.org", "cadence": "weekly", "filters": {}})
    alert_id = created.json()["id"]
    token = store.get_alert(alert_id)["unsubscribe_token"]
    client.post(f"/alerts/unsubscribe?id={alert_id}&token={token}")
    client.patch(f"/alerts/{alert_id}", headers=_user(), json={"paused": False})
    assert store.suppressions() == []
