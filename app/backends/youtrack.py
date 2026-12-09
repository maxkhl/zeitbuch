"""YouTrack: lesend, dazu genau ein Schreibzugriff – Autor, Dauer und Text eines
bestehenden Work Items ändern („Vorschläge übernehmen“). Nie Work Items anlegen oder
löschen, nie Tickets ändern. Echte REST-Anbindung und Mock auf Basis von testdata/."""

import json
import logging
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote

from ..model import Issue, WorkItem
from ..rules import load_authors
from . import BackendError, response_detail

log = logging.getLogger(__name__)

TESTDATA = Path(__file__).resolve().parent.parent.parent / "testdata" / "youtrack"

WORK_ITEM_FIELDS = ("id,date,duration(minutes),type(name),text,author(login),issue(idReadable),created,"
                    "updated,attributes(name,value(name))")
ISSUE_FIELDS = ("idReadable,summary,project(shortName),parent(issues(idReadable)),"
                "customFields(name,value(name,text,login))")
# Ticket-Vorschau: zusätzlich erledigt und Beschreibung
DETAIL_FIELDS = ISSUE_FIELDS + ",resolved,description"
PAGE = 500
ISSUE_BATCH = 40


# ------------------------------------------------------------ Parser (echt und Mock)

def _field_value(value):
    if value is None:
        return None
    if isinstance(value, dict):
        v = value.get("name") or value.get("text") or value.get("login")
        return str(v) if v is not None else None
    if isinstance(value, list):
        names = [_field_value(v) for v in value]
        return ", ".join(n for n in names if n) or None
    return str(value)


def parse_work_item(raw):
    ms = raw.get("date")
    if ms is None:
        raise BackendError(f"Work Item {raw.get('id')} ohne Datum")
    # date ist ein UTC-Zeitstempel auf Mitternacht des Tages
    day = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).date()
    return WorkItem(
        id=str(raw["id"]),
        issue=(raw.get("issue") or {}).get("idReadable", ""),
        date=day,
        minutes=int((raw.get("duration") or {}).get("minutes") or 0),
        work_type=(raw.get("type") or {}).get("name") or None,
        text=raw.get("text") or "",
        author=(raw.get("author") or {}).get("login"),
        created=int(raw.get("created") or 0),
        attributes={a["name"]: _field_value(a.get("value")) for a in raw.get("attributes") or []
                    if a.get("name")},
        updated=int(raw.get("updated") or 0),
    )


def update_body(author=None, minutes=None, text=None):
    """Body für das Ändern eines Work Items; nur übergebene Felder."""
    body = {}
    if author is not None:
        body["author"] = {"login": author}
    if minutes is not None:
        body["duration"] = {"minutes": minutes}
    if text is not None:
        body["text"] = text
    return body


def forbidden_message(issue, wi_id):
    # YouTrack nennt im 403 kein Recht ({"error": "Forbidden", ...}), siehe api-verifikation.md
    project = issue.split("-")[0]
    return (f"YouTrack verweigert das Ändern von Work Item {wi_id} an {issue} (HTTP 403): "
            f"Dem Token-Benutzer fehlt in Projekt {project} das Recht „Update Not Own Work Item“ "
            f"(dazu „Update Work Item“ und „Read Work Item“). Rolle des Token-Benutzers in "
            f"YouTrack prüfen.")


def delete_forbidden_message(issue, wi_id):
    project = issue.split("-")[0]
    return (f"YouTrack verweigert das Löschen von Work Item {wi_id} an {issue} (HTTP 403): "
            f"Dem Token-Benutzer fehlt in Projekt {project} das Recht „Delete Not Own Work Item“ "
            f"(Work Items anderer Autoren) bzw. „Delete Work Item“ (eigene). Rolle des "
            f"Token-Benutzers in YouTrack prüfen. Das Work Item ist unverändert.")


