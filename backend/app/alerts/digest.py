"""Secciones del resumen. Las usa el correo y /updates: lo que se ve es lo que se manda."""

import re
from datetime import date, datetime, timedelta

from app.accounts.profile import deadline_source
from app.matching.fit import explain_fit
from app.models.opportunity import Opportunity, compute_status
from app.search.query import SearchFilters, search_opportunities

THRESHOLDS = (14, 7, 3, 1)
_HORIZON = re.compile(r"HORIZON-([A-Z]+\d*)-.*?-(D\d+)-", re.IGNORECASE)


def due_threshold(days: int, sent: list[int]) -> int | None:
    """El menor umbral ya cruzado que aún no se avisó. Negativo: el plazo pasó."""
    if days < 0:
        return None
    pending = [mark for mark in THRESHOLDS if days <= mark and mark not in set(sent)]
    return min(pending) if pending else None


def seed_reminders(days: int | None) -> list[int]:
    """Quien guarda a 5 días no recibe el aviso de 14 ni el de 7: ya pasaron.

    Sin plazo no se marca nada: si el plazo aparece después, hay que avisar.
    """
    if days is None or days < 0:
        return []
    return [mark for mark in THRESHOLDS if days < mark]


def postponed(old: str | None, new: str | None) -> bool:
    """El cierre se aplaza. Se comparan instantes, no el texto (`Z` frente a `+00:00`)."""
    from app.store import _instant

    left, right = _instant(old), _instant(new)
    if left is None or right is None:
        return False
    return right > left


def _created(item: Opportunity) -> datetime | None:
    return item.created_at


def _after(item: Opportunity, since: str | None) -> bool:
    created = _created(item)
    if created is None or not since:
        return created is not None and since is None
    stamp = created if created.tzinfo else created.replace(tzinfo=datetime.now().astimezone().tzinfo)
    try:
        floor = datetime.fromisoformat(since)
    except ValueError:
        return False
    if floor.tzinfo is None:
        floor = floor.replace(tzinfo=stamp.tzinfo)
    return stamp > floor


def build_sections(
    *,
    profile: dict | None,
    saved: list[dict],
    items: list[Opportunity],
    history: list[dict],
    endings: dict,
    since: str | None,
    filters: dict | None,
    dismissed: set[str],
    today: date,
    include_saved_sections: bool,
    network: list[dict] | None = None,
    editions: list[dict] | None = None,
) -> dict:
    by_id = {item.id: item for item in items}
    saved_ids = {row.get("opportunity_id") for row in saved}
    sections: dict[str, list] = {
        "changes": [],
        "closing": [],
        "new": [],
        "coming": [],
        "consortia": [],
        "network": network or [],
        "editions": editions or [],
    }
    if include_saved_sections:
        sections["changes"] = _changes(saved, by_id, history, since)
        sections["closing"] = _closing(saved, by_id, today)
        sections["consortia"] = _consortia(saved, by_id, endings, today)[:5]
    wanted = SearchFilters(**(filters or {}), limit=50, offset=0)
    pool = [item for item in items if not since or _after(item, since)]
    found = search_opportunities(pool, wanted, today)["items"]
    fresh = []
    for item in found:
        if item.id in dismissed or item.id in saved_ids:
            continue
        if since and not _after(item, since):
            continue
        if since is None and _created(item) is None:
            continue
        fit = explain_fit(item, profile)
        if fit and fit["level"] == "likely_ineligible":
            continue
        fresh.append(_new_row(item, fit))
        if len(fresh) == 10:
            break
    sections["new"] = fresh
    if include_saved_sections:
        sections["coming"] = _coming(items, profile, dismissed, since, today)[:5]
    return sections


def has_content(sections: dict) -> bool:
    return any(sections.get(key) for key in ("changes", "closing", "new", "coming", "consortia", "network", "editions"))


def quiet_line(saved: list[dict], by_id: dict, today: date) -> list[dict]:
    rows = []
    for row in saved:
        item = by_id.get(row.get("opportunity_id"))
        if not item or not item.deadline_at:
            continue
        days = (item.deadline_at.date() - today).days
        if 0 <= days <= 30:
            rows.append({"id": item.id, "title": item.title_en or item.title, "days": days})
    return rows


