"""Mueve guardados, descartes y suscripciones al id que ganó la deduplicación."""

from app.store import get_store


def follow(store, opportunity_id: str, hops: int = 3) -> str:
    current = opportunity_id
    for _ in range(hops):
        item = store.get(current)
        if item is None or not item.superseded_by:
            return current
        current = item.superseded_by
    return current


def run(store=None) -> int:
    store = store or get_store()
    moved = store.repoint(lambda opportunity_id: follow(store, opportunity_id))
    print(f"[repoint] {moved}")
    return moved


if __name__ == "__main__":
    run()
