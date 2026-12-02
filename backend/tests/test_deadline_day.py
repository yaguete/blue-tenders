"""Día de plazo, cubos y un aviso por expediente."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models.opportunity import (
    DeadlineModel,
    Opportunity,
    OpportunityStatus,
    OpportunityType,
    compute_status,
)
from app.search.query import SearchFilters, deadline_bucket, search_opportunities
from app.sources.dates import place


def _item(**kwargs) -> Opportunity:
    base = {
        "id": kwargs.get("id", "1"),
        "source_id": "ted",
        "external_id": kwargs.get("id", "1"),
        "url": "https://example.test",
        "title": "Cable",
    }
    base.update(kwargs)
    return Opportunity(**base)


def test_a_date_only_deadline_stays_open_through_that_calendar_day():
    placed = place("2026-12-31", "Europe/Paris")
    assert placed is not None and placed.has_time is False
    assert placed.day == date(2026, 12, 31)
    item = _item(
        source_id="aides-territoires",
        deadline_at=placed.at,
        deadline_day=placed.day,
        deadline_has_time=False,
    )
    assert compute_status(item, date(2026, 12, 31)) == OpportunityStatus.open
    assert compute_status(item, date(2027, 1, 1)) == OpportunityStatus.closed


def test_a_tender_without_a_deadline_is_undated_for_ninety_days():
    today = date(2026, 12, 1)
    recent = _item(id="recent", published_at=today - timedelta(days=30))
    old = _item(id="old", published_at=today - timedelta(days=120))
    assert deadline_bucket(recent, today) == "undated"
    assert compute_status(recent, today) == OpportunityStatus.open
    assert deadline_bucket(old, today) == "closed"
    found = search_opportunities([recent], SearchFilters(deadline=["open"]), today=today)
    assert found["total"] == 0


def test_a_pin_without_a_deadline_is_upcoming_and_a_permanent_aid_stays_open():
    today = date(2026, 12, 1)
    pin = _item(id="pin", type=OpportunityType.prior_information_notice, published_at=today)
    aid = _item(
        id="aid",
        source_id="aides-territoires",
        type=OpportunityType.grant,
        deadline_model=DeadlineModel.continuous,
        published_at=date(2020, 1, 1),
    )
    ponctuelle = _item(id="once", source_id="aides-territoires", type=OpportunityType.grant, published_at=date(2024, 1, 1))
    assert deadline_bucket(pin, today) == "upcoming"
    assert deadline_bucket(aid, today) == "open"
    assert deadline_bucket(ponctuelle, today) == "closed"


def test_a_closed_call_is_not_closing_soon():
    today = date(2026, 12, 1)
    item = _item(
        deadline_at=datetime(2026, 12, 20, 12, tzinfo=UTC),
        deadline_day=date(2026, 12, 20),
        deadline_has_time=True,
        closed_at=datetime(2026, 11, 1, tzinfo=UTC),
    )
    assert deadline_bucket(item, today) == "closed"


def test_ted_reads_a_request_deadline_and_sorts_notice_types():
    from app.sources.ted import TedSource

    src = TedSource()
    request = src.to_tender(
        {
            "publication-number": "804512-2026",
            "notice-type": "cn-standard",
            "notice-title": {"eng": "Lot 5"},
            "deadline-receipt-request-date-lot": ["2026-12-18+01:00"],
            "deadline-receipt-request-time-lot": ["12:00:00+01:00"],
        }
    )
    assert request.deadline_day == date(2026, 12, 18)
    assert request.deadline_has_time is True
    assert request.deadline_at == datetime(2026, 12, 18, 12, 0, tzinfo=ZoneInfo("Europe/Paris")).astimezone(request.deadline_at.tzinfo)
    assert request.deadline_at.utcoffset() == timedelta(hours=1)

    call = src.to_tender(
        {
            "publication-number": "763286-2025",
            "notice-type": "pin-cfc-standard",
            "notice-title": {"eng": "Alpha Ventus"},
            "deadline-receipt-expressions-date-lot": ["2026-06-01+02:00"],
            "deadline-receipt-expressions-time-lot": ["10:00:00+02:00"],
        }
    )
    assert call.type == OpportunityType.tender
    assert call.deadline_has_time is True
    assert src.to_tender({"publication-number": "1", "notice-type": "veat", "notice-title": {"eng": "x"}}).type == OpportunityType.award
    quiet = src.to_tender({"publication-number": "2", "notice-type": "qu-sy", "notice-title": {"eng": "x"}})
    assert quiet.listed is False
    pmc = src.to_tender({"publication-number": "3", "notice-type": "pmc", "notice-title": {"eng": "x"}})
    assert pmc.type == OpportunityType.prior_information_notice
    try:
        src.to_tender({"publication-number": "4", "notice-type": "corr", "notice-title": {"eng": "x"}})
        raise AssertionError("un tipo desconocido no debe crear ficha")
    except ValueError:
        pass


def test_a_later_notice_of_the_same_procedure_unlists_the_earlier_one():
    from app.pipeline.run import dedupe

    older = _item(id="old", external_id="776803-2026", dedupe_key="proc", published_at=date(2026, 10, 1))
    newer = _item(id="new", external_id="817721-2026", dedupe_key="proc", published_at=date(2026, 11, 1))
    kept = {item.id: item for item in dedupe([older, newer])}
    assert kept["new"].listed is True
    assert kept["old"].listed is False
    assert kept["old"].superseded_by == "new"


def test_an_incoming_notice_that_loses_is_unlisted(tmp_path):
    from app.pipeline.run import dedupe
    from app.store import FileStore

    store = FileStore(tmp_path / "opportunities.json")
    stored = _item(id="stored", external_id="9", source_id="ted", dedupe_key="proc", published_at=date(2026, 11, 2))
    store.upsert_opportunities([stored])
    older = _item(id="older", external_id="1", source_id="ted", dedupe_key="proc", published_at=date(2026, 10, 1))
    kept = {item.id: item for item in dedupe([older], store)}
    assert kept["older"].listed is False
    assert kept["older"].superseded_by == stored.id


def test_spain_keys_match_only_the_same_contracting_authority():
    from app.models.opportunity import Buyer
    from app.pipeline.run import dedupe

    ted = _item(
        id="ted",
        source_id="ted",
        dedupe_key="ES:0065/2026 bis",
        buyer=Buyer(name="ITC", country="ES", identifier="aaa"),
    )
    placsp = _item(
        id="placsp",
        source_id="placsp",
        dedupe_key="ES:0065/2026 bis",
        buyer=Buyer(name="ITC", country="ES", identifier="aaa"),
    )
    other = _item(
        id="other",
        source_id="placsp",
        external_id="other",
        dedupe_key="ES:0065/2026 bis",
        buyer=Buyer(name="Otro", country="ES", identifier="bbb"),
    )
    kept = {item.id: item for item in dedupe([ted, placsp, other])}
    assert kept["placsp"].listed is False
    assert kept["placsp"].superseded_by == "ted"
    assert kept["other"].listed is True


def test_boamp_reads_paris_time_and_a_rectificatif_moves_the_original():
    from app.sources.boamp import BoampSource, rectificatif_patch

    item = BoampSource().to_tender(
        {
            "idweb": "26-108726",
            "objet": "Diques",
            "nature": "APPEL_OFFRE",
            "dateparution": "2026-11-01",
            "donnees": {"dateReceptionOffres": "2026-12-15T12:00:00"},
        }
    )
    assert item.deadline_has_time is True
    assert item.deadline_day == date(2026, 12, 15)
    assert item.deadline_at.astimezone(UTC) == datetime(2026, 12, 15, 11, 0, tzinfo=UTC)
    patch = rectificatif_patch(
        {
            "idweb": "26-113193",
            "nature": "RECTIFICATIF",
            "annonce_lie": ["26-73821"],
            "donnees": {"infosRectif": {"rubDelais": "ReceptionOffres", "lireDate": "2026-12-11T12:00:00"}},
        }
    )
    assert patch["id"] == Opportunity.make_id("boamp", "26-73821")
    assert patch["deadline_day"] == "2026-12-11"
    assert patch["deadline_has_time"] is True


def test_a_structural_patch_keeps_the_enrichment(tmp_path, monkeypatch):
    from app.pipeline.run import enrich
    from app.store import FileStore
    from app.vertical import load_vertical

    store = FileStore(tmp_path / "opportunities.json")
    item = _item(summary_en="Kept", subsectors=["offshore-wind"])
    item.content_hash = item.compute_hash()
    store.upsert_opportunities([item])
    monkeypatch.setattr("app.store.get_store", lambda: store)
    changed = item.model_copy(update={"type": OpportunityType.prior_information_notice, "notice": None, "kind": None})
    changed.notice = None
    changed.kind = None
    changed.summary_en = None
    changed.subsectors = []
    changed.content_hash = item.content_hash
    assert enrich([changed], load_vertical()) == []
    saved = store.get(item.id)
    assert saved.notice.value == "pin"
    assert saved.summary_en == "Kept"
    assert saved.subsectors == ["offshore-wind"]


def test_a_dateless_deadline_is_an_all_day_event():
    from app.api.opportunities import _event

    item = _item(
        deadline_at=datetime(2026, 12, 1, tzinfo=UTC),
        deadline_day=date(2026, 12, 1),
        deadline_has_time=False,
    )
    body = _event(item)
    assert "DTSTART;VALUE=DATE:20261201" in body
    assert "DTEND;VALUE=DATE:20261202" in body


def test_ted_keeps_the_spanish_tax_id_not_the_first_identifier():
    from app.sources.dates import spanish_tax_id
    from app.sources.ted import TedSource

    assert spanish_tax_id(["21050910148851", "A35313170"]) == "A35313170"
    assert spanish_tax_id(["ESA35313170"]) == "A35313170"
    item = TedSource().to_tender(
        {
            "publication-number": "790639-2026",
            "notice-type": "cn-standard",
            "notice-title": {"eng": "Cables"},
            "buyer-name": {"spa": ["ITC"]},
            "buyer-country": ["ESP"],
            "buyer-identifier": ["21050910148851", "A35313170"],
            "internal-identifier-proc": ["0065/2026 Bis"],
            "official-language": ["SPA"],
        }
    )
    assert item.dedupe_key == "ES:0065/2026 bis"
    assert item.buyer is not None and item.buyer.identifier
    assert "A35313170" not in (item.buyer.identifier or "")


def test_boamp_ignores_a_written_offset_and_reads_mapa():
    from app.sources.boamp import BoampSource

    national = BoampSource().to_tender(
        {
            "idweb": "26-113002",
            "objet": "Quai",
            "nature": "APPEL_OFFRE",
            "dateparution": "2026-11-01",
            "datelimitereponse": "2026-12-18T12:00:00+00:00",
            "donnees": {"dateReceptionOffres": "2026-12-18T12:00:00Z"},
        }
    )
    assert national.deadline_at.astimezone(UTC) == datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    mapa = BoampSource().to_tender(
        {
            "idweb": "26-73821",
            "objet": "Fos",
            "nature": "APPEL_OFFRE",
            "dateparution": "2026-07-23",
            "donnees": {"delais": {"receptionOffres": "2026-09-30T12:00:00"}},
        }
    )
    assert mapa.deadline_day == date(2026, 9, 30)
    assert mapa.deadline_at.astimezone(UTC) == datetime(2026, 9, 30, 10, 0, tzinfo=UTC)


def test_the_latest_boamp_extension_wins():
    from app.jobs.ingest_daily import latest_patches
    from app.sources.boamp import rectificatif_patch

    early = rectificatif_patch(
        {
            "idweb": "26-104546",
            "nature": "RECTIFICATIF",
            "dateparution": "2026-11-01",
            "annonce_lie": ["26-73821"],
            "donnees": {"infosRectif": {"rubDelais": "ReceptionOffres", "lireDate": "2026-12-01T12:00:00"}},
        }
    )
    late = rectificatif_patch(
        {
            "idweb": "26-113193",
            "nature": "RECTIFICATIF",
            "dateparution": "2026-11-20",
            "annonce_lie": ["26-73821"],
            "donnees": {"infosRectif": {"rubDelais": "ReceptionOffres", "lireDate": "2026-12-11T12:00:00"}},
        }
    )
    kept = latest_patches([late, early])
    assert len(kept) == 1
    assert kept[0]["deadline_day"] == "2026-12-11"
    assert "dateparution" not in kept[0]


def test_a_patch_does_not_reopen_a_closed_notice(tmp_path, monkeypatch):
    from app.pipeline.run import enrich
    from app.store import FileStore
    from app.vertical import load_vertical

    store = FileStore(tmp_path / "opportunities.json")
    item = _item(listed=False, summary_en="Kept", subsectors=["offshore-wind"])
    item.content_hash = item.compute_hash()
    store.upsert_opportunities([item])
    monkeypatch.setattr("app.store.get_store", lambda: store)
    again = item.model_copy(update={"listed": True})
    again.content_hash = item.content_hash
    enrich([again], load_vertical())
    assert store.get(item.id).listed is False


def test_place_labels_a_clock_without_a_zone():
    placed = place("2026-12-17T23:59:00", "Europe/Madrid")
    assert placed is not None
    assert placed.has_time is True
    assert placed.day == date(2026, 12, 17)
    assert placed.at.astimezone(UTC) == datetime(2026, 12, 17, 22, 59, tzinfo=UTC)
    assert placed.at.tzinfo == ZoneInfo("Europe/Madrid")
