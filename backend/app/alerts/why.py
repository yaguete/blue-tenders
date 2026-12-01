"""Una línea «para ti». Sin clave de API se queda la de explain_fit. Marcada generated si la escribe el modelo."""

from app.matching.fit import explain_fit
from app.settings import settings


def why_for_you(item, profile: dict | None) -> tuple[str | None, str]:
    fit = explain_fit(item, profile)
    line = fit["line"] if fit else None
    description = (profile or {}).get("description") or ""
    if not line or not description or not settings.anthropic_api_key:
        return line, "extracted"
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        message = client.messages.create(
            model=settings.classify_model,
            max_tokens=80,
            messages=[
                {
                    "role": "user",
                    "content": (
                        "One sentence on why this call might fit the organisation. "
                        "Do not promise eligibility. Call: "
                        f"{item.title_en or item.title}. Organisation: {description[:500]}"
                    ),
                }
            ],
        )
        text = ""
        for block in message.content:
            text += getattr(block, "text", "") or ""
        text = " ".join(text.split())
        if text:
            return text, "generated"
    except Exception:  # noqa: BLE001  el resumen no puede caerse por una línea opcional
        return line, "extracted"
    return line, "extracted"
