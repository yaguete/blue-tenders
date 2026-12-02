"""Búsqueda y ficha. Público, sin cuenta."""

import threading
import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from html import unescape
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse

from app.matching.fit import explain_fit
from app.models.opportunity import Opportunity, OpportunityKind, compute_status
from app.partners.track_record import ending_soon_for, track_record_for, wrapping_up_counts
from app.quality.text import plain_text
from app.search.query import SearchFilters, match_reason, search_opportunities, suggest_relaxation
from app.search.stats import platform_stats
from app.vertical import load_vertical

_CACHE: dict = {"at": 0.0, "items": None}
_ENDINGS_CACHE: dict = {"at": 0.0, "rows": None}
_STATS_CACHE: dict = {"at": 0.0, "body": None}
_CACHE_TTL = 300
_RETRY_AFTER = 30
_LOAD_LOCK = threading.Lock()
_ENDINGS_LOCK = threading.Lock()


def _cached(slot: dict, lock: threading.Lock, key: str, load):
    """Una sola lectura a la vez. Con copia previa, el resto no espera y un fallo no la tira.

    Con varias lecturas de `opportunities` a la vez, Postgres corta cada una a los 8 s
    (`statement_timeout` del rol de la API) y el caché no se llena nunca.
    """
    stale = slot[key]
    if stale is not None and time.monotonic() - slot["at"] < _CACHE_TTL:
        return stale
    if not lock.acquire(blocking=stale is None):
        return stale
    try:
        if slot[key] is not None and time.monotonic() - slot["at"] < _CACHE_TTL:
            return slot[key]
        try:
            value = load()
        except Exception:
            if stale is None:
                raise
            slot["at"] = time.monotonic() - _CACHE_TTL + _RETRY_AFTER
            return stale
        slot["at"] = time.monotonic()
        slot[key] = value
        return value
    finally:
        lock.release()


def cached_opportunities():
    return _cached(_CACHE, _LOAD_LOCK, "items", lambda: get_store().opportunities())


def cached_endings():
    """Socios relevantes que acaban, por convocatoria. Unas 100 filas pequeñas, no la tabla."""
    return _cached(_ENDINGS_CACHE, _ENDINGS_LOCK, "rows", lambda: get_store().ending_relevance())


def cached_stats() -> dict:
    """La frescura pagina `ingest_runs` entera. No hace falta repetirlo en cada visita."""
    now = time.monotonic()
    if _STATS_CACHE["body"] is not None and now - _STATS_CACHE["at"] < 300:
        return _STATS_CACHE["body"]
    items = cached_opportunities()
    body = platform_stats(items, get_store().source_freshness())
    counts = wrapping_up_counts(
        cached_endings(), date.today(), load_vertical().track_record.ending_window_months
    )
    grants = {item.id for item in items if item.kind == OpportunityKind.grant}
    body["wrapping_up"] = sum(1 for opportunity_id in counts if opportunity_id in grants)
    _STATS_CACHE["at"] = now
    _STATS_CACHE["body"] = body
    return body


from app.store import get_store

router = APIRouter(prefix="/opportunities", tags=["opportunities"])


def _filters(
    q: str | None,
    kind: list[str],
    status: list[str],
    subsector: list[str],
    programme_id: list[str],
    country: list[str],
    entity_type: str | None,
    consortium_required: bool | None,
    mission_ocean: bool | None,
    amount_min: float | None,
    amount_max: float | None,
    cofunding_min: float | None,
    sea_basin: list[str],
    trl: int | None,
    closing_within_days: int | None,
    deadline: list[str],
    exclude_unknown: bool,
    limit: int,
    offset: int,
) -> SearchFilters:
    return SearchFilters(
        q=q,
        kind=kind,
        status=status,
        subsector=subsector,
        programme_id=programme_id,
        country=country or [],
        entity_type=entity_type,
        consortium_required=consortium_required,
        mission_ocean=mission_ocean,
        amount_min=amount_min,
        amount_max=amount_max,
        cofunding_min=cofunding_min,
        sea_basin=sea_basin,
        trl=trl,
        closing_within_days=closing_within_days,
        deadline=deadline,
        exclude_unknown=exclude_unknown,
        limit=limit,
        offset=offset,
    )


