"""Perfil: validación, nombre normalizado y foto de la ficha al abrirla."""

import re
import unicodedata
from datetime import UTC, datetime

import yaml
from fastapi import HTTPException

from app.matching.fit import _ENTITY
from app.settings import settings

_ENTITY_TYPES = set(_ENTITY)
_ROLES = {"", "coordinator", "partner"}
_SIZES = {"", "micro", "small", "medium", "large"}
_SUFFIX = re.compile(
    r"\b(s\.?l\.?u?|s\.?a\.?|gmbh|ltd|limited|inc|bv|b\.v|sas|sarl|ab|as|oy|plc|llc|ag|nv)\b",
    re.IGNORECASE,
)
_ACTIVITY = {
    "REC": "research",
    "HES": "university",
    "PUB": "public_body",
    "OTH": "",
}


def name_norm(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()
    text = _SUFFIX.sub(" ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def entity_from_activity(activity: str | None, sme: bool | None) -> str:
    code = (activity or "").strip().upper()
    if code == "PRC":
        return "sme" if sme else "large_company"
    return _ACTIVITY.get(code, "")


def basins() -> list[str]:
    path = settings.config_dir / "geographies" / "sea-basins.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return sorted((data.get("names") or {}).keys())


def validate_profile(body: dict, subsector_ids: set[str]) -> dict:
    name = str(body.get("name") or "").strip()
    if not name or len(name) > 200:
        raise HTTPException(status_code=400, detail="Organisation name is required")
    entity = str(body.get("entity_type") or "")
    if entity and entity not in _ENTITY_TYPES:
        raise HTTPException(status_code=400, detail="Unknown entity type")
    country = str(body.get("country") or "").strip().upper()
    if country and (len(country) != 2 or not country.isalpha()):
        raise HTTPException(status_code=400, detail="Country must be an ISO code")
    raw_subs = body.get("subsectors") or []
    if not isinstance(raw_subs, list):
        raise HTTPException(status_code=400, detail="Subsectors must be a list")
    subsectors = []
    for item in raw_subs:
        if item not in subsector_ids:
            raise HTTPException(status_code=400, detail="Unknown subsector")
        if item not in subsectors:
            subsectors.append(item)
    known_basins = set(basins())
    raw_basins = body.get("basins") or []
    if not isinstance(raw_basins, list):
        raise HTTPException(status_code=400, detail="Basins must be a list")
    picked = []
    for item in raw_basins:
        if item not in known_basins:
            raise HTTPException(status_code=400, detail="Unknown sea basin")
        if item not in picked:
            picked.append(item)
    trl = body.get("trl")
    if trl in ("", None):
        trl = None
    else:
        try:
            trl = int(trl)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="TRL must be 1–9") from exc
        if trl < 1 or trl > 9:
            raise HTTPException(status_code=400, detail="TRL must be 1–9")
    size = str(body.get("size") or "")
    if size not in _SIZES:
        raise HTTPException(status_code=400, detail="Unknown size")
    role = str(body.get("role") or "")
    if role not in _ROLES:
        raise HTTPException(status_code=400, detail="Unknown role")
    description = str(body.get("description") or "").strip()
    if len(description) > 500:
        raise HTTPException(status_code=400, detail="Description is too long")
    pic = str(body.get("pic") or "").strip()
    if len(pic) > 20:
        raise HTTPException(status_code=400, detail="PIC is too long")
    return {
        "name": name,
        "pic": pic or None,
        "entity_type": entity or None,
        "country": country or None,
        "subsectors": subsectors,
        "basins": picked,
        "size": size or None,
        "trl": trl,
        "role": role or None,
        "description": description or None,
        "cordis_confirmed_at": body.get("cordis_confirmed_at"),
    }


def snapshot(item) -> dict:
    deadline = item.deadline_at.isoformat() if item.deadline_at else None
    return {
        "deadline_at": deadline,
        "status": item.status.value if item.status else None,
        "budget_total_eur": item.budget_total_eur,
        "eligible_countries": list(item.eligible_countries or []),
        "eligible_entity_types": list(item.eligible_entity_types or []),
        "documents": sorted(doc.url for doc in item.documents if doc.url),
    }


def diff_snapshot(before: dict | None, item) -> list[dict]:
    if not before:
        return []
    current = snapshot(item)
    labels = {
        "deadline_at": "Deadline",
        "status": "Status",
        "budget_total_eur": "Budget",
        "eligible_countries": "Eligible countries",
        "eligible_entity_types": "Eligible entities",
        "documents": "Documents",
    }
    changes = []
    for field, label in labels.items():
        old = before.get(field)
        new = current.get(field)
        if old != new:
            changes.append({"field": field, "label": label, "old": old, "new": new})
    return changes


def deadline_source(item) -> str | None:
    fact = next((row for row in item.facts if row.field == "deadline_at"), None)
    if fact is None:
        return None
    origin = fact.origin.value if hasattr(fact.origin, "value") else str(fact.origin)
    return {
        "source": "from the notice",
        "scraped": "from the official page",
        "programme_rule": "from the programme rules",
        "llm": "extracted from the documents",
        "manual": "from the curated record",
    }.get(origin)


def iso_now() -> str:
    return datetime.now(UTC).isoformat()
