"""Pasa los blobs app_* a las tablas de cuenta. Idempotente. Si la tabla ya no está, no hace nada."""

from app.store import get_store


def _uuid(value: str | None) -> bool:
    text = value or ""
    return len(text) >= 32 and "-" in text


def run(store=None) -> int:
    store = store or get_store()
    moved = 0
    if hasattr(store, "client"):
        profiles = _blobs(store, "app_profiles")
        saved = _blobs(store, "app_saved")
        alerts = _blobs(store, "app_alerts")
    else:
        data = store.load()
        profiles = data.get("profiles") or []
        saved = data.get("saved") or []
        alerts = data.get("alerts") or []
    for row in profiles:
        user_id = row.get("user_id")
        if not _uuid(user_id) or store.organization_for(user_id):
            continue
        fields = {key: row.get(key) for key in ("name", "pic", "entity_type", "country", "subsectors", "size", "trl", "role")}
        fields["name"] = fields.get("name") or "Organisation"
        fields["subsectors"] = fields.get("subsectors") or []
        store.save_organization(user_id, fields)
        moved += 1
    for row in saved:
        user_id = row.get("user_id")
        opportunity_id = row.get("opportunity_id")
        if not _uuid(user_id) or not opportunity_id or store.saved_row(user_id, opportunity_id):
            continue
        store.save_item(user_id, opportunity_id, row.get("title"), row.get("reminders_sent") or [])
        moved += 1
    for row in alerts:
        if not _uuid(row.get("user_id")) or not row.get("id") or store.get_alert(row["id"]):
            continue
        row = dict(row)
        row["consent_at"] = None
        row["confirmed_at"] = None
        store.upsert_alert(row)
        moved += 1
    print(f"[migrate-account] {moved}")
    return moved


def _blobs(store, table: str) -> list[dict]:
    try:
        rows = store.client.table(table).select("body").execute().data or []
    except Exception:  # noqa: BLE001  la 0016 ya pudo borrar la tabla
        return []
    return [row.get("body") or {} for row in rows]


if __name__ == "__main__":
    run()
