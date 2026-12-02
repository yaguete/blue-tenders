r"""Rellena deadline_day y deadline_has_time en filas anteriores a la migración 0018.

eu-ft va siempre sin hora. En el resto, sin hora si el instante es medianoche
en la zona de la fuente. No toca el hash ni el historial: es un parche de columnas.

Antes, y una sola vez, el desplazamiento de PLACSP (el feed no se puede reingerir):

    update opportunities
    set deadline_at = timezone('Europe/Madrid', deadline_at at time zone 'UTC')
    where source_id like 'placsp%'
      and deadline_at is not null
      and deadline_has_time is null;

Ese SQL no pasa por aquí: generaría historial de «plazo cambiado».
En la misma pasada, la clave de PLACSP pasa a `ES:{expediente}`:

    update opportunities
    set dedupe_key = 'ES:' || lower(btrim(regexp_replace(external_id, '\s+', ' ', 'g')))
    where source_id like 'placsp%'
      and external_id is not null
      and (dedupe_key is null or dedupe_key not like 'ES:%');
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.sources.priority import source_timezone
from app.store import get_store


def _day_and_flag(source_id: str, raw: str | None) -> tuple[str | None, bool | None]:
    if not raw:
        return None, None
    stamp = datetime.fromisoformat(raw)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    if source_id == "eu-ft":
        return stamp.astimezone(UTC).date().isoformat(), False
    name = source_timezone(source_id) or "UTC"
    local = stamp.astimezone(ZoneInfo(name))
    has_time = not (local.hour == 0 and local.minute == 0 and local.second == 0)
    return local.date().isoformat(), has_time


def main() -> None:
    store = get_store()
    rows = []
    for item in store.opportunities():
        if item.deadline_has_time is not None and item.deadline_day is not None:
            continue
        if item.deadline_at is None and item.deadline_day is None:
            continue
        day, has_time = _day_and_flag(
            item.source_id,
            item.deadline_at.isoformat() if item.deadline_at else None,
        )
        if day is None:
            continue
        rows.append({"id": item.id, "deadline_day": day, "deadline_has_time": has_time})
    saved = store.patch_opportunities(rows)
    print(f"[backfill] {saved} plazos")


if __name__ == "__main__":
    main()
