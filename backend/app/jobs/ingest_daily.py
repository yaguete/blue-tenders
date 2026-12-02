"""Una fuente por ejecución. La marca de agua cubre el hueco si el día anterior falló.

`watched` no entra aquí: el job `app.jobs.watch` publica esas fichas.
"""

import argparse
import sys
from datetime import UTC, date, datetime, timedelta

from app.jobs.notify import beat, report_failure
from app.pipeline import run
from app.sources import REGISTRY
from app.store import get_store
from app.vertical import load_vertical

OVERLAP_DAYS = 2
DEFAULT_LOOKBACK = 1


def since_for(source: str, today: date, days: int | None, store=None) -> date:
    if days is not None:
        return today - timedelta(days=days)
    store = store or get_store()
    previous = store.last_success_until(source)
    if not previous:
        return today - timedelta(days=DEFAULT_LOOKBACK)
    if isinstance(previous, str):
        previous = date.fromisoformat(previous)
    return previous - timedelta(days=OVERLAP_DAYS)


def _default_execute(source: str, since: date, vertical, store=None):
    store = store or get_store()
    src = REGISTRY[source]
    tenders = run.ingest(source, since, vertical)
    raw_count = len(tenders)
    if source == "curated":
        tenders = run.dedupe(tenders, store)
        skipped_eu = []
    else:
        filtered = run.prefilter(tenders, vertical)
        kept_eu, skipped_eu = run.split_eu(filtered)
        if hasattr(src, "attach_dedupe_keys"):
            src.attach_dedupe_keys(kept_eu)
        tenders = run.dedupe(kept_eu, store)
    _apply_source_patches(src, tenders)
    kept = len(tenders)
    tenders = run.enrich(tenders, vertical)
    indexed = run.index(tenders)
    closures = list(getattr(src, "closures", []) or [])
    for key in getattr(src, "closure_keys", []) or []:
        closures.extend(item.id for item in store.by_dedupe_key([key]))
    if closures:
        store.close_ids(closures, datetime.now(UTC).isoformat())
    patches = latest_patches([row for row in (getattr(src, "patches", []) or []) if row])
    if patches:
        store.patch_opportunities(patches)
    return {
        "raw_count": raw_count,
        "kept": kept,
        "indexed": indexed,
        "unchanged": raw_count - kept,
        "skipped_eu": len(skipped_eu),
    }


def latest_patches(patches: list[dict]) -> list[dict]:
    """De cada original, la prórroga publicada más tarde. El orden de la API no manda."""
    best: dict[str, dict] = {}
    for patch in patches:
        ident = patch.get("id")
        if not ident:
            continue
        current = best.get(ident)
        if current is None or str(patch.get("dateparution") or "") >= str(current.get("dateparution") or ""):
            best[ident] = patch
    cleaned = []
    for patch in best.values():
        cleaned.append({key: value for key, value in patch.items() if key != "dateparution"})
    return cleaned


def _apply_source_patches(src, tenders) -> None:
    """Un rectificativo mueve el plazo del original que viene en la misma pasada."""
    by_id = {item.id: item for item in tenders}
    for patch in latest_patches(list(getattr(src, "patches", []) or [])):
        item = by_id.get(patch.get("id"))
        if item is None:
            continue
        if patch.get("deadline_at"):
            item.deadline_at = datetime.fromisoformat(patch["deadline_at"])
        if patch.get("deadline_day"):
            item.deadline_day = date.fromisoformat(patch["deadline_day"])
        if "deadline_has_time" in patch:
            item.deadline_has_time = patch["deadline_has_time"]
        item.content_hash = item.compute_hash()


def refresh_stored_ted(store=None) -> int:
    """Vuelve a leer las fichas de TED ya indexadas, por número de publicación."""
    from app.sources.ted import TedSource

    store = store or get_store()
    numbers = [item.external_id for item in store.opportunities() if item.source_id == "ted" and item.external_id]
    raw = list(TedSource().fetch_numbers(numbers))
    tenders = []
    for row in raw:
        try:
            tenders.append(TedSource().to_opportunity(row))
        except Exception as exc:  # noqa: BLE001
            print(f"[ted] skip: {exc}")
    tenders = run.dedupe(tenders, store)
    tenders = run.enrich(tenders, load_vertical(None))
    indexed = run.index(tenders)
    print(f"[ted] {indexed} reescritos de {len(numbers)} guardados")
    return 0


def run_one(
    source: str,
    days: int | None = None,
    *,
    today: date | None = None,
    execute=None,
    store=None,
    refresh_stored: bool = False,
) -> int:
    if source == "watched":
        print("[watched] lo publica app.jobs.watch")
        return 0
    if refresh_stored:
        if source != "ted":
            print(f"[{source}] --refresh-stored solo vale para ted")
            return 1
        return refresh_stored_ted(store)
    today = today or date.today()
    store = store or get_store()
    now = datetime.now(UTC)
    run_id = store.begin_ingest(source, now)
    if run_id is None:
        print(f"[{source}] ya hay una ejecución en curso")
        return 0
    start = since_for(source, today, days, store)
    previous_raw = store.last_ok_raw(source)
    runner = execute or (lambda src, since, vertical: _default_execute(src, since, vertical, store))
    try:
        stats = runner(source, start, load_vertical(None))
    except Exception as exc:  # noqa: BLE001  el registro tiene que quedar aunque la fuente rompa
        store.finish_ingest(
            run_id,
            finished_at=datetime.now(UTC).isoformat(),
            status="failed",
            since=start.isoformat(),
            until=today.isoformat(),
            message=str(exc)[:500],
        )
        report_failure(source, str(exc))
        return 1
    store.finish_ingest(
        run_id,
        finished_at=datetime.now(UTC).isoformat(),
        status="ok",
        since=start.isoformat(),
        until=today.isoformat(),
        **stats,
        message=None,
    )
    raw = int(stats.get("raw_count") or 0)
    alerts = getattr(REGISTRY.get(source), "volume_alert", True)
    if alerts and (raw == 0 or (previous_raw and raw < previous_raw * 0.5)):
        report_failure(source, f"volume {raw}, previous {previous_raw}")
    beat()
    print(f"[{source}] {stats.get('indexed', 0)} indexados desde {start}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--days", type=int, default=None)
    parser.add_argument("--refresh-stored", action="store_true")
    args = parser.parse_args()
    sys.exit(run_one(args.source, args.days, refresh_stored=args.refresh_stored))


if __name__ == "__main__":
    main()
