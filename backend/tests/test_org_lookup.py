from app.accounts.lookup import lookup_orgs
from app.store import FileStore


def test_lookup_uses_participations_when_there_is_no_directory(tmp_path):
    store = FileStore(tmp_path / "opportunities.json")
    partners = store.partners_path()
    partners.write_text(
        """
        {
          "orgs": [
            {"id": "999", "pic": "999", "name": "Fundacion Oceano", "country": "ES", "activity_type": "REC", "sme": false}
          ],
          "projects": [
            {"id": "p1", "source": "cordis-horizon-europe", "acronym": "WIND", "title": "Wind", "subsectors": ["offshore-wind"], "end_date": "2024-01-01", "url": "https://cordis.europa.eu/project/id/1"}
          ],
          "participations": [
            {"org_id": "999", "project_id": "p1", "role": "coordinator"}
          ],
          "sources": []
        }
        """,
        encoding="utf-8",
    )
    found = lookup_orgs(store, "999")
    assert found[0]["country"] == "ES"
    assert found[0]["entity_type"] == "research"
    assert found[0]["subsectors"][0]["id"] == "offshore-wind"
    assert lookup_orgs(store, "no such foundation") == []
