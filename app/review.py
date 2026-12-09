"""Prüfen: Vorschläge durchgehen, Dauer und Text korrigieren, übernehmen, löschen.

Vorschlag = Work Item, dessen author nicht ZEITBUCH_YT_APPROVED_AUTHOR ist.
Übernehmen = author auf den Ziel-User setzen. Geschrieben wird direkt nach YouTrack,
eine lokale Kopie der Werte gibt es nicht; nach dem Löschen bleibt also nichts stehen.

Grundsätze für das Schreiben:
- Nur author, Dauer und Text bestehender Work Items ändern oder ein einzelnes Work
  Item löschen (nach Sicherheitsabfrage in der UI). Nie anlegen, nie Tickets ändern.
- Direkt vor jedem Update und jedem Löschen das Work Item neu lesen. Weicht es vom
  angezeigten Stand ab, wird nichts geschrieben.
- Jedes Work Item einzeln; am Ende steht je Work Item, was passiert ist.
"""

import threading
from datetime import date, timedelta

from .backends import BackendError
from .month import duration, money, parse_month
from .rules import (ASSIGNED, NONBILLABLE, PROJECT, UNASSIGNABLE, Resolver, approved_only,
                    assign, evaluate, is_proposal, revenue)

PERIODS = ("day", "week", "month")
MAX_MINUTES = 24 * 60
MAX_TEXT = 10000

# Ein Prozess (waitress mit Threads): Lesen und Schreiben eines Work Items nicht verzahnen
_write_lock = threading.Lock()


class ReviewError(Exception):
    """Ungültige Anfrage; Text geht so in die UI."""


def period_range(period, day):
    """→ (Start, Ende) inklusive. Woche = Montag bis Sonntag."""
    if period not in PERIODS:
        raise ReviewError("Zeitraum muss day, week oder month sein")
    try:
        d = date.fromisoformat(day or "")
    except ValueError:
        raise ReviewError("Datum muss die Form JJJJ-MM-TT haben")
    if period == "day":
        return d, d
    if period == "week":
        start = d - timedelta(days=d.weekday())
        return start, start + timedelta(days=6)
    return parse_month(d.isoformat()[:7])


def norm_text(text):
    return (text or "").replace("\r\n", "\n").strip()


def shown_state(wi):
    """Stand eines Work Items, wie die Oberfläche ihn anzeigt und zurückschickt."""
    return {"issue": wi.issue, "type": wi.work_type, "minutes": wi.minutes, "text": wi.text,
            "author": wi.author, "updated": wi.updated}


FIELD_LABELS = {"issue": "Ticket", "type": "Arbeitstyp", "minutes": "Dauer", "text": "Text",
                "author": "Autor", "updated": "Änderungszeitpunkt"}


def stale_fields(expected, current):
    """Felder, in denen der frisch gelesene Stand vom angezeigten abweicht."""
    now = shown_state(current)
    diff = []
    for key, label in FIELD_LABELS.items():
        a, b = expected.get(key), now[key]
        if key == "text":
            a, b = norm_text(a), norm_text(b)
        if a != b:
            diff.append(label)
    return diff


# ------------------------------------------------------------ Anzeige

