"""Perfil, guardados, alertas y borrado. La búsqueda no pasa por aquí.

Sin Supabase, solo responde si llega `X-Demo-User` y ALLOW_DEMO_AUTH=1.
Eso existe para la demo local, no para producción.
"""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse

from app.accounts.profile import diff_snapshot, snapshot, validate_profile
from app.alerts.digest import edition_hits, seed_reminders
from app.alerts.render import links
from app.alerts.send import click_matches, token_matches, unsubscribe_token
from app.auth import current_user, identify  # noqa: F401  el asistente importa current_user desde aquí
from app.settings import settings
from app.store import get_store
from app.vertical import load_vertical

router = APIRouter(tags=["account"])

_DISMISS = {"out_of_sector", "not_eligible", "too_big", "already_known"}
_STATUS = {"watching", "preparing", "submitted", "won", "lost", "dropped"}


def _secret() -> str:
    if settings.link_secret:
        return settings.link_secret
    if settings.supabase_url:
        raise HTTPException(status_code=500, detail="LINK_SECRET is required")
    return settings.admin_token or "dev-unsubscribe-secret"


def _ident(authorization: str | None, demo: str | None) -> dict:
    ident = identify(authorization, demo)
    get_store().touch_user(ident["user_id"], ident.get("email") or "", is_anonymous=ident.get("is_anonymous", False))
    return ident


def _real(ident: dict) -> dict:
    if ident.get("is_anonymous"):
        raise HTTPException(status_code=403, detail="Sign in with Google or email to use this.")
    return ident


def _state(org: dict | None, prefs: dict | None, alerts: list[dict]) -> str:
    active = any(not row.get("paused") for row in alerts)
    if org and org.get("subsectors") and active:
        return "complete"
    if prefs and prefs.get("onboarding_skipped"):
        return "skipped"
    return "missing"


def _public_alert(row: dict) -> dict:
    return {
        "id": row.get("id"),
        "kind": row.get("kind") or "search",
        "name": row.get("name"),
        "email": row.get("email"),
        "filters": row.get("filters") or {},
        "cadence": row.get("cadence"),
        "paused": bool(row.get("paused")),
        "empty_digest": bool(row.get("empty_digest")),
        "consent_at": row.get("consent_at"),
        "confirmed_at": row.get("confirmed_at"),
        "last_sent_at": row.get("last_sent_at"),
    }


