"""Fallos de la revisión del 18 nov."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.alerts.digest import postponed
from app.api import account as account_api
from app.api import opportunities as opportunities_api
from app.main import app
from app.models.opportunity import Opportunity
from app.settings import settings
from app.store import FileStore, _changed


def test_deadline_formats_are_the_same_instant():
    assert not _changed("deadline_at", "2026-12-01T00:00:00Z", "2026-12-01T00:00:00+00:00")
    assert not postponed("2026-12-01T00:00:00Z", "2026-12-01T00:00:00+00:00")
    assert postponed("2026-01-01T00:00:00+00:00", "2026-06-01T00:00:00Z")


def test_demo_auth_is_refused_when_supabase_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "allow_demo_auth", True)
    monkeypatch.setattr(settings, "supabase_url", "https://example.supabase.co")
    client = TestClient(app)
    assert client.get("/me", headers={"X-Demo-User": "ada"}).status_code == 401


def test_profile_edit_keeps_pic_and_confirmation(tmp_path, monkeypatch):
    store = FileStore(tmp_path / "opportunities.json")
    monkeypatch.setattr(settings, "allow_demo_auth", True)
    monkeypatch.setattr(settings, "supabase_url", "")
    monkeypatch.setattr(account_api, "get_store", lambda: store)
    monkeypatch.setattr("app.main.get_store", lambda: store)
    client = TestClient(app)
    headers = {"X-Demo-User": "ada"}
    client.put(
        "/me/profile",
        headers=headers,
        json={"name": "Ada", "country": "ES", "subsectors": ["offshore-wind"], "pic": "999", "confirm_cordis": True},
    )
    edited = client.put(
        "/me/profile",
        headers=headers,
        json={"name": "Ada Foundation", "description": "Ports and wind."},
    )
    body = edited.json()
    assert body["pic"] == "999"
    assert body["cordis_confirmed_at"]
    assert body["subsectors"] == ["offshore-wind"]
    assert body["description"] == "Ports and wind."


def test_updates_with_a_description_does_not_crash(tmp_path, monkeypatch):
    store = FileStore(tmp_path / "opportunities.json")
    monkeypatch.setattr(settings, "allow_demo_auth", True)
    monkeypatch.setattr(settings, "supabase_url", "")
    monkeypatch.setattr(account_api, "get_store", lambda: store)
    item = Opportunity(
        id="new",
        source_id="curated",
        external_id="new",
        url="https://example.test/new",
        title="New call",
        subsectors=["offshore-wind"],
        created_at=datetime.now(UTC),
        deadline_at=datetime.now(UTC) + timedelta(days=20),
    )
    store.upsert_opportunities([item])
    monkeypatch.setattr("app.main.get_store", lambda: store)
    monkeypatch.setattr("app.store.get_store", lambda: store)
    client = TestClient(app)
    headers = {"X-Demo-User": "ada"}
    client.put(
        "/me/profile",
        headers=headers,
        json={"name": "Ada", "subsectors": ["offshore-wind"], "description": "We build ports."},
    )
    store.set_prefs("ada", updates_seen_at="2020-01-01T00:00:00+00:00")
    response = client.get("/me/updates", headers=headers)
    assert response.status_code == 200
    assert response.json()["sections"]["new"]


def test_a_merged_call_is_not_a_404(tmp_path, monkeypatch):
    store = FileStore(tmp_path / "opportunities.json")
    monkeypatch.setattr(opportunities_api, "get_store", lambda: store)
    monkeypatch.setattr(opportunities_api, "_CACHE", {"at": 0.0, "items": None})
    loser = Opportunity(
        id="old",
        source_id="placsp",
        external_id="1",
        url="https://example.test/old",
        title="Old",
        listed=False,
        superseded_by="new",
    )
    winner = Opportunity(
        id="new",
        source_id="ted",
        external_id="1",
        url="https://example.test/new",
        title="New",
    )
    store.upsert_opportunities([loser, winner])
    client = TestClient(app)
    response = client.get("/opportunities/old")
    assert response.status_code == 200
    assert response.json()["superseded_by"] == "new"


def test_confirming_an_alert_is_a_post(tmp_path, monkeypatch):
    store = FileStore(tmp_path / "opportunities.json")
    monkeypatch.setattr(settings, "allow_demo_auth", True)
    monkeypatch.setattr(settings, "supabase_url", "")
    monkeypatch.setattr(settings, "email_alerts", True)
    monkeypatch.setattr(account_api, "get_store", lambda: store)
    monkeypatch.setattr("app.store.get_store", lambda: store)
    client = TestClient(app)
    created = client.post(
        "/alerts",
        headers={"X-Demo-User": "ada"},
        json={"email": "other@example.org", "cadence": "weekly", "filters": {}},
    )
    alert_id = created.json()["id"]
    token = store.get_alert(alert_id)["unsubscribe_token"]
    assert client.get(f"/alerts/{alert_id}/confirm", params={"token": token}).status_code == 200
    assert store.get_alert(alert_id)["consent_at"] is None
    assert client.post(f"/alerts/{alert_id}/confirm", params={"token": token}).status_code == 200
    assert store.get_alert(alert_id)["consent_at"]