def _changes(saved, by_id, history, since) -> list[dict]:
    grouped: dict[str, list] = {}
    seen_at = {row.get("opportunity_id"): row.get("seen_at") for row in saved}
    saved_ids = set(seen_at)
    for row in history:
        opp = row.get("opportunity_id")
        if opp not in saved_ids:
            continue
        changed = row.get("changed_at") or ""
        if since and changed <= since:
            continue
        seen = seen_at.get(opp)
        if seen and changed <= seen:
            continue
        grouped.setdefault(opp, []).append(row)
    out = []
    for opp, rows in grouped.items():
        item = by_id.get(opp)
        title = (item.title_en or item.title) if item else opp
        out.append(
            {
                "id": opp,
                "title": title,
                "fields": [
                    {"field": row.get("field"), "old": row.get("old_value"), "new": row.get("new_value")}
                    for row in rows
                ],
            }
        )
    return out


def _closing(saved, by_id, today: date) -> list[dict]:
    rows = []
    for row in saved:
        if row.get("status") in {"won", "lost", "dropped"}:
            continue
        item = by_id.get(row.get("opportunity_id"))
        if not item or not item.deadline_at:
            continue
        days = (item.deadline_at.date() - today).days
        if 0 <= days <= 14:
            rows.append(
                {
                    "id": item.id,
                    "title": item.title_en or item.title,
                    "days": days,
                    "deadline_at": item.deadline_at.isoformat(),
                    "source": deadline_source(item),
                }
            )
    rows.sort(key=lambda row: row["days"])
    return rows


def _new_row(item: Opportunity, fit: dict | None) -> dict:
    return {
        "id": item.id,
        "title": item.title_en or item.title,
        "deadline_at": item.deadline_at.isoformat() if item.deadline_at else None,
        "source": deadline_source(item),
        "fit": fit,
        "url_path": f"/opportunities/{item.id}",
    }


def _coming(items, profile, dismissed, since, today) -> list[dict]:
    rows = []
    for item in items:
        if item.id in dismissed or not item.searchable():
            continue
        status = compute_status(item, today)
        if status.value != "forthcoming" and (item.notice is None or item.notice.value != "pin"):
            continue
        if since and not _after(item, since):
            continue
        fit = explain_fit(item, profile)
        if profile and profile.get("subsectors") and fit and "does not overlap" in (fit.get("line") or ""):
            continue
        if fit and fit["level"] == "likely_ineligible":
            continue
        rows.append({"id": item.id, "title": item.title_en or item.title, "fit": fit})
    return rows


def _consortia(saved, by_id, endings, today: date) -> list[dict]:
    horizon = (today + timedelta(days=270)).isoformat()
    floor = today.isoformat()
    rows = []
    for row in saved:
        opp = row.get("opportunity_id")
        record = endings.get(opp) or {}
        names = []
        for pair in record.get("relevant") or []:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            if floor <= str(pair[1] or "") <= horizon:
                names.append(str(pair[0]))
        if not names:
            continue
        item = by_id.get(opp)
        rows.append(
            {
                "id": opp,
                "title": (item.title_en or item.title) if item else opp,
                "partners": names[:8],
            }
        )
    return rows


def reminder_batch(saved: list[dict], items: list[Opportunity], today: date) -> tuple[dict, list[dict]]:
    """Re-siembra si el plazo guardado no es el actual. No mira el historial."""
    from app.store import _instant

    by_id = {item.id: item for item in items}
    updates = []
    notes: dict[str, list] = {}
    for row in saved:
        item = by_id.get(row.get("opportunity_id"))
        if not item or row.get("status") in {"won", "lost", "dropped", "submitted"}:
            continue
        current = item.deadline_at.isoformat() if item.deadline_at else None
        sent = list(row.get("reminders_sent") or [])
        if _instant(current) != _instant(row.get("reminder_deadline")):
            days_now = (item.deadline_at.date() - today).days if item.deadline_at else None
            sent = seed_reminders(days_now)
            row = {**row, "reminders_sent": sent, "reminder_deadline": current}
            updates.append(row)
        if not item.deadline_at:
            continue
        days = (item.deadline_at.date() - today).days
        mark = due_threshold(days, sent)
        if mark is None:
            continue
        notes.setdefault(row["user_id"], []).append(
            {
                "id": item.id,
                "title": item.title_en or item.title,
                "days": days,
                "mark": mark,
                "deadline_at": item.deadline_at.isoformat(),
                "source": deadline_source(item),
            }
        )
        updates.append({**row, "reminders_sent": sorted(set(sent) | {mark}), "reminder_deadline": current})
    return notes, updates


