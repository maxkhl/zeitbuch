from datetime import date

import pytest

from app.backends import BackendError
from app.backends.youtrack import MockYouTrack, YouTrack, parse_issue, parse_work_item
from app.checks import check_approved_author, check_youtrack_config
from app.config import FieldConfig
from app.rules import evaluate

YT = FieldConfig()
SEP = (date(2026, 9, 1), date(2026, 9, 30))


@pytest.fixture
def mock():
    return MockYouTrack(shift_month=False)


def test_parse_work_item_utc_datum():
    raw = {"id": "1-1", "date": 1759190400000,  # 2025-09-30T00:00:00Z
           "duration": {"minutes": 45}, "type": None, "text": None,
           "author": {"login": "x"}, "issue": {"idReadable": "CON-1"}}
    wi = parse_work_item(raw)
    assert wi.date == date(2025, 9, 30)
    assert wi.minutes == 45
    assert wi.work_type is None
    assert wi.text == ""


def test_parse_work_item_attribute():
    raw = {"id": "1-1", "date": 1759190400000, "duration": {"minutes": 45},
           "issue": {"idReadable": "CON-1"},
           "attributes": [{"name": "Abrechenbar", "value": {"name": "nein"}},
                          {"name": "Ort", "value": None}]}
    assert parse_work_item(raw).attributes == {"Abrechenbar": "nein", "Ort": None}
    assert parse_work_item({**raw, "attributes": None}).attributes == {}


def test_parse_issue_felder_und_parent():
    raw = {"idReadable": "CON-2", "summary": "Pos", "project": {"shortName": "CON"},
           "parent": {"issues": [{"idReadable": "CON-1"}]},
           "customFields": [
               {"name": "Type", "value": {"name": "Abrechnungsposition"}},
               {"name": "Ext-Position", "value": "S | 1"},
               {"name": "Abstimmung", "value": None},
               {"name": "Tags", "value": [{"name": "a"}, {"name": "b"}]},
               {"name": "Notiz", "value": {"text": "lang"}},
           ]}
    issue = parse_issue(raw)
    assert issue.parent == "CON-1"
    assert issue.fields == {"Type": "Abrechnungsposition", "Ext-Position": "S | 1",
                            "Abstimmung": None, "Tags": "a, b", "Notiz": "lang"}
    assert parse_issue({**raw, "parent": {"issues": []}}).parent is None


def test_mock_load_laedt_kette_und_abrechnungstickets(mock):
    items, issues = mock.load(*SEP, ["CON"], YT)
    assert items and all(wi.issue.startswith("CON-") for wi in items)
    # CON-11 → CON-10 → CON-2 → CON-1 komplett geladen
    assert {"CON-11", "CON-10", "CON-2", "CON-1", "CON-4"} <= set(issues)
    assert "XSYS-1" not in issues


def test_mock_autorenfilter(mock):
    items = mock.work_items(*SEP, ["CON"], ("assistent",))
    assert {wi.author for wi in items} == {"assistent"}


def test_mock_verschiebt_in_angefragten_monat():
    items = MockYouTrack().work_items(date(2027, 2, 1), date(2027, 2, 28), ["CON", "XSYS"])
    assert items and all(wi.date.month == 2 and wi.date.year == 2027 for wi in items)


def test_beispieldaten_decken_regeln_ab(mock):
    items, issues = mock.load(*SEP, ["CON", "XSYS"], YT)
    r = evaluate(items, issues, YT)
    targets = {row.target for row in r.rows}
    assert {"CON-2", "CON-3", "CON-4", "CON-7", "CON-20", "CON-32", "XSYS-1"} <= targets
    reasons = " | ".join(p.reason for p in r.problems)
    for expected in ("Kein Abrechnungsprojekt", "Arbeitstyp fehlt", "keine Ext-Position",
                     "Projektebene, aber Abrechnungsprojekt CON-1 ist nicht bebuchbar",
                     "Abrechnungsposition CON-8 ist nicht bebuchbar"):
        assert expected in reasons
    # CON-31 hat keine Abstimmungsposition: Besprechung an CON-32 bleibt dort
    meeting = next(row for row in r.rows if row.target == "CON-32" and row.date.day == 7)
    assert meeting.raw_minutes == 150
    assert len(r.nonbillable) == 2


def test_konfigurationspruefung(mock):
    assert check_youtrack_config(mock, ["CON"], YT) == []
    assert check_youtrack_config(mock, ["XSYS"], YT) == ["Feld „Abstimmung“ fehlt in Projekt XSYS"]
    assert check_youtrack_config(mock, ["NOPE"], YT) == ["Projekt NOPE nicht gefunden oder kein Zugriff"]
    msgs = check_youtrack_config(mock, ["INT"], YT)
    assert "Wert „Abrechnungsprojekt“ fehlt im Feld „Type“ in Projekt INT" in msgs
    assert "Feld „Bebuchbar“ fehlt in Projekt INT" in msgs
    assert "Zeiterfassung ist in Projekt INT nicht aktiviert" in msgs


