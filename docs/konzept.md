# Konzept: Zeiterfassung über YouTrack → Zeitdaten für externe Systeme & Dolibarr

Stand: 20.10.2026 · Status: umgesetzt · Name der App/des Repos: `zeitbuch`

Änderungen nach der ersten Umsetzung (20.10.2026): Bebuchbar an Projekt und Position, verschachtelte Positionen, Ziel ist immer der nächste Abrechnungsknoten, Abstimmung optional (3.1, 3.3, 5.1–5.3, 7.1); Dolibarr-Benutzer für Zeitbuchungen (7.2, 8, 12.3); Abrechenbarkeit als Work-Item-Attribut statt Arbeitstyp (3.4, 3.5, 5.1, 8.1, 9); Dolibarr-Produkt für alle Zeitbuchungen (7.2, 8, 12.3); Arbeitstypen dynamisch, nur Besprechung hat eine Sonderregel (3.4, 5.1, 5.2, 8.1). Nachtrag 08.12.2026: Vorschläge übernehmen – Work Items anderer Autoren zählen erst nach dem Übernehmen; dafür schreibt zeitbuch author, Dauer und Text bestehender Work Items nach YouTrack (4, 5.6, 8, 8.1, 9, 10, 11). Umsatzanzeige mit Stundensatz je YouTrack-Projekt, nur Anzeige (5.7, 9, 11, 12.1). Eigene Basisadresse für Ticket-Links und Ticket-Vorschau beim Hovern (8.1, 9, 12.3).

> Dieses Dokument liegt in einem **öffentlichen** Repository. Alle Beispiele (Kunden, Projektnummern, Positionen) sind fiktiv. Echte Kunden- und Projektdaten gehören nicht ins Repo – weder in Doku noch in Testdaten.

> Ergebnisse der API-Prüfung (Abschnitte 7.2 und 8) und die daraus folgenden Umsetzungsdetails stehen in [api-verifikation.md](api-verifikation.md).

## 1. Ziel und Ausgangslage

**Heute:** Zeiten werden teils von Hand in externen Zeiterfassungssystemen von Auftraggebern erfasst (oft mit Buchung auf Projekt-Teilpositionen), dann von Hand nach Dolibarr übertragen; daraus wird am Monatsanfang die Rechnung für den Vormonat erzeugt. YouTrack wird nur für Aufgaben genutzt.

**Ziel:** Zeit wird genau einmal erfasst – als Work Item an YouTrack-Tickets, während der Arbeit. Eine kleine Web-App leitet daraus ab:

1. **Zeitdaten zur Übernahme in externe Systeme** (Datum, Dauer, externes Projekt/Position, Beschreibung) – eine neutrale Anzeige zum Übertragen von Hand. Externe Systeme werden **nicht** angebunden.
2. **Dolibarr-Zeitbuchungen** per API (eigenes System) als Grundlage der Monatsrechnung.

Der manuelle Übertragungsschritt nach Dolibarr entfällt; die Zuordnung zu Teilpositionen inkl. der Besprechungsregel passiert automatisch.

zeitbuch ist eine allgemeine Lösung und kennt kein bestimmtes externes System. „Extern“ meint im Folgenden immer: ein beliebiges Zeiterfassungssystem eines Auftraggebers, in das von Hand übertragen wird.

## 2. Rahmenbedingungen

| Thema | Festlegung |
|---|---|
| YouTrack | Self-hosted. Ein YouTrack-Projekt pro Auftraggeber (z. B. `CON`, `XSYS`). Keine YouTrack-Projekte pro Endkunde. |
| Dolibarr | 23.0.2, self-hosted, Module Projekte/Aufgaben aktiv. Je Auftraggeber ein Dolibarr-Projekt mit Teilaufgaben; Zeit wird auf die Teilaufgaben gebucht, ist abrechenbar und trägt das Kennzeichen **fakturiert ja/nein**, das Dolibarr beim Fakturieren setzt. Abrechnung: **eine Rechnungsposition pro Monat** je Auftraggeber. |
| Externe Systeme | Nur neutrale Anzeige der Zeitdaten zum Übertragen von Hand. Keine Anbindung, keine systemspezifischen Formate. |
| Rundung | **Immer aufwärts auf 15 Minuten**, pro Tag und Position (Details 5.4). |
| Betrieb | Docker-Container im Homelab, eingebunden per Dockge, hinter Nginx Proxy Manager mit Authentik Forward Auth. |
| Stack, Repo, CI | Siehe Abschnitt 12. |

## 3. Datenmodell in YouTrack

### 3.1 Hierarchie (Beispiel, fiktiv)

