"""Candidatos del gold set a partir de descartes y guardados. No confirma nada."""

import json
from pathlib import Path

from app.store import get_store

OUT = Path(__file__).with_name("candidates.jsonl")


def run(store=None) -> int:
    store = store or get_store()
    existing = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            existing.add((row.get("source_id"), row.get("external_id"), row.get("signal")))
    added = []
    for row in store.all_dismissals():
        if row.get("reason") != "out_of_sector":
            continue
        added.extend(_candidate(store, row.get("opportunity_id"), relevant=False, signal="out_of_sector", existing=existing))
    for row in store.all_saved():
        added.extend(_candidate(store, row.get("opportunity_id"), relevant=True, signal="saved", existing=existing))
    if added:
        with OUT.open("a", encoding="utf-8") as handle:
            for row in added:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"[gold] {len(added)} candidatos nuevos")
    return len(added)


def _candidate(store, opportunity_id: str, *, relevant: bool, signal: str, existing: set) -> list[dict]:
    item = store.get(opportunity_id) if opportunity_id else None
    if item is None:
        return []
    key = (item.source_id, item.external_id, signal)
    if key in existing:
        return []
    existing.add(key)
    return [
        {
            "source_id": item.source_id,
            "external_id": item.external_id,
            "title": item.title_en or item.title,
            "proposed_relevant": relevant,
            "proposed_subsectors": [],
            "status": "proposed",
            "reviewer": "user",
            "signal": signal,
        }
    ]


if __name__ == "__main__":
    run()
