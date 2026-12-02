"""PLACSP: feed ATOM con cuerpo CODICE.

Se leen el título, el enlace, el expediente y la fecha de presentación si vienen.
Un anuncio sin título o sin identificador se rechaza: no se fabrica uno.
"""

import hashlib
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from datetime import date, datetime

import httpx

from app.models.opportunity import (
    Budget,
    Buyer,
    Document,
    Fact,
    FactOrigin,
    Opportunity,
    OpportunityType,
)
from app.sources.base import Source
from app.sources.dates import normalize_ref, organ_key, place
from app.vertical import Vertical

# Feed de licitaciones de perfiles del contratante. Documentado en la
# especificación de sindicación del Ministerio; si cambia, el spike lo dirá.
FEED_URL = (
    "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_643/"
    "licitacionesPerfilesContratanteCompleto3.atom"
)
REGIONAL_FEED_URL = (
    "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_1044/"
    "licitacionesPerfilesContratanteCompleto3.atom"
)
# Consultas preliminares. El fichero es la actualización del día anterior
# (datos abiertos de Hacienda, sindicacion_1403). Comprobado el 13 nov 2026.
CONSULTAS_FEED_URL = (
    "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_1403/"
    "CPM_SectorPublico.atom"
)
_CLOSED = {"ADJ", "RES", "ANUL"}


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _find_text(node: ET.Element, name: str) -> str | None:
    for child in node.iter():
        if _local(child.tag) == name and child.text and child.text.strip():
            return child.text.strip()
    return None


def feed_root(content: bytes) -> ET.Element:
    """El feed es ATOM. Un HTML con 200 (certificado de cliente) no es un feed vacío."""
    head = content.lstrip()[:300].lower()
    if head.startswith(b"<html") or b"<html" in head:
        raise RuntimeError(
            "PLACSP ha devuelto HTML en lugar del feed ATOM: "
            "el feed exige certificado de cliente o la URL ha cambiado"
        )
    try:
        return ET.fromstring(content)
    except ET.ParseError as exc:
        raise RuntimeError(f"PLACSP: el feed no es ATOM ({exc})") from exc


def _published(entry: ET.Element) -> date | None:
    parsed = _parse_dt(_find_text(entry, "IssueDate")) or _parse_dt(_find_text(entry, "updated"))
    return parsed.date() if parsed else None


def _parse_dt(value: str | None) -> datetime | None:
    placed = place(value, "Europe/Madrid") if value else None
    return placed.at if placed else None


def _nif(entry: ET.Element) -> str | None:
    for node in entry.iter():
        if _local(node.tag) == "ID" and node.attrib.get("schemeName") == "NIF" and node.text:
            return node.text.strip()
    return None


