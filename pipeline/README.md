# Daten-Pipeline: kostenlose Startup-Karte

Erzeugt `data/startups.json` (und `data/startups.js` für den Start per Doppelklick).
Nur Python-Standardbibliothek, läuft täglich als GitHub Action und kostet nichts.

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
| **Finanzierungen** | deutsche-startups.de (RSS) | „X sammelt 5 Millionen ein“ aus dem #StartupTicker, mit Link zur Quelle |
| | CORDIS | EU-Fördersummen |
| **Status** | [coezbek/registerbekanntmachungen](https://github.com/coezbek/registerbekanntmachungen) | Löschungsankündigungen und Umwandlungen |

Jede Firma wird über Website-Domain, Registernummer oder Namen abgeglichen, damit nichts doppelt erscheint.
Ort und Registernummer kommen aus dem Impressum (Pflichtangaben), sonst aus dem Register oder der Quelle.

## Wöchentliche Prüfung (15–30 Minuten)

1. **`review.csv`**: Register-Treffer, bei denen die Bewertung unsicher ist. In der Spalte `decision` `ja` oder `nein` eintragen und committen. Nur `ja` kommt auf die Karte.
2. **Selbsteinträge**: neue Issues mit dem Label `eintrag` ansehen. Passt der Eintrag, Label `freigegeben` vergeben.
3. **`overrides.csv`**: falsche Branche, falscher Ort oder kein Startup, z. B. `beispiel.de,sector,KI & Daten` oder `beispiel.de,exclude,1`.

## OpenRegister einrichten (kostenlos)

1. Konto auf [openregister.de](https://openregister.de) anlegen und einen API-Schlüssel erzeugen.
2. In GitHub unter Settings → Secrets and variables → Actions als `OPENREGISTER_API_KEY` speichern.
3. In `.github/workflows/update-data.yml` sind die Werte für den kostenlosen Tarif schon gesetzt: Münsterland (45 km um Münster), eine Suche pro Woche, höchstens 120 Credits pro Lauf, also rund 480 der 500 Credits im Monat.
4. Für ganz Deutschland braucht es den Pro-Tarif: `OPENREGISTER_AREA` leeren, `OPENREGISTER_EVERY_DAYS: "1"`, `OPENREGISTER_BUDGET: "1500"`.

Ohne Schlüssel läuft alles andere trotzdem.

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
