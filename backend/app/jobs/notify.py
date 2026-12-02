"""Aviso cuando un trabajo falla, y latido cuando termina bien."""

import httpx

from app.settings import settings


def report_failure(source: str, message: str) -> None:
    """Correo de operación. Sale por Resend aunque el correo de usuario esté apagado."""
    text = message[:2000]
    if not settings.ops_email or not settings.resend_api_key:
        print(f"[notify] {source}: {text}")
        return
    try:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            json={
                "from": settings.resend_from,
                "to": [settings.ops_email],
                "subject": f"blue-tender ingest failed: {source}",
                "text": text,
            },
            timeout=20,
        )
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001  un aviso que falla no tumba la ingesta
        print(f"[notify] {source}: {text} ({exc})")


def beat() -> None:
    if not settings.heartbeat_url:
        return
    try:
        httpx.get(settings.heartbeat_url, timeout=15)
    except httpx.HTTPError as exc:
        print(f"[heartbeat] {exc}")