```
CON-001  [Type: Abrechnungsprojekt]  Webshop-Integration
         Ext-Projekt = "S-2026-MUSTER-001"
         Bebuchbar  = nein                        ← Zeit nur auf Positionen
├─ CON-002 [Type: Abrechnungsposition] 1. Kundenstammdaten
│    Ext-Position = "S-2026-MUSTER-001 | 1"
│    Bebuchbar    = ja
│    └─ CON-010  Filter Replikation               ← normales Ticket, hier wird Zeit geloggt
│         └─ (beliebig tiefe Subtasks)
├─ CON-003 [Type: Abrechnungsposition] 2. Partnerrollen
│    Ext-Position = "S-2026-MUSTER-001 | 2"
│    Bebuchbar    = nein                          ← Sammelposition, Zeit nur auf Unterpositionen
│    ├─ CON-005 [Type: Abrechnungsposition] 2.1 Rollenmodell
│    │    Ext-Position = "S-2026-MUSTER-001 | 2.1"
│    │    Bebuchbar    = ja
│    └─ CON-006 [Type: Abrechnungsposition] 2.2 Berechtigungen
│         Ext-Position = "S-2026-MUSTER-001 | 2.2"
│         Bebuchbar    = ja
└─ CON-004 [Type: Abrechnungsposition] 9. Koordination / Projektmanagement
     Ext-Position = "S-2026-MUSTER-001 | 9"
     Bebuchbar    = ja
     Abstimmung   = ja                            ← optional, höchstens eine je Abrechnungsprojekt
```

Beziehung = YouTrack-Standardlink „subtask of“ / „parent for“. Abrechnungspositionen dürfen unter Abrechnungspositionen hängen (beliebige Tiefe); jede Position hat ihre eigene Ext-Position.

### 3.2 Type-Werte

Neue Werte im Feld **Type**: `Abrechnungsprojekt`, `Abrechnungsposition`. Bewusst **nicht** Epic – Epic bleibt frei für fachliche Gruppierung.

> Hinweis Einrichtung: Prüfen, ob das Type-Feld ein projektübergreifend geteiltes Bundle nutzt. Falls ja, tauchen die Werte auch in anderen Projekten auf – entweder akzeptieren oder für die Auftraggeber-Projekte ein eigenes Bundle verwenden.

### 3.3 Custom Fields (bedingt sichtbar)

| Feld | Typ | Sichtbar wenn | Inhalt |
|---|---|---|---|
| Ext-Projekt | string | Type = Abrechnungsprojekt | Projektkennung im externen System, z. B. `S-2026-MUSTER-001` – optional (leer = keine Anzeige für externe Systeme) |
| Bebuchbar | enum (ja/nein) | Type = Abrechnungsprojekt oder Abrechnungsposition | Ob direkt auf diesen Knoten gebucht werden darf (entspricht bebuchbaren/nicht bebuchbaren Projekten und Positionen in externen Systemen). Leer gilt als `nein`. |
| Ext-Position | string | Type = Abrechnungsposition | Positionskennung im externen System, z. B. `S-2026-MUSTER-001 \| 9` |
| Abstimmung | enum (ja/nein) | Type = Abrechnungsposition | `ja` markiert die Abstimmungsposition des Projekts (optional, siehe 5.1) |

Bedingte Felder in YouTrack hängen an einem enum-artigen Feld (hier Type); Werte in ausgeblendeten Feldern werden geleert.

Der lesbare Positionsname für die Ausgabe ist der Ticket-Titel der Position – kein eigenes Feld nötig.

### 3.4 Arbeitstypen (Work Item Types)

Nur **ein** Arbeitstyp hat eine Sonderregel:

| Typ | Bedeutung |
|---|---|
| Besprechung | Calls, Jour Fix, Abstimmungen, Anforderungsklärung im Gespräch – wird auf die Abstimmungsposition umgeleitet (5.1) |

Alle anderen im Projekt vorhandenen Arbeitstypen (z. B. Umsetzung, Testing, Dokumentation, künftige Typen) werden **normal gebucht** – auf den nächsten Abrechnungsknoten. Welche es gibt, legt das YouTrack-Projekt fest; zeitbuch braucht dafür keine Konfiguration. Ein leerer Arbeitstyp ist nicht zuordenbar (5.2).

### 3.5 Work-Item-Attribut „Abrechenbar“

| Attribut | Werte | Bedeutung |
|---|---|---|
| Abrechenbar | ja / nein | `nein` → nicht abrechenbar (z. B. eigene Tool-/Infrastrukturprobleme): wird erfasst und informativ angezeigt, aber nie gebucht. Leer oder `ja` → abrechenbar. |

Abrechenbarkeit ist damit unabhängig vom Arbeitstyp: Auch eine Besprechung kann nicht abrechenbar sein.

## 4. Erfassung im Alltag

- **Arbeit** (Umsetzung, Test, Doku …) an dem Ticket loggen, an dem gearbeitet wurde.
- **Besprechung zu einem Thema** ebenfalls am Themen-Ticket loggen (Typ Besprechung) – keine eigenen Besprechungs-Tickets.
- **Allgemeine Besprechung** (Jour Fix) direkt am Abrechnungsprojekt loggen. Hat das Projekt eine Abstimmungsposition, landet sie dort; sonst muss das Projekt bebuchbar sein.
- Kommentar des Work Items = Beschreibungstext der Zeitzeile. Leer ist erlaubt (Fallback siehe 5.3).
- Nicht abrechenbare Zeit mit dem Attribut **Abrechenbar = nein** loggen; der Arbeitstyp bleibt der übliche.
- Legt ein Assistent die Work Items unter einem eigenen YouTrack-Benutzer an, sind sie Vorschläge (5.6) und werden in zeitbuch geprüft und übernommen.

## 5. Zuordnungs- und Berechnungsregeln

### 5.1 Auflösung des Ziels

**Abrechnungsknoten** sind Abrechnungsprojekte und Abrechnungspositionen. Work Items mit Abrechenbar = nein sind **nicht abrechenbar**: Sie werden nur informativ angezeigt (eigene Summe, 9), ergeben keine Zeitzeile und keine Dolibarr-Buchung; Arbeitstyp und Ziel spielen für sie keine Rolle. Für alle anderen Work Items:

