"""BOAMP. Los datos abiertos de la DILA se publican con Licence Ouverte 2.0 (Etalab).

La ficha del dataset no declara licencia propia: vale la del sitio
(«sauf mention contraire»). La búsqueda no es de frase exacta.

Se piden avisos de licitación. `famille = JOUE` ya está en TED: no se ingiere
y se cuenta en `skipped_eu`.
"""

import json
import re
from collections.abc import Iterable
from datetime import date

import httpx

from app.models.opportunity import Buyer, Document, NoticeKind, Opportunity, OpportunityType
from app.sources.base import SOURCE_SUBSECTORS, Source
from app.sources.dates import place
from app.sources.terms import search_pairs
from app.vertical import Vertical

SEARCH_URL = "https://www.boamp.fr/api/explore/v2.1/catalog/datasets/boamp/records"
# Se piden también los cambios y las anulaciones, pero no crean ficha.
_FETCH = {"APPEL_OFFRE", "PRE-INFORMATION", "PERIODIQUE", "RECTIFICATIF", "ANNULATION"}
_CREATE = {"APPEL_OFFRE", "PRE-INFORMATION", "PERIODIQUE"}
_PAGE = 100
_ZONE = "Europe/Paris"


def boamp_decision(raw: dict) -> str:
    """`keep`, `patch`, `cancel`, `eu` (ya va a TED) o `skip`."""
    if raw.get("famille") == "JOUE":
        return "eu"
    nature = raw.get("nature")
    etat = raw.get("etat")
    if nature == "ANNULATION" or etat == "ANNULATION":
        return "cancel"
    if nature == "RECTIFICATIF":
        return "patch"
    if nature not in _CREATE:
        return "skip"
    return "keep"


def _linked(raw: dict) -> str | None:
    """Idweb del aviso original. En un aviso inicial es el propio id."""
    linked = raw.get("annonce_lie")
    if isinstance(linked, list) and linked:
        return str(linked[0])
    if isinstance(linked, str) and linked.strip():
        return linked.strip()
    return None


def _root_id(raw: dict) -> str:
    return _linked(raw) or str(raw.get("idweb") or "")


def _blob(raw: dict) -> dict:
    blob = raw.get("donnees")
    if isinstance(blob, str):
        try:
            blob = json.loads(blob)
        except json.JSONDecodeError:
            return {}
    return blob if isinstance(blob, dict) else {}


_OFFSET = re.compile(r"(?:Z|[+-]\d{2}:?\d{2})$", re.IGNORECASE)


def _paris_clock(value) -> object | None:
    """El reloj escrito, en París. En los formularios nacionales el desfase no vale."""
    if not value:
        return None
    text = _OFFSET.sub("", str(value).strip())
    return place(text, _ZONE)


def _walk_dates(node, found: dict) -> None:
    if isinstance(node, dict):
        if node.get("dateReceptionOffres") and "reception" not in found:
            found["reception"] = node["dateReceptionOffres"]
        delays = node.get("delais")
        if isinstance(delays, dict) and delays.get("receptionOffres") and "mapa" not in found:
            found["mapa"] = delays["receptionOffres"]
        if node.get("rubDelais") == "ReceptionOffres" and node.get("lireDate"):
            found["lire"] = node["lireDate"]
        for value in node.values():
            _walk_dates(value, found)
    elif isinstance(node, list):
        for item in node:
            _walk_dates(item, found)


def _placed_deadline(raw: dict):
    """FNSimple, luego MAPA, luego `datelimitereponse`. Siempre en hora de París."""
    found: dict = {}
    _walk_dates(_blob(raw), found)
    for key in ("reception", "mapa"):
        placed = _paris_clock(found.get(key))
        if placed is not None:
            return placed
    return _paris_clock(raw.get("datelimitereponse"))


def rectificatif_patch(raw: dict) -> dict | None:
    """Plazo nuevo del original. Sin `lireDate` o sin aviso enlazado, no hay nada que mover."""
    if boamp_decision(raw) != "patch":
        return None
    root = _linked(raw)
    found: dict = {}
    _walk_dates(_blob(raw), found)
    moved = _paris_clock(found.get("lire"))
    if not root or moved is None:
        return None
    return {
        "id": Opportunity.make_id("boamp", root),
        "dateparution": str(raw.get("dateparution") or ""),
        "deadline_at": moved.at.isoformat(),
        "deadline_day": moved.day.isoformat(),
        "deadline_has_time": moved.has_time,
    }


def notice_body(raw: dict) -> dict:
    """Texto largo y enlaces que viven en `donnees`, no en el título `objet`."""
    blob = raw.get("donnees")
    if isinstance(blob, str):
        try:
            blob = json.loads(blob)
        except json.JSONDecodeError:
            blob = None
    found: dict[str, str] = {}
    if isinstance(blob, dict):
        _read_notice(blob, found)
    return found


def pdf_url(raw: dict) -> str | None:
    """La ficha de BOAMP arma el PDF así: esquema 3 usa FILES/PDF/año/mes."""
    ident = str(raw.get("idweb") or "")
    published = str(raw.get("dateparution") or "")
    if not ident or len(published) < 7:
        return None
    year, month = published[:4], published[5:7]
    if str(raw.get("source_schema") or "").startswith("3"):
        return f"https://www.boamp.fr/telechargements/FILES/PDF/{year}/{month}/{ident}.pdf"
    filename = str(raw.get("filename") or ident)
    return f"https://www.boamp.fr/telechargements/PDF/{year}/{filename}/{ident}.pdf"


