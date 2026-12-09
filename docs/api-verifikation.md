# API-Verifikation (Konzept 7.2 und 8)

Geprüft am 20.10.2026 gegen die offizielle YouTrack-REST-Doku und gegen den
Quelltext von Dolibarr **23.0.2** (Tag `23.0.2`, Dateien
`htdocs/projet/class/api_tasks.class.php`, `htdocs/projet/class/task.class.php`,
`htdocs/core/class/timespent.class.php`, `htdocs/api/class/api.class.php`).

## YouTrack: Work Items je Zeitraum

`GET /api/workItems` – bestätigt.

| Parameter | Bedeutung |
|---|---|
| `startDate`, `endDate` | Zeitraum der Work-Item-Daten, Format `YYYY-MM-DD` (beide Grenzen inklusive) |
| `query` | YouTrack-Suchanfrage für die Tickets, z. B. `project: CON, XSYS` |
| `author` | Login, mehrfach angebbar (für `ZEITBUCH_YT_AUTHORS`) |
| `fields` | Pflicht, sonst kommt nur die ID |
| `$top`, `$skip` | Paging; ohne `$top` liefert der Server nur 42 Einträge |

Genutzte Felder: `id, date, duration(minutes), type(name), text, author(login), issue(idReadable), created, attributes(name,value(name))`.
`attributes` ist eine Liste von `WorkItemAttribute` (`name`, `value` vom Typ
`WorkItemAttributeValue` mit `name`, kann leer sein) – darüber kommt das
Attribut „Abrechenbar“.
`date` ist ein UTC-Zeitstempel in Millisekunden auf Mitternacht des Tages →
zeitbuch nimmt das UTC-Datum.

Tickets: `GET /api/issues?query=…&fields=idReadable,summary,project(shortName),parent(issues(idReadable)),customFields(name,value(name))`.
`Issue.parent` ist ein `IssueLink`, dessen `issues` den Parent enthält (leer =
kein Subtask). String-Felder liefern `value` als String, Enum-Felder als Objekt
mit `name`.

Konfigurationsprüfung: `GET /api/admin/projects?fields=id,shortName,…`, dann
`/api/admin/projects/{id}/customFields?fields=field(name),bundle(values(name))`
und `/api/admin/projects/{id}/timeTrackingSettings?fields=enabled,workItemTypes(name),attributes(name,values(name))`
(`attributes` = Liste von `WorkItemProjectAttribute` mit den möglichen `values`).