1. Vom Ticket aus die Parent-Kette nach oben laufen (das Ticket selbst eingeschlossen).
2. Erster Abrechnungsknoten (Position oder Projekt) → **nächster Knoten**.
3. Erstes Ticket mit Type = Abrechnungsprojekt → **Abrechnungsprojekt** (muss existieren).
4. **Abstimmungspositionen** des Abrechnungsprojekts = alle Positionen mit Abstimmung = ja, in beliebiger Tiefe unter dem Projekt (ohne ein anderes Abrechnungsprojekt dazwischen).
5. Ziel nach Arbeitstyp:

| Arbeitstyp | Ziel |
|---|---|
| Besprechung | keine Abstimmungsposition → wie jeder andere Typ (nächster Knoten); genau eine → diese Abstimmungsposition, unabhängig davon, wo geloggt wurde; mehr als eine → nicht zuordenbar |
| jeder andere Arbeitstyp | der nächste Knoten aus Schritt 2 |
| leer | nicht zuordenbar (5.2) |

6. Das Ziel muss **bebuchbar** sein (Bebuchbar = ja). Ist es das nicht, ist das Work Item nicht zuordenbar. Es wird **nie** stillschweigend auf den nächsthöheren Knoten ausgewichen.

Normale Tickets (weder Abrechnungsprojekt noch -position) sind nie selbst ein Ziel; ihre Zeit wandert immer zum nächsten Abrechnungsknoten darüber. Gebucht werden kann also auf **Abrechnungsprojekte und Abrechnungspositionen jeder Ebene**, sofern sie bebuchbar sind.

### 5.2 Fehlerfälle – nie stillschweigend zuordnen

Folgende Work Items erscheinen in der UI unter **„Nicht zuordenbar“** und gehen in keine Ausgabe, bis sie in YouTrack korrigiert sind:

- Kein Abrechnungsprojekt in der Parent-Kette.
- Arbeitstyp leer. *(Bewusst kein Default: Eine vergessene Typangabe bei einer Besprechung würde sonst die falsche Position belasten.)* Jeder nicht leere Arbeitstyp außer Besprechung wird normal gebucht.
- Ziel ist nicht bebuchbar (Bebuchbar = nein oder leer) – Projekt, Position oder Abstimmungsposition.
- Besprechung, aber das Abrechnungsprojekt hat mehr als eine Abstimmungsposition.
- Ziel ist eine Abrechnungsposition ohne Ext-Position, obwohl das Projekt ein Ext-Projekt hat.

Ein Abrechnungsprojekt ohne Abstimmungsposition ist **kein** Fehler: Besprechungen werden dann wie jeder andere Arbeitstyp gebucht.

### 5.3 Aggregation zu Zeitzeilen

- Gruppierung: **Datum × Ziel** (Ziel = Abrechnungsposition oder Abrechnungsprojekt).
- Externe Kennung: bei einer Position deren Ext-Position, auf Projektebene das Ext-Projekt. Zeilen von Abrechnungsprojekten ohne Ext-Projekt erscheinen nicht in der Anzeige für externe Systeme, gehen aber nach Dolibarr.
- Dauer: Summe der Rohminuten, dann gerundet (5.4).
- Beschreibung: Kommentare der Work Items, dedupliziert, mit „, “ verbunden. Fallback je Work Item: Ticket-Titel. Wird eine Besprechung auf die Abstimmungsposition umgeleitet, wird das Thema mitgegeben, z. B. „Besprechung Partnerrollen“ (Titel des Tickets, an dem geloggt wurde, sofern es weder das Abrechnungsprojekt noch die Abstimmungsposition selbst ist; ein Kommentar wird mit „: “ angehängt).

### 5.4 Rundung

- Einheit 15 Minuten, **immer aufwärts**, angewandt **auf die Tagessumme je Ziel** (nicht auf einzelne Work Items).
- Formel: `gerundet = ceil(rohminuten / 15) * 15`. Beispiele: 1 → 15, 15 → 15, 16 → 30, 50 → 60.
- Rohzeit 0 → keine Zeile.

### 5.5 Konsistenz Dolibarr ↔ externes System

Eine gerundete Zeile (Datum × Ziel) wird **1:1** zu einer Dolibarr-Zeitbuchung auf der Aufgabe, die dieses Ziel spiegelt (Abschnitt 7). Damit ist die Rechnungssumme identisch mit dem, was ins externe System übertragen wird.

### 5.6 Vorschläge (optional)

- Ist `ZEITBUCH_YT_APPROVED_AUTHOR` gesetzt (Ziel-User), ist jedes Work Item, dessen author nicht der Ziel-User ist, ein **Vorschlag** – egal von welchem Benutzer. Leer = Funktion aus, alle Work Items zählen wie bisher.
- Vorschläge fließen **nicht** in Zeitzeilen (5.3), übertragen-Zustand (6), Dolibarr-Vorschau und -Übertragung (7). Sie erscheinen auch nicht unter „Nicht zuordenbar“ der Monatssicht, sondern nur in der Sicht „Prüfen“ (9).
- **Übernehmen** = author des Work Items in YouTrack auf den Ziel-User setzen. creator bleibt unverändert. Es werden keine YouTrack-Benutzer angelegt.
- `ZEITBUCH_YT_AUTHORS` schränkt nur ein, wessen Vorschläge geladen werden; der Ziel-User wird immer mitgeladen.
- Nicht zuordenbare Vorschläge lassen sich übernehmen; sie erscheinen danach unter „Nicht zuordenbar“ wie jedes andere Work Item.

