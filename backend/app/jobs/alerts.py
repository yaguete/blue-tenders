"""Resumen diario o semanal. No manda un correo vacío. Con el correo apagado queda en held."""

import argparse
from datetime import UTC, datetime

from app.alerts.digest import (
    build_sections,
    edition_hits,
    has_content,
    network_hits,
    quiet_line,
    reminder_batch,
)
from app.alerts.render import links, render
from app.alerts.send import deliver
from app.alerts.why import why_for_you
from app.store import get_store


def sections_for(store, user_id: str, profile: dict | None, since: str | None) -> dict:
    saved = store.saved_rows(user_id)
    ids = [row.get("opportunity_id") for row in saved if row.get("opportunity_id")]
    saved_items = store.opportunities_by_ids(ids)
    fresh = store.opportunities_created_since(since)
    by_key = {item.id: item for item in saved_items}
    for item in fresh:
        by_key.setdefault(item.id, item)
    items = list(by_key.values())
    dismissed = store.dismissed_ids(user_id)
    history = store.history_since(ids, since)
    endings = store.ending_relevance() if hasattr(store, "ending_relevance") else {}
    filters = {}
    if profile and profile.get("subsectors"):
        filters = {"subsector": list(profile["subsectors"])}
    network = []
    if profile and profile.get("pic") and profile.get("cordis_confirmed_at"):
        awards = [item for item in fresh if item.notice and item.notice.value == "award_notice"]
        network = network_hits(
            profile["pic"], store.participations_for_pic(profile["pic"]), set(ids), endings, awards, since
        )
    hits, _expired = edition_hits(store.edition_for(user_id), items, {item.id: item for item in items})
    return build_sections(
        profile=profile,
        saved=saved,
        items=items,
        history=history,
        endings=endings,
        since=since,
        filters=filters,
        dismissed=dismissed,
        today=datetime.now(UTC).date(),
        include_saved_sections=True,
        network=network,
        editions=hits,
    )


def _personalise(sections: dict, profile: dict | None, items: list) -> None:
    from app.settings import settings

    if not settings.digest_why or not profile or not profile.get("description"):
        return
    by_id = {item.id: item for item in items}
    for row in sections.get("new") or []:
        item = by_id.get(row.get("id"))
        if item is None:
            continue
        line, origin = why_for_you(item, profile)
        if line and origin == "generated":
            row["why"] = {"line": line, "origin": origin}


def run(cadence: str, *, reminders: bool = False) -> str:
    store = get_store()
    messages = _digest_messages(store, cadence)
    if reminders:
        messages.extend(_reminder_messages(store))
    if not messages:
        print(f"[alerts] {cadence}: nothing to send")
        return "empty"
    result = deliver(messages)
    now = datetime.now(UTC).isoformat()
    for message in messages:
        alert = message.get("alert")
        if alert:
            alert["last_sent_at"] = now
            store.upsert_alert(alert)
        if message.get("user_id") and message.get("kind") == "digest":
            store.add_event(message["user_id"], "digest_sent")
    return result