def review_view(youtrack, db, yt, period, day):
    start, end = period_range(period, day)
    projects = [p["short_name"] for p in db.projects()]
    items, issues = youtrack.load(start, end, projects, yt)
    res = Resolver(issues, yt)
    url = youtrack.issue_url
    # Zeitzeilen, wie sie nach dem Übernehmen aller Vorschläge entstehen (Zeilen sind je Tag)
    after = evaluate(items, issues, yt)
    # Umsatz: übernommene Zeitzeilen, offen = was nach dem Übernehmen hinzukäme
    now = evaluate(approved_only(items, yt.approved_author), issues, yt)
    rates = db.rates()
    by_day = revenue(now.rows, after.rows, rates, lambda r: r.date)
    total_revenue = revenue(now.rows, after.rows, rates).get(None)

    days = {}

    def day_entry(d):
        return days.setdefault(d, {"date": d.isoformat(), "items": [], "rows": [],
                                   "proposals": 0})

    for wi in sorted(items, key=lambda w: (w.date, w.created, w.id)):
        a = assign(res, wi)
        logged = issues.get(wi.issue)
        proposal = is_proposal(wi, yt.approved_author)
        entry = {
            "id": wi.id,
            "issue": wi.issue,
            "issue_summary": logged.summary if logged else "",
            "url": url(wi.issue),
            "date": wi.date.isoformat(),
            "type": wi.work_type,
            **duration(wi.minutes),
            "text": wi.text,
            "author": wi.author,
            "proposal": proposal,
            "shown": shown_state(wi),
            "status": a.status,
            "reason": a.reason,
            "target": None,
        }
        if a.status == ASSIGNED:
            entry["target"] = {
                "id": a.target.id, "label": a.target.summary, "url": url(a.target.id),
                "kind": PROJECT if a.target is a.project else "position",
                "billing_project": a.project.id, "redirected": a.redirected}
        elif a.status == NONBILLABLE and a.project is not None:
            entry["target"] = {"id": a.project.id, "label": a.project.summary,
                               "url": url(a.project.id), "kind": PROJECT,
                               "billing_project": a.project.id, "redirected": False}
        d = day_entry(wi.date)
        d["items"].append(entry)
        if proposal:
            d["proposals"] += 1

    for row in after.rows:
        day_entry(row.date)["rows"].append({
            "target": row.target, "label": row.label, "target_kind": row.target_kind,
            "billing_project": row.billing_project, "ext_key": row.ext_key,
            "external": row.external, "url": url(row.target), "raw_minutes": row.raw_minutes,
            **duration(row.minutes), "description": row.description})

    for d, entry in days.items():
        entry["revenue"] = money(by_day.get(d))
    result_days = [days[k] for k in sorted(days)]
    all_items = [i for d in result_days for i in d["items"]]
    return {
        "period": period,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "approved_author": yt.approved_author,
        "projects": projects,
        "days": result_days,
        "totals": {
            "items": len(all_items),
            "proposals": sum(d["proposals"] for d in result_days),
            "unassignable": sum(1 for i in all_items if i["status"] == UNASSIGNABLE),
            "revenue": money(total_revenue),
        },
    }


# ------------------------------------------------------------ Schreiben

def _entry(raw):
    """Prüft einen Eintrag aus dem Request → dict oder ReviewError."""
    if not isinstance(raw, dict):
        raise ReviewError("Ungültiger Eintrag")
    wi_id, issue = raw.get("id"), raw.get("issue")
    if not isinstance(wi_id, str) or not wi_id or not isinstance(issue, str) or not issue:
        raise ReviewError("Work Item ohne ID oder Ticket")
    expected = raw.get("shown")
    if not isinstance(expected, dict):
        raise ReviewError(f"Work Item {wi_id}: angezeigter Stand fehlt")
    minutes = raw.get("minutes")
    if minutes is not None:
        if isinstance(minutes, bool) or not isinstance(minutes, int):
            raise ReviewError(f"Work Item {wi_id}: Dauer muss eine ganze Zahl Minuten sein")
        if not 1 <= minutes <= MAX_MINUTES:
            raise ReviewError(f"Work Item {wi_id}: Dauer muss zwischen 0:01 und 24:00 liegen")
    text = raw.get("text")
    if text is not None:
        if not isinstance(text, str):
            raise ReviewError(f"Work Item {wi_id}: Text muss ein Text sein")
        if len(text) > MAX_TEXT:
            raise ReviewError(f"Work Item {wi_id}: Text ist zu lang")
    return {"id": wi_id, "issue": issue, "shown": expected, "minutes": minutes,
            "text": text, "approve": raw.get("approve") is True}