### 5.7 Umsatzanzeige (nur Anzeige)

- Stundensatz je YouTrack-Projekt, netto in Euro, gepflegt in den Einstellungen neben dem Dolibarr-Mapping und in der Datenbank gespeichert (keine Env-Variable). Leer = kein Satz.
- Grundlage sind die gerundeten Zeitzeilen (5.3/5.4), also nur abrechenbare, zugeordnete und übernommene Zeiten. Betrag je Zeitzeile = Stunden × Stundensatz des YouTrack-Projekts der Zeile, kaufmännisch auf Cent gerundet. Summen sind Summen der Zeilenbeträge.
- Offene Vorschläge (5.6) werden getrennt als „+ x € offen“ ausgewiesen und zählen nicht in die Summe: Differenz der Beträge aus den Zeitzeilen nach dem Übernehmen aller Vorschläge und den Zeitzeilen jetzt. Ohne Ziel-User zählen alle Zeiten, es gibt keinen offenen Betrag.
- Projekte ohne Satz erscheinen ohne Betrag und zählen nicht in Summen. Nicht zuordenbare und nicht abrechenbare Work Items haben keinen Betrag.
- Ein Satz je Projekt ohne Historie: Eine Änderung gilt auch für vergangene Zeiträume.
- Beträge werden nirgends hin übertragen; Zeitzeilen, Übertragung und Prüfschritt bleiben unverändert.

## 6. Anzeige für externe Systeme

Neutrale Anzeige der Zeitzeilen zur Übernahme von Hand in ein beliebiges externes System – ohne systemspezifisches Format.

Ansicht je Monat (und filterbar je Tag/Abrechnungsprojekt):

| übertragen | Datum | Dauer | Kennung und Beschreibung |
|---|---|---|---|

- Externe Kennung = Ext-Position bzw. auf Projektebene Ext-Projekt (5.3); Bezeichnung = Titel der Abrechnungsposition bzw. des Abrechnungsprojekts.
- Die letzte Spalte zeigt oben die externe Kennung (darf umbrechen) mit dem Ticket-Link dahinter, darunter die Beschreibung. Linktext ist die Bezeichnung bzw. nur die Ticket-ID, wenn die Bezeichnung schon in der Kennung enthalten ist. Die Liste scrollt nicht seitlich.
- Filter „nur offene“ (Standard an): übertragene Zeilen werden ausgeblendet; „geändert“ gilt als offen.
- Dauer wird in zwei Formaten angezeigt, jeweils mit eigenem Copy-Button: Stunden:Minuten (`1:45`) und Dezimalstunden mit Komma und Einheit (`1,75h`). Durch die Rundung auf 15 Minuten sind die Dezimalwerte immer exakt (Schritte von 0,25h).

- Copy-Button je Zeile/Feld zum Abtippen.
- Checkbox „übertragen“, Zustand wird in der App gespeichert.
- Ändert sich eine bereits als übertragen markierte Zeile nachträglich (neues/geändertes Work Item), wird sie als **geändert** markiert und zeigt alt → neu.

## 7. Ausgabe Dolibarr

Ablauf heute: Je Auftraggeber gibt es ein Dolibarr-Projekt mit Teilaufgaben. Zeiten werden als abrechenbare Zeit auf die Teilaufgaben gebucht. Beim Fakturieren erzeugt Dolibarr die Rechnung aus diesen Zeiten und setzt das Kennzeichen „fakturiert“. Die App übernimmt das Anlegen der Aufgabenstruktur und das Buchen der Zeiten – das Fakturieren bleibt in Dolibarr.

### 7.1 Mapping und Aufgabenstruktur

- In der App wird je **YouTrack-Projekt ein Dolibarr-Projekt** zugeordnet (z. B. `CON` → Dolibarr-Projekt des Auftraggebers). Das ist das einzige manuell gepflegte Mapping.
- Darunter spiegelt die App die YouTrack-Struktur als Aufgaben:

```
Dolibarr-Projekt (Auftraggeber)            ← Mapping in der App
├─ Aufgabe  CON-001 Webshop-Integration    ← je Abrechnungsprojekt
│  ├─ Unteraufgabe  CON-002 1. Kundenstammdaten   ← je Abrechnungsposition
│  ├─ Unteraufgabe  CON-003 2. Partnerrollen
│  │  └─ Unteraufgabe  CON-005 2.1 Rollenmodell   ← verschachtelte Position
│  └─ Unteraufgabe  CON-004 9. Koordination / PM
└─ Aufgabe  CON-020 Support-Projekt        ← Abrechnungsprojekt ohne Positionen
```

Übergeordnete Aufgabe einer Position ist die Aufgabe des nächsten Abrechnungsknotens darüber. Angelegt werden die Aufgaben, die als Ziel einer Buchung gebraucht werden, samt ihren übergeordneten Knoten.

