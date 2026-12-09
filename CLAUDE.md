# CLAUDE.md – zeitbuch

Kleine Web-App: liest Work Items aus YouTrack, ordnet sie Abrechnungsprojekten
und -positionen zu, zeigt gerundete Zeitzeilen zum Übertragen in externe
Systeme und bucht sie per API nach Dolibarr. Work Items anderer Autoren sind
Vorschläge, die in der Sicht „Prüfen“ übernommen werden. Fachliche Grundlage ist
`docs/konzept.md`; die API-Befunde stehen in `docs/api-verifikation.md`.
UI, Doku und Fehlermeldungen sind auf Deutsch.

## Entscheidungen (nicht ohne Grund ändern)

- **Stack:** Python 3.13 + Flask + waitress + requests, Vanilla-JS/CSS ohne
  Build-Schritt und ohne CDN (muss offline im LAN laufen). Kein Go, kein PHP.
  Im Container kommen die Pakete per apt aus Debian trixie, nicht per pip.
  Weitere Abhängigkeiten nur nach Rücksprache.
- **Genau ein Prozess** (waitress mit Threads). Die Übertragungssperre
  (`_apply_lock` in `app/sync.py`) liegt im Arbeitsspeicher.
- **SQLite** über `sqlite3` in `/data`, WAL-Modus. Schema-Version über
  `PRAGMA user_version`; neue Migration = neuer Eintrag am Ende von
  `MIGRATIONS` in `app/db.py`, bestehende nie ändern.
- **Keine eigene Anmeldung**; Authentik Forward Auth im NPM davor.
  Schreibende Requests verlangen `Content-Type: application/json` (sonst 415).
  CSP `default-src 'self'`: keine Inline-Skripte, keine `style=`-Attribute.
- **Konfiguration nur per Env-Variablen** mit Präfix `ZEITBUCH_`. Feldnamen,
  Werte und Arbeitstypen von YouTrack sind nie fest verdrahtet (`FieldConfig`).
  Neue Variable → `config.py`, `.env.example`, README-Tabelle.
- **Keine Features außerhalb des Konzepts.** Ideen als Vorschlag nennen.

## Aufbau

- `app/rules.py` – Zuordnung, Fehlerfälle, Aggregation, Rundung (Konzept 5).
  Ziel ist immer der nächste Abrechnungsknoten, der bebuchbar sein muss; nie
  auf höhere Knoten ausweichen. Abstimmung optional (0 = keine Umleitung).
  Nicht abrechenbar = Work-Item-Attribut (`ZEITBUCH_YT_ATTR_BILLABLE`), wird vor
  allen anderen Regeln aussortiert; es gibt keinen Arbeitstyp dafür.
  Arbeitstypen sind dynamisch: Nur `ZEITBUCH_YT_WORK_MEETING` hat eine
  Sonderregel, jeder andere nicht leere Typ wird normal gebucht, leer = nicht
  zuordenbar. Keine Liste erlaubter Typen einführen.
  Vorschlag = Work Item, dessen author nicht `ZEITBUCH_YT_APPROVED_AUTHOR` ist
  (egal welcher User); leer = Funktion aus, keine Vorschläge. Vorschläge fließen
  nicht in Zeitzeilen, übertragen-Zustand und Dolibarr (`approved_only` in
  `load_month`). Kein Login fest verdrahtet oder als Default.
  Reine Funktionen, keine I/O. Hier liegt die Fachlogik; Änderungen nur mit Test.
- `app/month.py` – Monatsauswertung für die UI, übertragen-Zustand.
- `app/review.py` – Sicht „Prüfen“ und Schreibpfad nach YouTrack (Übernehmen,
  Dauer/Text ändern, Löschen).
- `app/sync.py` – Dolibarr-Vorschau und -Übertragung (Konzept 7).
- `app/backends/` – `youtrack.py` und `dolibarr.py` mit je echter und
  Mock-Implementierung. `ZEITBUCH_BACKEND=auto` nimmt je System den Mock, wenn
  URL oder Zugang fehlen (laut geloggt, UI-Banner „MOCK-MODUS“).
- `app/checks.py` – Konfigurationsprüfung (Konzept 8.1).

## YouTrack

- **Schreiben nur in „Prüfen“:** Update bestehender Work Items mit den Feldern
  `author`, `duration` und `text`
  (`POST /api/issues/{issue}/timeTracking/workItems/{id}`) und Löschen eines
  einzelnen Work Items nach Sicherheitsabfrage
  (`DELETE /api/issues/{issue}/timeTracking/workItems/{id}`). Verboten: Work
  Items anlegen, Tickets ändern, andere Felder schreiben, mehrere Work Items auf
  einmal löschen. Die Backends haben außer `delete_work_item` keine Methode zum
  Anlegen oder Löschen (ein Test prüft das). Löschen fasst Dolibarr nicht an.
