"""Prüfen: Vorschläge über die API-Routen, gegen den YouTrack-Mock.

Beispieldaten (September 2026): Alle Work Items sind von „m.muster“, nur 141-17
(14.09., CON-11, 200 Minuten) ist von „assistent“.
"""

from datetime import date

import pytest

from app.config import FieldConfig
from app.review import ReviewError, period_range
from app.web import create_app

from .conftest import MONTH, make_config


def make_client(tmp_path, youtrack, dolibarr, approved="m.muster", projects=("CON",)):
    cfg = make_config(tmp_path, yt=FieldConfig(approved_author=approved))
    app = create_app(cfg, youtrack=youtrack, dolibarr=dolibarr)
    db = app.extensions["zeitbuch"]["db"]
    for p in projects:
        db.set_project(p, 1 if p == "CON" else None)
    return app.test_client()


@pytest.fixture
def rclient(tmp_path, youtrack, dolibarr):
    return make_client(tmp_path, youtrack, dolibarr)


def view(client, period="week", day="2026-09-14"):
    r = client.get(f"/api/review?period={period}&date={day}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def item(data, wi_id):
    return next(i for d in data["days"] for i in d["items"] if i["id"] == wi_id)


def save(client, *entries):
    r = client.post("/api/review/save", json={"items": list(entries)})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def entry(it, approve=True, **changes):
    return {"id": it["id"], "issue": it["issue"], "shown": it["shown"], "approve": approve, **changes}


def month(client):
    r = client.get(f"/api/month?month={MONTH}")
    assert r.status_code == 200
    return r.get_json()


def raw(youtrack, wi_id):
    return next(r for r in youtrack.raw_work_items if r["id"] == wi_id)


# ------------------------------------------------------------ Zeitraum

def test_zeitraum():
    assert period_range("day", "2026-09-14") == (date(2026, 9, 14), date(2026, 9, 14))
    # Woche Montag bis Sonntag, auch über den Monatswechsel
    assert period_range("week", "2026-10-01") == (date(2026, 9, 28), date(2026, 10, 4))
    assert period_range("month", "2026-02-10") == (date(2026, 2, 1), date(2026, 2, 28))
    for args in (("year", "2026-09-14"), ("day", "14.09.2026"), ("day", None)):
        with pytest.raises(ReviewError):
            period_range(*args)


def test_ungueltiger_zeitraum_400(rclient):
    assert rclient.get("/api/review?period=jahr&date=2026-09-14").status_code == 400


# ------------------------------------------------------------ Funktion aus

def test_aus_ohne_ziel_user(client, mapped, youtrack):
    assert client.get("/api/info").get_json()["review"] is False
    assert client.get("/api/review?period=day&date=2026-09-14").status_code == 404
    r = client.post("/api/review/save", json={"items": []})
    assert r.status_code == 404
    # Verhalten wie bisher: auch Work Items von „assistent“ zählen
    data = month(client)
    assert any(r["key"] == "2026-09-14|CON-2" for r in data["rows"])
    assert data["totals"]["proposals"] == 0


def test_schreiben_verlangt_json(rclient):
    r = rclient.post("/api/review/save", data="items=1",
                     content_type="application/x-www-form-urlencoded")
    assert r.status_code == 415


# ------------------------------------------------------------ Vorschläge zählen nicht

def test_monat_ohne_vorschlaege(rclient):
    data = month(rclient)
    assert rclient.get("/api/info").get_json()["review"] is True
    assert not any(r["key"] == "2026-09-14|CON-2" for r in data["rows"])
    assert data["totals"]["proposals"] == 1
    assert data["totals"]["proposals_duration"]["minutes"] == 200


def test_dolibarr_vorschau_ohne_vorschlaege(rclient):
    plan = rclient.get(f"/api/dolibarr/preview?month={MONTH}").get_json()
    keys = {t["key"] for t in plan["times"]}
    assert "2026-09-14|CON-2" not in keys
    assert "2026-09-15|CON-2" in keys


def test_einschalten_markiert_uebertragene_vorschlagszeile_als_entfallen(tmp_path, youtrack,
                                                                         dolibarr):
    # Inbetriebnahme: übertragen, als noch alles zählte – danach Ziel-User gesetzt
    off = make_client(tmp_path, youtrack, dolibarr, approved="")
    row = next(r for r in month(off)["rows"] if r["key"] == "2026-09-01|CON-2")
    assert off.post("/api/transfer", json={"row": row, "done": True}).status_code == 200
    on = make_client(tmp_path, youtrack, dolibarr, approved="assistent")
    assert [r["key"] for r in month(on)["removed_transfers"]] == ["2026-09-01|CON-2"]


# ------------------------------------------------------------ Sicht

def test_sicht_woche(rclient):
    data = view(rclient)
    assert (data["start"], data["end"]) == ("2026-09-14", "2026-09-20")
    assert data["approved_author"] == "m.muster"
    day = next(d for d in data["days"] if d["date"] == "2026-09-14")
    assert day["proposals"] == data["totals"]["proposals"] == 1
    p = item(data, "141-17")
    assert p["proposal"] and p["author"] == "assistent"
    assert p["target"]["id"] == "CON-2" and p["url"].endswith("/issue/CON-11")
    assert p["shown"] == {"issue": "CON-11", "type": "Umsetzung", "minutes": 200,
                          "text": "Tests, Transport", "author": "assistent", "updated": 0}
    m = item(data, "141-18")
    assert not m["proposal"]
    assert m["status"] == "nonbillable" and m["target"]["id"] == "CON-1"
    # Zeitzeilen nach Übernahme aller Vorschläge des Tages: 200 Minuten → 3:30
    assert [(r["target"], r["raw_minutes"], r["hm"]) for r in day["rows"]] == [("CON-2", 200, "3:30")]
    # Besprechung mit Umleitung auf die Abstimmungsposition
    j = item(data, "141-20")
    assert j["target"]["id"] == "CON-4" and j["target"]["redirected"]


def test_sicht_zeigt_nicht_zuordenbare(rclient):
    data = view(rclient, "day", "2026-09-04")
    it = item(data, "141-10")
    assert it["status"] == "unassignable" and it["reason"] == "Arbeitstyp fehlt"
    assert item(data, "141-9")["reason"] == "Kein Abrechnungsprojekt in der Parent-Kette"
    assert data["totals"]["unassignable"] == 2


# ------------------------------------------------------------ Schreiben

def test_uebernehmen(rclient, youtrack):
    p = item(view(rclient), "141-17")
    r = save(rclient, entry(p))
    assert r["counts"] == {"approved": 1, "saved": 0, "skipped": 0, "error": 0}
    assert raw(youtrack, "141-17")["author"]["login"] == "m.muster"
    data = month(rclient)
    assert data["totals"]["proposals"] == 0
    assert next(r for r in data["rows"] if r["key"] == "2026-09-14|CON-2")["minutes"] == 210


def test_uebernehmen_mit_aenderung(rclient, youtrack):
    p = item(view(rclient), "141-17")
    r = save(rclient, entry(p, minutes=90, text="  Tests  "))
    assert r["results"][0]["status"] == "approved"
    wi = youtrack.work_item("CON-11", "141-17")
    assert (wi.author, wi.minutes, wi.text) == ("m.muster", 90, "Tests")


def test_speichern_ohne_uebernehmen(rclient, youtrack):
    p = item(view(rclient), "141-17")
    r = save(rclient, entry(p, approve=False, text="Nur Text"))
    assert r["results"][0]["status"] == "saved"
    wi = youtrack.work_item("CON-11", "141-17")
    assert (wi.author, wi.text) == ("assistent", "Nur Text")


def test_uebernommenen_satz_bearbeiten(rclient, youtrack):
    m = item(view(rclient), "141-18")
    r = save(rclient, entry(m, approve=False, minutes=25))
    assert r["results"][0]["status"] == "saved"
    assert youtrack.work_item("CON-11", "141-18").minutes == 25


def test_ohne_aenderung_und_bereits_uebernommen(rclient):
    data = view(rclient)
    r = save(rclient, entry(item(data, "141-18")), entry(item(data, "141-17"), approve=False))
    assert [x["message"] for x in r["results"]] == ["bereits übernommen", "keine Änderung"]
    assert r["counts"]["skipped"] == 2


def test_veralteter_stand_schreibt_nichts(rclient, youtrack):
    p = item(view(rclient), "141-17")
    youtrack.update_work_item("CON-11", "141-17", text="inzwischen in YouTrack geändert")
    r = save(rclient, entry(p, minutes=60))
    res = r["results"][0]
    assert res["status"] == "skipped"
    assert "inzwischen in YouTrack geändert (Text, Änderungszeitpunkt)" in res["message"]
    wi = youtrack.work_item("CON-11", "141-17")
    assert (wi.author, wi.minutes) == ("assistent", 200)


def test_geloescht_wird_uebersprungen(rclient, youtrack):
    p = item(view(rclient), "141-17")
    youtrack.raw_work_items.remove(raw(youtrack, "141-17"))
    assert "nicht mehr" in save(rclient, entry(p))["results"][0]["message"]


def test_fehlendes_recht(rclient, youtrack):
    p = item(view(rclient), "141-17")
    youtrack.deny_update.add("141-17")
    res = save(rclient, entry(p))["results"][0]
    assert res["status"] == "error"
    assert "HTTP 403" in res["message"] and "Update Not Own Work Item" in res["message"]
    assert raw(youtrack, "141-17")["author"]["login"] == "assistent"


def test_zeitraum_mit_teilweisem_erfolg(tmp_path, youtrack, dolibarr):
    # Ziel-User „assistent“: alle Work Items von m.muster sind Vorschläge
    client = make_client(tmp_path, youtrack, dolibarr, approved="assistent",
                         projects=("CON", "XSYS"))
    data = view(client, "week", "2026-09-07")
    proposals = [i for d in data["days"] for i in d["items"] if i["proposal"]]
    assert [i["id"] for i in proposals] == ["141-11", "141-12", "141-13", "141-14", "141-15",
                                            "141-16"]
    youtrack.deny_update.add("141-12")
    youtrack.update_work_item("XSYS-2", "141-15", minutes=80)  # veraltet
    r = save(client, *[entry(i) for i in proposals])
    assert r["counts"] == {"approved": 4, "saved": 0, "skipped": 1, "error": 1}
    status = {x["id"]: x["status"] for x in r["results"]}
    assert status["141-12"] == "error" and status["141-15"] == "skipped"
    # Nicht zuordenbare Vorschläge (141-11, 141-14) lassen sich trotzdem übernehmen
    assert status["141-11"] == status["141-14"] == "approved"
    authors = {i: raw(youtrack, i)["author"]["login"] for i in status}
    assert authors == {"141-11": "assistent", "141-12": "m.muster", "141-13": "assistent",
                       "141-14": "assistent", "141-15": "m.muster", "141-16": "assistent"}
    assert view(client, "week", "2026-09-07")["totals"]["proposals"] == 2


@pytest.mark.parametrize("change, msg", [
    ({"minutes": 0}, "Dauer"),
    ({"minutes": "1:30"}, "ganze Zahl"),
    ({"minutes": 24 * 60 + 1}, "Dauer"),
    ({"text": 5}, "Text"),
    ({"shown": None}, "angezeigter Stand"),
])
def test_ungueltige_eingaben_schreiben_nichts(rclient, youtrack, change, msg):
    data = view(rclient)
    ok = entry(item(data, "141-17"))
    bad = {**entry(item(data, "141-18"), approve=False), **change}
    r = rclient.post("/api/review/save", json={"items": [ok, bad]})
    assert r.status_code == 400 and msg in r.get_json()["error"]
    assert raw(youtrack, "141-17")["author"]["login"] == "assistent"


def test_leere_liste_400(rclient):
    assert rclient.post("/api/review/save", json={"items": []}).status_code == 400


def test_verbindungstest_prueft_ziel_user(tmp_path, youtrack, dolibarr):
    client = make_client(tmp_path, youtrack, dolibarr, approved="gibt.es.nicht")
    config = client.post("/api/check", json={}).get_json()["config"]
    assert any("ZEITBUCH_YT_APPROVED_AUTHOR" in m for m in config)
    client = make_client(tmp_path, youtrack, dolibarr)
    assert client.post("/api/check", json={}).get_json()["config"] == []


# ------------------------------------------------------------ Löschen

def delete(client, it):
    r = client.post("/api/review/delete", json={"item": {"id": it["id"], "issue": it["issue"],
                                                         "shown": it["shown"]}})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def with_rate(client):
    r = client.post("/api/settings/rate", json={"short_name": "CON", "hourly_rate": "90"})
    assert r.status_code == 200
    return client


def test_loeschen_vorschlag_und_uebernommenen(rclient, youtrack):
    data = view(rclient)
    for wi_id in ("141-17", "141-18"):  # Vorschlag und übernommener Satz
        res = delete(rclient, item(data, wi_id))
        assert (res["id"], res["status"]) == (wi_id, "deleted")
        assert youtrack.work_item("CON-11", wi_id) is None
    ids = {i["id"] for d in view(rclient)["days"] for i in d["items"]}
    assert not ids & {"141-17", "141-18"}


def test_nach_loeschen_stimmen_summen_rundung_und_umsatz(tmp_path, dolibarr):
    """Nach dem Löschen sieht alles so aus, als hätte es das Work Item nie gegeben."""
    from app.backends.youtrack import MockYouTrack

    yt_a, yt_b = MockYouTrack(shift_month=False), MockYouTrack(shift_month=False)
    a = with_rate(make_client(tmp_path / "a", yt_a, dolibarr))
    b = with_rate(make_client(tmp_path / "b", yt_b, dolibarr))
    # ein übernommener, abrechenbarer Satz in der Woche
    victim = next(i for d in view(a)["days"] for i in d["items"]
                  if not i["proposal"] and i["status"] == "assigned")
    before = month(a)["totals"]["revenue"]["cents"]
    assert delete(a, victim)["status"] == "deleted"
    yt_b.raw_work_items.remove(raw(yt_b, victim["id"]))
    assert view(a) == view(b)
    assert month(a) == month(b)
    assert month(a)["totals"]["revenue"]["cents"] < before


def test_loeschen_veralteter_stand_loescht_nichts(rclient, youtrack):
    p = item(view(rclient), "141-17")
    youtrack.update_work_item("CON-11", "141-17", minutes=60)
    res = delete(rclient, p)
    assert res["status"] == "skipped"
    assert "inzwischen in YouTrack geändert (Dauer, Änderungszeitpunkt) – nichts gelöscht" in res["message"]
    assert youtrack.work_item("CON-11", "141-17") is not None


def test_loeschen_schon_weg(rclient, youtrack):
    p = item(view(rclient), "141-17")
    youtrack.raw_work_items.remove(raw(youtrack, "141-17"))
    res = delete(rclient, p)
    assert res["status"] == "skipped" and "nicht mehr" in res["message"]


def test_loeschen_ohne_recht_bleibt_stehen(rclient, youtrack):
    data = view(rclient)
    youtrack.deny_delete.add("141-17")
    res = delete(rclient, item(data, "141-17"))
    assert res["status"] == "error"
    assert "HTTP 403" in res["message"] and "Delete Not Own Work Item" in res["message"]
    assert youtrack.work_item("CON-11", "141-17") is not None
    assert view(rclient) == data


def test_loeschen_ungueltig_und_aus(rclient, tmp_path, youtrack, dolibarr):
    assert rclient.post("/api/review/delete", json={"item": "x"}).status_code == 400
    assert rclient.post("/api/review/delete", json={"item": {"id": "141-17", "issue": "CON-11"}}).status_code == 400
    assert rclient.post("/api/review/delete", data="x").status_code == 415
    off = make_client(tmp_path / "aus", youtrack, dolibarr, approved="")
    p = {"id": "141-17", "issue": "CON-11", "shown": {}}
    assert off.post("/api/review/delete", json={"item": p}).status_code in (400, 404)
    assert youtrack.work_item("CON-11", "141-17") is not None
