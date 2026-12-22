# Daten-Pipeline: kostenlose Startup-Karte

Erzeugt `data/startups.json` (und `data/startups.js` für den Start per Doppelklick).
Zwei Läufe pro Morgen, die nie dieselbe Datei schreiben:

| Wann | Wo | Was | Schreibt |
|---|---|---|---|
| ca. 6 Uhr | GitHub Actions | `run.py`: Quellen, Prüfung, Karte bauen. Ohne KI, nur Standardbibliothek | `data/`, `state.json`, `registry.json`, `review.csv` |
| 7 Uhr | Azure-Server | `agents.py`: Claude-Agenten suchen neue Startups und kontrollieren bestehende | `scout/`, `overrides_auto.csv`, `checkup.csv`, `agents_state.json` |

Der GitHub-Lauf liest am nächsten Morgen, was die Agenten geschrieben haben. Funde der Agenten erscheinen also am Tag danach auf der Karte. Einrichtung des Servers: [`deploy/azure/`](../deploy/azure/README.md).

```bash
python pipeline/run.py                 # ganz Deutschland
python pipeline/run.py --region nrw    # nur NRW
python pipeline/run.py --limit 40      # schneller Test
```

Der erste Lauf dauert etwa eine Stunde (höchstens 1 Anfrage pro Sekunde und Website). Danach liegt alles in `pipeline/.cache/`.

## Quellen