@router.get("/me")
def me(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    store = get_store()
    uid = ident["user_id"]
    org = store.organization_for(uid)
    prefs = store.prefs(uid)
    alerts = store.alerts_for(uid)
    return {
        "user_id": uid,
        "email": ident.get("email") or (prefs or {}).get("email") or "",
        "is_anonymous": bool(ident.get("is_anonymous")),
        "profile": org,
        "prefs": prefs,
        "onboarding_state": _state(org, prefs, alerts),
        "email_alerts": settings.email_alerts,
        "calendar_token": store.calendar_token(uid),
    }


@router.put("/me/profile")
def save_profile(body: dict, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    store = get_store()
    current = store.organization_for(ident["user_id"]) or {}
    merged = {
        "name": current.get("name"),
        "pic": current.get("pic"),
        "entity_type": current.get("entity_type"),
        "country": current.get("country"),
        "subsectors": current.get("subsectors") or [],
        "basins": current.get("basins") or [],
        "size": current.get("size"),
        "trl": current.get("trl"),
        "role": current.get("role"),
        "description": current.get("description"),
    }
    for key in merged:
        if key in body:
            merged[key] = body.get(key)
    vertical = load_vertical()
    fields = validate_profile(merged, {item.id for item in vertical.active_subsectors})
    pic_changed = "pic" in body and (body.get("pic") or None) != (current.get("pic") or None)
    if pic_changed:
        fields["cordis_confirmed_at"] = datetime.now(UTC).isoformat() if body.get("confirm_cordis") else None
    elif body.get("confirm_cordis"):
        fields["cordis_confirmed_at"] = datetime.now(UTC).isoformat()
    else:
        fields["cordis_confirmed_at"] = current.get("cordis_confirmed_at")
    org = store.save_organization(ident["user_id"], fields)
    if fields["subsectors"] and not current.get("subsectors"):
        store.add_event(ident["user_id"], "profile_completed")
    return org


@router.post("/me/skip")
def skip_onboarding(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    get_store().set_prefs(ident["user_id"], onboarding_skipped=True)
    get_store().add_event(ident["user_id"], "profile_skipped")
    return {"ok": True}


@router.get("/org/lookup")
def org_lookup(q: str, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    _limit_lookup(ident["user_id"])
    from app.accounts.lookup import lookup_orgs

    return {"items": lookup_orgs(get_store(), q)}


_LOOKUP: dict[str, list[float]] = {}


def _limit_lookup(user_id: str) -> None:
    import time

    now = time.monotonic()
    recent = [stamp for stamp in _LOOKUP.get(user_id, []) if now - stamp < 60]
    if len(recent) >= 20:
        raise HTTPException(status_code=429, detail="Too many lookups. Try again in a minute.")
    recent.append(now)
    _LOOKUP[user_id] = recent


@router.post("/saved/{opportunity_id}")
def save_opportunity(opportunity_id: str, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    store = get_store()
    item = store.get(opportunity_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    from app.sources.dates import days_until, madrid_today

    days = days_until(item, madrid_today())
    from app.accounts.profile import snapshot as shot

    deadline = item.deadline_at.isoformat() if item.deadline_at else None
    row = store.save_item(
        ident["user_id"],
        opportunity_id,
        item.title_en or item.title,
        seed_reminders(days),
        reminder_deadline=deadline,
        seen_snapshot=shot(item),
    )
    store.add_event(ident["user_id"], "save", opportunity_id)
    return {"ok": True, "saved": row}


@router.patch("/saved/{opportunity_id}")
def patch_saved(opportunity_id: str, body: dict, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    store = get_store()
    fields = {}
    if "status" in body:
        if body["status"] not in _STATUS:
            raise HTTPException(status_code=400, detail="Unknown status")
        fields["status"] = body["status"]
    if "note" in body:
        fields["note"] = str(body.get("note") or "")[:2000]
    if body.get("seen"):
        item = store.get(opportunity_id)
        fields["seen_at"] = datetime.now(UTC).isoformat()
        fields["seen_snapshot"] = snapshot(item) if item else None
    row = store.update_saved(ident["user_id"], opportunity_id, **fields)
    if row is None:
        raise HTTPException(status_code=404, detail="Not saved")
    if "status" in fields:
        store.add_event(ident["user_id"], "status_change", opportunity_id, {"status": fields["status"]})
    return row


@router.delete("/saved/{opportunity_id}")
def delete_saved(opportunity_id: str, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    get_store().unsave(ident["user_id"], opportunity_id)
    return {"ok": True}


@router.get("/saved")
def list_saved(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    store = get_store()
    saved = store.saved_rows(ident["user_id"])
    ids = [row.get("opportunity_id") for row in saved]
    fetched = store.opportunities_by_ids(ids)
    extra = [item.superseded_by for item in fetched if item.superseded_by]
    fetched.extend(store.opportunities_by_ids(extra))
    items = {item.id: item for item in fetched}
    rows = []
    for row in saved:
        item = items.get(row.get("opportunity_id"))
        if item and item.superseded_by and items.get(item.superseded_by):
            winner = items[item.superseded_by]
            merged = {"id": winner.id, "title": winner.title_en or winner.title}
        else:
            merged = None
        suggestion = _may_be_open(item, items) if item else []
        rows.append(
            {
                **row,
                "title": (item.title_en or item.title) if item else row.get("title"),
                "deadline_at": item.deadline_at.isoformat() if item and item.deadline_at else None,
                "deadline_day": item.deadline_day.isoformat() if item and item.deadline_day else None,
                "deadline_has_time": item.deadline_has_time if item else None,
                "status_call": item.status.value if item and item.status else None,
                "source_id": item.source_id if item else None,
                "programme_id": item.programme_id if item else None,
                "missing": item is None,
                "changes": diff_snapshot(row.get("seen_snapshot"), item) if item and row.get("seen_snapshot") else [],
                "merged_into": merged,
                "may_be_open": suggestion,
            }
        )
    return {"items": rows}


def _may_be_open(item, items: dict) -> list[dict]:
    if item is None or item.notice is None or item.notice.value != "pin":
        return []
    found = []
    for other in items.values():
        if other.id == item.id or not other.searchable():
            continue
        if not (set(other.subsectors) & set(item.subsectors)):
            continue
        same = (item.programme_id and other.programme_id == item.programme_id) or (
            item.funder_id and other.funder_id == item.funder_id
        )
        if same and other.created_at and item.created_at and other.created_at > item.created_at:
            found.append({"id": other.id, "title": other.title_en or other.title})
        if len(found) == 3:
            break
    return found


def _filters(raw: dict) -> dict:
    from app.search.query import SearchFilters

    if not isinstance(raw, dict):
        raise HTTPException(status_code=400, detail="Invalid filters")
    allowed = set(SearchFilters.__dataclass_fields__)
    cleaned = {key: value for key, value in raw.items() if key in allowed}
    try:
        SearchFilters(**cleaned)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid filters") from exc
    return cleaned


@router.post("/alerts")
def create_alert(body: dict, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    store = get_store()
    prefs = store.prefs(ident["user_id"]) or {}
    account_email = (ident.get("email") or prefs.get("email") or "").strip().casefold()
    email = (body.get("email") or account_email).strip().casefold()
    kind = body.get("kind") if body.get("kind") in {"digest", "search"} else "digest"
    filters = _filters(body.get("filters") or {})
    if kind == "digest":
        existing = next((row for row in store.alerts_for(ident["user_id"]) if row.get("kind") == "digest"), None)
        if existing:
            existing["cadence"] = body.get("cadence") if body.get("cadence") in {"daily", "weekly"} else existing.get("cadence")
            existing["filters"] = filters or existing.get("filters")
            if settings.email_alerts and body.get("consent") and account_email:
                existing["email"] = account_email
                existing["consent_at"] = existing.get("consent_at") or datetime.now(UTC).isoformat()
                existing["confirmed_at"] = existing["consent_at"]
                store.clear_suppressions(email=account_email)
            store.upsert_alert(existing)
            return {"id": existing["id"], "pending": False, "unsubscribe_url": links(existing["id"], existing.get("unsubscribe_token") or "")[1]}
    alert_id = uuid4().hex[:12]
    token = unsubscribe_token(alert_id, _secret())
    now = datetime.now(UTC).isoformat()
    own = bool(email) and email == account_email
    pending = bool(email) and not own
    consent = now if settings.email_alerts and own else None
    row = {
        "id": alert_id,
        "user_id": ident["user_id"],
        "email": email or None,
        "filters": filters,
        "cadence": body.get("cadence") if body.get("cadence") in {"daily", "weekly"} else "weekly",
        "kind": kind,
        "name": (body.get("name") or "")[:120] or None,
        "consent_at": consent,
        "confirmed_at": now if pending else (now if consent else None),
        "empty_digest": bool(body.get("empty_digest")),
        "paused": False,
        "last_sent_at": now,
        "unsubscribe_token": token,
        "created_at": now,
    }
    if pending:
        row["confirmed_at"] = None
    store.upsert_alert(row)
    if consent or (settings.email_alerts and own):
        store.clear_suppressions(email=email)
    if pending and settings.email_alerts:
        _queue_confirm(ident["user_id"], email, alert_id, token)
    api_url, page_url = links(alert_id, token)
    return {"id": alert_id, "pending": pending, "unsubscribe_url": page_url, "list_unsubscribe": api_url}


def _queue_confirm(user_id: str, email: str, alert_id: str, token: str) -> None:
    from app.alerts.send import deliver

    front = (settings.public_base_url or "").rstrip("/")
    url = f"{front}/alerts/{alert_id}/confirm?token={token}"
    deliver(
        [
            {
                "user_id": user_id,
                "email": email,
                "kind": "confirm",
                "subject": "Confirm your Blue Tender alert",
                "text": f"Confirm this address to receive alerts: {url}\n",
                "html": f"<p>Confirm this address to receive alerts: <a href=\"{url}\">Confirm</a></p>",
                "unsubscribe_url": links(alert_id, token)[0],
            }
        ]
    )


@router.get("/alerts")
def list_alerts(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    return {"items": [_public_alert(row) for row in get_store().alerts_for(ident["user_id"])]}


@router.patch("/alerts/{alert_id}")
def patch_alert(alert_id: str, body: dict, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    store = get_store()
    row = store.get_alert(alert_id)
    if row is None or row.get("user_id") != ident["user_id"]:
        raise HTTPException(status_code=404, detail="Alert not found")
    if "cadence" in body and body["cadence"] in {"daily", "weekly"}:
        row["cadence"] = body["cadence"]
    if "paused" in body:
        row["paused"] = bool(body["paused"])
        if not row["paused"] and row.get("email"):
            store.clear_suppressions(email=row["email"], alert_id=alert_id)
    if "empty_digest" in body:
        row["empty_digest"] = bool(body["empty_digest"])
    if "filters" in body and isinstance(body["filters"], dict):
        row["filters"] = body["filters"]
    if body.get("consent") and settings.email_alerts:
        email = (ident.get("email") or (store.prefs(ident["user_id"]) or {}).get("email") or "").strip()
        row["email"] = email
        row["consent_at"] = datetime.now(UTC).isoformat()
        row["confirmed_at"] = row["consent_at"]
        store.clear_suppressions(email=email)
    store.upsert_alert(row)
    return _public_alert(row)


@router.delete("/alerts/{alert_id}")
def remove_alert(alert_id: str, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    get_store().delete_alert(ident["user_id"], alert_id)
    return {"ok": True}


@router.get("/alerts/{alert_id}/confirm", response_class=PlainTextResponse)
def confirm_alert_page(alert_id: str, token: str) -> str:
    if not token_matches(alert_id, token, _secret()):
        raise HTTPException(status_code=400, detail="Invalid confirmation link")
    return "Open the page and confirm this address. This link does not confirm it on its own."


@router.post("/alerts/{alert_id}/confirm")
def confirm_alert(alert_id: str, token: str) -> dict:
    if not token_matches(alert_id, token, _secret()):
        raise HTTPException(status_code=400, detail="Invalid confirmation link")
    store = get_store()
    row = store.get_alert(alert_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    now = datetime.now(UTC).isoformat()
    row["confirmed_at"] = now
    row["consent_at"] = row.get("consent_at") or now
    store.upsert_alert(row)
    if row.get("email"):
        store.clear_suppressions(email=row["email"])
    return {"ok": True}


@router.get("/alerts/unsubscribe", response_class=PlainTextResponse)
def unsubscribe_page(id: str, token: str) -> str:
    """Un GET no da de baja: los filtros de correo abren los enlaces solos."""
    if not token_matches(id, token, _secret()):
        raise HTTPException(status_code=400, detail="Invalid unsubscribe link")
    return "Open the page and confirm to unsubscribe. This link does not unsubscribe you on its own."


@router.post("/alerts/unsubscribe", response_class=PlainTextResponse)
async def unsubscribe(id: str, token: str, request: Request) -> str:
    if not token_matches(id, token, _secret()):
        raise HTTPException(status_code=400, detail="Invalid unsubscribe link")
    await request.body()
    store = get_store()
    row = store.get_alert(id)
    email = (row or {}).get("email")
    user_id = (row or {}).get("user_id")
    store.add_suppression(id, email)
    if row:
        row["paused"] = True
        store.upsert_alert(row)
    if user_id:
        store.add_event(user_id, "unsubscribe", metadata={"alert_id": id})
    return "You are unsubscribed. You will not receive further alerts for that search."


@router.post("/events/alert-click")
def alert_click(body: dict) -> dict:
    alert_id = str(body.get("alert_id") or "")
    opportunity_id = str(body.get("opportunity_id") or "")
    ref = str(body.get("ref") or "")
    today = date.today()
    days = [today.isoformat(), (today - timedelta(days=1)).isoformat()]
    if not any(click_matches(alert_id, opportunity_id, day, ref, _secret()) for day in days):
        raise HTTPException(status_code=400, detail="Invalid alert reference")
    store = get_store()
    row = store.get_alert(alert_id)
    if row is None:
        return {"ok": True}
    day = today.isoformat()
    already = any(
        event.get("kind") == "alert_click"
        and event.get("opportunity_id") == opportunity_id
        and str(event.get("created_at") or "").startswith(day)
        and (event.get("metadata") or {}).get("alert_id") == alert_id
        for event in store.events_for(row["user_id"])
    )
    if not already:
        store.add_event(row["user_id"], "alert_click", opportunity_id, {"alert_id": alert_id})
    return {"ok": True}


@router.post("/opportunities/{opportunity_id}/dismiss")
def dismiss(opportunity_id: str, body: dict, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    reason = body.get("reason")
    if reason not in _DISMISS:
        raise HTTPException(status_code=400, detail="Unknown reason")
    if get_store().get(opportunity_id) is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    get_store().dismiss(ident["user_id"], opportunity_id, reason)
    get_store().add_event(ident["user_id"], "not_interested", opportunity_id, {"reason": reason})
    return {"ok": True}


@router.post("/me/editions")
def subscribe_edition(body: dict, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    scope = body.get("scope")
    scope_id = str(body.get("scope_id") or "")
    if scope not in {"opportunity", "programme"} or not scope_id:
        raise HTTPException(status_code=400, detail="Scope and id are required")
    if scope == "opportunity" and get_store().get(scope_id) is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return get_store().edition_subscribe(ident["user_id"], scope, scope_id)


@router.delete("/me/editions")
def unsubscribe_edition(scope: str, scope_id: str, authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _real(_ident(authorization, x_demo_user))
    get_store().edition_unsubscribe(ident["user_id"], scope, scope_id)
    return {"ok": True}


@router.get("/me/updates")
def updates(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    from app.jobs.alerts import sections_for

    store = get_store()
    prefs = store.prefs(ident["user_id"]) or {}
    since = prefs.get("updates_seen_at") or prefs.get("created_at")
    org = store.organization_for(ident["user_id"])
    sections = sections_for(store, ident["user_id"], org, since)
    count = sum(len(sections.get(key) or []) for key in ("changes", "closing", "new", "coming", "consortia", "network", "editions"))
    return {"since": since, "count": count, "sections": sections, "email_alerts": settings.email_alerts}


@router.get("/me/updates/count")
def updates_count(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    store = get_store()
    prefs = store.prefs(ident["user_id"]) or {}
    since = prefs.get("updates_seen_at") or prefs.get("created_at")
    ids = [row.get("opportunity_id") for row in store.saved_rows(ident["user_id"])]
    changes = len(store.history_since(ids, since)) if ids else 0
    return {"count": store.count_created_since(since) + changes}


@router.post("/me/updates/seen")
def updates_seen(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    get_store().set_prefs(ident["user_id"], updates_seen_at=datetime.now(UTC).isoformat())
    return {"ok": True}


@router.get("/me/calendar.ics", response_class=PlainTextResponse)
def calendar_me(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> str:
    ident = _ident(authorization, x_demo_user)
    return _calendar(ident["user_id"])


@router.get("/calendar/{token}.ics", response_class=PlainTextResponse)
def calendar_token(token: str) -> str:
    user_id = get_store().user_for_calendar_token(token)
    if not user_id:
        raise HTTPException(status_code=404, detail="Calendar not found")
    return _calendar(user_id)


def _calendar(user_id: str) -> str:
    from app.api.opportunities import user_calendar

    store = get_store()
    ids = [row.get("opportunity_id") for row in store.saved_rows(user_id)]
    items = [item for item in store.opportunities_by_ids(ids) if item.deadline_at]
    return user_calendar(items)


@router.get("/me/export")
def export_me(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    store = get_store()
    body = store.export_account(ident["user_id"])
    body["conversations"] = [row for row in store.load().get("conversations") or [] if row.get("user_id") == ident["user_id"]]
    body["assistant_messages"] = store.messages_for_user(ident["user_id"])
    body["assistant_uploads"] = [
        {**row, "pages": store.upload_pages(row["id"])} for row in store.uploads_for_user(ident["user_id"])
    ]
    return body


@router.delete("/me")
def delete_me(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    uid = ident["user_id"]
    store = get_store()
    store.delete_account(uid)
    _delete_auth_user(uid)
    return {"ok": True}


def _delete_auth_user(user_id: str) -> None:
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return
    if settings.allow_demo_auth and not _looks_uuid(user_id):
        return
    from supabase import create_client

    client = create_client(settings.supabase_url, settings.supabase_service_role_key)
    client.auth.admin.delete_user(user_id)


def _looks_uuid(value: str) -> bool:
    return len(value) >= 32 and "-" in value


@router.post("/me/merge")
def merge_anonymous(body: dict, authorization: str | None = Header(default=None)) -> dict:
    """El anónimo llega en `anonymous_token`. La sesión es la cuenta que se queda."""
    ident = _real(identify(authorization, None))
    anon = identify(f"Bearer {body.get('anonymous_token') or ''}", None)
    if not anon.get("is_anonymous"):
        raise HTTPException(status_code=400, detail="Nothing to merge")
    if anon["user_id"] == ident["user_id"]:
        return {"ok": True}
    _move(anon["user_id"], ident["user_id"])
    _delete_auth_user(anon["user_id"])
    return {"ok": True}


def _move(source: str, target: str) -> None:
    store = get_store()
    for row in store.saved_rows(source):
        if store.saved_row(target, row["opportunity_id"]) is None:
            row = dict(row)
            row["user_id"] = target
            store._insert("saved_opportunities", row)
        store.unsave(source, row["opportunity_id"])
    for row in store.alerts_for(source):
        row = dict(row)
        row["user_id"] = target
        store.upsert_alert(row)
    for row in store.dismissals_for(source):
        if row.get("opportunity_id") not in store.dismissed_ids(target):
            moved = dict(row)
            moved["user_id"] = target
            store._write_dismissal(moved)
    store.delete_account(source)


@router.get("/me/editions/preview")
def edition_preview(authorization: str | None = Header(default=None), x_demo_user: str | None = Header(default=None)) -> dict:
    ident = _ident(authorization, x_demo_user)
    store = get_store()
    items = store.opportunities()
    by_id = {item.id: item for item in items}
    hits, expired = edition_hits(store.edition_for(ident["user_id"]), items, by_id)
    return {"hits": hits, "expired": [row.get("scope_id") for row in expired]}