def _save_one(youtrack, approved_author, e):
    result = {"id": e["id"], "issue": e["issue"]}
    current = youtrack.work_item(e["issue"], e["id"])
    if current is None:
        return {**result, "status": "skipped",
                "message": "gibt es in YouTrack nicht mehr – neu laden"}
    diff = stale_fields(e["shown"], current)
    if diff:
        return {**result, "status": "skipped",
                "message": f"inzwischen in YouTrack geändert ({', '.join(diff)}) – nichts "
                           f"geschrieben, neu laden"}

    changes = {}
    if e["minutes"] is not None and e["minutes"] != current.minutes:
        changes["minutes"] = e["minutes"]
    if e["text"] is not None and norm_text(e["text"]) != norm_text(current.text):
        changes["text"] = norm_text(e["text"])
    approve = e["approve"] and is_proposal(current, approved_author)
    if approve:
        changes["author"] = approved_author
    if not changes:
        message = "bereits übernommen" if e["approve"] else "keine Änderung"
        return {**result, "status": "skipped", "message": message}

    new = youtrack.update_work_item(e["issue"], e["id"], **changes)
    wrong = []
    if "author" in changes and new.author != changes["author"]:
        wrong.append("Autor")
    if "minutes" in changes and new.minutes != changes["minutes"]:
        wrong.append("Dauer")
    if "text" in changes and norm_text(new.text) != changes["text"]:
        wrong.append("Text")
    if wrong:
        return {**result, "status": "error",
                "message": f"YouTrack hat {', '.join(wrong)} nicht wie gesendet übernommen – "
                           f"Work Item in YouTrack prüfen"}
    return {**result, "status": "approved" if approve else "saved",
            "message": "übernommen" if approve else "gespeichert"}


def save_items(youtrack, yt, raw_items):
    """Speichert bzw. übernimmt jedes Work Item einzeln. → Ergebnis je Work Item."""
    if not yt.approved_author:
        raise ReviewError("Prüfen ist ausgeschaltet (ZEITBUCH_YT_APPROVED_AUTHOR ist leer)")
    if not isinstance(raw_items, list) or not raw_items:
        raise ReviewError("Keine Work Items angegeben")
    entries = [_entry(r) for r in raw_items]
    results = []
    for e in entries:
        with _write_lock:
            try:
                results.append(_save_one(youtrack, yt.approved_author, e))
            except BackendError as err:
                results.append({"id": e["id"], "issue": e["issue"], "status": "error",
                                "message": str(err)})
    counts = {s: sum(1 for r in results if r["status"] == s)
              for s in ("approved", "saved", "skipped", "error")}
    return {"results": results, "counts": counts}


def delete_item(youtrack, yt, raw):
    """Löscht ein Work Item in YouTrack, wenn es noch dem angezeigten Stand entspricht.

    Dolibarr bleibt unberührt: Die Vorschau zeigt beim nächsten Übertragen die gekürzte
    Zeile bzw. eine verwaiste Buchung.
    """
    if not yt.approved_author:
        raise ReviewError("Prüfen ist ausgeschaltet (ZEITBUCH_YT_APPROVED_AUTHOR ist leer)")
    e = _entry(raw)
    result = {"id": e["id"], "issue": e["issue"]}
    with _write_lock:
        try:
            current = youtrack.work_item(e["issue"], e["id"])
            if current is None:
                return {**result, "status": "skipped",
                        "message": "gibt es in YouTrack nicht mehr – neu laden"}
            diff = stale_fields(e["shown"], current)
            if diff:
                return {**result, "status": "skipped",
                        "message": f"inzwischen in YouTrack geändert ({', '.join(diff)}) – nichts "
                                   f"gelöscht, neu laden"}
            youtrack.delete_work_item(e["issue"], e["id"])
            if youtrack.work_item(e["issue"], e["id"]) is not None:
                return {**result, "status": "error",
                        "message": "YouTrack meldet Erfolg, das Work Item ist aber noch da – "
                                   "in YouTrack prüfen"}
        except BackendError as err:
            return {**result, "status": "error", "message": str(err)}
    return {**result, "status": "deleted", "message": "gelöscht"}
