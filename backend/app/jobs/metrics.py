"""Organizaciones activas por semana: guardaron al menos una convocatoria. Sin cuentas internas."""

import json
from datetime import UTC, datetime, timedelta

from app.store import get_store


def run(store=None) -> dict:
    store = store or get_store()
    since = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    internal = {row["user_id"] for row in store._all("user_prefs") if row.get("is_internal")}
    orgs = {row["id"]: row for row in store._all("organizations")}
    membership = {row["user_id"]: row["org_id"] for row in store._all("memberships")}
    active = set()
    saves = 0
    for event in store.recent_events(since):
        if event.get("user_id") in internal:
            continue
        if event.get("kind") != "save":
            continue
        saves += 1
        org_id = membership.get(event["user_id"])
        org = orgs.get(org_id) or {}
        active.add(org.get("pic") or org_id or event["user_id"])
    body = {
        "week": datetime.now(UTC).strftime("%G-W%V"),
        "active_organisations": len(active),
        "saves": saves,
        "dismissals": sum(1 for event in store.recent_events(since) if event.get("kind") == "not_interested"),
        "unsubscribes": sum(1 for event in store.recent_events(since) if event.get("kind") == "unsubscribe"),
    }
    path = store.path if hasattr(store, "path") else None
    if path is not None:
        target = path.with_name("metrics.json")
        target.write_text(json.dumps(body, indent=2), encoding="utf-8")
    print(f"[metrics] {body['active_organisations']} organisations saved at least one call")
    return body


if __name__ == "__main__":
    run()
