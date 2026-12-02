"""Alertas y recordatorios. Sin clave de Resend se escriben en data/outbox."""

import hashlib
import hmac
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from app.models.opportunity import Opportunity, compute_status
from app.search.query import SearchFilters, search_opportunities
from app.sources.dates import days_until, madrid_today


def unsubscribe_token(alert_id: str, secret: str) -> str:
    return hmac.new(secret.encode(), alert_id.encode(), hashlib.sha256).hexdigest()[:32]


def token_matches(alert_id: str, token: str, secret: str) -> bool:
    return hmac.compare_digest(unsubscribe_token(alert_id, secret), token)


def click_token(alert_id: str, opportunity_id: str, day: str, secret: str) -> str:
    message = f"{alert_id}:{opportunity_id}:{day}"
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()[:32]


def click_matches(alert_id: str, opportunity_id: str, day: str, token: str, secret: str) -> bool:
    return hmac.compare_digest(click_token(alert_id, opportunity_id, day, secret), token)


def new_since(items: list[Opportunity], alert: dict, today: date | None = None) -> list[Opportunity]:
    filters = SearchFilters(**alert.get("filters") or {}, limit=20)
    found = search_opportunities(items, filters, today)["items"]
    watermark = alert.get("last_sent_at")
    if not watermark:
        return found
    stamp = datetime.fromisoformat(watermark)
    fresh = []
    for item in found:
        created = getattr(item, "published_at", None)
        if created is None:
            fresh.append(item)
            continue
        if datetime.combine(created, datetime.min.time(), tzinfo=UTC) > stamp:
            fresh.append(item)
    return fresh


def due_reminders(saved: list[dict], items: list[Opportunity], today: date | None = None) -> list[dict]:
    today = madrid_today(today)
    by_id = {item.id: item for item in items}
    notes = []
    for row in saved:
        item = by_id.get(row.get("opportunity_id"))
        days = days_until(item, today) if item else None
        if item is None or days is None:
            continue
        if days in (14, 3):
            notes.append(
                {
                    "email": row.get("email"),
                    "opportunity_id": item.id,
                    "title": item.title_en or item.title,
                    "days": days,
                    "kind": "deadline",
                }
            )
        if compute_status(item, today).value == "closed" and row.get("status") != "closed":
            notes.append(
                {
                    "email": row.get("email"),
                    "opportunity_id": item.id,
                    "title": item.title_en or item.title,
                    "kind": "status_change",
                }
            )
    return notes


def write_outbox(path: Path, messages: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
    existing.extend(messages)
    path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")


def deliver(messages: list[dict]) -> str:
    """off y outbox guardan el correo en `held` y no lo envían. resend lo manda."""
    from app.settings import settings

    if not messages:
        return "empty"
    mode = (settings.email_delivery or "off").lower()
    if mode == "resend":
        _require_resend(settings)
        return _send_resend(settings, messages)
    _hold(messages)
    return "held"


def _require_resend(settings) -> None:
    missing = []
    if not settings.resend_api_key:
        missing.append("RESEND_API_KEY")
    if not settings.public_base_url:
        missing.append("PUBLIC_BASE_URL")
    if not settings.api_base_url:
        missing.append("API_BASE_URL")
    if "localhost" in (settings.resend_from or ""):
        missing.append("RESEND_FROM")
    if missing:
        raise RuntimeError("email delivery is resend but missing " + ", ".join(missing))


def _hold(messages: list[dict]) -> None:
    from app.store import get_store

    store = get_store()
    for message in messages:
        store.put_outbox(
            {
                "user_id": message.get("user_id"),
                "kind": message.get("kind") or "digest",
                "subject": message.get("subject") or "",
                "html": message.get("html") or f"<pre>{message.get('text') or ''}</pre>",
                "text_body": message.get("text") or "",
                "status": "held",
            }
        )


def _send_resend(settings, messages: list[dict]) -> str:
    import httpx

    from app.store import get_store

    store = get_store()
    for message in messages:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            json={
                "from": settings.resend_from,
                "to": [message["email"]],
                "subject": message["subject"],
                "text": message.get("text") or "",
                "html": message.get("html") or "",
                "headers": {
                    "List-Unsubscribe": f"<{message['unsubscribe_url']}>",
                    "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
                },
            },
            timeout=20,
        )
        response.raise_for_status()
        store.put_outbox(
            {
                "user_id": message.get("user_id"),
                "kind": message.get("kind") or "digest",
                "subject": message.get("subject") or "",
                "html": message.get("html") or "",
                "text_body": message.get("text") or "",
                "status": "sent",
            }
        )
    return "resend"


def reminder_window(today: date | None = None) -> tuple[date, date]:
    today = today or date.today()
    return today, today + timedelta(days=14)