- Bezeichnung = YouTrack-ID + Titel. Die Zuordnung YouTrack-Ticket → Dolibarr-Aufgaben-ID wird in der App gespeichert, nicht über den Namen gesucht.
- Gespiegelt werden nur Abrechnungsprojekte und -positionen. Normale Tickets werden nie als Aufgabe angelegt; ihre Zeit wandert nach 5.1 nach oben.
- Anlegen fehlender Aufgaben passiert in der Dolibarr-Vorschau („wird angelegt“) und erst beim Bestätigen.
- Titeländerung in YouTrack → Bezeichnung wird beim nächsten Abgleich angepasst.
- Die App **löscht oder verschiebt nie** Dolibarr-Aufgaben. Wird ein Abrechnungsprojekt/-position in YouTrack gelöscht, umgehängt oder der Type entfernt, zeigt die App eine Warnung; aufgeräumt wird von Hand.

### 7.2 Zeitbuchungen

- Eine Zeitbuchung **je Tag und Ziel**, auf der gespiegelten Aufgabe (Projektebene → Aufgabe des Abrechnungsprojekts, Position → Unteraufgabe). Dauer und Notiz = die gerundete Zeile aus 5.3/5.4.
- Gebucht wird als **abrechenbar** und **nicht fakturiert**.
- Gebucht wird auf den Dolibarr-Benutzer `ZEITBUCH_DOLIBARR_USER_ID` (sein Stundensatz gilt); der API-Benutzer ist nur technischer Zugang. Leer = API-Benutzer. Existiert die ID nicht, meldet das die Konfigurationsprüfung und es wird nicht gebucht.
- Jede Buchung trägt das Produkt `ZEITBUCH_DOLIBARR_PRODUCT_ID` (eine Dienstleistung, für alle Buchungen gleich); leer = kein Produkt. Es wird bei jedem Anlegen und Ändern mitgegeben, weil Dolibarr beim Ändern sonst das Produkt leert. Eigene, nicht fakturierte Buchungen mit abweichendem Produkt gelten als geändert und werden korrigiert; fakturierte bleiben unverändert. Existiert das Produkt nicht, wird nicht gebucht.
- Übertragung nur per Button mit Vorschau (Datum, Dauer, Zielaufgabe), nie automatisch.
- **Idempotenz:** Die App speichert je übertragenem Eintrag die Dolibarr-ID. Erneutes Übertragen erzeugt keine Duplikate, sondern aktualisiert Dauer/Notiz eigener, nicht fakturierter Einträge.
- **Grundsatz: Die App löscht in Dolibarr nie etwas** – keine Aufgaben, keine Zeitbuchungen. Fällt eine Zeile weg (Work Item in YouTrack gelöscht oder umgehängt), zeigt die App den verwaisten Dolibarr-Eintrag als Warnung mit Link; gelöscht wird von Hand.
- Die App fasst nur Aufgaben und Zeitbuchungen an, die sie selbst angelegt hat (über die gespeicherten IDs). Von Hand angelegte Aufgaben und Zeiten im selben Dolibarr-Projekt bleiben unberührt.
- **Sperre über das Fakturiert-Kennzeichen:** Vor jeder Übertragung liest die App den Status der betroffenen Dolibarr-Zeitbuchungen. Bereits fakturierte Einträge werden nie geändert oder gelöscht; Abweichungen zu YouTrack werden dort nur als Warnung angezeigt. Eine eigene Monatssperre in der App entfällt damit.
- **Verifiziert** gegen die Dolibarr-23-API, Ergebnis in [api-verifikation.md](api-verifikation.md): Aufgaben mit übergeordneter Aufgabe, Umbenennen, Zeitbuchungen anlegen/ändern/lesen, abrechenbar/fakturiert, abweichender Benutzer.
- Fakturieren: Dolibarr fasst beim Erzeugen der Rechnung auf Wunsch alle Zeitdatensätze zu einer Position zusammen (im Einsatz, funktioniert). Die Aufgabenstruktur ändert daran nichts.

## 8. Schnittstellen und Zugänge

| System | Zugriff | Zweck |
|---|---|---|
| YouTrack REST-API | Permanent Token eines eigenen Benutzers. Leserechte; für Vorschläge (5.6) zusätzlich „Update Work Item“ und „Update Not Own Work Item“, zum Löschen „Delete Work Item“ und „Delete Not Own Work Item“ | Work Items je Zeitraum lesen (`/api/workItems` mit Datumsfilter – verifiziert), Tickets inkl. Parent-Kette, Type und Custom Fields, Projektfelder und Arbeitstypen für die Konfigurationsprüfung (8.1). Schreiben **nur** beim Prüfen: author, Dauer und Text bestehender Work Items ändern (verifiziert) und einzelne Work Items nach Sicherheitsabfrage löschen. Nie Work Items anlegen, nie Tickets ändern. |
| Dolibarr REST-API | API-Key eines eigenen Benutzers, Rechte auf Projekte/Aufgaben/Zeiten, zusätzlich „Benutzer lesen“ und „Produkte lesen“ für die Prüfung von `ZEITBUCH_DOLIBARR_USER_ID` und `ZEITBUCH_DOLIBARR_PRODUCT_ID` | Aufgaben anlegen/umbenennen, Zeitbuchungen anlegen/ändern/lesen |
| Externe Systeme | keiner | – |

Secrets ausschließlich per Umgebungsvariablen im Dockge-Stack – nie im Image, nie im Repo. Im Repo nur `.env.example` mit Platzhaltern.

### 8.1 Konfiguration der YouTrack-Felder