| Bereich | Quelle | Was sie bringt |
|---|---|---|
| **Neue Startups** | [OpenRegister](https://openregister.de), kostenloser Tarif | Neueintragungen (GmbH, UG, AG, SE) im Münsterland, einmal pro Woche. Vorfilter auf den Unternehmensgegenstand, dann Bewertung. Unsichere Fälle kommen in die Prüfliste |
| | [Startup-Radar](https://startupradar.substack.com), [#Brandneu](https://www.deutsche-startups.de) | Namen neuer Startups. Ohne Register-Schlüssel sucht die Pipeline die Website über naheliegende Domains und akzeptiert sie nur, wenn das Impressum den Namen bestätigt |
| **Bestand** | VCM, STARTPLATZ, [High-Tech Gründerfonds](https://www.htgf.de/portfolio/) | Portfolio-Listen mit Website |
| | [CORDIS](https://cordis.europa.eu) (EU Open Data) | Deutsche KMU mit EIC-Förderung, mit Standort und Fördersumme |
| | Selbsteintrag | GitHub-Formular „Startup eintragen“; erscheint nach dem Label `freigegeben` |
| | `seeds.csv` | Eure eigene Liste (Name + Website) |
| | Claude-Scouts (`scout.py`) | Claude-Agenten suchen im offenen Web in ganz Deutschland nach Startups, jeder in einer Region und einer Quellengruppe. Siehe unten |
| **Finanzierungen** | deutsche-startups.de (RSS) | „X sammelt 5 Millionen ein“ aus dem #StartupTicker, mit Link zur Quelle |
| | CORDIS | EU-Fördersummen |
| **Status** | [coezbek/registerbekanntmachungen](https://github.com/coezbek/registerbekanntmachungen) | Löschungsankündigungen und Umwandlungen |

Jede Firma wird über Website-Domain, Registernummer oder Namen abgeglichen, damit nichts doppelt erscheint.
Ort und Registernummer kommen aus dem Impressum (Pflichtangaben), sonst aus dem Register oder der Quelle.

## Wöchentliche Prüfung (15–30 Minuten)

1. **`review.csv`** und **`checkup.csv`**: unsichere Register- und Scout-Funde sowie Korrekturvorschläge des Check-ups. In der Spalte `decision` `ja` oder `nein` eintragen und committen. Nur `ja` kommt auf die Karte.
2. **Selbsteinträge**: neue Issues mit dem Label `eintrag` ansehen. Passt der Eintrag, Label `freigegeben` vergeben.
3. **`overrides.csv`**: falsche Branche, falscher Ort oder kein Startup, z. B. `beispiel.de,sector,KI & Daten` oder `beispiel.de,exclude,1`.

## OpenRegister einrichten (kostenlos)

1. Konto auf [openregister.de](https://openregister.de) anlegen und einen API-Schlüssel erzeugen.
2. Auf dem Server in `/etc/startup-karte.env` als `OPENREGISTER_API_KEY` eintragen.
3. In `/etc/startup-karte.env` auf dem Server (Vorlage: `deploy/azure/env.example`) sind die Werte für den kostenlosen Tarif schon gesetzt: Münsterland (45 km um Münster), eine Suche pro Woche, höchstens 120 Credits pro Lauf, also rund 480 der 500 Credits im Monat.
4. Für ganz Deutschland braucht es den Pro-Tarif: `OPENREGISTER_AREA` leeren, `OPENREGISTER_EVERY_DAYS: "1"`, `OPENREGISTER_BUDGET: "1500"`.

Ohne Schlüssel läuft alles andere trotzdem.

## Claude-Scouts (Suche in ganz Deutschland)

Deutschland ist in **363 Aufgaben** aufgeteilt: 60 Regionen (47 Städte, dazu der Rest der 13 Flächenländer) mal fünf Quellengruppen (Hubs und Programme, Förderung, Medien, Forschung, offenes Web). In den sieben größten Startup-Städten ist das offene Web zusätzlich nach Branche aufgeteilt. Jede Aufgabe ist ein Agent: ein Aufruf der Claude API, bei dem die Web-Suche auf Anthropics Servern läuft. Die Agenten laufen auf dem Azure-Server (`agents.py`), ihre Funde nimmt der GitHub-Lauf am nächsten Morgen auf.

- **Aufbauphase:** 8 Agenten arbeiten gleichzeitig, 40 Aufgaben pro Morgen, bis jede Aufgabe einmal erledigt ist (mindestens 10 Läufe). Zuerst kommen die Hubs aller Regionen dran, damit schnell das ganze Land vertreten ist.
- **Danach täglich:** 2 Aufgaben pro Morgen, immer die am längsten nicht erledigten. Der Wechsel passiert von selbst.
- **Budget:** Ab geschätzt `SCOUT_BUDGET_USD` (Standard 25) startet an dem Morgen kein neuer Agent mehr. Offene Aufgaben laufen am nächsten Tag weiter.
- **Prüfung:** Im GitHub-Lauf durchlaufen die Funde dieselben Schritte wie alle anderen (Website, Impressum, Geocoding). Ohne deutsche PLZ im Impressum landet der Fund in `review.csv`.
- **Abdeckung:** Aus den Überschneidungen der Quellengruppen schätzt jeder Lauf pro Region, wie viele Startups es gibt (Chao2) und wie viele gefunden sind. Steht in `agents_state.json` unter `_scout`.
- **Dateien:** `scout/found.json` (alle Funde) und `scout/tasks.json` (was wann erledigt wurde). Beide werden nach jeder Aufgabe gespeichert.
- **Regeln:** LinkedIn, Xing, Startbase, Dealroom, Crunchbase und ähnliche Datenbanken sind gesperrt. Gespeichert werden nur Firmendaten.

Einrichten: API-Schlüssel in der [Claude Console](https://platform.claude.com) erzeugen und auf dem Server in `/etc/startup-karte.env` als `ANTHROPIC_API_KEY` eintragen. Lokal `pip install -r pipeline/requirements-scout.txt`, dann `ant auth login` oder `ANTHROPIC_API_KEY` setzen. Für einen günstigen ersten Test `SCOUT_ONLY=Münster` (5 Aufgaben). Alle Einstellungen stehen oben in `scout.py`.

## Täglicher Check-up (Korrekturen)

Jeder Eintrag wird einmal in 30 Tagen kontrolliert. Die Menge wächst also mit der Karte:

| Einträge auf der Karte | Kontrollen pro Tag | Haiku-Agenten pro Tag |
|---|---|---|
| 1.200 | 40 | 4 |
| 5.000 | 167 | 17 |
| 22.000 | 734 | 74 (8 gleichzeitig) |

1. **Kontrolle (Claude Haiku):** Je 10 Einträge pro Agent. Die Agenten suchen nicht im Web, sondern bekommen den Text von Website und Impressum, den die Pipeline ohnehin geladen hat. Das hält sie günstig. Allein ändern dürfen sie nur die Branche.
2. **Zweitmeinung (Claude Opus, mit Web-Suche):** Falscher Ort, falscher Name, „geschlossen“ oder „kein Startup“ prüft ein stärkerer Agent nach, höchstens 20 pro Tag. Der Rest wartet bis zum nächsten Morgen.

- **Sichere Korrekturen** landen in `overrides_auto.csv` und sind ab dem nächsten GitHub-Lauf auf der Karte. `overrides.csv` gewinnt immer; eine Zeile in `overrides_auto.csv` löschen macht sie rückgängig.
- **Unsicheres** und jedes bestätigte „geschlossen“ oder „kein Startup“ landet in `checkup.csv`. In der Spalte `decision` `ja` oder `nein` eintragen: `ja` wird beim nächsten Lauf übernommen, `nein` nie wieder vorgeschlagen.

## Selbsteintrag einschalten

Sobald das Projekt in einem GitHub-Repo liegt, in `index.html` vor `app.js` eintragen:

```html
<script>window.SM_SUBMIT_URL = 'https://github.com/<org>/<repo>/issues/new?template=startup-eintragen.yml';</script>
```

Dann erscheint unter der Karte der Button „Startup eintragen“. Das Formular liegt in `.github/ISSUE_TEMPLATE/`. Die Labels `eintrag` und `freigegeben` einmal im Repo anlegen.

## Spielregeln

- robots.txt beachten, langsam abfragen, Antworten zwischenspeichern.
- Nur Firmendaten, keine Personennamen. Koordinaten auf ~100 m gerundet, keine Straße veröffentlichen.
- Nicht anfassen: LinkedIn, Google-Suchergebnisse, Startbase, Dealroom, Crunchbase. Dort lieber eine Partnerschaft anfragen.
- Vor dem öffentlichen Start STARTPLATZ, HTGF und Startup-Radar fragen, ob ihre Listen so genutzt werden dürfen. Die Quelle steht bei jedem Startup im Popup.