class PlacspSource(Source):
    id = "placsp"
    kind = "rss"

    def __init__(self, feed_url: str = FEED_URL):
        self.feed_url = feed_url

    def fetch(self, since: date, vertical: Vertical) -> Iterable[dict]:
        url: str | None = self.feed_url
        pages = 0
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            while url and pages < 40:
                response = client.get(url)
                response.raise_for_status()
                root = feed_root(response.content)
                oldest = None
                for entry in root.iter():
                    if _local(entry.tag) != "entry":
                        continue
                    updated = _parse_dt(_find_text(entry, "updated"))
                    if updated and (oldest is None or updated < oldest):
                        oldest = updated
                    if updated and updated.date() < since:
                        continue
                    if not _cpv_ok(entry, vertical.cpv):
                        continue
                    yield {
                        "xml": ET.tostring(entry, encoding="unicode"),
                        "status": _find_text(entry, "ContractFolderStatusCode"),
                    }
                pages += 1
                if oldest and oldest.date() < since:
                    return
                url = _next(root)

    def to_tender(self, raw: dict) -> Opportunity:
        entry = ET.fromstring(raw["xml"])
        external = _find_text(entry, "ContractFolderID") or _find_text(entry, "id")
        title = _find_text(entry, "title")
        if not title:
            for node in entry.iter():
                if _local(node.tag) == "ProcurementProject":
                    title = _find_text(node, "Name")
                    break
        if not external or not title:
            raise ValueError("entrada de PLACSP sin expediente o sin título")
        link = None
        for node in entry.iter():
            if _local(node.tag) == "link" and node.attrib.get("href"):
                link = node.attrib["href"]
                break
        amount = _find_text(entry, "TaxExclusiveAmount") or _find_text(entry, "TotalAmount")
        budget = None
        if amount:
            try:
                budget = Budget(amount=float(amount), currency="EUR", amount_eur=float(amount))
            except ValueError:
                budget = None
        cpv = []
        for node in entry.iter():
            if _local(node.tag) == "ItemClassificationCode" and node.text:
                cpv.append(node.text.strip())
        party = None
        for node in entry.iter():
            if _local(node.tag) == "PartyName":
                party = _find_text(node, "Name")
                break
        nuts = _find_text(entry, "CountrySubentityCode")
        status = raw.get("status") or ""
        if status == "PRE":
            notice_type = OpportunityType.prior_information_notice
        elif status in _CLOSED:
            notice_type = OpportunityType.award
        else:
            notice_type = OpportunityType.tender
        deadline = _submission_deadline(entry)
        return Opportunity(
            id=Opportunity.make_id(self.id, external),
            source_id=self.id,
            external_id=external,
            url=link or "https://contrataciondelestado.es/",
            type=notice_type,
            title=title,
            description=_find_text(entry, "summary") or _find_text(entry, "Description"),
            buyer=Buyer(name=party, country="ES", identifier=organ_key(_nif(entry))) if party else None,
            country="ES",
            region=nuts,
            nuts=[nuts] if nuts else [],
            cpv=list(dict.fromkeys(cpv)),
            budget=budget,
            language="es",
            deadline_at=deadline.at if deadline else None,
            deadline_day=deadline.day if deadline else None,
            deadline_has_time=deadline.has_time if deadline else None,
            published_at=_published(entry),
            documents=_documents(entry, link),
            facts=_closed_facts(entry) if (raw.get("status") or "") in _CLOSED else [],
            call_id=external,
            dedupe_key=f"ES:{normalize_ref(external)}",
            raw={"external_id": external, "procedure": external, "procedure-identifier": external},
        )


_PLIEGO_NAMES = {
    "DOC_PCAP": "Administrative specifications",
    "PCAP": "Administrative specifications",
    "DOC_PPT": "Technical specifications",
    "PPT": "Technical specifications",
}
_DOC_NODES = {
    "LegalDocumentReference",
    "AdditionalDocumentReference",
    "CallForTendersDocumentReference",
}


def _documents(entry: ET.Element, link: str | None) -> list[Document]:
    """El anuncio y los pliegos que la propia entrada ya enlaza (misma plataforma)."""
    documents = [Document(url=link, name="Notice", kind="html", access="fetch")] if link else []
    seen = {link} if link else set()
    for node in entry.iter():
        if _local(node.tag) not in _DOC_NODES:
            continue
        code = None
        uri = None
        for child in node.iter():
            if _local(child.tag) in {"DocumentTypeCode", "DocumentType"} and child.text:
                code = child.text.strip()
            if _local(child.tag) == "URI" and child.text and child.text.strip().startswith("http"):
                uri = child.text.strip()
        if not uri or uri in seen:
            continue
        seen.add(uri)
        documents.append(
            Document(
                url=uri,
                name=_PLIEGO_NAMES.get(code or "", code or "Tender document"),
                kind="pliego",
                access="fetch",
            )
        )
    return documents


def _next(root: ET.Element) -> str | None:
    for node in root:
        if _local(node.tag) == "link" and node.attrib.get("rel") == "next":
            return node.attrib.get("href")
    return None