def test_konfigurationspruefung_attribut(mock):
    msgs = check_youtrack_config(mock, ["CON"], FieldConfig(attr_billable="Abrechenbarkeit"))
    assert msgs == ["Work-Item-Attribut „Abrechenbarkeit“ fehlt in Projekt CON"]
    msgs = check_youtrack_config(mock, ["CON"], FieldConfig(attr_billable_no="no"))
    assert msgs == ["Wert „no“ fehlt im Work-Item-Attribut „Abrechenbar“ in Projekt CON"]


def test_konfigurationspruefung_tippfehler(mock):
    yt = FieldConfig(field_bookable="Bebuchbahr", work_meeting="Besprechungen")
    msgs = check_youtrack_config(mock, ["CON"], yt)
    assert msgs == ["Feld „Bebuchbahr“ fehlt in Projekt CON",
                    "Arbeitstyp „Besprechungen“ fehlt in Projekt CON"]


# ------------------------------------------------------------ echte Implementierung, Fake-HTTP

class FakeResponse:
    def __init__(self, status, data, text=""):
        self.status_code = status
        self._data = data
        self.text = text

    def json(self):
        if self._data is None and self.text:
            raise ValueError("kein JSON")
        return self._data


class FakeSession:
    def __init__(self, handler, post_handler=None, delete_handler=None):
        self.handler = handler
        self.post_handler = post_handler
        self.delete_handler = delete_handler
        self.calls = []
        self.posts = []
        self.deletes = []
        self.headers = {}

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        return self.handler(url, params or {})

    def post(self, url, params=None, json=None, timeout=None, allow_redirects=True):
        self.posts.append({"url": url, "params": params, "json": json,
                           "allow_redirects": allow_redirects})
        return self.post_handler(url, json)

    def delete(self, url, timeout=None, allow_redirects=True):
        self.deletes.append({"url": url, "allow_redirects": allow_redirects})
        return self.delete_handler(url)


def make_real(handler, post_handler=None, delete_handler=None):
    yt = YouTrack("https://yt.example", "geheim")
    yt.session = FakeSession(handler, post_handler, delete_handler)
    return yt


def test_real_work_items_parameter_und_paging(monkeypatch):
    monkeypatch.setattr("app.backends.youtrack.PAGE", 2)
    raw = [{"id": f"1-{i}", "date": 1790812800000, "duration": {"minutes": 15},
            "issue": {"idReadable": "CON-1"}} for i in range(3)]

    def handler(url, params):
        return FakeResponse(200, raw[params["$skip"]:params["$skip"] + params["$top"]])

    yt = make_real(handler)
    items = yt.work_items(*SEP, ["CON", "XSYS"], ("max",))
    assert len(items) == 3
    url, params = yt.session.calls[0]
    assert url == "https://yt.example/api/workItems"
    assert params["startDate"] == "2026-09-01" and params["endDate"] == "2026-09-30"
    assert params["query"] == "project: {CON}, {XSYS}"
    assert params["author"] == ["max"]
    assert "attributes(name,value(name))" in params["fields"]
    assert len(yt.session.calls) == 2


def test_real_billing_query():
    yt = make_real(lambda url, params: FakeResponse(200, []))
    yt.billing_issues(["CON"], YT)
    assert yt.session.calls[0][1]["query"] == (
        "project: {CON} {Type}: {Abrechnungsprojekt}, {Abrechnungsposition}")


def test_real_fehlermeldungen():
    yt = make_real(lambda url, params: FakeResponse(401, {}))
    with pytest.raises(BackendError, match="Token prüfen"):
        yt.ping()
    yt = make_real(lambda url, params: FakeResponse(400, {"error_description": "Unbekanntes Feld"}))
    with pytest.raises(BackendError, match="Unbekanntes Feld"):
        yt.billing_issues(["CON"], YT)


def test_real_issues_fallback_bei_unbekannter_id():
    def handler(url, params):
        if url.endswith("/api/issues"):
            return FakeResponse(400, {"error_description": "Unknown issue"})
        if url.endswith("CON-404"):
            return FakeResponse(404, {})
        return FakeResponse(200, {"idReadable": "CON-1", "summary": "x", "project": {"shortName": "CON"}})

    yt = make_real(handler)
    assert [i.id for i in yt.issues(["CON-1", "CON-404"])] == ["CON-1"]


def test_load_gelöschtes_ticket_wird_nicht_zuordenbar(mock):
    mock.raw_issues = [r for r in mock.raw_issues if r["idReadable"] != "CON-30"]
    items, issues = mock.load(*SEP, ["CON"], YT)
    assert issues["CON-30"].fields == {}
    r = evaluate(items, issues, YT)
    assert any(p.work_item.issue == "CON-30" for p in r.problems)