Feldnamen, Werte und Arbeitstypen sind **nicht im Code fest verdrahtet**, sondern Env-Variablen mit Defaults gemäß diesem Konzept. Eine Konfiguration gilt für alle gemappten YouTrack-Projekte (Custom Fields sind in YouTrack global definiert und den Projekten nur zugewiesen).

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
| `ZEITBUCH_YT_WORK_MEETING` | `Besprechung` | Arbeitstyp Besprechung – der einzige Typ mit Sonderregel; alle anderen werden normal gebucht |
| `ZEITBUCH_YT_ATTR_BILLABLE` | `Abrechenbar` | Work-Item-Attribut für die Abrechenbarkeit |
| `ZEITBUCH_YT_ATTR_BILLABLE_NO` | `nein` | Attributwert für „nicht abrechenbar“ |
| `ZEITBUCH_YT_AUTHORS` | leer | Kommagetrennte Logins, deren Work Items geladen werden; leer = alle. Mit Ziel-User: schränkt nur die Vorschläge ein (5.6) |
| `ZEITBUCH_YT_APPROVED_AUTHOR` | leer | Login des Ziel-Users für Vorschläge (5.6); leer = Funktion aus. Kein Default. |
| `ZEITBUCH_YT_PREVIEW_FIELDS` | leer | Kommagetrennte Feldnamen für die Ticket-Vorschau (9); leer = keine Felder |

**Konfigurationsprüfung** beim Start und im Verbindungstest: Für jedes gemappte YouTrack-Projekt prüft die App, ob alle Felder und Werte, der Arbeitstyp Besprechung sowie das Work-Item-Attribut mit seinem Wert existieren, dazu ob es den Login aus `ZEITBUCH_YT_APPROVED_AUTHOR` in YouTrack gibt (unbekannt = Fehler), und meldet Lücken konkret (z. B. „Feld ‚Bebuchbar‘ fehlt in Projekt XSYS“). Ein Tippfehler darf nicht stillschweigend dazu führen, dass alles unter „Nicht zuordenbar“ landet. Die App startet trotzdem und zeigt die Meldungen prominent an.

## 9. UI (Umfang MVP)

1. **Monatsübersicht:** Summen je Abrechnungsprojekt und Position, nicht abrechenbare Zeit als eigene Summe (gesamt und je Abrechnungsprojekt), Ampel für „Nicht zuordenbar“ und Warnungen, Umsatz netto je Abrechnungsprojekt und gesamt mit offenem Betrag (5.7).
2. **Zeitzeilen für externe Systeme** (Abschnitt 6).
3. **Nicht zuordenbar:** Liste mit Grund und Direktlink ins YouTrack-Ticket.
4. **Dolibarr:** Vorschau (neu anzulegende Aufgaben, Umbenennungen, Zeitbuchungen), Übertragen, Anzeige fakturierter/gesperrter Einträge, Strukturwarnungen.
5. **Einstellungen:** Mapping YouTrack-Projekt → Dolibarr-Projekt, Stundensatz je YouTrack-Projekt (5.7), Verbindungstest beider APIs inkl. Konfigurationsprüfung (8.1), Anzeige der aktiven Feldkonfiguration (nur lesend).
6. **Prüfen** (nur mit Ziel-User, 5.6): Zeitraum Tag/Woche/Monat mit Vor/Zurück, gruppiert nach Tag. Je Work Item Ticket (Link), aufgelöstes Ziel, Arbeitstyp, Dauer, Text, Status (Vorschlag/übernommen); nicht zuordenbare gekennzeichnet. Dauer und Text editierbar (Vorschläge und übernommene), gespeichert direkt in YouTrack ohne lokale Kopie. Übernehmen je Zeile, je Tag und für den angezeigten Zeitraum; ungespeicherte Änderungen einer Zeile gehen mit. Je Tag die gerundeten Zeitzeilen je Ziel nach Übernahme aller Vorschläge des Tages. Zähler offener Vorschläge in der Navigation. Umsatz je Tag und für den Zeitraum mit offenem Betrag (5.7).
   Schreiben: direkt vor jedem Update das Work Item neu lesen; weicht es vom angezeigten Stand ab, nichts schreiben. Mehrere Work Items einzeln behandeln und am Ende melden, was übernommen und was übersprungen wurde. 403 = Meldung mit dem fehlenden Recht.

7. **Ticket-Vorschau:** Beim Hovern (ca. 300 ms Verzögerung) und bei Tastaturfokus auf einem Ticket-Link eine kleine Karte: Ticket-ID und Titel, Pfad der übergeordneten Tickets, erledigt/offen (`resolved`), Werte der Felder aus `ZEITBUCH_YT_PREVIEW_FIELDS`, Anfang der Beschreibung als reiner Text (höchstens etwa 300 Zeichen, Markdown nicht gerendert, ohne Beschreibung entfällt die Zeile). Verschwindet beim Verlassen und mit Escape. Gilt für alle Ticket-Links; in der Dolibarr-Vorschau steht dafür die Ticket-ID vor der Zielaufgabe. Daten über einen lesenden Endpunkt von zeitbuch, im Browser je Ticket bis zum Neuladen gemerkt. Fehler und gelöschte Tickets als kurze Meldung in der Karte. Alles escaped, kein HTML aus YouTrack. Ticket-Links nutzen `ZEITBUCH_YOUTRACK_LINK_URL` (leer = `ZEITBUCH_YOUTRACK_URL`).

