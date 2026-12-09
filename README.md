# zeitbuch

Zeit wird genau einmal erfasst – als Work Item an YouTrack-Tickets. zeitbuch
leitet daraus ab:

1. **Zeitzeilen für externe Systeme** – eine neutrale Liste (Datum, Dauer,
   externe Kennung, Bezeichnung, Beschreibung) zum Übertragen von Hand in die
   Zeiterfassung eines Auftraggebers, mit Copy-Buttons und Häkchen „übertragen“.
2. **Dolibarr-Zeitbuchungen** per API als Grundlage der Monatsrechnung. Die
   Aufgabenstruktur legt zeitbuch selbst an; fakturiert wird weiter in Dolibarr.

Zuordnung zu Abrechnungsprojekten und -positionen inklusive Besprechungsregel
und Rundung (immer aufwärts auf 15 Minuten je Tag und Ziel) passieren
automatisch. Fachliche Grundlage: [docs/konzept.md](docs/konzept.md).

Optional gelten Work Items anderer Autoren (z. B. von einem Assistenten
angelegt) als **Vorschläge**: Sie zählen erst, wenn sie in der Sicht **Prüfen**
übernommen sind.

zeitbuch schreibt nach YouTrack **nur** beim Prüfen – Autor, Dauer und Text
bestehender Work Items. Es legt dort nichts an, löscht nichts und ändert keine
Tickets. In Dolibarr **löscht oder verschiebt zeitbuch nie etwas**.

## Inhalt

