"""ingest → normalize → dedupe → enrich → index."""

from datetime import date

# Los nombres con guion bajo se conservan: `app.enrich.classify` los importa de aquí.
from app.keywords import keyword_words as _keyword_words
from app.keywords import mentions as _mentions
from app.keywords import tokens as _tokens
from app.models.tender import Tender
from app.sources import REGISTRY
from app.sources.base import source_subsectors
from app.sources.priority import source_priority
from app.vertical import Vertical


def ingest(source_id: str, since: date, vertical: Vertical) -> list[Tender]:
    src = REGISTRY[source_id]
    out = []
    for raw in src.fetch(since, vertical):
        try:
            out.append(src.to_opportunity(raw))
        except Exception as e:  # noqa: BLE001  una fuente rota no tumba la ingesta
            print(f"[{source_id}] skip: {e}")
    return out


def prefilter(tenders: list[Tender], vertical: Vertical) -> list[Tender]:
    """Filtro barato por keywords antes de gastar LLM.

    Solo ahorra, no decide: está pensado para no perder nada relevante. Por eso busca
    palabras completas (no subcadenas) y no aplica `exclude_keywords`: descartar un texto
    porque menciona "onshore" tira convocatorias de eólica "offshore and onshore". Las
    exclusiones son ejemplos negativos para el clasificador de `enrich`.

    Aquí solo se ven el título y la descripción. Si la fuente ya encontró el vocabulario del
    vertical en el texto completo del registro (`source_subsectors`), el registro pasa.
    """
    keywords = [_keyword_words(k) for s in vertical.active_subsectors for k in s.keywords]
    kept = []
    for t in tenders:
        if source_subsectors(t.raw):
            kept.append(t)
            continue
        tokens = _tokens(f"{t.title} | {t.title_en or ''} | {t.description or ''}")
        if any(_mentions(tokens, k) for k in keywords):
            kept.append(t)
    return kept


def split_eu(tenders: list[Tender]) -> tuple[list[Tender], list[Tender]]:
    """La marca europea se aplica después del prefiltro: solo cuenta lo que sería ficha."""
    kept, skipped = [], []
    for tender in tenders:
        if (tender.raw or {}).get("_skip_eu"):
            print(f"[{tender.source_id}] skipped_eu {tender.external_id} {tender.title[:120]}")
            skipped.append(tender)
        else:
            kept.append(tender)
    return kept, skipped


def dedupe(tenders: list[Tender], store=None) -> list[Tender]:
    """Por id de fuente y, si hay clave compartida, entre fuentes.

    Una licitación y su adjudicación son el mismo expediente y las dos se quedan: si no,
    «Who won» no tiene con qué cruzar. Solo se descarta el duplicado entre fuentes distintas.
    La clave se compara también con lo ya indexado: cada fuente corre en su propia ejecución.
    Gana la de mayor prioridad en config/sources.yaml. La perdedora que ya estaba guardada
    vuelve con `listed=False` para que deje de salir en la búsqueda; no se borra.
    """
    by_id: dict[str, Tender] = {}
    for tender in tenders:
        by_id[tender.id] = tender
    seen_procedure: dict[str, str] = {}
    dropped = set()
    for tender in by_id.values():
        procedure = str((tender.raw or {}).get("procedure-identifier") or tender.dedupe_key or "")
        if not procedure:
            continue
        key = procedure.strip().lower()
        previous_id = seen_procedure.get(key)
        if not previous_id or previous_id == tender.id:
            seen_procedure[key] = tender.id
            continue
        previous = by_id[previous_id]
        if previous.source_id == tender.source_id:
            if previous.notice == tender.notice:
                dropped.add(previous_id)
                seen_procedure[key] = tender.id
            continue
        winner = _preferred(previous, tender)
        dropped.add(previous.id if winner is tender else tender.id)
        if winner is tender:
            seen_procedure[key] = tender.id
    kept = [tender for tender in by_id.values() if tender.id not in dropped]
    if store is None:
        return kept
    keys = list({tender.dedupe_key for tender in kept if tender.dedupe_key})
    if not keys:
        return kept
    known = {
        item.id: item
        for item in store.by_dedupe_key(keys)
        if item.dedupe_key and item.id not in by_id
    }
    unlist: dict[str, Tender] = {}
    still = []
    for tender in kept:
        if not tender.dedupe_key:
            still.append(tender)
            continue
        rivals = [
            item
            for item in known.values()
            if item.dedupe_key == tender.dedupe_key and item.source_id != tender.source_id
        ]
        if not rivals:
            still.append(tender)
            continue
        beaten = []
        lost = False
        for rival in rivals:
            if _preferred(tender, rival) is tender:
                beaten.append(rival)
            else:
                lost = True
                break
        if lost:
            continue
        for rival in beaten:
            rival.listed = False
            rival.superseded_by = tender.id
            unlist[rival.id] = rival
        still.append(tender)
    still.extend(unlist.values())
    return still


def _preferred(left: Tender, right: Tender) -> Tender:
    """La fuente con más prioridad. A igualdad se queda la de la izquierda (la que ya estaba)."""
    rank = source_priority()
    if rank.get(right.source_id, 0) > rank.get(left.source_id, 0):
        return right
    return left


def enrich(tenders: list[Tender], vertical: Vertical) -> list[Tender]:
    """Reglas siempre. LLM solo dentro de classify/analyse/translate si hay clave."""
    from app.enrich.analyse import analyse
    from app.enrich.classify import classify, classify_rules
    from app.enrich.documents import fetch_documents
    from app.enrich.rules import apply_programme_rules, apply_sea_basins
    from app.enrich.translate import translate
    from app.models.opportunity import NoticeKind
    from app.quality.validate import apply_scraped_checks, review_item, validate_opportunity

    known = {}
    try:
        from app.store import get_store

        known = get_store().content_hashes([tender.id for tender in tenders])
    except Exception as exc:  # noqa: BLE001  sin almacén se enriquece todo
        print(f"[enrich] sin hashes previos: {exc}")
    kept = []
    for tender in tenders:
        if known.get(tender.id) == tender.content_hash:
            if tender.listed:
                continue
            kept.append(tender)
            continue
        if tender.notice == NoticeKind.award_notice:
            # Una adjudicación no tiene ficha: clasificar por reglas y no gastar el modelo.
            classify_rules(tender, vertical)
            if not tender.subsectors and tender.source_id != "curated":
                continue
            tender.content_hash = tender.compute_hash()
            kept.append(tender)
            continue
        before = tender.content_hash
        classify(tender, vertical)
        if not tender.subsectors and tender.source_id != "curated":
            continue
        apply_programme_rules(tender)
        apply_sea_basins(tender)
        translate(tender)
        analyse(tender)
        tender.review_items.extend(apply_scraped_checks(tender))
        tender.content_hash = tender.compute_hash()
        errors = validate_opportunity(tender)
        if errors:
            tender.review_status = "invalid:" + "; ".join(errors)
            tender.review_items.append(review_item(tender, "invalid", None, "; ".join(errors)))
        elif before != tender.content_hash:
            tender.review_status = tender.review_status or "changed"
        fetch_documents(tender)
        kept.append(tender)
    return kept


def index(tenders: list[Tender]) -> int:
    from app.partners.precompute import refresh_opportunities
    from app.store import get_store

    store = get_store()
    saved = store.upsert_opportunities(tenders)
    reviews = [item for tender in tenders for item in tender.review_items]
    if reviews:
        store.add_reviews(reviews)
    refresh_opportunities(tenders, store)
    return saved
