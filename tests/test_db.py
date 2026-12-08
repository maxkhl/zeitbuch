import sqlite3

from app.db import MIGRATIONS, Database


def test_schema_version(tmp_path):
    db = Database(tmp_path / "x" / "z.db")
    assert db.version == len(MIGRATIONS)
    # Zweites Öffnen migriert nicht erneut
    Database(tmp_path / "x" / "z.db").set_project("CON", 3)
    assert Database(tmp_path / "x" / "z.db").projects() == [
        {"short_name": "CON", "dolibarr_project_id": 3}]


def test_projekt_mapping_upsert(tmp_path):
    db = Database(tmp_path / "z.db")
    db.set_project("CON", None)
    db.set_project("CON", 7)
    db.set_project("ABC", None)
    assert db.projects() == [{"short_name": "ABC", "dolibarr_project_id": None},
                             {"short_name": "CON", "dolibarr_project_id": 7}]
    db.delete_project("ABC")
    assert len(db.projects()) == 1


def test_transfers_je_monat(tmp_path):
    db = Database(tmp_path / "z.db")
    db.mark_transfer("2026-09-01|CON-2", "2026-09-01", "CON-2", 30, "E|1", "Pos", "Text")
    db.mark_transfer("2026-10-01|CON-2", "2026-10-01", "CON-2", 15, "E|1", "Pos", "Text")
    assert list(db.transfers("2026-09")) == ["2026-09-01|CON-2"]
    db.unmark_transfer("2026-09-01|CON-2")
    assert db.transfers("2026-09") == {}


def test_datei_ist_sqlite(tmp_path):
    Database(tmp_path / "z.db")
    con = sqlite3.connect(tmp_path / "z.db")
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"yt_project", "transfer", "dolibarr_task", "dolibarr_time"} <= tables


def test_migration_stundensatz_behaelt_daten(tmp_path):
    # Datenbank auf Schema-Version 1, wie vor dem Stundensatz
    path = tmp_path / "alt.db"
    con = sqlite3.connect(path)
    con.executescript(MIGRATIONS[0])
    con.execute("PRAGMA user_version = 1")
    con.execute("INSERT INTO yt_project VALUES ('CON', 4)")
    con.commit()
    con.close()
    db = Database(path)
    assert db.version == len(MIGRATIONS) >= 2
    assert db.projects() == [{"short_name": "CON", "dolibarr_project_id": 4}]
    assert db.rates() == {}


def test_stundensatz(tmp_path):
    db = Database(tmp_path / "z.db")
    db.set_project("CON", 7)
    db.set_project("ABC", None)
    assert db.set_rate("CON", 9550)
    assert db.rates() == {"CON": 9550}
    db.set_project("CON", 8)  # Mapping ändern lässt den Satz stehen
    assert db.rates() == {"CON": 9550}
    assert db.set_rate("CON", None)
    assert db.rates() == {}
    assert not db.set_rate("XYZ", 100)  # nicht eingerichtet