UI, Doku und Fehlermeldungen auf Deutsch. Schreibzugriff auf YouTrack nur für „Prüfen“ (8).

## 10. Einmalige Einrichtung in YouTrack (manuell, nicht Teil der App)

1. Time Tracking im Auftraggeber-Projekt aktivieren (falls noch nicht), Arbeitstyp Besprechung anlegen (weitere Typen nach Bedarf, 3.4), Work-Item-Attribut gemäß 3.5.
2. Type-Werte `Abrechnungsprojekt`, `Abrechnungsposition` anlegen (Bundle-Hinweis 3.2).
3. Felder Ext-Projekt, Bebuchbar, Ext-Position, Abstimmung anlegen, bedingt auf Type (Bebuchbar bei beiden Type-Werten sichtbar).
4. Je Kundenprojekt ein Abrechnungsprojekt mit seinen Positionen (ggf. verschachtelt) als Subtasks anlegen. Bebuchbar an jedem Knoten setzen, auf den gebucht wird – leer gilt als nein. Optional genau eine Position mit Abstimmung = ja.
5. Bestehende Arbeitstickets unter die passenden Positionen hängen.
6. Falls ein Assistenz-Benutzer (z. B. `assistent`) Work Items für dich anlegt (siehe 11, Erfassung per Assistent): diesem Benutzer im Projekt das Recht zum Anlegen von Work Items geben. Für Vorschläge (5.6) dem Token-Benutzer von zeitbuch zusätzlich „Update Work Item“ und „Update Not Own Work Item“ geben und `ZEITBUCH_YT_APPROVED_AUTHOR` setzen; ohne Vorschläge den Assistenz-Benutzer ggf. in `ZEITBUCH_YT_AUTHORS` aufnehmen.

## 11. Entscheidungen

| Thema | Entscheidung |
|---|---|
| Rechnung | Entsteht in Dolibarr aus den Zeitbuchungen der Aufgaben; Dolibarr fasst beim Fakturieren alle Zeiten zu einer Position zusammen. |
| Dolibarr-Mapping | Nur YouTrack-Projekt → Dolibarr-Projekt; die Aufgabenstruktur legt die App an. |
| Bebuchbar | Steuert an Abrechnungsprojekt und -position, ob direkt dorthin gebucht werden darf. Kein Ausweichen auf den nächsthöheren Knoten. |
| Abstimmung | Optional. Höchstens eine Abstimmungsposition je Abrechnungsprojekt; ohne sie werden Besprechungen wie jeder andere Arbeitstyp gebucht. |
| Arbeitstypen | Dynamisch. Nur Besprechung hat eine Sonderregel; alle anderen vorhandenen Typen werden normal gebucht, leer ist nicht zuordenbar. |
| Dolibarr-Benutzer | Zeiten werden auf `ZEITBUCH_DOLIBARR_USER_ID` gebucht; der API-Benutzer ist nur technischer Zugang. |
| Dolibarr-Produkt | Eine Konstante `ZEITBUCH_DOLIBARR_PRODUCT_ID` für alle Buchungen. |
| Positionen bei Direktkunden | Möglich, aber optional. Ohne Ext-Projekt keine Anzeige für externe Systeme, nur Dolibarr-Buchungen. |
| Übergang | Fließend, kein Stichtag. Ab sofort Zeiten in YouTrack statt direkt in Dolibarr erfassen. Bisherige Aufgaben und Zeiten in Dolibarr bleiben unangetastet; die App legt ihre Struktur daneben an. **Nichts wird gelöscht.** Hinweis: Dieselbe Zeit nicht zusätzlich von Hand in Dolibarr buchen – die App sieht manuelle Einträge nicht. |
| Erfassung per Assistent | Ein Assistent legt Work Items aus Stichpunkten unter einem eigenen YouTrack-Benutzer an – **außerhalb von zeitbuch** direkt in YouTrack. Mit Ziel-User sind sie Vorschläge (5.6), die in zeitbuch geprüft und übernommen werden; ohne werden sie wie alle anderen behandelt. |
| Umsatzanzeige | Nur Anzeige (5.7): Monatssicht mit Betrag je Abrechnungsprojekt und Gesamtsumme, „Prüfen“ je Tag und Zeitraum, jeweils mit offenem Betrag. Immer sichtbar. Nicht: Gültig-ab/Historie, Sätze je Ticket oder Position, andere Währungen, Umsatzsteuer, Übertragung nach Dolibarr. |
| Schreibzugriff YouTrack | Nur beim Prüfen: Update bestehender Work Items mit den Feldern author, duration und text; Löschen eines einzelnen Work Items (Vorschlag oder übernommen) nach Sicherheitsabfrage, Dolibarr bleibt dabei unberührt. Nicht: Work Items anlegen, Tickets ändern, Work Item umhängen, Arbeitstyp oder Datum ändern, Übernahme zurücknehmen. |
| Feldkonfiguration | Env-Variablen mit Defaults und Konfigurationsprüfung (8.1). |
| Abrechenbarkeit | Work-Item-Attribut Abrechenbar (ja/nein), kein eigener Arbeitstyp. Leer = abrechenbar. |
| Rundung | Immer aufwärts auf 15 Minuten je Tag und Ziel. |
| Name | `zeitbuch` |