def test_real_fehler_ohne_json_zeigt_antworttext():
    yt = make_real(lambda url, params: FakeResponse(502, None, "<html><h1>502 Bad Gateway</h1></html>"))
    with pytest.raises(BackendError, match="HTTP 502 bei /api/users/me: 502 Bad Gateway"):
        yt.ping()


def test_konfigurationspruefung_nur_besprechungstyp(mock):
    con = next(p for p in mock.raw_projects if p["shortName"] == "CON")
    con["timeTrackingSettings"]["workItemTypes"] = [{"name": "Besprechung"}, {"name": "Testing"}]
    assert check_youtrack_config(mock, ["CON"], YT) == []
    con["timeTrackingSettings"]["workItemTypes"] = [{"name": "Umsetzung"}]
    assert check_youtrack_config(mock, ["CON"], YT) == ["Arbeitstyp „Besprechung“ fehlt in Projekt CON"]


# ------------------------------------------------------------ Schreiben: Work Item ändern

RAW_WI = {"id": "9-1", "date": 1788220800000, "duration": {"minutes": 47}, "text": "Test",
          "type": {"name": "Umsetzung"}, "author": {"login": "max"},
          "issue": {"idReadable": "CON-10"}, "created": 1, "updated": 1790000000000}


def test_real_aendern_body_und_keine_umleitung():
    yt = make_real(None, lambda url, body: FakeResponse(200, RAW_WI))
    new = yt.update_work_item("CON-10", "9-1", author="max", minutes=47, text="Test")
    post = yt.session.posts[0]
    assert post["url"] == "https://yt.example/api/issues/CON-10/timeTracking/workItems/9-1"
    assert post["json"] == {"author": {"login": "max"}, "duration": {"minutes": 47}, "text": "Test"}
    # requests würde aus einem umgeleiteten POST ein GET machen
    assert post["allow_redirects"] is False
    assert "updated" in post["params"]["fields"]
    assert (new.author, new.minutes, new.text, new.updated) == ("max", 47, "Test", 1790000000000)


def test_real_aendern_nur_uebergebene_felder():
    yt = make_real(None, lambda url, body: FakeResponse(200, RAW_WI))
    yt.update_work_item("CON-10", "9-1", text="nur Text")
    assert yt.session.posts[0]["json"] == {"text": "nur Text"}


def test_real_aendern_ohne_recht_nennt_recht():
    # So antwortet YouTrack ohne Recht (api-verifikation.md): kein Hinweis auf das Recht
    yt = make_real(None, lambda url, body: FakeResponse(
        403, {"error": "Forbidden", "error_description": "HTTP 403 Forbidden"}))
    with pytest.raises(BackendError, match="Update Not Own Work Item") as e:
        yt.update_work_item("CON-10", "9-1", author="max")
    assert e.value.status == 403
    assert "Projekt CON" in str(e.value)


def test_real_aendern_umleitung_ist_fehler():
    yt = make_real(None, lambda url, body: FakeResponse(302, None, "<html>302 Found</html>"))
    with pytest.raises(BackendError, match="leitet um.*nicht geändert"):
        yt.update_work_item("CON-10", "9-1", author="max")


def test_real_aendern_unbekanntes_work_item():
    yt = make_real(None, lambda url, body: FakeResponse(404, {"error": "Not Found"}))
    with pytest.raises(BackendError, match="gibt es in YouTrack nicht"):
        yt.update_work_item("CON-10", "9-9", text="x")


def test_real_work_item_lesen():
    def handler(url, params):
        if url.endswith("/9-1"):
            return FakeResponse(200, RAW_WI)
        return FakeResponse(404, {"error": "Not Found"})

    yt = make_real(handler)
    wi = yt.work_item("CON-10", "9-1")
    assert wi.author == "max" and wi.updated == 1790000000000
    assert yt.session.calls[0][0] == "https://yt.example/api/issues/CON-10/timeTracking/workItems/9-1"
    assert yt.work_item("CON-10", "9-9") is None


def test_real_benutzer_pruefen():
    def handler(url, params):
        if url.endswith("/api/users/max"):
            return FakeResponse(200, {"id": "1-7", "login": "max"})
        return FakeResponse(404, {"error": "Not Found",
                                  "error_description": "Entity with id x not found"})

    yt = make_real(handler)
    assert yt.user("max") == {"id": "1-7", "login": "max"}
    assert yt.user("gibt-es-nicht") is None
    yt.user("a/b")
    assert yt.session.calls[-1][0].endswith("/api/users/a%2Fb")


def test_youtrack_backends_legen_nichts_an_und_loeschen_nur_work_items():
    for cls in (YouTrack, MockYouTrack):
        names = [n for n in dir(cls) if not n.startswith("__")]
        found = [n for n in names if any(w in n.lower() for w in ("delete", "remove", "create", "add"))]
        assert found == ["delete_work_item"]