def _cpv_ok(entry: ET.Element, wanted: list[str]) -> bool:
    if not wanted:
        return True
    codes = [
        node.text.strip()
        for node in entry.iter()
        if _local(node.tag) == "ItemClassificationCode" and node.text and node.text.strip()
    ]
    if not codes:
        return True
    return any(code.startswith(prefix[:8]) or prefix.startswith(code[:8]) for code in codes for prefix in wanted)


def _closed_facts(entry: ET.Element) -> list[Fact]:
    """Adjudicatario, importe y fin de ejecución. Sin el nodo, el fact no se crea.

    El NIF no se guarda en claro: solo su hash, igual que el identificador de TED.
    Un PlannedPeriod que solo trae duración no se convierte en fecha.
    """
    winners = _winners(entry)
    facts: list[Fact] = []
    if winners:
        facts.append(Fact(field="winners", value=winners, origin=FactOrigin.source, confidence=0.9))
        facts.append(
            Fact(
                field="winner_name",
                value=", ".join(row["name"] for row in winners),
                origin=FactOrigin.source,
                confidence=0.9,
            )
        )
    amount = _award_eur(entry)
    if amount is not None:
        facts.append(Fact(field="award_value_eur", value=amount, origin=FactOrigin.source, confidence=0.9))
    end = _contract_end(entry)
    if end is not None:
        facts.append(Fact(field="contract_end_at", value=end, origin=FactOrigin.source, confidence=0.9))
    return facts


def _winners(entry: ET.Element) -> list[dict]:
    rows = []
    seen = set()
    for result in _named(entry, "TenderResult"):
        sme = (_find_text(result, "SMEAwardedIndicator") or "").strip().lower() == "true"
        for party in _named(result, "WinningParty"):
            name = None
            for node in party.iter():
                if _local(node.tag) == "PartyName":
                    name = _find_text(node, "Name")
                    break
            if not name or name in seen:
                continue
            seen.add(name)
            nif = None
            for node in party.iter():
                if _local(node.tag) == "ID" and node.attrib.get("schemeName") == "NIF" and node.text:
                    nif = node.text.strip()
                    break
            country = None
            for node in party.iter():
                if _local(node.tag) == "IdentificationCode" and node.text and len(node.text.strip()) == 2:
                    country = node.text.strip().upper()
                    break
            rows.append(
                {
                    "name": name,
                    "country": country,
                    "size": "sme" if sme else None,
                    "id_hash": hashlib.sha256(nif.encode()).hexdigest()[:16] if nif else None,
                }
            )
    return rows


def _award_eur(entry: ET.Element) -> float | None:
    total = 0.0
    found = False
    for project in _named(entry, "AwardedTenderedProject"):
        for node in project.iter():
            if _local(node.tag) != "TaxExclusiveAmount" or not (node.text and node.text.strip()):
                continue
            if (node.attrib.get("currencyID") or "EUR").upper() != "EUR":
                break
            try:
                value = float(node.text.strip())
            except ValueError:
                break
            if value <= 0:
                break
            total += value
            found = True
            break
    return total if found else None


def _contract_end(entry: ET.Element) -> str | None:
    """Fin de ejecución solo si todos los lotes dicen la misma fecha."""
    dates = set()
    for period in _named(entry, "PlannedPeriod"):
        end = _find_text(period, "EndDate")
        if not end:
            continue
        day = end.strip()[:10]
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        dates.add(day)
    if len(dates) != 1:
        return None
    return dates.pop()


def _named(entry: ET.Element, name: str) -> list[ET.Element]:
    return [node for node in entry.iter() if _local(node.tag) == name]


