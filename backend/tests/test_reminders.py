"""Un aviso por umbral. Guardar tarde no rellena los que ya pasaron. Aplazar el plazo los vacía."""

from datetime import UTC, datetime, timedelta

from app.alerts.digest import due_threshold, reminder_batch, seed_reminders
from app.models.opportunity import Opportunity


def _item(days: int) -> Opportunity:
    return Opportunity(
        id="call",
        source_id="curated",
        external_id="call",
        url="https://example.test/call",
        title="Call",
        deadline_at=datetime.now(UTC) + timedelta(days=days),
    )


def test_saving_with_five_days_only_leaves_three_and_one():
    assert seed_reminders(5) == [14, 7]
    assert due_threshold(5, [14, 7]) is None
    assert due_threshold(3, [14, 7]) == 3
    assert due_threshold(1, [14, 7, 3]) == 1


def test_a_missed_day_sends_the_next_threshold_once():
    assert due_threshold(2, [14, 7]) == 3


def test_postponing_the_deadline_clears_reminders():
    item = _item(40)
    saved = [{
        "user_id": "ada",
        "opportunity_id": "call",
        "status": "watching",
        "reminders_sent": [14, 7],
        "reminder_deadline": "2026-01-01T00:00:00+00:00",
    }]
    notes, updates = reminder_batch(saved, [item], datetime.now(UTC).date())
    assert notes == {}
    assert updates[0]["reminders_sent"] == []


def test_one_note_per_user():
    soon = _item(3)
    saved = [
        {
            "user_id": "ada",
            "opportunity_id": "call",
            "status": "watching",
            "reminders_sent": [14, 7],
            "reminder_deadline": soon.deadline_at.isoformat(),
        },
    ]
    notes, updates = reminder_batch(saved, [soon], datetime.now(UTC).date())
    assert len(notes["ada"]) == 1
    assert updates[0]["reminders_sent"] == [3, 7, 14]