def test_real_loeschen_pfad_und_keine_umleitung():
    yt = make_real(None, None, lambda url: FakeResponse(200, None, ""))
    assert yt.delete_work_item("CON-10", "9-1") is None
    d = yt.session.deletes[0]
    assert d["url"] == "https://yt.example/api/issues/CON-10/timeTracking/workItems/9-1"
    assert d["allow_redirects"] is False


def test_real_loeschen_ohne_recht_nennt_recht():
    yt = make_real(None, None, lambda url: FakeResponse(
        403, {"error": "Forbidden", "error_description": "HTTP 403 Forbidden"}))
    with pytest.raises(BackendError, match="Delete Not Own Work Item") as e:
        yt.delete_work_item("CON-10", "9-1")
    assert e.value.status == 403
    assert "Projekt CON" in str(e.value) and "unverändert" in str(e.value)


@pytest.mark.parametrize("status,body,msg", [
    (302, "<html>302 Found</html>", "leitet um.*nicht gelöscht"),
    (404, {"error": "Not Found"}, "gibt es in YouTrack nicht"),
    (500, {"error_description": "kaputt"}, "HTTP 500 beim Löschen.*kaputt"),
])
def test_real_loeschen_fehler(status, body, msg):
    yt = make_real(None, None, lambda url: FakeResponse(
        status, body if isinstance(body, dict) else None, body if isinstance(body, str) else ""))
    with pytest.raises(BackendError, match=msg):
        yt.delete_work_item("CON-10", "9-1")


def test_mock_loeschen(mock):
    mock.deny_delete.add("141-18")
    with pytest.raises(BackendError, match="Delete Not Own Work Item"):
        mock.delete_work_item("CON-11", "141-18")
    assert mock.work_item("CON-11", "141-18") is not None
    mock.delete_work_item("CON-11", "141-17")
    assert mock.work_item("CON-11", "141-17") is None
    with pytest.raises(BackendError, match="nicht"):
        mock.delete_work_item("CON-11", "141-17")


def test_mock_aendern(mock):
    mock.update_work_item("CON-11", "141-17", author="m.muster", minutes=90, text="neu")
    wi = mock.work_item("CON-11", "141-17")
    assert (wi.author, wi.minutes, wi.text) == ("m.muster", 90, "neu")
    assert wi.updated > 0
    assert mock.work_item("CON-10", "141-17") is None  # anderes Ticket
    mock.deny_update.add("141-1")
    with pytest.raises(BackendError, match="Update Not Own Work Item"):
        mock.update_work_item("CON-11", "141-1", author="x")


def test_load_laedt_ziel_user_immer_mit(mock):
    yt = FieldConfig(authors=("assistent",), approved_author="m.muster")
    items, _ = mock.load(*SEP, ["CON"], yt)
    assert {wi.author for wi in items} == {"assistent", "m.muster"}
    items, _ = mock.load(*SEP, ["CON"], FieldConfig(authors=("assistent",)))
    assert {wi.author for wi in items} == {"assistent"}


def test_konfigurationspruefung_ziel_user(mock):
    assert check_approved_author(mock, "") == []
    assert check_approved_author(mock, "m.muster") == []
    msgs = check_approved_author(mock, "gibt.es.nicht")
    assert msgs == ["ZEITBUCH_YT_APPROVED_AUTHOR: YouTrack-Benutzer „gibt.es.nicht“ gibt es nicht "
                    "– Vorschläge lassen sich nicht übernehmen"]


def test_konfigurationspruefung_ziel_user_schreibweise():
    yt = make_real(lambda url, params: FakeResponse(200, {"id": "1-7", "login": "max"}))
    assert "genau so" in check_approved_author(yt, "Max")[0]


# ------------------------------------------------------------ Ticket-Vorschau

def test_real_ticket_details():
    raw = {"idReadable": "CON-5", "summary": "Titel", "project": {"shortName": "CON"},
           "parent": {"issues": [{"idReadable": "CON-1"}]}, "customFields": [],
           "resolved": 1789862400000, "description": "Text"}

    def handler(url, params):
        if url.endswith("/api/issues/CON-5"):
            return FakeResponse(200, raw)
        return FakeResponse(404, {"error": "Not Found"})

    yt = make_real(handler)
    d = yt.issue_details("CON-5")
    assert d["resolved"] is True and d["description"] == "Text"
    assert d["issue"].parent == "CON-1"
    assert "resolved,description" in yt.session.calls[0][1]["fields"]
    assert yt.issue_details("CON-6") is None
    raw.update(resolved=None, description=None)
    d = yt.issue_details("CON-5")
    assert d["resolved"] is False and d["description"] == ""
