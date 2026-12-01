"""HTML del resumen. MJML para que Outlook no rompa la columna. Sin MJML, el mismo texto."""

from html import escape

from app.settings import settings


def render(sections: dict, *, subject: str, quiet: str | None, footer: str) -> tuple[str, str]:
    text = _text(sections, quiet, footer)
    html = _html(sections, quiet, footer, subject)
    return html, text


def _text(sections: dict, quiet: str | None, footer: str) -> str:
    lines = []
    if quiet:
        lines.append(quiet)
    order = (
        ("changes", "Changes in your saved calls"),
        ("closing", "Closing soon"),
        ("new", "New calls that fit your profile"),
        ("coming", "Coming up"),
        ("consortia", "Consortia wrapping up"),
        ("network", "Your network"),
        ("editions", "Possible next editions"),
    )
    for key, title in order:
        rows = sections.get(key) or []
        if not rows:
            continue
        lines.append("")
        lines.append(title)
        for row in rows:
            lines.append(f"- {row.get('title') or row.get('name') or row.get('id')}")
            if row.get("href"):
                lines.append(f"  {row['href']}")
            if row.get("fit") and row["fit"].get("line"):
                lines.append(f"  {row['fit']['line']}")
            if row.get("source"):
                lines.append(f"  Deadline {row.get('deadline_at') or ''} {row['source']}")
            if row.get("fields"):
                for field in row["fields"]:
                    lines.append(f"  {field.get('field')}: {field.get('old')} -> {field.get('new')}")
            if row.get("matches"):
                for match in row["matches"]:
                    lines.append(f"  Possible next edition of {row.get('title')}: {match.get('title')}")
    lines.append("")
    lines.append(footer)
    return "\n".join(lines).strip() + "\n"


def _html(sections: dict, quiet: str | None, footer: str, subject: str) -> str:
    text = escape(_text(sections, quiet, footer)).replace("\n", "<br>\n")
    inner = f"<h1>{escape(subject)}</h1><p>{text}</p>"
    mjml = (
        "<mjml><mj-body><mj-section><mj-column>"
        f"<mj-text>{inner}</mj-text>"
        "</mj-column></mj-section></mj-body></mjml>"
    )
    try:
        from mjml import mjml2html

        compiled = mjml2html(mjml)
        html = compiled if isinstance(compiled, str) else compiled.get("html")
        if html:
            return html
    except Exception:  # noqa: BLE001  sin MJML se manda el HTML simple
        return f"<html><body>{inner}</body></html>"


def links(alert_id: str, token: str) -> tuple[str, str]:
    api = (settings.api_base_url or settings.public_base_url or "").rstrip("/")
    front = (settings.public_base_url or api).rstrip("/")
    query = f"id={alert_id}&token={token}"
    return f"{api}/alerts/unsubscribe?{query}", f"{front}/alerts/unsubscribe?{query}"