def _submission_deadline(entry: ET.Element):
    """Solo el plazo de presentación. Un EndDate suelto puede ser el fin de ejecución."""
    period = None
    for node in entry.iter():
        if _local(node.tag) == "TenderSubmissionDeadlinePeriod":
            period = node
            break
    if period is None:
        return None
    day = _find_text(period, "EndDate") or _find_text(period, "DueDate")
    clock = _find_text(period, "EndTime")
    if day and clock and "T" not in day:
        return place(f"{day}T{clock}", "Europe/Madrid")
    return place(day, "Europe/Madrid", has_time=False) if day else None


class PlacspRegionalSource(PlacspSource):
    id = "placsp-regional"

    def __init__(self):
        super().__init__(REGIONAL_FEED_URL)


class PlacspConsultasSource(PlacspSource):
    """Consulta previa al pliego. No es la licitación: el plazo de respuesta no es un cierre."""

    id = "placsp-consultas"
    # Un día sin consultas del sector no es una fuente caída. Un HTML sí rompe el feed.
    volume_alert = False

    def __init__(self):
        super().__init__(CONSULTAS_FEED_URL)

    def to_tender(self, raw: dict) -> Opportunity:
        entry = ET.fromstring(raw["xml"])
        external = _find_text(entry, "PreliminaryMarketConsultationID") or _find_text(entry, "id")
        title = _find_text(entry, "title") or _find_text(entry, "ConsultationName")
        if not title:
            for node in entry.iter():
                if _local(node.tag) == "ProcurementProject":
                    title = _find_text(node, "Name")
                    break
        if not external or not title:
            raise ValueError("consulta de PLACSP sin identificador o sin título")
        link = None
        for node in entry.iter():
            if _local(node.tag) == "link" and node.attrib.get("href"):
                link = node.attrib["href"]
                break
        published = _parse_dt(_find_text(entry, "updated")) or _parse_dt(_find_text(entry, "IssueDate"))
        if published is None:
            raise ValueError(f"consulta de PLACSP {external} sin fecha")
        party = None
        for node in entry.iter():
            if _local(node.tag) == "PartyName":
                party = _find_text(node, "Name")
                break
        cpv = [
            node.text.strip()
            for node in entry.iter()
            if _local(node.tag) == "ItemClassificationCode" and node.text and node.text.strip()
        ]
        nuts = _find_text(entry, "CountrySubentityCode")
        return Opportunity(
            id=Opportunity.make_id(self.id, external),
            source_id=self.id,
            external_id=external,
            url=link or "https://contrataciondelestado.es/",
            type=OpportunityType.prior_information_notice,
            title=title,
            description=_find_text(entry, "summary"),
            buyer=Buyer(name=party, country="ES") if party else None,
            country="ES",
            region=nuts,
            nuts=[nuts] if nuts else [],
            cpv=list(dict.fromkeys(cpv)),
            language="es",
            published_at=published.date(),
            documents=_consultation_documents(entry, link),
            facts=_response_fact(entry, link),
            raw={"external_id": external},
        )


def _response_fact(entry: ET.Element, link: str | None) -> list[Fact]:
    """El límite para contestar va citado. No se convierte en plazo de la licitación."""
    limit = _find_text(entry, "LimitDate")
    if not limit:
        return []
    parsed = _parse_dt(limit)
    return [
        Fact(
            field="response_by",
            value=parsed.date().isoformat() if parsed else None,
            origin=FactOrigin.source,
            confidence=0.9,
            quote=limit,
            document_url=link,
        )
    ]


def _consultation_documents(entry: ET.Element, link: str | None) -> list[Document]:
    documents = [Document(url=link, name="Notice", kind="html", access="fetch")] if link else []
    seen = {link} if link else set()
    for node in entry.iter():
        if _local(node.tag) != "GeneralDocument":
            continue
        uri = _find_text(node, "URI")
        if not uri or not uri.startswith("http") or uri in seen:
            continue
        seen.add(uri)
        documents.append(
            Document(
                url=uri,
                name=_find_text(node, "FileName") or "Consultation document",
                kind="html",
                access="fetch",
            )
        )
    return documents
