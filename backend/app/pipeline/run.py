"""ingest → normalize → dedupe → enrich → index."""

from datetime import date, datetime

# Los nombres con guion bajo se conservan: `app.enrich.classify` los importa de aquí.
from app.keywords import keyword_words as _keyword_words
from app.keywords import mentions as _mentions
from app.keywords import tokens as _tokens
from app.models.opportunity import NoticeKind
from app.models.tender import Tender
from app.sources import REGISTRY
from app.sources.base import source_subsectors
from app.sources.dates import normalize_ref
from app.sources.priority import source_priority
from app.vertical import Vertical

# Columnas que no entran en el hash. Un cambio aquí no vuelve a llamar al modelo.
_PATCH_FIELDS = (
    "type",
    "kind",
    "notice",
    "listed",
    "deadline_model",
    "dedupe_key",
    "superseded_by",
    "closed_at",
    "deadline_day",
    "deadline_has_time",
)
_CALLS = {NoticeKind.contract_notice, NoticeKind.pin, NoticeKind.call_for_proposals, NoticeKind.cascade}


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
    """Un aviso por expediente, y una sola ficha entre fuentes que comparten clave.

    En la misma fuente gana el anuncio más reciente. Una licitación gana a un PIN.
    Las adjudicaciones no se sustituyen. Entre fuentes gana la de más prioridad.
    La que pierde vuelve con `listed=False` y `superseded_by`: no se borra.
    """
    by_id: dict[str, Tender] = {}
    for tender in tenders:
        by_id[tender.id] = tender
    groups: dict[tuple[str, str], list[Tender]] = {}
    for tender in by_id.values():
        if not _is_call(tender) or not tender.dedupe_key:
            continue
        groups.setdefault(_case_key(tender), []).append(tender)
    for group in groups.values():
        winner = group[0]
        for other in group[1:]:
            winner = _fresher(winner, other)
        for other in group:
            if other.id == winner.id:
                continue
            other.listed = False
            other.superseded_by = winner.id
    by_key: dict[str, list[Tender]] = {}
    for tender in by_id.values():
        if not tender.listed or not _is_call(tender) or not tender.dedupe_key:
            continue
        by_key.setdefault(tender.dedupe_key.strip().lower(), []).append(tender)
    for group in by_key.values():
        for left in group:
            for right in group:
                if left.id == right.id or left.source_id == right.source_id:
                    continue
                if not _same_case(left, right):
                    continue
                loser = right if _preferred(left, right) is left else left
                loser.listed = False
                loser.superseded_by = left.id if loser is right else right.id
    kept = list(by_id.values())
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
    for tender in kept:
        if not tender.listed or not tender.dedupe_key or not _is_call(tender):
            continue
        for rival in known.values():
            if not rival.listed or not _same_case(tender, rival) or not _is_call(rival):
                continue
            if rival.source_id == tender.source_id:
                winner = _fresher(tender, rival)
            else:
                winner = _preferred(tender, rival)
            if winner is tender:
                rival.listed = False
                rival.superseded_by = tender.id
                unlist[rival.id] = rival
            else:
                tender.listed = False
                tender.superseded_by = rival.id
                break
    kept.extend(unlist.values())
    return kept


def _case_key(tender: Tender) -> tuple:
    """Misma fuente y mismo expediente. En España, también el mismo órgano."""
    key = tender.dedupe_key.strip().lower()
    if key.startswith("es:"):
        return (tender.source_id, key, _buyer_id(tender) or _buyer_name(tender))
    return (tender.source_id, key)


def _is_call(item: Tender) -> bool:
    return item.notice in _CALLS


def _same_case(left: Tender, right: Tender) -> bool:
    if not left.dedupe_key or not right.dedupe_key:
        return False
    if left.dedupe_key.strip().lower() != right.dedupe_key.strip().lower():
        return False
    if not left.dedupe_key.upper().startswith("ES:"):
        return True
    return _same_buyer(left, right)


def _buyer_id(item: Tender) -> str:
    buyer = item.buyer
    return normalize_ref(buyer.identifier) if buyer and buyer.identifier else ""


def _buyer_name(item: Tender) -> str:
    buyer = item.buyer
    return normalize_ref(buyer.name) if buyer and buyer.name else ""


