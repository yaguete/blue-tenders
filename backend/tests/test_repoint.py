"""repoint mueve el guardado al id ganador y no duplica la nota."""

from app.jobs.repoint_saved import run
from app.models.opportunity import Opportunity
from app.store import FileStore


def test_repoint_moves_the_save_and_merges_notes(tmp_path):
    store = FileStore(tmp_path / "opportunities.json")
    loser = Opportunity(
        id="old",
        source_id="placsp",
        external_id="1",
        url="https://example.test/old",
        title="Old",
        superseded_by="new",
        listed=False,
    )
    winner = Opportunity(
        id="new",
        source_id="ted",
        external_id="1",
        url="https://example.test/new",
        title="New",
    )
    store.upsert_opportunities([loser, winner])
    store.save_item("ada", "old", "Old", [])
    store.update_saved("ada", "old", note="from the copy")
    store.save_item("ada", "new", "New", [])
    store.update_saved("ada", "new", note="from TED", status="preparing")
    assert run(store) >= 1
    rows = {row["opportunity_id"]: row for row in store.saved_rows("ada")}
    assert "old" not in rows
    assert rows["new"]["status"] == "preparing"
    assert "from the copy" in rows["new"]["note"]
    assert "from TED" in rows["new"]["note"]
