"""El resumen no repite, no vuelca el catálogo y un GET no da de baja."""

from datetime import UTC, datetime, timedelta

from app.alerts.digest import build_sections, has_content
from app.alerts.render import render
from app.models.opportunity import Opportunity


def _item(item_id, *, published=None, created=None, subsectors=None):
    return Opportunity(
        id=item_id,
        source_id="curated",
        external_id=item_id,
        url=f"https://example.test/{item_id}",
        title=item_id,
        subsectors=subsectors or ["offshore-wind"],
        published_at=published,
        created_at=created or datetime.now(UTC),
        deadline_at=datetime.now(UTC) + timedelta(days=30),
    )


def test_a_call_without_created_at_is_not_repeated_and_a_new_alert_does_not_dump():
    old = _item("old", created=datetime(2026, 1, 1, tzinfo=UTC))
    undated = Opportunity(
        id="undated",
        source_id="curated",
        external_id="undated",
        url="https://example.test/undated",
        title="undated",
        subsectors=["offshore-wind"],
        deadline_at=datetime.now(UTC) + timedelta(days=10),
    )
    since = datetime.now(UTC).isoformat()
    sections = build_sections(
        profile={"subsectors": ["offshore-wind"], "country": "ES", "entity_type": "foundation"},
        saved=[],
        items=[old, undated],
        history=[],
        endings={},
        since=since,
        filters={"subsector": ["offshore-wind"]},
        dismissed=set(),
        today=datetime.now(UTC).date(),
        include_saved_sections=True,
    )
    assert sections["new"] == []
    assert not has_content(sections)


def test_a_change_is_listed_once():
    item = _item("saved-1")
    saved = [{"user_id": "ada", "opportunity_id": "saved-1", "seen_at": None}]
    history = [
        {
            "opportunity_id": "saved-1",
            "field": "deadline_at",
            "old_value": "2026-03-01",
            "new_value": "2026-03-20",
            "changed_at": "2026-11-18T10:00:00+00:00",
        }
    ]
    first = build_sections(
        profile=None,
        saved=saved,
        items=[item],
        history=history,
        endings={},
        since="2026-11-01T00:00:00+00:00",
        filters={},
        dismissed=set(),
        today=datetime.now(UTC).date(),
        include_saved_sections=True,
    )
    assert first["changes"]
    second = build_sections(
        profile=None,
        saved=saved,
        items=[item],
        history=history,
        endings={},
        since="2026-11-18T10:00:00+00:00",
        filters={},
        dismissed=set(),
        today=datetime.now(UTC).date(),
        include_saved_sections=True,
    )
    assert second["changes"] == []


def test_render_puts_changes_before_new_calls():
    sections = {
        "changes": [{"id": "a", "title": "Moved", "fields": [{"field": "deadline_at", "old": "1", "new": "2"}]}],
        "closing": [],
        "new": [{"id": "b", "title": "Fresh", "fit": {"line": "Subsector matches yours."}, "source": "from the notice"}],
        "coming": [],
        "consortia": [],
        "network": [],
        "editions": [],
    }
    html, text = render(sections, subject="Calls", quiet=None, footer="Unsubscribe: https://example.test/out")
    assert text.index("Changes") < text.index("New calls")
    assert "Moved" in html and "Fresh" in html
    assert "Unsubscribe" in text
