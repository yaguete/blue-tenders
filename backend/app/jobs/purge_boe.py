"""Quita del índice las fichas del BOE que ya no deben salir.

La sección V-A (licitación y formalización) se ingería como aviso previo.
`listed=False` las saca de la búsqueda sin borrar la fila.
"""

from app.sources.boe import is_award
from app.store import get_store

_TENDER_HEAD = "anuncio de licitación de:"
_AWARD_HEAD = "anuncio de formalización de contratos de:"


def purge(store=None) -> int:
    store = store or get_store()
    rows = []
    for item in store.opportunities():
        if item.source_id != "boe" or not item.listed:
            continue
        title = (item.title or "").strip().lower()
        if title.startswith((_TENDER_HEAD, _AWARD_HEAD)) or is_award(item.title):
            rows.append({"id": item.id, "listed": False})
    return store.patch_opportunities(rows)


def main() -> None:
    print(f"[boe] {purge()} fichas fuera de la búsqueda")


if __name__ == "__main__":
    main()
