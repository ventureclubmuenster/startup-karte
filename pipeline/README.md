# Daten-Pipeline: kostenlose Startup-Karte

Erzeugt `data/startups.json` (und `data/startups.js` für den Start per Doppelklick).
Drei Teile, nur der erste läuft von selbst:

| Was | Wo | Wann | Schreibt | Kosten |
|---|---|---|---|---|
| **Karte bauen** (`run.py`), ohne KI | GitHub Actions | täglich | `data/`, `state.json`, `registry.json`, `review.csv` | keine |
| **Scouten**: Claude-Agenten (Sonnet) suchen neue Startups in allen Großstädten | dein PC, Claude Code | auf Zuruf: „scoute weiter“ | `scouted.csv` | zählt auf dein Claude-Limit |
| **Kontrollieren** (`checkup.py`): Gemini prüft die Einträge der Karte | dein PC | wenn du es startest | `overrides_auto.csv`, `checkup.csv`, `checkup_state.json` | keine (kostenloser Zugang) |

Was Scouts und Kontrolle schreiben, kommt beim nächsten Lauf von `run.py` auf die Karte. Auf GitHub erst, wenn die Dateien gepusht sind.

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
| | `scouted.csv` | Funde der Claude-Agenten, siehe unten |
| **Finanzierungen** | deutsche-startups.de (RSS) | „X sammelt 5 Millionen ein“ aus dem #StartupTicker, mit Link zur Quelle |
| | CORDIS | EU-Fördersummen |
| **Status** | [coezbek/registerbekanntmachungen](https://github.com/coezbek/registerbekanntmachungen) | Löschungsankündigungen und Umwandlungen |

Jede Firma wird über Website-Domain, Registernummer oder Namen abgeglichen, damit nichts doppelt erscheint.
Ort und Registernummer kommen aus dem Impressum (Pflichtangaben), sonst aus dem Register oder der Quelle.

## Was nicht auf die Karte kommt

- Verkaufte Firmen (beim High-Tech Gründerfonds mit „(Exit)“ markiert).
- Firmen, die vor 2016 gegründet wurden. Ist das Gründungsjahr unbekannt, bleibt der Eintrag stehen, bis die Kontrolle ein Jahr findet.
- Alles, was in `overrides.csv` oder `overrides_auto.csv` mit `exclude,1` steht. `beispiel.de,exclude,0` in `overrides.csv` holt einen Eintrag dauerhaft zurück, auch gegen die Regeln oben.

## Wöchentliche Prüfung (15–30 Minuten)

1. **`review.csv`** und **`checkup.csv`**: unsichere Register- und Scout-Funde sowie Vorschläge der Gemini-Kontrolle. In der Spalte `decision` `ja` oder `nein` eintragen und committen. Nur `ja` kommt auf die Karte.
2. **Selbsteinträge**: neue Issues mit dem Label `eintrag` ansehen. Passt der Eintrag, Label `freigegeben` vergeben.
3. **`overrides.csv`**: falsche Branche, falscher Ort oder kein Startup, z. B. `beispiel.de,sector,KI & Daten` (Kategorien: `sectors.py`), `beispiel.de,pitch,Ein kurzer Satz.` oder `beispiel.de,exclude,1`.

## OpenRegister einrichten (kostenlos)

1. Konto auf [openregister.de](https://openregister.de) anlegen und einen API-Schlüssel erzeugen.
2. Im GitHub-Repo unter Settings → Secrets and variables → Actions als `OPENREGISTER_API_KEY` speichern.
3. Die Werte für den kostenlosen Tarif stehen schon in `.github/workflows/update-data.yml`: Münsterland (45 km um Münster), eine Suche pro Woche, höchstens 120 Credits pro Lauf, also rund 480 der 500 Credits im Monat.
4. Für ganz Deutschland braucht es den Pro-Tarif: `OPENREGISTER_AREA` leeren, `OPENREGISTER_EVERY_DAYS: "1"`, `OPENREGISTER_BUDGET: "1500"`.

Ohne Schlüssel läuft alles andere trotzdem.

## Scouten: „scoute weiter“

In Claude Code in diesem Ordner „scoute weiter“ schreiben. Zwölf Sonnet-Agenten arbeiten dann eine Warteschlange mit allen 82 deutschen Großstädten ab (Münster ist schon erledigt). Für eine einzelne Stadt „scoute Bonn“. Der Ablauf steht in `.claude/skills/scoute/SKILL.md`.

- **Stand ansehen:** `python pipeline/scouted.py status`
- **Nichts geht verloren:** Jeder Fund liegt sofort in `pipeline/.scout/`. Ist das Claude-Limit erreicht, geht es beim nächsten „scoute weiter“ dort weiter. Abgebrochene Aufgaben sind nach 3 Stunden wieder frei.
- **Prüfung:** `run.py` übernimmt einen Fund automatisch, wenn die Website lebt und das Impressum eine deutsche Adresse und dazu den gemeldeten Ort oder den Namen des Startups nennt (dann gilt der Ort aus dem Impressum). Sonst landet er in `review.csv`.
- **Regeln:** LinkedIn, Xing, Startbase, Dealroom, Crunchbase und ähnliche Datenbanken sind gesperrt. Gespeichert werden nur Firmendaten.

## Kontrollieren mit Gemini (kostenlos)

Einrichten, einmalig:

1. In [Google AI Studio](https://aistudio.google.com/apikey) einen API-Key erzeugen. Das Projekt **ohne Abrechnung** lassen, dann kann nichts kosten.
2. Die Datei `pipeline/.env` anlegen, mit einer Zeile: `GEMINI_API_KEY=dein-key`. Sie wird nie committet.

```bash
python pipeline/checkup.py --limit 20   # kleiner Test
python pipeline/checkup.py              # alles, was fällig ist
```

Gemini bekommt den Text der Startseite und der „Über uns“-Seite und beantwortet: Ist das ein Startup? Stimmt die Branche? Wann gegründet? Es sucht nicht im Web, denn Googles Regeln verbieten, aus den Suchergebnissen eine Datenbank zu bauen. Ist das Tageslimit erreicht, hört das Skript auf und macht beim nächsten Start dort weiter. Jeder Eintrag kommt alle 90 Tage wieder dran, STARTPLATZ, EU-Förderung und die Funde der Claude-Agenten zuerst.

| Ergebnis | Was passiert |
|---|---|
| Branche passt nicht, Gemini ist sicher | wird geändert |
| Gründungsjahr, wörtlich auf der Website belegt | wird eingetragen; vor 2016 fällt der Eintrag weg |
| sicher kein Startup, Eintrag nur aus STARTPLATZ, EU-Förderung oder von den Claude-Agenten | fällt weg |
| kein Startup bei anderen Quellen, unsichere Fälle, „geschlossen“ | Vorschlag in `checkup.csv`: ihr entscheidet mit `ja` oder `nein` |

Automatische Änderungen stehen mit Begründung in `overrides_auto.csv`. Eine Zeile in `overrides.csv` gewinnt immer. Einträge ohne Website kann Gemini nicht prüfen. Im kostenlosen Zugang darf Google die Texte zur Verbesserung seiner Produkte nutzen; Impressum, E-Mail-Adressen und Telefonnummern werden deshalb nicht mitgeschickt.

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
