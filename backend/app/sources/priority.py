"""Prioridad entre fuentes. Vive en config/sources.yaml, no en el pipeline."""

from functools import lru_cache

import yaml

from app.settings import settings


def _sources() -> dict:
    path = settings.config_dir / "sources.yaml"
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


@lru_cache
def source_priority() -> dict[str, int]:
    return {str(key): int(value) for key, value in (_sources().get("priority") or {}).items()}


@lru_cache
def source_timezone(source_id: str) -> str | None:
    """Zona de la fuente. Las páginas scrapeadas la declaran en su YAML."""
    zone = (_sources().get("timezone") or {}).get(source_id)
    if zone:
        return str(zone)
    scraped = settings.config_dir / "scraped" / f"{source_id}.yaml"
    if scraped.exists():
        data = yaml.safe_load(scraped.read_text(encoding="utf-8")) or {}
        if data.get("timezone"):
            return str(data["timezone"])
    watched = settings.config_dir / "watched.yaml"
    if watched.exists():
        pages = yaml.safe_load(watched.read_text(encoding="utf-8")) or []
        if isinstance(pages, list):
            for page in pages:
                if isinstance(page, dict) and page.get("id") == source_id and page.get("timezone"):
                    return str(page["timezone"])
    return None