1. [Setup mit Docker Compose / Dockge](#setup-mit-docker-compose--dockge)
2. [Konfiguration](#konfiguration)
3. [Hinter Nginx Proxy Manager mit Authentik](#hinter-nginx-proxy-manager-mit-authentik)
4. [Einrichtung in YouTrack](#einrichtung-in-youtrack)
5. [Einrichtung in Dolibarr](#einrichtung-in-dolibarr)
6. [Bedienung](#bedienung)
7. [Vorschläge übernehmen](#vorschläge-übernehmen)
8. [Regeln in Kürze](#regeln-in-kürze)
9. [Datensicherung](#datensicherung)
10. [Entwicklung](#entwicklung)
11. [API](#api)

## Setup mit Docker Compose / Dockge

```bash
# [Host]
git clone https://github.com/maxkhl/zeitbuch.git
cd zeitbuch
cp .env.example .env
# .env ausfüllen: URLs, Token/Key, ggf. Feldkonfiguration
docker compose up -d --build
```

In Dockge: neuen Stack anlegen, Inhalt von `docker-compose.yml` einfügen und die
Variablen aus `.env.example` im Env-Bereich des Stacks setzen. Secrets gehören
nur dorthin – nie ins Image, nie ins Repo.

Danach unter **Einstellungen** die YouTrack-Projekte hinzufügen, je Projekt das
Dolibarr-Projekt wählen, optional den Stundensatz für die
[Umsatzanzeige](#umsatzanzeige) eintragen und den **Verbindungstest** ausführen.

### Fertiges Image aus GHCR

Jeder Push auf `main` baut nach erfolgreichen Tests ein Image für `linux/amd64`:

- `ghcr.io/maxkhl/zeitbuch:latest`
- `ghcr.io/maxkhl/zeitbuch:<short-sha>` (für feste Versionen)

In `docker-compose.yml` die Zeile `build: .` auskommentieren und
`image: ghcr.io/maxkhl/zeitbuch:latest` aktivieren. Die Version (Short-SHA)
steht unten in der Oberfläche.

> Neue GHCR-Pakete sind zunächst **privat**. Einmalig auf GitHub unter
> *Packages → zeitbuch → Package settings → Change visibility* auf **Public**
> stellen, sonst braucht `docker pull` eine Anmeldung.

### Daten und Rechte

Die SQLite-Datenbank liegt im benannten Volume `zeitbuch-data` unter
`/data/zeitbuch.db`. Der Container läuft als unprivilegierter Benutzer
`zeitbuch` (UID/GID 10001); ein benanntes Volume übernimmt beim ersten Start die
Rechte aus dem Image. Bei einem Bind-Mount muss das Verzeichnis UID 10001 gehören:

```bash
# [Host]
mkdir -p ./data && sudo chown 10001:10001 ./data
```

## Konfiguration

Alle Einstellungen kommen aus Env-Variablen (siehe `.env.example`). Das
Mapping YouTrack-Projekt → Dolibarr-Projekt wird in der Oberfläche gepflegt und
in der Datenbank gespeichert.

### Betrieb und Zugänge

| Variable | Default | Bedeutung |
|---|---|---|
| `ZEITBUCH_PUBLISH` | `127.0.0.1:8000` | Nur Compose: Adresse:Port auf dem Host |
| `ZEITBUCH_PORT` | `8000` | Port im Container |
| `ZEITBUCH_BIND` | `0.0.0.0` | Bind-Adresse von waitress im Container |
| `ZEITBUCH_DB` | `/data/zeitbuch.db` | SQLite-Datei, muss im Volume liegen |
| `ZEITBUCH_BACKEND` | `auto` | `auto`: je System echt, wenn URL und Zugang gesetzt sind, sonst Mock. `real`: beide echt, fehlende Angaben sind ein Startfehler. `mock`: beide simuliert. Im Betrieb `real`. |
| `ZEITBUCH_HTTP_TIMEOUT` | `20` | Zeitlimit für API-Aufrufe in Sekunden |
| `ZEITBUCH_LOG_LEVEL` | `INFO` | Log-Level |
| `ZEITBUCH_YOUTRACK_URL` | – | Basis-URL von YouTrack ohne `/api` |
| `ZEITBUCH_YOUTRACK_LINK_URL` | leer | Basisadresse für alle Ticket-Links in der Oberfläche, z. B. die von außen erreichbare Adresse, wenn `ZEITBUCH_YOUTRACK_URL` intern ist. Leer = `ZEITBUCH_YOUTRACK_URL`. Lesen und Schreiben laufen immer über `ZEITBUCH_YOUTRACK_URL`. |
| `ZEITBUCH_YOUTRACK_TOKEN` | – | Permanent Token eines eigenen Benutzers: Leserechte, für **Prüfen** zusätzlich Work Items ändern ([Rechte](#einrichtung-in-youtrack)) |
| `ZEITBUCH_DOLIBARR_URL` | – | Basis-URL von Dolibarr ohne `/api` |
| `ZEITBUCH_DOLIBARR_KEY` | – | API-Key eines eigenen Benutzers (Rechte siehe unten) |
| `ZEITBUCH_DOLIBARR_USER_ID` | leer | ID des Dolibarr-Benutzers, auf den die Zeiten gebucht werden (sein Stundensatz gilt). Leer = API-Benutzer. |
| `ZEITBUCH_DOLIBARR_PRODUCT_ID` | leer | ID des Produkts/der Leistung, das bzw. die jede Zeitbuchung trägt. Leer = kein Produkt/keine Leistung. |

Im Mock-Modus zeigt die Oberfläche ein rotes Banner „MOCK-MODUS“. Der Mock
liest fiktive Beispieldaten aus `testdata/youtrack/` und hält Dolibarr nur im
Arbeitsspeicher.

### YouTrack-Feldkonfiguration

Feldnamen, Werte und Arbeitstypen sind nicht fest verdrahtet. Die Konfiguration
gilt für alle eingerichteten YouTrack-Projekte.

| Variable | Default | Bedeutung |
|---|---|---|
| `ZEITBUCH_YT_FIELD_TYPE` | `Type` | Feld, das Abrechnungsprojekt/-position kennzeichnet |
| `ZEITBUCH_YT_TYPE_PROJECT` | `Abrechnungsprojekt` | Wert für Abrechnungsprojekt |
| `ZEITBUCH_YT_TYPE_POSITION` | `Abrechnungsposition` | Wert für Abrechnungsposition |
| `ZEITBUCH_YT_FIELD_EXT_PROJECT` | `Ext-Projekt` | Feld externe Projektkennung |
| `ZEITBUCH_YT_FIELD_EXT_POSITION` | `Ext-Position` | Feld externe Positionskennung |
| `ZEITBUCH_YT_FIELD_BOOKABLE` | `Bebuchbar` | Feld Bebuchbar |
| `ZEITBUCH_YT_FIELD_COORDINATION` | `Abstimmung` | Feld Abstimmungsposition |
| `ZEITBUCH_YT_VALUE_YES` | `ja` | Enum-Wert für „ja“ in Bebuchbar/Abstimmung |
| `ZEITBUCH_YT_WORK_MEETING` | `Besprechung` | Arbeitstyp Besprechung – einziger Typ mit Sonderregel (Umleitung auf die Abstimmungsposition). Alle anderen Arbeitstypen werden normal gebucht. |
| `ZEITBUCH_YT_ATTR_BILLABLE` | `Abrechenbar` | Work-Item-Attribut für die Abrechenbarkeit |
| `ZEITBUCH_YT_ATTR_BILLABLE_NO` | `nein` | Attributwert für „nicht abrechenbar“; leer oder anderer Wert = abrechenbar |
| `ZEITBUCH_YT_AUTHORS` | leer | Kommagetrennte Logins, deren Work Items geladen werden; leer = alle. Mit `ZEITBUCH_YT_APPROVED_AUTHOR` schränkt es nur ein, wessen Vorschläge geladen werden – der Ziel-User wird immer mitgeladen. |
| `ZEITBUCH_YT_PREVIEW_FIELDS` | leer | Kommagetrennte Feldnamen, deren Werte die [Ticket-Vorschau](#bedienung) zeigt (z. B. `State,Assignee`); leer = keine Felder. Felder, die ein Ticket nicht hat, entfallen. |
| `ZEITBUCH_YT_APPROVED_AUTHOR` | leer | Login des Ziel-Users für [Vorschläge übernehmen](#vorschläge-übernehmen), genau wie in YouTrack geschrieben. Work Items aller anderen Autoren sind Vorschläge. Leer = Funktion aus, alle Work Items zählen wie bisher. |

**Konfigurationsprüfung:** Beim Start und im Verbindungstest prüft zeitbuch je
YouTrack-Projekt, ob alle Felder und Werte, der Arbeitstyp Besprechung und das
Work-Item-Attribut samt Wert existieren, und meldet
Lücken konkret (z. B. „Feld ‚Bebuchbar‘ fehlt in Projekt XSYS“). Ist
`ZEITBUCH_YT_APPROVED_AUTHOR` gesetzt, prüft es außerdem, ob es den Login in
YouTrack gibt (unbekannt oder anders geschrieben = Fehler). Die App startet
trotzdem und zeigt die Meldungen als Banner oben an.

## Hinter Nginx Proxy Manager mit Authentik

zeitbuch hat **keine eigene Anmeldung**. Es darf nur über den NPM mit Authentik
Forward Auth erreichbar sein.

1. In Authentik einen Proxy-Provider (*Forward auth, single application*) und
   eine Anwendung für `zeitbuch.example.org` anlegen und dem Outpost zuweisen.
2. Im NPM einen Proxy Host `zeitbuch.example.org` → `http://<host>:8000`
   anlegen, SSL aktivieren und unter *Advanced* die Forward-Auth-Konfiguration
   von Authentik eintragen (Vorlage in der Authentik-Doku: „Nginx Proxy Manager“).
3. Den Port per `ZEITBUCH_PUBLISH` nur lokal bzw. per Firewall nur für den NPM
   freigeben.

Schreibende Requests verlangen `Content-Type: application/json` (sonst 415);
damit können fremde Seiten keine Formulare an zeitbuch schicken.

## Einrichtung in YouTrack

Einmalig, von Hand (Konzept Abschnitt 10):

1. Zeiterfassung im Auftraggeber-Projekt aktivieren. Arbeitstyp `Besprechung`
   muss existieren; alle weiteren Typen (Umsetzung, Testing, Dokumentation …)
   sind frei wählbar und werden normal gebucht. Work-Item-Attribut
   `Abrechenbar` mit den Werten `ja` und `nein` anlegen und dem Projekt zuweisen.
2. Im Feld **Type** die Werte `Abrechnungsprojekt` und `Abrechnungsposition`
   anlegen. Nutzt das Feld ein projektübergreifendes Bundle, erscheinen sie auch
   in anderen Projekten.
3. Felder `Ext-Projekt` (string), `Bebuchbar` (enum ja/nein), `Ext-Position`
   (string) und `Abstimmung` (enum ja/nein) anlegen, bedingt sichtbar je Type;
   `Bebuchbar` bei Abrechnungsprojekt **und** Abrechnungsposition.
4. Je Kundenprojekt ein Abrechnungsprojekt mit seinen Positionen als Subtasks;
   Positionen dürfen verschachtelt sein, jede mit eigener `Ext-Position`.
   `Bebuchbar = ja` an jedem Knoten setzen, auf den gebucht wird – **leer gilt
   als nein**. Optional genau eine Position mit `Abstimmung = ja`.
5. Bestehende Arbeitstickets unter die passenden Positionen hängen.
6. Legt ein Assistenz-Benutzer Work Items an, ihm das Recht dazu geben. Mit
   `ZEITBUCH_YT_APPROVED_AUTHOR` sind seine Work Items Vorschläge; ohne zählen
   sie direkt (dann ggf. in `ZEITBUCH_YT_AUTHORS` aufnehmen).

Der Token-Benutzer braucht Leserechte: Tickets, Work Items, Benutzer und die
Projekteinstellungen (Felder, Arbeitstypen) der eingerichteten Projekte.

Für **Prüfen** (`ZEITBUCH_YT_APPROVED_AUTHOR` gesetzt) braucht er in jedem
eingerichteten Projekt zusätzlich **„Update Work Item“** und **„Update Not Own
Work Item“**, für den Knopf **Löschen** außerdem **„Delete Work Item“** und
**„Delete Not Own Work Item“**. Der Token gehört einem eigenen Benutzer; für ihn
ist jedes Work Item fremd. Fehlt ein Recht, antwortet YouTrack nur mit
`HTTP 403 Forbidden`; zeitbuch meldet dann je Work Item, welche Rechte nötig
sind. Rechte zum Anlegen von Work Items oder zum Ändern von Tickets braucht
zeitbuch nicht – nicht vergeben.

`ZEITBUCH_YOUTRACK_URL` muss direkt auf YouTrack zeigen, ohne Umleitung (z. B.
`http` → `https` oder eine Forward-Auth-Anmeldung im Proxy). Schreibende
Anfragen folgen keiner Umleitung und brechen mit einer Meldung ab.

## Einrichtung in Dolibarr

- Version **23.0.4 oder neuer**, Module **Projekte** mit Aufgaben und **API**
  aktiv. In 23.0.2 und 23.0.3 bricht `POST /tasks/{id}/addtimespent` mit HTTP
  500 ab (PHP Fatal „Illegal offset type in isset or empty“ in Restler); ohne
  Update muss der Docblock gepatcht werden, siehe
  [docs/api-verifikation.md](docs/api-verifikation.md#dolibarr-2302-und-2303-addtimespent-endet-mit-http-500).
- In jedem Dolibarr-Projekt eines Auftraggebers **„Zeit abrechnen“ aktivieren**
  (Projektkarte → Ändern). zeitbuch stellt das nicht selbst ein.
- Eigener technischer Benutzer für zeitbuch mit API-Key. Rechte:
  - Projekte: lesen und anlegen/ändern (**kein** Löschen nötig), Zugriff auf die
    betroffenen Projekte (Recht „alle Projekte“ oder als Kontakt eingetragen),
  - Geschäftspartner: **„Zugriff auf alle Geschäftspartner erweitern“**
    (`societe->client->voir`). Ohne dieses Recht liefert die Projektliste nur
    Projekte von Geschäftspartnern, bei denen der API-Benutzer
    Vertriebsmitarbeiter ist – Projektrechte allein reichen nicht, die Auswahl
    in den Einstellungen bleibt sonst leer. Alternative ohne das Recht: den
    API-Benutzer beim jeweiligen Geschäftspartner als Vertriebsmitarbeiter
    eintragen,
  - Benutzer: lesen – nur damit die Konfigurationsprüfung
    `ZEITBUCH_DOLIBARR_USER_ID` prüfen kann,
  - „Produkte lesen“ – nur damit die Konfigurationsprüfung
    `ZEITBUCH_DOLIBARR_PRODUCT_ID` prüfen kann. Dolibarr verlangt genau dieses
    Recht auch für Leistungen; „Leistungen einsehen“ allein reicht nicht. Ohne
    das Recht (oder ohne aktives Modul Produkte) meldet zeitbuch dauerhaft den
    neutralen Hinweis „nicht prüfbar“ und bucht trotzdem.
- `ZEITBUCH_DOLIBARR_USER_ID` auf den Benutzer setzen, auf den die Zeiten
  gebucht werden sollen (ID in Dolibarr unter Benutzer & Gruppen, `id=` in der
  URL). Dessen Stundensatz übernimmt Dolibarr in die Buchung. Leer = API-Benutzer.
  Existiert die ID nicht, sperrt zeitbuch das Übertragen.
- `ZEITBUCH_DOLIBARR_PRODUCT_ID` auf das Produkt/die Leistung setzen, das bzw.
  die auch die manuellen Zeitbuchungen tragen (ID in der Karte des
  Produkts/der Leistung, `id=` in der URL). zeitbuch gibt es bei jedem Anlegen
  und Ändern mit; eigene, nicht fakturierte Buchungen mit anderem oder
  fehlendem Produkt/Leistung erscheinen in der Vorschau als „wird geändert“
  und werden beim Übertragen korrigiert. Fakturierte Buchungen bleiben
  unverändert. Existiert die ID nicht, sperrt zeitbuch das Übertragen; fehlt
  nur das Leserecht, ist das ein neutraler Hinweis „nicht prüfbar“.

Details zu den genutzten Endpunkten und ihren Eigenheiten in
[docs/api-verifikation.md](docs/api-verifikation.md).

**Übergang:** Bisherige Aufgaben und Zeiten in Dolibarr bleiben unangetastet;
zeitbuch legt seine Aufgaben daneben an. Dieselbe Zeit nicht zusätzlich von
Hand in Dolibarr buchen – zeitbuch sieht manuelle Einträge nicht.

## Bedienung

Oben den Monat wählen. „Neu laden“ liest YouTrack erneut.

- **Übersicht:** Summen je Abrechnungsprojekt und Position, Ampel (rot = nicht
  zuordenbare Work Items oder ein Konfigurationsfehler, gelb = übertragene
  Zeilen haben sich geändert; neutrale Hinweise wie „nicht prüfbar“ färben sie
  nicht), nicht abrechenbare Zeit als eigene Summe gesamt und je
  Abrechnungsprojekt (Rohzeit, nicht gerundet) mit Einzelliste. Offene
  Vorschläge des Monats stehen als Hinweis darüber. Umsatz netto des Monats
  und je Abrechnungsprojekt, siehe [Umsatzanzeige](#umsatzanzeige).
- **Prüfen** (nur mit `ZEITBUCH_YT_APPROVED_AUTHOR`): siehe
  [Vorschläge übernehmen](#vorschläge-übernehmen). Die Zahl am Reiter sind die
  offenen Vorschläge des oben gewählten Monats. Umsatz je Tag und für den
  angezeigten Zeitraum; ändert Übernehmen oder Speichern einen Betrag, zählt er
  sichtbar vom alten zum neuen Wert (bei „Bewegung reduzieren“ im System ohne
  Animation). Steigt der Umsatz durch Übernehmen, fliegen vom Button
  Geldscheine auf (einer je angefangene 25 €, höchstens 15), dazu steigt
  langsamer der eingenommene Betrag in Grün auf (beides nicht bei
  „Bewegung reduzieren“), und es klingelt einmal, im Browser erzeugt, ohne
  Tondatei. Der Schalter „Ton“ wird im Browser gespeichert.
- **Externe Systeme:** Zeitzeilen mit Copy-Button je Feld, ohne seitliches
  Scrollen: vorn das Häkchen „übertragen“, dann Datum, Dauer als `1:45` und
  darunter `1,75h`, zuletzt die externe Kennung (bricht um) mit Ticket-Link und
  darunter die Beschreibung. Der Link zeigt die Bezeichnung, oder nur die
  Ticket-ID, wenn die Bezeichnung schon in der Kennung steht. Häkchen setzen,
  sobald die Zeile im externen System steht. „nur offene“ (Standard) blendet
  übertragene Zeilen dann aus. Ändert sich eine markierte Zeile später, wird sie
  gelb mit alt → neu angezeigt („Neu bestätigen“) und gilt wieder als offen.
  Entfallene Zeilen erscheinen oben als Hinweis.
- **Nicht zuordenbar:** Work Items mit Grund und Link ins Ticket. Sie fehlen in
  allen Ausgaben, bis sie in YouTrack korrigiert sind.
- **Dolibarr:** „Vorschau laden“ zeigt neue Aufgaben, Umbenennungen und
  Buchungen samt Status (neu, geändert, unverändert, fakturiert) und Warnungen.
  „Nach Dolibarr übertragen“ führt genau diese Vorschau aus; hat sich seither
  etwas geändert, bricht zeitbuch ab und zeigt die neue Vorschau.
- **Einstellungen:** Mapping, Stundensatz je YouTrack-Projekt, Verbindungstest
  mit Konfigurationsprüfung, aktive Feldkonfiguration (nur lesend).
- **Ticket-Vorschau:** Mit der Maus über einem Ticket-Link verweilen (oder ihn
  per Tastatur fokussieren) zeigt nach kurzer Verzögerung eine Karte mit
  Ticket-ID und Titel, dem Pfad der übergeordneten Tickets, erledigt/offen, den
  Feldern aus `ZEITBUCH_YT_PREVIEW_FIELDS` und dem Anfang der Beschreibung als
  reinem Text (höchstens etwa 300 Zeichen, Markdown wird nicht gerendert).
  Escape oder Verlassen schließt sie. Gilt für alle Ticket-Links, in der
  Dolibarr-Vorschau für die Ticket-ID vor der Zielaufgabe. Die Daten liest
  zeitbuch beim ersten Hovern aus YouTrack und merkt sie sich bis zum Neuladen
  der Seite. Der Klick auf den Link öffnet das Ticket wie bisher; die Adresse
  der Links kommt aus `ZEITBUCH_YOUTRACK_LINK_URL`.

### Umsatzanzeige

Reine Anzeige, wie viel die erfassten Zeiten wert sind. Es wird nichts nach
YouTrack oder Dolibarr gesendet.

- **Stundensatz** je YouTrack-Projekt unter **Einstellungen** neben dem
  Dolibarr-Mapping, netto in Euro (z. B. `85` oder `85,50`). Leer = kein Satz:
  Für das Projekt erscheint kein Betrag, und es zählt nicht in die Summen. Ein
  Satz gilt ohne Historie – nach einer Änderung rechnen auch vergangene Monate
  mit dem neuen Wert.
- **Betrag** je gerundeter Zeitzeile = Stunden × Stundensatz, auf Cent gerundet;
  Summen sind Summen dieser Zeilenbeträge. Es zählen nur abrechenbare,
  zugeordnete und übernommene Zeiten; nicht zuordenbare und nicht abrechenbare
  Work Items haben keinen Betrag.
- **„+ x € offen“**: Betrag, der durch das Übernehmen der offenen Vorschläge
  hinzukäme (berechnet aus den gerundeten Zeitzeilen danach). Er zählt nicht in
  die Summe. Ohne `ZEITBUCH_YT_APPROVED_AUTHOR` zählen alle Zeiten, und es gibt
  keinen offenen Betrag.
- **Übersicht:** Umsatz des Monats als Karte und je Abrechnungsprojekt in der
  Tabelle. **Prüfen:** Umsatz je Tag und für den angezeigten Zeitraum.

## Vorschläge übernehmen

Ist `ZEITBUCH_YT_APPROVED_AUTHOR` gesetzt, ist jedes Work Item, dessen Autor
nicht dieser Login ist, ein **Vorschlag** – egal von welchem Benutzer. Vorschläge
erscheinen nicht in Zeitzeilen, übertragen-Zustand, Dolibarr-Vorschau und
Dolibarr-Übertragung. **Übernehmen** setzt den Autor des Work Items in YouTrack
auf den Ziel-User; der Ersteller (`creator`) bleibt unverändert.

Im Reiter **Prüfen**:

- Zeitraum **Tag / Woche / Monat** mit ‹ und ›, gruppiert nach Tag. Je Work Item
  Ticket (Link), aufgelöstes Ziel, Arbeitstyp, Dauer, Text und Status
  (Vorschlag / übernommen). Nicht zuordenbare und nicht abrechenbare Work Items
  sind gekennzeichnet und lassen sich trotzdem übernehmen.
- **Dauer** (`h:mm`) und **Text** sind bei Vorschlägen und übernommenen Work
  Items editierbar. **Speichern** schreibt direkt nach YouTrack, der Autor
  bleibt; zeitbuch hält keine eigene Kopie.
- **Übernehmen** je Zeile, **Tag übernehmen** und **Alle Vorschläge im Zeitraum
  übernehmen**. Ungespeicherte Änderungen einer Zeile gehen beim Übernehmen mit.
- **Löschen** je Zeile (Vorschlag oder übernommen) löscht das Work Item nach
  einer Sicherheitsabfrage in YouTrack – nicht rückgängig zu machen. Lehnt
  YouTrack ab (z. B. 403), bleibt es stehen und die Meldung nennt den Grund.
  Dolibarr wird dabei nicht angefasst: Beim nächsten Übertragen zeigt die
  Vorschau eine gekürzte Buchung als „ändern“; fällt eine Zeitzeile ganz weg,
  erscheint ihre Buchung als verwaist und ist in Dolibarr von Hand zu löschen.
- Unter jedem Tag stehen die gerundeten Zeitzeilen je Ziel, wie sie nach dem
  Übernehmen aller Vorschläge dieses Tages entstehen.

Vor jedem Schreiben liest zeitbuch das Work Item neu. Hat es sich seit der
Anzeige in YouTrack geändert (Dauer, Text, Autor, Typ oder Änderungszeitpunkt),
wird es übersprungen und nichts geschrieben – neu laden und erneut prüfen. Beim
Übernehmen mehrerer Work Items wird jedes einzeln behandelt; am Ende steht, was
übernommen, gespeichert, übersprungen oder mit Fehler abgelehnt wurde.

### Inbetriebnahme

Laufen bisher alle Work Items auf dem Assistenz-Benutzer, sind sie nach dem
Einschalten **alle Vorschläge**. Bereits übertragene Zeilen erscheinen dann als
geändert bzw. entfallen, und die Dolibarr-Vorschau meldet die schon gebuchten
Zeiten als verwaiste Buchungen. Deshalb:

1. Token-Rechte erweitern (siehe [Einrichtung in YouTrack](#einrichtung-in-youtrack)),
   `ZEITBUCH_YT_APPROVED_AUTHOR` setzen, Container neu starten,
   Verbindungstest ausführen.
2. **Vor dem nächsten Übertragen nach Dolibarr** den Altbestand übernehmen: in
   **Prüfen** den Zeitraum **Monat** wählen und Monat für Monat **Alle Vorschläge
   im Zeitraum übernehmen**, bis die Zahl am Reiter für jeden bereits
   übertragenen Monat 0 ist.
3. Danach Übersicht und Dolibarr-Vorschau prüfen: Es dürfen keine geänderten
   Zeilen und keine verwaisten Buchungen mehr übrig sein, die vom Einschalten
   kommen. Erst dann wieder übertragen.

Übertragen nach Dolibarr, solange Altbestand als Vorschlag offen ist, ändert
nichts an den bestehenden Buchungen (zeitbuch löscht nie), zeigt sie aber als
verwaist an.

## Regeln in Kürze

- Ziel eines Work Items mit **beliebigem Arbeitstyp außer Besprechung** ist
  der nächste Abrechnungsknoten (Position jeder Ebene oder Projekt) in der
  Parent-Kette. Er muss `Bebuchbar = ja` haben; es
  wird nie auf einen höheren Knoten ausgewichen.
- Ziel einer **Besprechung**: Hat das Abrechnungsprojekt genau eine
  Abstimmungsposition (beliebige Tiefe), diese; hat es keine, wie jeder andere
  Arbeitstyp.
- **Abrechenbar = nein** (Work-Item-Attribut) wird nur angezeigt – eigene
  Summe in der Übersicht, keine Zeitzeile, keine Buchung. Leer = abrechenbar.
- Nie stillschweigend: Leerer Arbeitstyp, kein Abrechnungsprojekt, nicht
  bebuchbares Ziel, mehrere Abstimmungspositionen und fehlende Ext-Position bei
  gesetztem Ext-Projekt landen unter „Nicht zuordenbar“.
- Zeilen je **Datum × Ziel**, Dauer = Tagessumme, **aufwärts auf 15 Minuten**.
- Mit `ZEITBUCH_YT_APPROVED_AUTHOR`: Work Items anderer Autoren sind Vorschläge
  und zählen erst nach dem Übernehmen.
- Eine Zeile = eine Dolibarr-Buchung. Fakturierte Buchungen werden nie
  geändert; verwaiste Buchungen erscheinen als Warnung mit Link und werden von
  Hand gelöscht.

## Datensicherung

Gesichert werden muss nur die SQLite-Datei. Sie enthält das Mapping samt
Stundensätzen, die Häkchen „übertragen“ und die Zuordnung zu Dolibarr-Aufgaben
und -Buchungen.
Ohne diese Zuordnung würde zeitbuch Aufgaben und Buchungen neu anlegen.

Konsistente Kopie im laufenden Betrieb (WAL-Modus, daher nicht einfach die
Datei kopieren):

```bash
# [Host]
docker exec zeitbuch python3 -c "import sqlite3; s=sqlite3.connect('/data/zeitbuch.db'); d=sqlite3.connect('/data/backup.db'); s.backup(d); d.close()"
docker cp zeitbuch:/data/backup.db ./zeitbuch-$(date +%F).db
```

Alternativ das Volume `zeitbuch-data` bei gestopptem Container sichern.
Wiederherstellen: Container stoppen, Datei als `/data/zeitbuch.db` zurücklegen
(Rechte UID 10001), `zeitbuch.db-wal` und `zeitbuch.db-shm` entfernen, starten.

## Entwicklung

```bash
# [Dev]
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q

# Lokal mit Mock-Daten
ZEITBUCH_BACKEND=mock ZEITBUCH_DB=./data/zeitbuch.db .venv/bin/python -m app
# → http://127.0.0.1:8000
```

Die Tests laufen nur gegen die Mocks und gegen nachgebildete API-Antworten; CI
hat keinen Zugriff auf YouTrack oder Dolibarr. Beispieldaten in `testdata/`
sind fiktiv.

## API

Alle Antworten JSON; Fehler als `{"error": "…"}`. Schreibende Requests nur mit
`Content-Type: application/json`.

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/healthz` | Healthcheck |
| GET | `/api/info` | Version, Mock-Modus, Ergebnis der Konfigurationsprüfung |
| GET | `/api/month?month=JJJJ-MM` | Zeitzeilen, Übersicht, nicht zuordenbar, übertragen-Zustand, Zahl offener Vorschläge |
| GET | `/api/review?period=day\|week\|month&date=JJJJ-MM-TT` | Prüfen: Work Items des Zeitraums mit Ziel und Status, Zeitzeilen je Tag nach Übernahme (404, wenn ausgeschaltet) |
| POST | `/api/review/save` | `{"items": [{"id", "issue", "shown", "minutes"?, "text"?, "approve"}]}` – Dauer/Text speichern, übernehmen; Ergebnis je Work Item |
| POST | `/api/transfer` | `{"row": {…}, "done": true\|false}` – Häkchen setzen/entfernen |
| GET | `/api/dolibarr/preview?month=JJJJ-MM` | Vorschau, schreibt nichts |
| POST | `/api/dolibarr/apply` | `{"month", "fingerprint"}` – führt die Vorschau aus (409 bei veralteter Vorschau) |
| GET | `/api/issues/<TICKET>/preview` | Ticket-Vorschau: Titel, Pfad, erledigt, konfigurierte Felder, gekürzte Beschreibung (404, wenn es das Ticket nicht gibt) |
| GET | `/api/settings` | Mapping, Stundensätze (Cent), verfügbare Projekte, Feldkonfiguration |
| POST | `/api/settings/rate` | `{"short_name", "hourly_rate"}` – Stundensatz in Euro als Text (`"85,50"`), leer = kein Satz |
| POST | `/api/settings/projects` | `{"short_name", "dolibarr_project_id"}` – Mapping anlegen/ändern |
| DELETE | `/api/settings/projects/<KURZNAME>` | Mapping entfernen |
| POST | `/api/check` | Verbindungstest und Konfigurationsprüfung |