def parse_issue(raw):
    parents = (raw.get("parent") or {}).get("issues") or []
    return Issue(
        id=raw["idReadable"],
        summary=raw.get("summary") or "",
        project=(raw.get("project") or {}).get("shortName", ""),
        parent=parents[0]["idReadable"] if parents else None,
        fields={cf["name"]: _field_value(cf.get("value")) for cf in raw.get("customFields") or []},
    )


def parse_issue_details(raw):
    """→ {"issue": Issue, "resolved": bool, "description": str} für die Ticket-Vorschau.
    resolved ist in YouTrack ein Zeitstempel oder null."""
    return {"issue": parse_issue(raw), "resolved": raw.get("resolved") is not None,
            "description": raw.get("description") or ""}


def parse_project_config(project_fields, time_tracking):
    """→ {"fields": {Name: [Werte] | None}, "time_tracking": bool, "work_types": [...],
    "attributes": {Name: [Werte]}}"""
    fields = {}
    for pf in project_fields or []:
        name = (pf.get("field") or {}).get("name")
        if not name:
            continue
        bundle = pf.get("bundle")
        fields[name] = [v.get("name") for v in bundle.get("values") or []] if bundle else None
    tt = time_tracking or {}
    return {
        "fields": fields,
        "time_tracking": bool(tt.get("enabled")),
        "work_types": [t.get("name") for t in tt.get("workItemTypes") or []],
        "attributes": {a.get("name"): [v.get("name") for v in a.get("values") or []]
                       for a in tt.get("attributes") or [] if a.get("name")},
    }


def _quote(value):
    # Werte und Feldnamen in YouTrack-Suchanfragen in {} – erlaubt Leer- und Sonderzeichen
    return "{" + value.replace("}", "") + "}"


def _project_query(projects):
    return "project: " + ", ".join(_quote(p) for p in projects)


class YouTrackBase:
    mode = "real"

    def load(self, start, end, projects, yt):
        """Work Items des Zeitraums plus alle nötigen Tickets (Kette und Abrechnungstickets)."""
        if not projects:
            return [], {}
        items = self.work_items(start, end, projects, load_authors(yt.authors, yt.approved_author))
        issues = {i.id: i for i in self.billing_issues(projects, yt)}
        wanted = {wi.issue for wi in items}
        while True:
            missing = {i for i in wanted if i and i not in issues}
            if not missing:
                break
            loaded = self.issues(sorted(missing))
            for issue in loaded:
                issues[issue.id] = issue
            for i in missing - {issue.id for issue in loaded}:
                # Gelöscht oder kein Zugriff: als Ticket ohne Felder führen, damit es
                # unter „Nicht zuordenbar“ erscheint statt die Suche zu wiederholen.
                issues[i] = Issue(i, "", i.split("-")[0])
            wanted = {i.parent for i in issues.values() if i.parent}
        return items, issues

    def parents(self, issue, limit=20):
        """Übergeordnete Tickets, oberstes zuerst. Nicht ladbare enden als leeres Ticket."""
        chain, seen = [], {issue.id}
        parent = issue.parent
        while parent and parent not in seen and len(chain) < limit:
            seen.add(parent)
            loaded = self.issues([parent])
            current = loaded[0] if loaded else Issue(parent, "", parent.split("-")[0])
            chain.append(current)
            parent = current.parent
        return list(reversed(chain))


