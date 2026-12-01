from datetime import UTC, datetime, timedelta

from app.api.opportunities import user_calendar
from app.models.opportunity import Opportunity
from app.store import FileStore


def test_calendar_lists_saved_deadlines_and_is_revoked_with_the_account(tmp_path):
    store = FileStore(tmp_path / "opportunities.json")
    item = Opportunity(
        id="call",
        source_id="curated",
        external_id="call",
        url="https://example.test/call",
        title="Call",
        deadline_at=datetime.now(UTC) + timedelta(days=20),
    )
    store.upsert_opportunities([item])
    store.touch_user("ada", "ada@example.org")
    store.save_item("ada", "call", "Call", [])
    token = store.calendar_token("ada")
    body = user_calendar([item])
    assert "BEGIN:VALARM" in body
    assert "UID:call@blue-tender" in body
    assert store.user_for_calendar_token(token) == "ada"
    store.delete_account("ada")
    assert store.user_for_calendar_token(token) is None
