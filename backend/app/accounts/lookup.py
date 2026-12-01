"""Prefill del onboarding. En Postgres mira cordis_orgs (todas). En local, solo el corte."""

from app.accounts.profile import entity_from_activity, name_norm


def lookup_orgs(store, query: str) -> list[dict]:
    text = (query or "").strip()
    if not text:
        return []
    rows = store.search_cordis_orgs(text, limit=3)
    if rows:
        return [_from_directory(store, row) for row in rows]
    return _from_participations(store, text)


def _from_directory(store, row: dict) -> dict:
    projects = _projects_for(store, row.get("pic"))
    subs: dict[str, int] = {}
    for project in projects:
        for sub in project.get("subsectors") or []:
            subs[sub] = subs.get(sub, 0) + 1
    return {
        "pic": row.get("pic"),
        "name": row.get("name"),
        "country": row.get("country"),
        "entity_type": entity_from_activity(row.get("activity_type"), row.get("sme")),
        "subsectors": [{"id": key, "count": count} for key, count in sorted(subs.items())],
        "projects": projects[:5],
    }


def _from_participations(store, query: str) -> list[dict]:
    rows = store.cordis_participations()
    if not rows:
        return []
    if query.isdigit():
        matched = [row for row in rows if str(row.get("pic") or "") == query]
    else:
        tokens = name_norm(query).split()
        if not tokens:
            return []
        matched = [
            row
            for row in rows
            if all(token in name_norm(str(row.get("org_name") or "")) for token in tokens)
        ]
    by_pic: dict[str, dict] = {}
    for row in matched:
        key = str(row.get("pic") or row.get("org_name") or "")
        bucket = by_pic.setdefault(
            key,
            {
                "pic": row.get("pic"),
                "name": row.get("org_name"),
                "country": row.get("country"),
                "entity_type": entity_from_activity(row.get("activity_type"), row.get("sme")),
                "subsectors": {},
                "projects": [],
            },
        )
        for sub in row.get("subsectors") or []:
            bucket["subsectors"][sub] = bucket["subsectors"].get(sub, 0) + 1
        if len(bucket["projects"]) < 5:
            bucket["projects"].append(_project(row))
    found = list(by_pic.values())
    found.sort(key=lambda row: -sum(row["subsectors"].values()))
    out = []
    for row in found[:3]:
        row["subsectors"] = [{"id": key, "count": count} for key, count in sorted(row["subsectors"].items())]
        out.append(row)
    return out


def _projects_for(store, pic: str | None) -> list[dict]:
    if not pic:
        return []
    rows = store.participations_for_pic(pic) if pic and hasattr(store, "participations_for_pic") else []
    rows.sort(key=lambda row: str(row.get("end_year") or ""), reverse=True)
    return [_project(row) for row in rows[:5]]


def _project(row: dict) -> dict:
    return {
        "acronym": row.get("acronym"),
        "title": row.get("title"),
        "year": row.get("end_year"),
        "role": row.get("role"),
        "url": row.get("url"),
        "subsectors": row.get("subsectors") or [],
    }
