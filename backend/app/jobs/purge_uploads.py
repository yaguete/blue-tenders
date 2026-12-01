"""Borra las subidas del asistente pasadas 24 horas.

uv run python -m app.jobs.purge_uploads
"""

from datetime import UTC, datetime

from app.store import get_store


def main() -> None:
    from datetime import timedelta

    store = get_store()
    now = datetime.now(UTC)
    gone = store.purge_expired_uploads(now)
    events = store.purge_events((now - timedelta(days=365)).isoformat())
    held = store.purge_outbox((now - timedelta(days=30)).isoformat())
    anonymous = 0
    for user_id in store.anonymous_before((now - timedelta(days=30)).isoformat()):
        store.delete_account(user_id)
        from app.api.account import _delete_auth_user

        _delete_auth_user(user_id)
        anonymous += 1
    print(f"[uploads] purged {gone}; events {events}; held {held}; anonymous {anonymous}")


if __name__ == "__main__":
    main()
