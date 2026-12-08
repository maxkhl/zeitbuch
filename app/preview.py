"""Ticket-Vorschau beim Hovern über einen Ticket-Link. Nur lesend."""

import re

DESCRIPTION_MAX = 300
ISSUE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]*-\d+")


def preview_text(text, limit=DESCRIPTION_MAX):
    """Anfang der Beschreibung als reiner Text: Leerraum zusammengefasst, höchstens etwa
    limit Zeichen, an einer Wortgrenze gekürzt. Markdown bleibt, wie es ist. None = leer."""
    text = " ".join((text or "").split())
    if not text:
        return None
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:.-–") + " …"


def issue_preview(youtrack, yt, issue_id):
    """→ Daten der Vorschaukarte oder None, wenn es das Ticket nicht gibt."""
    details = youtrack.issue_details(issue_id)
    if details is None:
        return None
    issue = details["issue"]
    fields = [{"name": name, "value": issue.fields.get(name) or "–"}
              for name in yt.preview_fields if name in issue.fields]
    return {
        "id": issue.id,
        "summary": issue.summary,
        "url": youtrack.issue_url(issue.id),
        "resolved": details["resolved"],
        "path": [{"id": p.id, "summary": p.summary} for p in youtrack.parents(issue)],
        "fields": fields,
        "description": preview_text(details["description"]),
    }
