"""Ticket-Vorschau: Kürzung der Beschreibung und Endpunkt gegen den YouTrack-Mock."""

import pytest

from app.config import FieldConfig
from app.preview import preview_text
from app.web import create_app

from .conftest import make_config


@pytest.fixture
def pclient(tmp_path, youtrack, dolibarr):
    cfg = make_config(tmp_path, yt=FieldConfig(preview_fields=("State", "Ext-Position", "Fehlt")))
    return create_app(cfg, youtrack=youtrack, dolibarr=dolibarr).test_client()


# ------------------------------------------------------------ Kürzung

def test_kurze_beschreibung_bleibt():
    assert preview_text("Kurz und **knapp**.") == "Kurz und **knapp**."


@pytest.mark.parametrize("value", [None, "", "  \n\t "])
def test_keine_beschreibung(value):
    assert preview_text(value) is None


def test_leerraum_zusammengefasst():
    assert preview_text("## Ziel\n\n- eins\n-  zwei") == "## Ziel - eins - zwei"


def test_lange_beschreibung_an_wortgrenze():
    text = " ".join(["Wort"] * 100)  # 499 Zeichen
    short = preview_text(text)
    assert short.endswith(" …")
    assert len(short) <= 302
    assert short[:-2].endswith("Wort")  # kein halbes Wort


def test_ohne_leerzeichen_hart_gekuerzt():
    short = preview_text("x" * 400, limit=300)
    assert short == "x" * 300 + " …"


# ------------------------------------------------------------ Endpunkt

def get(client, issue):
    r = client.get(f"/api/issues/{issue}/preview")
    return r.status_code, r.get_json()


def test_vorschau(pclient):
    status, d = get(pclient, "CON-11")
    assert status == 200
    assert (d["id"], d["summary"]) == ("CON-11", "Mapping Adressfelder")
    assert d["url"].endswith("/issue/CON-11")
    assert [p["id"] for p in d["path"]] == ["CON-1", "CON-2", "CON-10"]
    assert d["path"][0]["summary"] == "Webshop-Integration"
    assert d["resolved"] is True  # State „Fixed“
    # Nur konfigurierte Felder, die das Ticket hat („Fehlt“ entfällt); leerer Wert = „–“
    assert [f["name"] for f in d["fields"]] == ["State", "Ext-Position"]
    assert d["fields"][1]["value"] == "–"
    # Beschreibung als Text, gekürzt; HTML aus YouTrack bleibt Text (escaped im Browser)
    assert d["description"].startswith("## Ziel Die **Adressfelder**")
    assert d["description"].endswith(" …") and len(d["description"]) <= 302


def test_vorschau_offen_ohne_parent_und_ohne_beschreibung(pclient):
    status, d = get(pclient, "CON-30")
    assert status == 200
    assert d["resolved"] is False and d["path"] == [] and d["description"] is None


def test_vorschau_position_mit_feld(pclient):
    _, d = get(pclient, "CON-2")
    assert {"name": "Ext-Position", "value": "S-2026-MUSTER-001 | 1"} in d["fields"]


def test_vorschau_ohne_konfigurierte_felder(client):
    assert get(client, "CON-11")[1]["fields"] == []


def test_vorschau_unbekanntes_ticket(pclient):
    status, d = get(pclient, "CON-999")
    assert status == 404 and "CON-999" in d["error"]


@pytest.mark.parametrize("issue", ["CON", "CON-1x", "-1", "CON-1%3Bx"])
def test_vorschau_ungueltige_id(pclient, issue):
    assert get(pclient, issue)[0] in (400, 404)


def test_vorschau_geloeschter_parent(pclient, youtrack):
    youtrack.raw_issues = [r for r in youtrack.raw_issues if r["idReadable"] != "CON-10"]
    _, d = get(pclient, "CON-11")
    assert d["path"] == [{"id": "CON-10", "summary": ""}]