def _digest_messages(store, cadence: str) -> list[dict]:
    suppressed_ids = {row.get("id") for row in store.suppressions()}
    suppressed_emails = {row.get("email") for row in store.suppressions() if row.get("email")}
    items = store.opportunities()
    now = datetime.now(UTC)
    messages = []
    seen_new: dict[str, set] = {}
    saved_section_users: set[str] = set()
    alerts = sorted(store.alerts_due(cadence), key=lambda row: (row.get("created_at") or "", row.get("id") or ""))
    for alert in alerts:
        if alert.get("id") in suppressed_ids or alert.get("email") in suppressed_emails:
            alert["last_sent_at"] = now.isoformat()
            store.upsert_alert(alert)
            continue
        user_id = alert.get("user_id")
        profile = store.organization_for(user_id) if user_id else None
        saved = store.saved_rows(user_id) if user_id else []
        include_saved = alert.get("kind") == "digest" and user_id not in saved_section_users
        sections = build_sections(
            profile=profile,
            saved=saved,
            items=items,
            history=store.history_since([row.get("opportunity_id") for row in saved], alert.get("last_sent_at")),
            endings=store.ending_relevance() if hasattr(store, "ending_relevance") else {},
            since=alert.get("last_sent_at"),
            filters=alert.get("filters") or {},
            dismissed=store.dismissed_ids(user_id) if user_id else set(),
            today=now.date(),
            include_saved_sections=include_saved,
        )
        already = seen_new.setdefault(user_id, set())
        sections["new"] = [row for row in sections["new"] if row["id"] not in already]
        already.update(row["id"] for row in sections["new"])
        if include_saved:
            saved_section_users.add(user_id)
        _personalise(sections, profile, items)
        _stamp(sections, alert["id"])
        quiet = None
        send = has_content(sections)
        if not send and alert.get("empty_digest"):
            by_id = {item.id: item for item in items}
            upcoming = quiet_line(saved, by_id, now.date())
            if upcoming:
                quiet = "Nothing new this week. Calls you follow that close in the next 30 days are listed below."
                sections = {**sections, "closing": upcoming}
                send = True
        if not send or not alert.get("email"):
            alert["last_sent_at"] = now.isoformat()
            store.upsert_alert(alert)
            continue
        api_url, page_url = links(alert["id"], alert.get("unsubscribe_token") or "")
        subject = "Calls matching your search"
        footer = f"You signed up as {alert.get('email')}. Unsubscribe: {page_url}"
        html, text = render(sections, subject=subject, quiet=quiet, footer=footer)
        messages.append(
            {
                "user_id": user_id,
                "email": alert["email"],
                "kind": "digest",
                "subject": subject,
                "html": html,
                "text": text,
                "unsubscribe_url": api_url,
                "alert": alert,
            }
        )
    return messages


def _stamp(sections: dict, alert_id: str) -> None:
    from datetime import date

    from app.alerts.send import click_token
    from app.api.account import _secret
    from app.settings import settings

    base = (settings.public_base_url or "").rstrip("/")
    if not base:
        return
    day = date.today().isoformat()
    secret = _secret()
    for rows in sections.values():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            token = click_token(alert_id, row["id"], day, secret)
            row["href"] = f"{base}/opportunities/{row['id']}?ref={token}&alert={alert_id}"


def _reminder_messages(store) -> list[dict]:
    saved = store.all_saved()
    ids = [row.get("opportunity_id") for row in saved if row.get("opportunity_id")]
    items = store.opportunities_by_ids(ids)
    notes, updates = reminder_batch(saved, items, datetime.now(UTC).date())
    for row in updates:
        store.update_saved(
            row["user_id"],
            row["opportunity_id"],
            reminders_sent=row.get("reminders_sent") or [],
            reminder_deadline=row.get("reminder_deadline"),
        )
    messages = []
    for user_id, rows in notes.items():
        prefs = store.prefs(user_id) or {}
        email = prefs.get("email")
        if not email or email in {row.get("email") for row in store.suppressions()}:
            continue
        alert = next(
            (
                row
                for row in store.alerts_for(user_id)
                if row.get("consent_at") and not row.get("paused") and row.get("unsubscribe_token")
            ),
            None,
        )
        if alert is None:
            continue
        api_url, _page = links(alert["id"], alert.get("unsubscribe_token") or "")
        lines = [f"- {row['title']} ({row['days']} days)" for row in rows]
        text = "Deadlines you follow:\n" + "\n".join(lines) + "\n"
        messages.append(
            {
                "user_id": user_id,
                "email": email,
                "kind": "reminders",
                "subject": "Deadlines coming up",
                "html": "<p>" + text.replace("\n", "<br>") + "</p>",
                "text": text,
                "unsubscribe_url": api_url,
            }
        )
    return messages


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--digest", choices=["daily", "weekly"], required=True)
    parser.add_argument("--reminders", action="store_true")
    args = parser.parse_args()
    run(args.digest, reminders=args.reminders)


if __name__ == "__main__":
    main()