class YouTrack(YouTrackBase):
    def __init__(self, url, token, timeout=20, link_url=""):
        import requests

        self.url = url  # nur für API-Zugriffe
        self.link_url = link_url or url  # für Ticket-Links in der Oberfläche
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        })

    def issue_url(self, issue_id):
        return f"{self.link_url}/issue/{issue_id}"

    def _get(self, path, params=None):
        import requests

        try:
            r = self.session.get(self.url + path, params=params, timeout=self.timeout)
        except requests.RequestException as e:
            raise BackendError(f"YouTrack nicht erreichbar: {e.__class__.__name__}")
        if r.status_code >= 400:
            detail = response_detail(r, lambda d: d.get("error_description") or d.get("error"))
            if r.status_code in (401, 403):
                msg = f"YouTrack verweigert den Zugriff (HTTP {r.status_code}) – Token prüfen"
            else:
                msg = f"YouTrack-Fehler HTTP {r.status_code} bei {path}"
            msg += f": {detail}" if detail else ""
            log.warning("%s", msg)
            raise BackendError(msg, r.status_code)
        try:
            return r.json()
        except ValueError:
            detail = response_detail(r, lambda d: None)
            msg = f"YouTrack lieferte kein JSON bei {path} – URL prüfen" + (
                f": {detail}" if detail else "")
            log.warning("%s", msg)
            raise BackendError(msg)

    def _paged(self, path, params):
        skip = 0
        while True:
            page = self._get(path, {**params, "$top": PAGE, "$skip": skip})
            yield from page
            if len(page) < PAGE:
                return
            skip += PAGE

    def ping(self):
        me = self._get("/api/users/me", {"fields": "login,name"})
        return me.get("login") or me.get("name") or "?"

    def projects(self):
        raw = self._paged("/api/admin/projects", {"fields": "id,shortName,name,archived"})
        return [{"id": p["id"], "short_name": p["shortName"], "name": p.get("name") or ""}
                for p in raw if not p.get("archived")]

    def work_items(self, start, end, projects, authors=()):
        params = {
            "fields": WORK_ITEM_FIELDS,
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "query": _project_query(projects),
        }
        if authors:
            params["author"] = list(authors)
        return [parse_work_item(r) for r in self._paged("/api/workItems", params)]

    def issues(self, ids):
        result = []
        for i in range(0, len(ids), ISSUE_BATCH):
            batch = ids[i:i + ISSUE_BATCH]
            query = "issue id: " + ", ".join(batch)
            try:
                raw = self._get("/api/issues", {"query": query, "fields": ISSUE_FIELDS,
                                                "$top": len(batch) * 2})
            except BackendError as e:
                if e.status != 400:
                    raise
                # Unbekannte ID in der Suche (gelöschtes Ticket): einzeln laden
                raw = []
                for issue_id in batch:
                    try:
                        raw.append(self._get(f"/api/issues/{issue_id}", {"fields": ISSUE_FIELDS}))
                    except BackendError as e2:
                        if e2.status != 404:
                            raise
            result.extend(parse_issue(r) for r in raw)
        return result

    def billing_issues(self, projects, yt):
        query = (f"{_project_query(projects)} {_quote(yt.field_type)}: "
                 f"{_quote(yt.type_project)}, {_quote(yt.type_position)}")
        raw = self._paged("/api/issues", {"query": query, "fields": ISSUE_FIELDS})
        return [parse_issue(r) for r in raw]

    def project_config(self, short_name):
        match = [p for p in self.projects() if p["short_name"] == short_name]
        if not match:
            return None
        pid = match[0]["id"]
        fields = self._get(f"/api/admin/projects/{pid}/customFields",
                           {"fields": "field(name),bundle(values(name))", "$top": 500})
        tt = self._get(f"/api/admin/projects/{pid}/timeTrackingSettings",
                       {"fields": "enabled,workItemTypes(name),attributes(name,values(name))"})
        return parse_project_config(fields, tt)

    def user(self, login):
        """→ {"id", "login"} oder None, wenn es den Login nicht gibt."""
        try:
            raw = self._get(f"/api/users/{quote(login, safe='')}", {"fields": "id,login"})
        except BackendError as e:
            if e.status == 404:
                return None
            raise
        return {"id": raw.get("id"), "login": raw.get("login")}

    def issue_details(self, issue_id):
        """Ein Ticket mit erledigt und Beschreibung; None, wenn es nicht (mehr) existiert."""
        try:
            raw = self._get(f"/api/issues/{quote(issue_id, safe='')}", {"fields": DETAIL_FIELDS})
        except BackendError as e:
            if e.status == 404:
                return None
            raise
        return parse_issue_details(raw)

    def _work_item_path(self, issue, wi_id):
        return (f"/api/issues/{quote(issue, safe='')}/timeTracking/workItems/"
                f"{quote(wi_id, safe='')}")

    def work_item(self, issue, wi_id):
        """Ein Work Item frisch lesen; None, wenn es nicht (mehr) existiert."""
        try:
            raw = self._get(self._work_item_path(issue, wi_id), {"fields": WORK_ITEM_FIELDS})
        except BackendError as e:
            if e.status == 404:
                return None
            raise
        return parse_work_item(raw)

    def update_work_item(self, issue, wi_id, author=None, minutes=None, text=None):
        """Ändert author, Dauer und/oder Text eines bestehenden Work Items. → neuer Stand."""
        import requests

        path = self._work_item_path(issue, wi_id)
        try:
            # Keiner Umleitung folgen: requests macht bei 302 aus dem POST ein GET, das
            # Ergebnis sähe dann wie ein Erfolg aus, ohne dass etwas geschrieben wurde.
            r = self.session.post(self.url + path, params={"fields": WORK_ITEM_FIELDS},
                                  json=update_body(author, minutes, text),
                                  timeout=self.timeout, allow_redirects=False)
        except requests.RequestException as e:
            raise BackendError(f"YouTrack nicht erreichbar: {e.__class__.__name__}")
        status = r.status_code
        if 300 <= status < 400:
            msg = (f"YouTrack-Adresse leitet um (HTTP {status}) – Work Item {wi_id} wurde nicht "
                   f"geändert. ZEITBUCH_YOUTRACK_URL muss direkt auf YouTrack zeigen.")
        elif status == 403:
            msg = forbidden_message(issue, wi_id)
        elif status == 404:
            msg = f"Work Item {wi_id} an {issue} gibt es in YouTrack nicht (mehr)"
        elif status >= 400:
            detail = response_detail(r, lambda d: d.get("error_description") or d.get("error"))
            msg = f"YouTrack-Fehler HTTP {status} beim Ändern von Work Item {wi_id}"
            msg += f": {detail}" if detail else ""
        else:
            try:
                return parse_work_item(r.json())
            except (ValueError, KeyError, TypeError, AttributeError):
                msg = (f"YouTrack lieferte nach dem Ändern von Work Item {wi_id} keine lesbare "
                       f"Antwort – Stand in YouTrack prüfen")
        log.warning("%s", msg)
        raise BackendError(msg, status)


    def delete_work_item(self, issue, wi_id):
        """Löscht ein bestehendes Work Item. Nicht rückgängig zu machen."""
        import requests

        path = self._work_item_path(issue, wi_id)
        try:
            # Keiner Umleitung folgen (wie beim Ändern): ein umgeleiteter Request sähe sonst
            # wie ein Erfolg aus, ohne dass etwas gelöscht wurde.
            r = self.session.delete(self.url + path, timeout=self.timeout, allow_redirects=False)
        except requests.RequestException as e:
            raise BackendError(f"YouTrack nicht erreichbar: {e.__class__.__name__}")
        status = r.status_code
        if 200 <= status < 300:
            return
        if 300 <= status < 400:
            msg = (f"YouTrack-Adresse leitet um (HTTP {status}) – Work Item {wi_id} wurde nicht "
                   f"gelöscht. ZEITBUCH_YOUTRACK_URL muss direkt auf YouTrack zeigen.")
        elif status == 403:
            msg = delete_forbidden_message(issue, wi_id)
        elif status == 404:
            msg = f"Work Item {wi_id} an {issue} gibt es in YouTrack nicht (mehr)"
        else:
            detail = response_detail(r, lambda d: d.get("error_description") or d.get("error"))
            msg = f"YouTrack-Fehler HTTP {status} beim Löschen von Work Item {wi_id}"
            msg += f": {detail}" if detail else ""
        log.warning("%s", msg)
        raise BackendError(msg, status)