@router.get("")
def search(
    q: str | None = None,
    kind: Annotated[list[str] | None, Query()] = None,
    status: Annotated[list[str] | None, Query()] = None,
    subsector: Annotated[list[str] | None, Query()] = None,
    programme_id: Annotated[list[str] | None, Query()] = None,
    country: Annotated[list[str] | None, Query()] = None,
    entity_type: str | None = None,
    consortium_required: bool | None = None,
    mission_ocean: bool | None = None,
    amount_min: float | None = None,
    amount_max: float | None = None,
    cofunding_min: float | None = None,
    sea_basin: Annotated[list[str] | None, Query()] = None,
    trl: int | None = None,
    closing_within_days: int | None = None,
    deadline: Annotated[list[str] | None, Query()] = None,
    exclude_unknown: bool = False,
    wrapping_up: bool = False,
    limit: Annotated[int, Query(le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    profile_subsector: Annotated[list[str] | None, Query()] = None,
    profile_country: str | None = None,
    profile_entity: str | None = None,
    profile_trl: int | None = None,
    include_ineligible: bool = False,
    authorization: Annotated[str | None, Header()] = None,
    x_demo_user: Annotated[str | None, Header()] = None,
) -> dict:
    items = cached_opportunities()
    # El aviso de la tarjeta se calcula siempre. El interruptor deja solo las subvenciones
    # con socios del historial relevante que acaban en la ventana: el subsector solo no distingue.
    counts_by_id = wrapping_up_counts(
        cached_endings(), date.today(), load_vertical().track_record.ending_window_months
    )
    if wrapping_up:
        items = [
            item
            for item in items
            if item.kind == OpportunityKind.grant and counts_by_id.get(item.id)
        ]
    filters = _filters(
        q, kind or [], status or [], subsector or [], programme_id or [], country or [], entity_type,
        consortium_required, mission_ocean, amount_min, amount_max, cofunding_min, sea_basin or [],
        trl, closing_within_days, deadline or [], exclude_unknown, limit, offset,
    )
    profile = None
    if profile_country or profile_entity or profile_subsector or profile_trl:
        profile = {
            "country": profile_country,
            "entity_type": profile_entity,
            "subsectors": profile_subsector or [],
            "trl": profile_trl,
        }
    dismissed = set()
    from app.auth import optional_identity

    ident = optional_identity(authorization, x_demo_user)
    if ident:
        dismissed = get_store().dismissed_ids(ident["user_id"])
    if profile or dismissed:
        wide = replace(filters, limit=10000, offset=0)
        found = search_opportunities(items, wide)
    else:
        found = search_opportunities(items, filters)
    rows = []
    for item in found["items"]:
        row = _card(item, counts_by_id.get(item.id))
        if q:
            row["why"] = match_reason(item, q)
        fit = explain_fit(item, profile)
        if fit:
            row["fit"] = fit
        rows.append(row)
    if profile:
        rows.sort(key=lambda row: {"strong": 0, "possible": 1, "check": 2, "likely_ineligible": 3}.get(
            (row.get("fit") or {}).get("level"), 2
        ))
        hidden = sum(1 for row in rows if (row.get("fit") or {}).get("level") == "likely_ineligible")
        if not include_ineligible:
            rows = [row for row in rows if (row.get("fit") or {}).get("level") != "likely_ineligible"]
    else:
        hidden = 0
    if dismissed:
        rows = [row for row in rows if row["id"] not in dismissed]
    if profile or dismissed:
        total = len(rows)
        page = rows[offset : offset + limit]
    else:
        total = found["total"]
        page = rows
    suggestion = suggest_relaxation(items, filters) if total == 0 else None
    return {
        "total": total,
        "counts": found["counts"],
        "unknown": found["unknown"],
        "facets": found["facets"],
        "hidden_ineligible": hidden,
        "suggestion": suggestion,
        "items": page,
    }


@router.get("/stats")
def stats() -> dict:
    return cached_stats()


@router.get("/{opportunity_id}")
def detail(
    opportunity_id: str,
    authorization: Annotated[str | None, Header()] = None,
    x_demo_user: Annotated[str | None, Header()] = None,
) -> dict:
    store = get_store()
    item = store.get(opportunity_id)
    if item is None or (not item.searchable() and not item.superseded_by):
        raise HTTPException(status_code=404, detail="Opportunity not found")
    payload = item.model_dump(mode="json")
    for field in ("title", "title_en", "description"):
        payload[field] = unescape(payload[field]) if payload.get(field) else payload.get(field)
    payload["summary_en"] = plain_text(payload.get("summary_en")) or None
    analysis = payload.get("analysis")
    if analysis:
        analysis["summary"] = plain_text(analysis.get("summary")) or None
        for block in analysis.get("blocks") or []:
            block["heading"] = plain_text(block.get("heading"))
            block["text"] = plain_text(block.get("text"))
    payload["status"] = compute_status(item).value
    vertical = load_vertical()
    record = track_record_for(item, store, vertical)
    payload["track_record"] = record
    payload["partners"] = record["items"]
    if item.kind != OpportunityKind.tender:
        payload["ending_soon"] = ending_soon_for(item, store, vertical, track=record)
    payload["awards"] = store.awards_for(item.call_id)
    payload["updated_at"] = item.analysis.updated_at.isoformat() if item.analysis and item.analysis.updated_at else None
    from app.auth import optional_identity

    ident = optional_identity(authorization, x_demo_user)
    if ident:
        org = store.organization_for(ident["user_id"])
        payload["fit"] = explain_fit(item, org)
        payload["saved"] = store.saved_row(ident["user_id"], item.id)
        payload["dismissed"] = item.id in store.dismissed_ids(ident["user_id"])
    if item.superseded_by:
        payload["superseded_by"] = item.superseded_by
    return payload


@router.get("/{opportunity_id}/calendar", response_class=PlainTextResponse)
def calendar(opportunity_id: str) -> str:
    item = get_store().get(opportunity_id)
    if item is None or item.deadline_at is None:
        raise HTTPException(status_code=404, detail="No deadline to export")
    return _ics(item)


def _card(item: Opportunity, wrapping_up: int | None = None) -> dict:
    row = {
        "id": item.id,
        "title": unescape(item.title) if item.title else item.title,
        "title_en": unescape(item.title_en) if item.title_en else item.title_en,
        "summary_en": plain_text(item.summary_en) or None,
        "kind": item.kind.value if item.kind else None,
        "notice": item.notice.value if item.notice else None,
        "status": item.status.value if item.status else None,
        "programme_id": item.programme_id,
        "funder_id": item.funder_id,
        "country": item.country,
        "deadline_at": item.deadline_at.isoformat() if item.deadline_at else None,
        "deadline_day": item.deadline_day.isoformat() if item.deadline_day else None,
        "deadline_has_time": item.deadline_has_time,
        "opens_at": item.opens_at.isoformat() if item.opens_at else None,
        "published_at": item.published_at.isoformat() if item.published_at else None,
        "budget_total_eur": item.budget_total_eur,
        "budget_amount": item.budget.amount if item.budget else None,
        "budget_currency": item.budget.currency if item.budget else None,
        "amount_min_eur": item.amount_min_eur,
        "amount_max_eur": item.amount_max_eur,
        "cofunding_min": item.cofunding_min,
        "cofunding_max": item.cofunding_max,
        "subsectors": item.subsectors,
        "relevance": item.relevance,
        "url": item.url,
        "language": item.language,
    }
    if item.kind == OpportunityKind.grant and wrapping_up:
        row["wrapping_up"] = wrapping_up
    return row


def user_calendar(items: list[Opportunity]) -> str:
    events = [_event(item) for item in items if item.deadline_at]
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//blue-tender//EN\r\n" + "".join(events) + "END:VCALENDAR\r\n"


def _ics(item: Opportunity) -> str:
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//blue-tender//EN\r\n" + _event(item) + "END:VCALENDAR\r\n"


def _ics_text(value: str) -> str:
    text = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    line = f"SUMMARY:{text}"
    folded = []
    while len(line.encode("utf-8")) > 75:
        cut = 73
        while len(line[:cut].encode("utf-8")) > 75:
            cut -= 1
        folded.append(line[:cut])
        line = " " + line[cut:]
    folded.append(line)
    return "\r\n".join(folded)


def _event(item: Opportunity) -> str:
    when = item.deadline_at
    assert when is not None
    title = (item.title_en or item.title).replace("\n", " ")
    alarms = ""
    for days in (14, 7, 3, 1):
        alarms += (
            "BEGIN:VALARM\r\n"
            f"TRIGGER:-P{days}D\r\n"
            "ACTION:DISPLAY\r\n"
            f"DESCRIPTION:Deadline in {days} days\r\n"
            "END:VALARM\r\n"
        )
    if item.deadline_has_time is False and item.deadline_day:
        start = item.deadline_day.strftime("%Y%m%d")
        end = (item.deadline_day + timedelta(days=1)).strftime("%Y%m%d")
        when_lines = f"DTSTART;VALUE=DATE:{start}\r\nDTEND;VALUE=DATE:{end}\r\n"
    else:
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        stamp = when.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
        when_lines = f"DTSTART:{stamp}\r\n"
    return (
        "BEGIN:VEVENT\r\n"
        f"UID:{item.id}@blue-tender\r\n"
        f"DTSTAMP:{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}\r\n"
        f"{when_lines}"
        f"{_ics_text(title)}\r\n"
        f"URL:{item.url}\r\n"
        f"{alarms}"
        "END:VEVENT\r\n"
    )


@router.post("/{opportunity_id}/report")
def report(opportunity_id: str, body: dict) -> dict:
    store = get_store()
    item = store.get(opportunity_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    data = store.load()
    entry = {
        "opportunity_id": opportunity_id,
        "field": body.get("field"),
        "note": (body.get("note") or "")[:500],
        "at": date.today().isoformat(),
    }
    data["reports"].append(entry)
    data["reviews"].append({**entry, "reason": "user_report", "resolved": False})
    store.save(data)
    return {"ok": True}
