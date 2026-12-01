"""Descartes y guardados proponen candidatos. No confirman."""

import json

from app.models.opportunity import Opportunity
from app.store import FileStore
from evals.gold.from_signals import run


def test_signals_append_proposed_rows_once(tmp_path, monkeypatch):
    store = FileStore(tmp_path / "opportunities.json")
    item = Opportunity(
        id="call",
        source_id="ted",
        external_id="1-2026",
        url="https://example.test/1",
        title="Cable",
    )
    store.upsert_opportunities([item])
    store.dismiss("ada", "call", "out_of_sector")
    store.save_item("ada", "call", "Cable", [])
    target = tmp_path / "candidates.jsonl"
    monkeypatch.setattr("evals.gold.from_signals.OUT", target)
    assert run(store) == 2
    assert run(store) == 0
    rows = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
    assert {row["status"] for row in rows} == {"proposed"}
    assert {row["proposed_relevant"] for row in rows} == {False, True}