class MockYouTrack(YouTrackBase):
    """Liest anonymisierte API-Antworten aus testdata/youtrack/.

    Die Work Items liegen in einem Beispielmonat; der Mock verschiebt sie in den
    angefragten Monat (gleicher Tag), damit die UI in jedem Monat Daten zeigt.
    """

    mode = "mock"

    def __init__(self, directory=TESTDATA, shift_month=True, link_url=""):
        def load(name):
            return json.loads((Path(directory) / name).read_text(encoding="utf-8"))

        self.raw_work_items = load("workitems.json")
        self.raw_issues = load("issues.json")
        self.raw_projects = load("projects.json")
        self.shift_month = shift_month
        self.deny_update = set()
        self.deny_delete = set()
        self.link_url = link_url or "https://youtrack.example.org"

    def issue_url(self, issue_id):
        return f"{self.link_url}/issue/{issue_id}"

    def ping(self):
        return "mock"

    def projects(self):
        return [{"id": p["id"], "short_name": p["shortName"], "name": p["name"]}
                for p in self.raw_projects]

    def work_items(self, start, end, projects, authors=()):
        result = []
        for raw in self.raw_work_items:
            wi = parse_work_item(raw)
            if self.shift_month:
                try:
                    wi = WorkItem(**{**wi.__dict__, "date": date(start.year, start.month, wi.date.day)})
                except ValueError:  # 31. im kürzeren Monat
                    continue
            if not start <= wi.date <= end:
                continue
            if wi.issue.split("-")[0] not in projects:
                continue
            if authors and wi.author not in authors:
                continue
            result.append(wi)
        return result

    def issues(self, ids):
        wanted = set(ids)
        return [parse_issue(r) for r in self.raw_issues if r["idReadable"] in wanted]

    def issue_details(self, issue_id):
        for raw in self.raw_issues:
            if raw["idReadable"] == issue_id:
                return parse_issue_details(raw)
        return None

    def billing_issues(self, projects, yt):
        result = []
        for raw in self.raw_issues:
            issue = parse_issue(raw)
            if issue.project in projects and issue.fields.get(yt.field_type) in (
                    yt.type_project, yt.type_position):
                result.append(issue)
        return result

    def project_config(self, short_name):
        for p in self.raw_projects:
            if p["shortName"] == short_name:
                return parse_project_config(p["customFields"], p["timeTrackingSettings"])
        return None

    # Schreibzugriff des Mocks: ändert nur den Arbeitsspeicher, nie testdata/.
    # deny_update/deny_delete: IDs, bei denen ein fehlendes Recht (403) simuliert wird.

    def user(self, login):
        logins = {(r.get("author") or {}).get("login") for r in self.raw_work_items}
        return {"id": f"mock-{login}", "login": login} if login in logins else None

    def _raw(self, issue, wi_id):
        for raw in self.raw_work_items:
            if raw["id"] == wi_id and (raw.get("issue") or {}).get("idReadable") == issue:
                return raw
        return None

    def work_item(self, issue, wi_id):
        raw = self._raw(issue, wi_id)
        return parse_work_item(raw) if raw else None

    def update_work_item(self, issue, wi_id, author=None, minutes=None, text=None):
        raw = self._raw(issue, wi_id)
        if raw is None:
            raise BackendError(f"Work Item {wi_id} an {issue} gibt es in YouTrack nicht (mehr)", 404)
        if wi_id in self.deny_update:
            raise BackendError(forbidden_message(issue, wi_id), 403)
        body = update_body(author, minutes, text)
        if "author" in body:
            raw["author"] = {"login": author, "$type": "User"}
        if "duration" in body:
            raw["duration"] = {"minutes": minutes, "$type": "DurationValue"}
        if "text" in body:
            raw["text"] = text
        raw["updated"] = int(time.time() * 1000)
        return parse_work_item(raw)

    def delete_work_item(self, issue, wi_id):
        raw = self._raw(issue, wi_id)
        if raw is None:
            raise BackendError(f"Work Item {wi_id} an {issue} gibt es in YouTrack nicht (mehr)", 404)
        if wi_id in self.deny_delete:
            raise BackendError(delete_forbidden_message(issue, wi_id), 403)
        self.raw_work_items.remove(raw)
