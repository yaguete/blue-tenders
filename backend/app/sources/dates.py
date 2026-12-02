"""Lee una fecha escrita en la página. No inventa el día si el texto no es una fecha.

`place` separa el día de calendario de la hora. Un plazo de solo fecha es el
inicio de ese día en la zona de la fuente, y el día no se pierde al guardarlo
en UTC.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

import yaml

from app.settings import settings

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
MADRID = ZoneInfo("Europe/Madrid")


@dataclass(frozen=True)
class Placed:
    """Instante, día de calendario de la fuente, y si la fuente dio hora."""

    at: datetime
    day: date
    has_time: bool


def madrid_today(today: date | None = None) -> date:
    """«Hoy» en Madrid. En Fly, `date.today()` es UTC y de madrugada es todavía ayer."""
    if today is not None:
        return today
    return datetime.now(MADRID).date()


def place(value, timezone: str, *, has_time: bool | None = None) -> Placed | None:
    """Día y hora. Una hora sin zona se etiqueta con `timezone`. Un desfase ya escrito se respeta.

    Una fecha suelta, o un texto sin reloj, es el inicio de ese día. `has_time`
    queda en falso: no se inventa una hora.
    """
    if value is None:
        return None
    zone = ZoneInfo(timezone)
    if isinstance(value, datetime):
        aware = value if value.tzinfo else value.replace(tzinfo=zone)
        clock = True if has_time is None else has_time
        return Placed(aware, aware.date(), clock)
    if isinstance(value, date):
        return Placed(datetime(value.year, value.month, value.day, tzinfo=zone), value, False)
    text = str(value).strip()
    if not text:
        return None
    if "T" not in text and has_time is not True:
        day_text = text[:10]
        offset = text[10:]
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            return None
        if not offset:
            at = datetime(day.year, day.month, day.day, tzinfo=zone)
        elif offset in {"Z", "z"}:
            at = datetime(day.year, day.month, day.day, tzinfo=UTC)
        else:
            try:
                at = datetime.fromisoformat(f"{day_text}T00:00:00{offset}")
            except ValueError:
                return None
            if at.tzinfo is None:
                at = at.replace(tzinfo=zone)
        return Placed(at, day, False)
    normalized = text.replace("Z", "+00:00").replace("z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    clock = True if has_time is None else has_time
    return Placed(parsed, parsed.date(), clock)


def calendar_deadline(item) -> date | None:
    """Día del plazo. En una fila vieja, el instante pasado a la zona de la fuente."""
    day = getattr(item, "deadline_day", None)
    if day is not None:
        return day
    return instant_day(getattr(item, "deadline_at", None), getattr(item, "source_id", "") or "")


def instant_day(stamp: datetime | None, source_id: str) -> date | None:
    if stamp is None:
        return None
    from app.sources.priority import source_timezone

    name = source_timezone(source_id)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=ZoneInfo(name) if name else UTC)
    if name:
        return stamp.astimezone(ZoneInfo(name)).date()
    return stamp.date()


_TAX_ID = re.compile(r"^(?:ES)?([A-Z]\d{7}[0-9A-Z]|\d{8}[A-Z]|[XYZ]\d{7}[A-Z])$")


def spanish_tax_id(value) -> str | None:
    """El NIF o CIF de una lista. `buyer-identifier` de TED no lo pone el primero."""
    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            for item in node.values():
                walk(item)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif node not in (None, ""):
            found.append(str(node))

    walk(value)
    for item in found:
        text = re.sub(r"[\s.\-]", "", item).upper()
        match = _TAX_ID.match(text)
        if match:
            return match.group(1)
    return None


def organ_key(value: str | None) -> str | None:
    """Hash del NIF. El número en claro no se guarda en la ficha."""
    import hashlib

    text = re.sub(r"\s+", "", str(value or "")).upper()
    if not text or text in {"-1", "0"}:
        return None
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def normalize_ref(value: str) -> str:
    """Expediente comparable: sin espacios de más y sin distinguir mayúsculas."""
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def days_until(item, today: date) -> int | None:
    day = calendar_deadline(item)
    if day is None:
        return None
    return (day - today).days


@lru_cache
def month_names() -> dict[str, list[str]]:
    path = settings.config_dir / "months.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(key): [str(name) for name in names] for key, names in data.items()}


_CLOCK = re.compile(r"\d{1,2}:\d{2}")


def parse_placed(text: str | None, language: str, formats: list[str], timezone: str) -> Placed | None:
    """Como `parse_when`, y dice si el texto traía hora."""
    parsed = parse_when(text, language, formats, timezone)
    if parsed is None:
        return None
    return Placed(parsed, parsed.date(), bool(_CLOCK.search(str(text or ""))))


def parse_when(text: str | None, language: str, formats: list[str], timezone: str) -> datetime | None:
    """Inicio del día en `timezone` si la página no da hora. None si no es una fecha."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return None
    iso = _iso(raw)
    if iso is not None:
        if iso.tzinfo is None:
            return iso.replace(tzinfo=ZoneInfo(timezone))
        return iso
    numbered, replaced = _number_months(raw, language)
    zone = ZoneInfo(timezone)
    for fmt in formats:
        candidate = numbered if replaced else raw
        pattern = fmt.replace("%B", "%m").replace("%b", "%m") if replaced else fmt
        if language in {"es", "pt"}:
            candidate = re.sub(r"\bde\b", " ", candidate)
            candidate = " ".join(candidate.split())
            pattern = pattern.replace(" de ", " ")
        try:
            parsed = datetime.strptime(candidate, pattern)
        except ValueError:
            continue
        return parsed.replace(tzinfo=zone)
    return _embedded(numbered if replaced else raw, replaced, language, zone)


def _embedded(text: str, already_numbered: bool, language: str, zone: ZoneInfo) -> datetime | None:
    """Una fecha escrita dentro de una frase. Se queda con la última: suele ser el cierre."""
    numbered = text if already_numbered else _number_months(text, language)[0]
    found = list(
        re.finditer(
            r"(\d{1,2})\.?\s+(\d{2})\s+(\d{4})(?:\D{0,16}(\d{1,2}):(\d{2}))?",
            numbered,
        )
    )
    if not found:
        return None
    day, month, year, hour, minute = found[-1].groups()
    try:
        return datetime(
            int(year),
            int(month),
            int(day),
            int(hour or 0),
            int(minute or 0),
            tzinfo=zone,
        )
    except ValueError:
        return None


def _iso(text: str) -> datetime | None:
    candidate = text.replace("Z", "+00:00")
    if "T" not in candidate and len(candidate) > 10:
        return None
    try:
        return datetime.fromisoformat(candidate)
    except ValueError:
        return None


def _number_months(text: str, language: str) -> tuple[str, bool]:
    names = month_names()
    table = list(enumerate(names.get(language) or [], start=1))
    table += list(enumerate(names.get("abbr") or [], start=1))
    replaced = False
    words = text.split()
    out = []
    for word in words:
        bare = _WORD.fullmatch(word.strip(".,"))
        key = bare.group(0).lower() if bare else ""
        month = next((index for index, name in table if name.lower() == key), None)
        if month is None:
            out.append(word)
            continue
        replaced = True
        out.append(f"{month:02d}")
    return " ".join(out), replaced