def topic_key(topic_id: str | None) -> tuple[str, str] | None:
    if not topic_id:
        return None
    found = _HORIZON.search(topic_id)
    if not found:
        return None
    return found.group(1).upper(), found.group(2).upper()


def edition_hits(subscriptions: list[dict], items: list[Opportunity], by_saved_id: dict[str, Opportunity]) -> tuple[list[dict], list[dict]]:
    """Coincidencias posibles y suscripciones de más de 18 meses sin ninguna."""
    hits = []
    expired = []
    now = datetime.now().astimezone()
    for sub in subscriptions:
        created = sub.get("created_at") or ""
        try:
            started = datetime.fromisoformat(created)
        except ValueError:
            continue
        if started.tzinfo is None:
            started = started.replace(tzinfo=now.tzinfo)
        age = now - started
        matches = []
        if sub.get("scope") == "programme":
            programme = sub.get("scope_id")
            for item in items:
                if item.programme_id != programme or not _newer(item, started):
                    continue
                matches.append(item)
        else:
            origin = by_saved_id.get(sub.get("scope_id"))
            if origin is None:
                if age > timedelta(days=540):
                    expired.append(sub)
                continue
            origin_topic = topic_key(origin.topic_id)
            for item in items:
                if item.id == origin.id or not _newer(item, started):
                    continue
                if not (set(item.subsectors) & set(origin.subsectors)):
                    continue
                same_programme = origin.programme_id and item.programme_id == origin.programme_id
                same_funder = not origin.programme_id and origin.funder_id and item.funder_id == origin.funder_id
                same_page = origin.source_id == "watched" and item.external_id == origin.external_id
                if origin_topic and topic_key(item.topic_id) != origin_topic:
                    continue
                if not (same_programme or same_funder or same_page or origin_topic):
                    continue
                matches.append(item)
        if matches:
            hits.append(
                {
                    "scope": sub.get("scope"),
                    "scope_id": sub.get("scope_id"),
                    "title": (by_saved_id.get(sub.get("scope_id")).title if sub.get("scope") == "opportunity" and by_saved_id.get(sub.get("scope_id")) else sub.get("scope_id")),
                    "matches": [{"id": item.id, "title": item.title_en or item.title} for item in matches[:3]],
                }
            )
        elif age > timedelta(days=540):
            expired.append(sub)
    return hits, expired


def _newer(item: Opportunity, started: datetime) -> bool:
    if item.created_at is None:
        return False
    created = item.created_at if item.created_at.tzinfo else item.created_at.replace(tzinfo=started.tzinfo)
    return created > started


def network_hits(pic: str, participations: list[dict], saved_ids: set[str], endings: dict, awards: list[Opportunity], since: str | None) -> list[dict]:
    if not pic:
        return []
    mine = {row.get("project_id") for row in participations if str(row.get("pic") or "") == pic}
    if not mine:
        return []
    partners: dict[str, dict] = {}
    for row in participations:
        if row.get("project_id") not in mine or str(row.get("pic") or "") == pic:
            continue
        key = str(row.get("pic") or row.get("org_name") or "")
        if key:
            partners[key] = row
    names = {str(row.get("org_name") or "").casefold() for row in partners.values() if row.get("org_name")}
    hits = []
    today = date.today()
    horizon = (today + timedelta(days=270)).isoformat()
    for opp in saved_ids:
        for pair in (endings.get(opp) or {}).get("relevant") or []:
            if isinstance(pair, (list, tuple)) and str(pair[0]) in partners and today.isoformat() <= str(pair[1] or "") <= horizon:
                partner = partners[str(pair[0])]
                hits.append(
                    {
                        "name": partner.get("org_name"),
                        "where": "wrapping_up",
                        "opportunity_id": opp,
                    }
                )
    for award in awards:
        if since and not _after(award, since):
            continue
        winner = next((fact.value for fact in award.facts if fact.field == "winner_name"), None)
        if isinstance(winner, str) and winner.casefold() in names:
            hits.append({"name": winner, "where": "award", "opportunity_id": award.id, "title": award.title_en or award.title})
    return hits[:5]
