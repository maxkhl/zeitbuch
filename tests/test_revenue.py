"""Umsatzanzeige über die API-Routen, gegen den YouTrack-Mock (Stundensätze erfunden).

Beispieldaten September 2026, Satz CON 90,00 €/h: übernommen CON-1 10:30 h, CON-20 0:45 h,
CON-31 2:30 h; der Vorschlag von „assistent“ (14.09., 200 Minuten → 3:30 h) ist offen.
"""

import pytest

from app.config import FieldConfig
from app.web import create_app

from .conftest import MONTH, make_config


def make_client(tmp_path, youtrack, dolibarr, approved="m.muster", rate="90"):
    cfg = make_config(tmp_path, yt=FieldConfig(approved_author=approved))
    client = create_app(cfg, youtrack=youtrack, dolibarr=dolibarr).test_client()
    for short, doli in (("CON", 1), ("XSYS", None)):
        client.post("/api/settings/projects", json={"short_name": short, "dolibarr_project_id": doli})
    if rate is not None:
        r = client.post("/api/settings/rate", json={"short_name": "CON", "hourly_rate": rate})
        assert r.status_code == 200, r.get_json()
    return client


def month(client):
    r = client.get(f"/api/month?month={MONTH}")
    assert r.status_code == 200
    return r.get_json()


def project(data, billing_project):
    return next(p for p in data["overview"] if p["billing_project"] == billing_project)


@pytest.mark.parametrize("value, cents", [
    ("90", 9000), ("85,5", 8550), ("85,50", 8550), ("85.50", 8550), (" 120 ", 12000),
    ("", None), (None, None),
])
def test_stundensatz_speichern(tmp_path, youtrack, dolibarr, value, cents):
    client = make_client(tmp_path, youtrack, dolibarr, rate=value)
    rates = client.get("/api/settings").get_json()["rates"]
    assert rates == ({} if cents is None else {"CON": cents})


@pytest.mark.parametrize("value", ["-5", "85,505", "abc", "1.234,50", 90])
def test_stundensatz_ungueltig(tmp_path, youtrack, dolibarr, value):
    client = make_client(tmp_path, youtrack, dolibarr, rate=None)
    r = client.post("/api/settings/rate", json={"short_name": "CON", "hourly_rate": value})
    assert r.status_code == 400


def test_stundensatz_nur_fuer_eingerichtete_projekte(tmp_path, youtrack, dolibarr):
    client = make_client(tmp_path, youtrack, dolibarr, rate=None)
    r = client.post("/api/settings/rate", json={"short_name": "ABC", "hourly_rate": "90"})
    assert r.status_code == 404


def test_monat_betrag_je_projekt_und_summe(tmp_path, youtrack, dolibarr):
    data = month(make_client(tmp_path, youtrack, dolibarr))
    assert project(data, "CON-1")["revenue"] == {
        "cents": 94500, "text": "945,00 €", "open_cents": 31500, "open_text": "315,00 €"}
    assert project(data, "CON-20")["revenue"]["cents"] == 6750
    assert project(data, "CON-31")["revenue"]["cents"] == 22500
    # Projekt ohne Satz: kein Betrag, nicht in der Summe
    assert project(data, "XSYS-1")["revenue"] is None
    total = data["totals"]["revenue"]
    assert (total["text"], total["open_text"]) == ("1.237,50 €", "315,00 €")


def test_monat_ohne_pruefschritt_alles_zaehlt(tmp_path, youtrack, dolibarr):
    data = month(make_client(tmp_path, youtrack, dolibarr, approved=""))
    total = data["totals"]["revenue"]
    assert (total["cents"], total["open_cents"]) == (94500 + 31500 + 6750 + 22500, 0)


def test_monat_ohne_saetze_keine_betraege(tmp_path, youtrack, dolibarr):
    data = month(make_client(tmp_path, youtrack, dolibarr, rate=None))
    assert data["totals"]["revenue"] is None
    assert all(p["revenue"] is None for p in data["overview"])


def test_satz_aendern_gilt_rueckwirkend(tmp_path, youtrack, dolibarr):
    client = make_client(tmp_path, youtrack, dolibarr)
    client.post("/api/settings/rate", json={"short_name": "CON", "hourly_rate": "100"})
    assert month(client)["totals"]["revenue"]["cents"] == 137500  # 13:45 h × 100 €


def test_nicht_zuordenbare_ohne_betrag(tmp_path, youtrack, dolibarr):
    # 04.09.: nur nicht zuordenbare Work Items → kein Betrag für den Tag
    client = make_client(tmp_path, youtrack, dolibarr)
    data = client.get("/api/review?period=day&date=2026-09-04").get_json()
    assert data["days"][0]["revenue"] is None and data["totals"]["revenue"] is None


def test_pruefen_betrag_je_tag_und_zeitraum(tmp_path, youtrack, dolibarr):
    client = make_client(tmp_path, youtrack, dolibarr)
    data = client.get("/api/review?period=week&date=2026-09-14").get_json()
    days = {d["date"]: d["revenue"] for d in data["days"]}
    assert (days["2026-09-14"]["cents"], days["2026-09-14"]["open_cents"]) == (0, 31500)
    total = data["totals"]["revenue"]
    assert total["cents"] == sum(r["cents"] for r in days.values() if r)
    assert total["open_cents"] == 31500
    # Nach dem Übernehmen ist der Betrag nicht mehr offen
    item = next(i for d in data["days"] for i in d["items"] if i["proposal"])
    client.post("/api/review/save", json={"items": [
        {"id": item["id"], "issue": item["issue"], "shown": item["shown"], "approve": True}]})
    total = client.get("/api/review?period=week&date=2026-09-14").get_json()["totals"]["revenue"]
    assert (total["cents"], total["open_cents"]) == (data["totals"]["revenue"]["cents"] + 31500, 0)