- Direkt vor jedem Update und Löschen das Work Item neu lesen und mit dem
  angezeigten Stand vergleichen (inkl. `updated`); abweichend = nichts schreiben. Jedes Work Item
  einzeln, Ergebnis je Work Item melden. Schreibende Requests folgen keiner
  Umleitung (requests macht aus einem umgeleiteten POST ein GET). Details:
  `docs/api-verifikation.md`.
- Work Items über `/api/workItems` mit `startDate`/`endDate` (inklusive) und
  `query=project: {A}, {B}`; immer mit `$top`/`$skip` paginieren (Default 42).
- `date` eines Work Items ist UTC-Mitternacht → UTC-Datum verwenden.
- `load()` holt Abrechnungstickets der Projekte und alle Tickets der
  Parent-Ketten. Nicht ladbare Tickets (gelöscht) werden zu leeren Tickets und
  landen unter „Nicht zuordenbar“.

## Dolibarr (Details: docs/api-verifikation.md)

- **Nie löschen, nie verschieben.** Die Backends haben absichtlich keine
  Löschmethode (ein Test prüft das). `delete_by_hand` im Mock simuliert nur
  Handarbeit in Dolibarr für Tests.
- Nur Aufgaben/Buchungen mit gespeicherter ID anfassen (`dolibarr_task`,
  `dolibarr_time`); nie über Namen suchen.
- `addtimespent` liefert keine ID → Vorher/Nachher-Vergleich unter Sperre;
  nicht eindeutig = Abbruch mit Meldung, nie raten.
- Fakturiert = `invoice_id`, nur per `getTimeSpent` lesbar. `PUT timespent`
  setzt `invoice_id` zurück → direkt vor jedem PUT erneut lesen und bei
  fakturiert überspringen.
- Abrechenbar ist `billable` der Aufgabe; zeitbuch legt Aufgaben mit 1 an.
- Datum wird als `JJJJ-MM-TT 12:00:00` (GMT) gesendet.
- Gebucht wird auf `ZEITBUCH_DOLIBARR_USER_ID` (0 = API-Benutzer). Dolibarr prüft
  die ID nicht → zeitbuch prüft per `GET /users/{id}`; unbekannt = Übertragen
  gesperrt, 403 (Recht fehlt) = neutraler Hinweis.
- Konfigurationsprüfung: `config` = Fehler (sperren oder machen unzuordenbar;
  Banner, Ampel rot), `hints` = neutrale Hinweise (nur Verbindungstest und
  Dolibarr-Ansicht).
- Produkt `ZEITBUCH_DOLIBARR_PRODUCT_ID` bei **jedem** addtimespent und PUT
  mitgeben: PUT ohne `product_id` leert `fk_product`. Prüfung wie beim Benutzer
  (`GET /products/{id}`, Recht „Produkte lesen“ auch für Leistungen).
  In der UI heißt es „Produkt/Leistung“; der Variablenname bleibt.
  Abweichendes Produkt an eigener, nicht fakturierter Buchung = „update“.
- Übertragen berechnet die Vorschau neu und vergleicht den Fingerprint; bei
  Abweichung 409 statt etwas anderes auszuführen als angezeigt.

## Arbeiten am Code

- Tests: `.venv/bin/python -m pytest -q` (venv aus `requirements-dev.txt`).
- Lokal: `ZEITBUCH_BACKEND=mock ZEITBUCH_DB=./data/zeitbuch.db .venv/bin/python -m app`.
- Der YouTrack-Mock verschiebt die Beispieldaten (September 2026) in den
  angefragten Monat; Tests nutzen `MockYouTrack(shift_month=False)` und `2026-09`.
  Änderungen an Work Items hält der Mock nur im Arbeitsspeicher; `deny_update`
  und `deny_delete` simulieren ein fehlendes Recht (403).
- Ein neuer Backend-Aufruf gehört in beide Implementierungen und in einen Test
  (echte Implementierung gegen Fake-HTTP, siehe `tests/test_dolibarr.py`).

## Öffentliches Repo

Keine echten Kunden-, Projekt- oder Personendaten in Code, Doku, Commits oder
`testdata/`. Beispiele sind fiktiv (`CON`, `XSYS`, `S-2026-MUSTER-001`).
`testdata/youtrack/*.json` folgt dem Format echter API-Antworten; neue
Mitschnitte vor dem Commit anonymisieren.