def _same_buyer(left: Tender, right: Tender) -> bool:
    """Mismo órgano. Sin NIF, el nombre. Sin ninguno de los dos, no se cruzan."""
    left_id, right_id = _buyer_id(left), _buyer_id(right)
    if left_id and right_id:
        return left_id == right_id
    left_name, right_name = _buyer_name(left), _buyer_name(right)
    if left_name and right_name:
        return left_name == right_name
    return False


def _fresher(left: Tender, right: Tender) -> Tender:
    """La licitación gana a un PIN. Si no, la publicación más reciente y el id mayor."""
    left_call = left.notice == NoticeKind.contract_notice
    right_call = right.notice == NoticeKind.contract_notice
    if left_call != right_call:
        return left if left_call else right
    left_day = left.published_at or date.min
    right_day = right.published_at or date.min
    if left_day != right_day:
        return left if left_day > right_day else right
    return left if (left.external_id or "") >= (right.external_id or "") else right


def _preferred(left: Tender, right: Tender) -> Tender:
    """La fuente con más prioridad. A igualdad se queda la de la izquierda (la que ya estaba)."""
    rank = source_priority()
    if rank.get(right.source_id, 0) > rank.get(left.source_id, 0):
        return right
    return left


def enrich(tenders: list[Tender], vertical: Vertical) -> list[Tender]:
    """Reglas siempre. LLM solo dentro de classify/analyse/translate si hay clave.

    Si el hash no cambia, solo se parchean las columnas estructurales. Reescribir
    la fila con el objeto recién leído borraría subsectores y resumen.
    """
    from app.enrich.analyse import analyse
    from app.enrich.classify import classify, classify_rules
    from app.enrich.documents import fetch_documents
    from app.enrich.rules import apply_programme_rules, apply_sea_basins
    from app.enrich.translate import translate
    from app.models.opportunity import NoticeKind
    from app.quality.validate import apply_scraped_checks, review_item, validate_opportunity

    known: dict[str, dict] = {}
    store = None
    try:
        from app.store import get_store

        store = get_store()
        known = store.stored_rows([tender.id for tender in tenders])
    except Exception as exc:  # noqa: BLE001  sin almacén se enriquece todo
        print(f"[enrich] sin hashes previos: {exc}")
    kept = []
    patches = []
    for tender in tenders:
        stored = known.get(tender.id)
        if not tender.listed and stored is None:
            continue
        if stored and stored.get("content_hash") == tender.content_hash:
            patch = _changed_patch(stored, tender, _PATCH_FIELDS)
            if patch:
                patches.append(patch)
            continue
        if tender.notice == NoticeKind.award_notice:
            # Una adjudicación no tiene ficha: clasificar por reglas y no gastar el modelo.
            classify_rules(tender, vertical)
            if not tender.subsectors and tender.source_id != "curated":
                if stored:
                    patches.append(_changed_patch(stored, tender, _PATCH_FIELDS + _DEADLINE_FIELDS))
                continue
            tender.content_hash = tender.compute_hash()
            kept.append(tender)
            continue
        before = tender.content_hash
        classify(tender, vertical)
        if not tender.subsectors and tender.source_id != "curated":
            if stored:
                patches.append(_changed_patch(stored, tender, _PATCH_FIELDS + _DEADLINE_FIELDS))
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
    if store is not None and patches:
        store.patch_opportunities([row for row in patches if row])
    return kept


_DEADLINE_FIELDS = ("deadline_at", "opens_at", "deadlines", "deadline_day", "deadline_has_time", "deadline_model")


def _json_value(value):
    if hasattr(value, "value"):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return [
            item.model_dump(mode="json") if hasattr(item, "model_dump") else _json_value(item) for item in value
        ]
    return value


def _changed_patch(stored: dict, tender: Tender, fields: tuple[str, ...]) -> dict | None:
    """`listed`, `closed_at` y `superseded_by` solo se parchean para cerrar.

    El objeto recién leído trae `True`, `None` y `None`. No puede reabrir una ficha
    que otra vía deslistó o cerró.
    """
    patch = {"id": tender.id}
    for field in fields:
        new = _json_value(getattr(tender, field))
        old = stored.get(field)
        if field == "listed":
            if new is False and old is not False:
                patch[field] = False
            continue
        if field in {"closed_at", "superseded_by"}:
            if new not in (None, "") and old != new:
                patch[field] = new
            continue
        if field == "deadlines":
            old = old or []
            new = new or []
        if old != new and not (old in (None, "") and new in (None, "")):
            patch[field] = new
    if len(patch) == 1:
        return None
    return patch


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