> **Nachtrag nach der Inbetriebnahme:** In 23.0.2 und 23.0.3 ist `addtimespent`
> über die API nicht nutzbar (HTTP 500), erst ab **23.0.4** behoben – siehe
> [unten](#dolibarr-2302-und-2303-addtimespent-endet-mit-http-500). Die
> Projektliste braucht zusätzlich ein Geschäftspartner-Recht, siehe
> [Projektliste](#dolibarr-2302-projektliste-und-geschäftspartner-rechte).

## YouTrack: Work Item ändern (Vorschläge übernehmen)

Geprüft am 08.12.2026 an einer echten Instanz mit zwei Test-Work-Items, die ein
Assistenz-Benutzer angelegt hatte (author = creator = `<assistent>`). Der Token
gehört dem eigenen Benutzer `<zeitbuch>`, nicht dem Ziel-User `<ziel-login>`.

```bash
F='id,author(id,login),creator(id,login),duration(minutes),text,date,type(name),updated'
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  "$YT/api/issues/<ISSUE>/timeTracking/workItems/<ID>?fields=$F" \
  -d '{"author":{"login":"<ziel-login>"},"duration":{"minutes":47},"text":"…"}'
```

| Frage | Befund |
|---|---|
| Lässt sich `author` ändern? | **Ja.** `{"author": {"login": …}}` genügt, die Benutzer-ID ist nicht nötig. Antwort 200 mit dem geänderten Work Item (`fields` wie beim Lesen). |
| Bleibt `creator` erhalten? | **Ja**, `creator` bleibt der Assistenz-Benutzer. |
| Teil-Update | Nur übergebene Felder werden geändert; ein Body nur mit `duration`/`text` lässt `author` unverändert. |
| `updated` | `null` bei nie geänderten Work Items, danach Zeitstempel in ms; jede Änderung setzt ihn neu. zeitbuch nimmt ihn in den Vergleich mit dem angezeigten Stand auf. |
| Fehlendes Recht | **403** mit `{"error":"Forbidden","error_description":"HTTP 403 Forbidden"}` – ohne Hinweis, welches Recht fehlt. Lesen klappt weiter, nichts wird geändert. Gilt auch für ein Update nur von Dauer/Text. |
| Rechte | Nach dem Freischalten der Work-Item-Änderungsrechte in der Projektrolle des Token-Benutzers: 200. Da der Token einem eigenen Benutzer gehört, ist für ihn jedes Work Item fremd; nötig sind **„Update Work Item“** und **„Update Not Own Work Item“**. Ob eines davon allein genügt, wurde nicht einzeln geprüft. |
| Benutzer prüfen | `GET /api/users/{login}?fields=id,login` → 200 mit `login`, unbekannt → 404 `Entity with id … not found`. Mit den Leserechten des Tokens möglich. |

Folgen für die Umsetzung:

1. **Keine Umleitung folgen:** Zeigt die URL auf einen Proxy, der umleitet
   (z. B. Forward-Auth-Anmeldung, `http` → `https`), antwortet er mit 302.
   `requests` macht aus einem umgeleiteten POST ein GET; YouTrack lieferte dann
   das unveränderte Work Item, und es sähe nach Erfolg aus. zeitbuch sendet
   Updates deshalb mit `allow_redirects=False` und meldet 3xx als Fehler.
2. **Antwort prüfen:** zeitbuch vergleicht author, Dauer und Text der Antwort mit
   dem Gesendeten und meldet eine Abweichung.
3. **403-Meldung:** Weil YouTrack das Recht nicht nennt, nennt zeitbuch die
   nötigen Rechte selbst.
4. **Exakter Login:** Vorschläge werden über einen genauen Vergleich von
   `author.login` mit `ZEITBUCH_YT_APPROVED_AUTHOR` erkannt. Die
   Konfigurationsprüfung meldet einen Fehler, wenn YouTrack den Login anders
   schreibt.

## YouTrack: Work Item löschen

`DELETE /api/issues/{issue}/timeTracking/workItems/{id}` – **noch nicht an einer
echten Instanz geprüft.** Umgesetzt wie das Ändern: vorher neu lesen und mit dem
angezeigten Stand vergleichen, keiner Umleitung folgen (3xx = Fehler, nichts
gelöscht), 403 mit den nötigen Rechten melden („Delete Work Item“, „Delete Not
Own Work Item“), danach erneut lesen und melden, falls das Work Item noch da
ist. Beim Prüfen festhalten: Statuscode und Body bei Erfolg, 403-Body ohne Recht.

```bash
curl -i -X DELETE -H "Authorization: Bearer $TOKEN" \
  "$YT/api/issues/<ISSUE>/timeTracking/workItems/<ID>"
```

## Dolibarr 23.0.2: Aufgaben

- **Anlegen:** `POST /api/index.php/tasks` mit Pflichtfeldern `ref`, `label`,
  `fk_project`. `ref: "auto"` vergibt die nächste Nummer über das eingestellte
  Nummernmodul. Übergeordnete Aufgabe über `fk_task_parent`. Rückgabe: die neue ID.
- **Bezeichnung ändern:** `PUT /api/index.php/tasks/{id}` mit `{"label": …}`;
  nur übergebene Felder werden geändert.
- **Lesen:** `GET /api/index.php/tasks/{id}` (404, wenn gelöscht).

## Dolibarr 23.0.2: Zeitbuchungen

| Aktion | Endpunkt | Befund |
|---|---|---|
| Anlegen | `POST /tasks/{id}/addtimespent` mit `date` (`YYYY-MM-DD HH:MM:SS`, GMT), `duration` (Sekunden), `user_id` (0 = API-Benutzer), `note` | **Liefert keine ID**, nur `{"success": …}` |
| Liste | `GET /tasks/{id}/timespent` | Zeilen mit `timespent_line_id`, `timespent_line_duration`, `timespent_line_note`; **ohne** Fakturiert-Kennzeichen |
| Einzeln | `GET /tasks/{id}/getTimeSpent/{timespent_id}` | Enthält `invoice_id` (= fakturiert, wenn gesetzt), `element_duration`, Notiz in `note_private` |
| Ändern | `PUT /tasks/{id}/timespent/{timespent_id}` mit `date`, `duration`, `note` | Setzt `invoice_id`/`invoice_line_id` auf leer zurück (siehe unten) |

### Abrechenbar und fakturiert

- **Abrechenbar** ist in Dolibarr 23 eine Eigenschaft der **Aufgabe**
  (`billable`, Default 1), nicht der einzelnen Zeitbuchung. zeitbuch legt seine
  Aufgaben deshalb mit `billable: 1` an. Zusätzlich muss im Dolibarr-Projekt
  „Zeit abrechnen“ (`usage_bill_time`) aktiv sein; das stellt zeitbuch nicht
  ein, sondern setzt es voraus.
- **Fakturiert** ist `invoice_id` der Zeitbuchung (`llx_element_time`). Gesetzt
  = fakturiert. Lesbar nur über den Einzelabruf `getTimeSpent`.

### Folgen für die Umsetzung

1. **ID nach dem Anlegen:** zeitbuch liest vor und nach `addtimespent` die
   Zeilen der Aufgabe; die neue ID ist die einzige hinzugekommene. Ist das nicht
   eindeutig (z. B. paralleles Buchen von Hand auf dieselbe Aufgabe), bricht die
   Übertragung mit einer Meldung ab, statt zu raten. Die Aufgaben gehören
   zeitbuch, gleichzeitige Handbuchungen darauf sind nicht vorgesehen.
2. **Fakturiert-Status:** Vor jeder Übertragung wird jede betroffene
   Zeitbuchung einzeln per `getTimeSpent` gelesen.
3. **`PUT` löscht das Fakturiert-Kennzeichen:** `putTimeSpent` lädt die
   Buchung über `fetchTimeSpent`, das `invoice_id` nicht übernimmt; beim
   Speichern wird `invoice_id` daher auf leer gesetzt. zeitbuch ändert nur
   Buchungen, die unmittelbar vorher als nicht fakturiert gelesen wurden – damit
   ist das unkritisch. Eine fakturierte Buchung darf nie per API geändert werden.
4. **Datum:** zeitbuch sendet `YYYY-MM-DD 12:00:00` (GMT). Die Mittagszeit hält
   den Tag in jeder europäischen Zeitzone stabil. In Dolibarr erscheint die
   Buchung deshalb mit Startzeit 12:00 bzw. 13:00/14:00 Ortszeit.
5. **Benutzer:** siehe nächster Abschnitt.

## Dolibarr 23.0.2: Buchung auf einen anderen Benutzer

Nachgeprüft für `ZEITBUCH_DOLIBARR_USER_ID`.

- **`addtimespent` nimmt einen abweichenden Benutzer an.** `user_id` wird
  ohne weitere Prüfung als `fk_user` der Buchung übernommen; `0` oder leer =
  API-Benutzer. Verlangt werden nur das Recht **Projekte: anlegen/ändern**
  (`projet->creer`) und Zugriff auf das Projekt der Aufgabe
  (`_checkAccessToResource('project', …)`, d. h. Recht „alle Projekte“ oder
  API-Benutzer als Kontakt im Projekt). Ein Recht „Zeiten anderer Benutzer
  erfassen“ wird über die API **nicht** geprüft.
- **Stundensatz:** Beim Anlegen übernimmt `Task::addTimeSpent` den `thm` des
  gebuchten Benutzers (`SELECT thm FROM llx_user WHERE rowid = fk_user`), nicht
  den des API-Benutzers.
- **Keine Existenzprüfung:** `llx_element_time.fk_user` hat keinen
  Fremdschlüssel. Eine nicht existierende ID wird stillschweigend gespeichert.
  Deshalb prüft zeitbuch die ID vorher und sperrt das Übertragen, wenn es sie
  nicht gibt.
- **Prüfen, ob die ID existiert:** `GET /api/index.php/users/{id}` (404 = gibt es
  nicht). Dafür braucht der API-Benutzer das Recht **Benutzer: lesen**
  (`user->user->lire`) oder Admin; ohne das Recht kommt 403, außer für die
  eigene ID. Fehlt das Recht, meldet zeitbuch „nicht prüfbar“ und bucht trotzdem.
- **Ändern:** `PUT /tasks/{id}/timespent/{tid}` setzt `fk_user` nur, wenn
  `user_id` > 0 ist; mit 0 bleibt der Benutzer der Buchung unverändert. zeitbuch
  sendet die konfigurierte ID (bzw. 0 ohne Konfiguration). Der `thm` wird beim
  Ändern nur neu bestimmt, wenn er leer ist oder `TIMESPENT_ALWAYS_UPDATE_THM`
  gesetzt ist.

## Dolibarr 23.0.2: Produkt/Leistung der Zeitbuchung

Nachgeprüft für `ZEITBUCH_DOLIBARR_PRODUCT_ID`.

- **Anlegen:** `addtimespent` nimmt `product_id` an und schreibt es nach
  `fk_product` der Buchung.
- **Ändern löscht das Produkt, wenn es fehlt:** `putTimeSpent` setzt
  `timespent_fk_product = $product_id` (Default `null`), und
  `Task::updateTimeSpent` übernimmt `fk_product` **ohne Bedingung** aus dem
  Aufruf. Ein PUT ohne `product_id` leert also ein vorhandenes Produkt – auch
  wenn die Buchung vorher per `fetchTimeSpent` mit Produkt geladen wurde.
  zeitbuch gibt das konfigurierte Produkt deshalb bei **jedem** Anlegen und
  Ändern mit. Ist kein Produkt konfiguriert, wird `product_id` weggelassen und
  das Produkt damit bewusst geleert („leer = kein Produkt“).
- **Lesen:** `GET /tasks/{id}/getTimeSpent/{tid}` enthält `fk_product`
  (`_cleanTimeSpentObjectDatas` entfernt nur `product`). Darüber erkennt die
  Vorschau Buchungen, deren Produkt von der Konfiguration abweicht.
- **Prüfen, ob das Produkt existiert:** `GET /api/index.php/products/{id}`
  (404 = gibt es nicht). `api_products.class.php` (`_fetch`) verlangt das
  Recht **„Produkte lesen“** (`produit->lire`) – auch wenn es eine **Leistung**
  ist; „Leistungen einsehen“ allein reicht nicht. Ohne Recht 403 → zeitbuch
  meldet den neutralen Hinweis „nicht prüfbar“ und bucht trotzdem.
- **Keine Existenzprüfung beim Buchen:** Wie beim Benutzer prüft Dolibarr die
  Produkt-ID beim Anlegen nicht; zeitbuch sperrt das Übertragen, wenn sie nicht
  existiert.

## Dolibarr 23.0.2 und 23.0.3: addtimespent endet mit HTTP 500

Beim ersten echten Lauf gefunden und am Quelltext bestätigt; die reine
Quelltextprüfung oben hatte es übersehen.

- **Fehler:** `POST /api/index.php/tasks/{id}/addtimespent` endet mit HTTP 500,
  PHP Fatal „Illegal offset type in isset or empty“ in
  `htdocs/includes/restler/framework/Luracast/Restler/Data/Validator.php:427`.
- **Ursache:** Im Docblock von `Tasks::addTimeSpent` stehen Union-Typen –
  `@param datetime|string $date` und `@param int|null $progress`. Restler
  übernimmt den Typ aus dem Docblock und verwendet ihn als Array-Schlüssel; ein
  Union-Typ ist dort kein gültiger Schlüssel.
- **Betroffen:** 23.0.2 und 23.0.3. In **23.0.4** stehen wieder einfache Typen
  (`@param datetime $date`), der Fehler ist behoben.
- **Abhilfe:** Dolibarr auf ≥ 23.0.4 aktualisieren. Alternativ in
  `htdocs/projet/class/api_tasks.class.php` die beiden Docblock-Zeilen von
  `addTimeSpent` auf `@param datetime $date` und `@param int $progress` ändern
  (wie in 23.0.4). Den Routen-Cache (`api/temp/routes.php` im
  Dokumentenverzeichnis) erzeugt Dolibarr standardmäßig bei jedem Aufruf neu;
  nur wenn `API_PRODUCTION_DO_NOT_ALWAYS_REFRESH_CACHE` gesetzt ist, die Datei
  nach dem Patch löschen.
- **Folge für zeitbuch:** keine Codeänderung; seit dieser Inbetriebnahme zeigt
  zeitbuch bei Antworten ohne JSON den gekürzten Antworttext in Meldung und Log,
  sodass ein solcher PHP-Fehler direkt sichtbar ist.

## Dolibarr 23.0.2: Projektliste und Geschäftspartner-Rechte

- `GET /api/index.php/projects` (`api_projects.class.php`, `index()`) setzt ohne
  das Recht `societe->client->voir` („Zugriff auf alle Geschäftspartner
  erweitern“) einen Filter auf den Vertriebsmitarbeiter: Es kommen nur
  Projekte von Geschäftspartnern, bei denen der API-Benutzer in
  `llx_societe_commerciaux` eingetragen ist. Projektrechte allein reichen nicht.
- **Abhilfe:** dem API-Benutzer das Recht „Zugriff auf alle Geschäftspartner
  erweitern“ geben, oder ihn bei den betroffenen Geschäftspartnern als
  Vertriebsmitarbeiter eintragen.
- zeitbuch zeigt in den Einstellungen einen Hinweis, wenn Dolibarr eine leere
  Projektliste liefert.