Offen: keine.

## 12. Stack, Repository und CI

Vorlage für Aufbau, Container und CI ist **vmdash** (github.com/maxkhl/vmdash) – dasselbe Muster wie sapfav, aber in Python. Von sapfav werden Workflow-Aufbau, Image-Tags und Doku-Stil übernommen, **nicht** der Go-Stack.

### 12.1 Stack – bewusst gewählt

- **Python 3.13 + Flask + waitress**, genau ein Prozess (waitress mit Threads). **Kein Go, kein PHP.**
- Pakete im Container per **apt aus Debian trixie** (`python3-flask`, `python3-waitress`, `python3-requests`), nicht per pip – wie vmdash. Weitere Abhängigkeiten nur nach Rücksprache.
- **SQLite** über das Standardmodul `sqlite3` im Volume `/data` (Übertragungsstand inkl. Dolibarr-IDs, „übertragen“-Häkchen, Mapping-Konfiguration samt Stundensätzen). Schema-Versionierung über `PRAGMA user_version`, kein Migrations-Framework.
- **Frontend:** statisches HTML/CSS/Vanilla-JS, kein Build-Schritt, kein npm, keine CDN-Ressourcen (läuft offline im LAN).
- **Keine eigene Anmeldung** – Authentik Forward Auth im NPM davor. Schreibende Requests nur mit `Content-Type: application/json`, sonst 415 (CSRF-Schutz, wie sapfav/vmdash).
- `GET /healthz` für den Docker-Healthcheck (Python-Einzeiler, kein curl).
- **Backend-Abstraktion** für YouTrack und Dolibarr mit je einer echten und einer Mock-Implementierung. Tests laufen ausschließlich gegen Mocks bzw. aufgezeichnete, **anonymisierte** API-Antworten in `testdata/` – CI hat keinen Zugriff auf YouTrack/Dolibarr.

### 12.2 Repository (öffentlich)

- `README.md` (Deutsch): Zweck, Setup mit Docker Compose/Dockge, fertiges Image aus GHCR, Konfigurationstabelle der Env-Variablen, Betrieb hinter NPM/Authentik, Datensicherung.
- `CLAUDE.md`: Entscheidungen zu Stack und Aufbau (wie bei sapfav/vmdash).
- `.env.example`, `.dockerignore`, `.gitignore` (u. a. `.env`, `*.db`).
- `docker-compose.yml` mit `build: .` und auskommentierter `image: ghcr.io/maxkhl/zeitbuch:latest`-Zeile, benanntes Volume für `/data`.
- Keine echten Kunden-, Projekt- oder Personendaten in Code, Doku, Commits oder Testdaten.

### 12.3 Container

- Basis `debian:trixie-slim`, unprivilegierter Benutzer, `EXPOSE 8000`, `VOLUME /data`, `HEALTHCHECK` auf `/healthz`.
- Build-Arg `VERSION` (Short-SHA) → Env-Variable, in der UI sichtbar.
- Konfiguration nur über Env-Variablen mit App-Präfix, z. B. `ZEITBUCH_PORT`, `ZEITBUCH_DB`, `ZEITBUCH_YOUTRACK_URL`, `ZEITBUCH_YOUTRACK_LINK_URL` (Basisadresse für Ticket-Links, leer = API-Adresse), `ZEITBUCH_YOUTRACK_TOKEN`, `ZEITBUCH_DOLIBARR_URL`, `ZEITBUCH_DOLIBARR_KEY`, `ZEITBUCH_DOLIBARR_USER_ID`, `ZEITBUCH_DOLIBARR_PRODUCT_ID`, dazu die Feldkonfiguration aus 8.1. Alle Variablen mit Default und Bedeutung in README und `.env.example`.

### 12.4 GitHub Actions

Eine Workflow-Datei nach dem Muster von sapfav/vmdash:

- Trigger: Push auf `main`, zusätzlich `workflow_dispatch`.
- `concurrency` je Ref mit `cancel-in-progress` (wie sapfav).
- Job **test**: `actions/setup-python` (3.13, wie Debian trixie), Abhängigkeiten aus `requirements-dev.txt`, `python -m pytest -q`.
- Job **image** (`needs: test`, `packages: write`): Buildx, Login an `ghcr.io` mit `GITHUB_TOKEN`, Build **nur für `linux/amd64`** (kein arm64, daher auch kein QEMU), Push nach `ghcr.io/maxkhl/zeitbuch` mit Tags `:latest` und `:<short-sha>`, OCI-Labels `source`/`revision`, GHA-Cache.
- Actions in den aktuellen Hauptversionen wie in sapfav (`checkout@v7`, `setup-buildx-action@v4`, `login-action@v4`, `build-push-action@v7`); für `setup-python` die aktuelle Hauptversion prüfen.
- Hinweis für die README: Neue GHCR-Pakete sind zunächst privat → Sichtbarkeit im Package auf *Public* stellen.

### 12.5 Arbeitsweise für Claude Code

- Keine Features einbauen, die nicht in diesem Konzept stehen – Ideen als Vorschlag nennen.
- Vor dem ersten Code die beiden „zu verifizieren“-Punkte (YouTrack-Work-Items-Endpunkt, Dolibarr-Zeitbuchung) gegen die echten API-Dokus der eingesetzten Versionen prüfen.
- In kleinen Schritten committen; jeder Commit muss für sich bauen und testen.