def _read_notice(node: dict, found: dict[str, str]) -> None:
    market = node.get("natureMarche")
    if isinstance(market, dict):
        text = market.get("description")
        if isinstance(text, str) and text.strip():
            found["description"] = " ".join(text.split())
    communication = node.get("communication")
    if isinstance(communication, dict):
        url = communication.get("urlDocConsul")
        if isinstance(url, str) and url.startswith("http"):
            found["consultation"] = url
    for value in node.values():
        if isinstance(value, dict):
            _read_notice(value, found)


def _documents(raw: dict, body: dict) -> list[Document]:
    documents = []
    pdf = pdf_url(raw)
    if pdf:
        documents.append(Document(url=pdf, name="Notice (PDF)", kind="notice", access="fetch"))
    consultation = body.get("consultation")
    if consultation:
        documents.append(
            Document(
                url=consultation, name="Consultation documents", kind="portal", access="link_only"
            )
        )
    return documents


def _where(since: date, term: str) -> str:
    safe = term.replace('"', " ").strip()
    natures = ", ".join(f'"{nature}"' for nature in sorted(_FETCH))
    return (
        f"dateparution >= date'{since.isoformat()}' "
        f"AND nature in ({natures}) "
        f'AND search(objet, "{safe}")'
    )


class BoampSource(Source):
    id = "boamp"
    kind = "api"
    volume_alert = False

    def fetch(self, since: date, vertical: Vertical) -> Iterable[dict]:
        pairs = search_pairs(vertical, self.id)
        if not pairs:
            raise ValueError(
                "BOAMP: el vertical no tiene search_terms.boamp; no se baja el archivo entero."
            )
        self.skipped_eu = 0
        self.patches: list[dict] = []
        self.closures: list[str] = []
        seen: dict[str, dict] = {}
        with httpx.Client(timeout=40, headers={"User-Agent": "blue-tender/1.0"}) as client:
            for subsector, term in pairs:
                offset = 0
                while offset < 5000:
                    response = client.get(
                        SEARCH_URL,
                        params={"where": _where(since, term), "limit": _PAGE, "offset": offset},
                    )
                    response.raise_for_status()
                    payload = response.json()
                    rows = payload.get("results") or []
                    for row in rows:
                        decision = boamp_decision(row)
                        ident = str(row.get("idweb") or "")
                        if decision == "cancel":
                            root = _root_id(row)
                            if root:
                                self.closures.append(Opportunity.make_id(self.id, root))
                            continue
                        if decision == "patch":
                            patch = rectificatif_patch(row)
                            if patch:
                                self.patches.append(patch)
                            continue
                        if decision == "skip" or not ident:
                            continue
                        if ident in seen:
                            found = seen[ident].setdefault(SOURCE_SUBSECTORS, [])
                            if subsector not in found:
                                found.append(subsector)
                            continue
                        row = dict(row)
                        if decision == "eu":
                            row["_skip_eu"] = True
                        row[SOURCE_SUBSECTORS] = [subsector]
                        seen[ident] = row
                    total = int(payload.get("total_count") or 0)
                    offset += _PAGE
                    if not rows or offset >= total:
                        break
        rows = list(seen.values())
        rows.sort(key=lambda row: (str(row.get("etat") or "") == "RECTIFICATIF", str(row.get("dateparution") or "")))
        yield from rows

    def to_tender(self, raw: dict) -> Opportunity:
        ident = str(raw.get("idweb") or raw.get("filename") or "")
        title = raw.get("objet") or raw.get("nomacheteur")
        if not ident or not title:
            raise ValueError("anuncio BOAMP sin id o sin objeto")
        deadline = _placed_deadline(raw)
        published = str(raw.get("dateparution") or "")[:10]
        indicative = raw.get("nature") in {"PRE-INFORMATION", "PERIODIQUE"}
        notice = NoticeKind.pin if indicative else None
        kind = OpportunityType.prior_information_notice if indicative else OpportunityType.tender
        buyer = raw.get("nomacheteur")
        folder = raw.get("contractfolderid")
        body = notice_body(raw)
        return Opportunity(
            id=Opportunity.make_id(self.id, ident),
            source_id=self.id,
            external_id=ident,
            url=raw.get("url_avis") or f"https://www.boamp.fr/avis/detail/{ident}",
            type=kind,
            notice=notice,
            title=str(title),
            description=body.get("description") or raw.get("objet"),
            documents=_documents(raw, body),
            buyer=Buyer(name=str(buyer), country="FR") if buyer else None,
            country="FR",
            language="fr",
            published_at=date.fromisoformat(published) if published else None,
            deadline_at=deadline.at if deadline else None,
            deadline_day=deadline.day if deadline else None,
            deadline_has_time=deadline.has_time if deadline else None,
            dedupe_key=f"boamp:{_root_id(raw)}" if _root_id(raw) else (str(folder) if folder else None),
            raw=raw,
        )
