# Startup-Karte: Claude-Agenten auf dem Azure-Server

Jeden Morgen laufen zwei Dinge nacheinander:

| Uhrzeit | Wo | Was passiert | Kosten |
|---|---|---|---|
| ca. 6:00 | GitHub Actions | Die Karte wird gebaut: Startup-Listen, News, Website- und Impressum-Prüfung. Ohne KI, wie bisher | kostenlos |
| 7:00 | Azure-Server | Claude-Agenten suchen neue Startups und kontrollieren bestehende Einträge | Claude API, siehe unten |

Die beiden schreiben nie dieselbe Datei. Die Agenten legen ihre Ergebnisse in `pipeline/scout/`, `overrides_auto.csv` und `checkup.csv` ab. Der GitHub-Lauf am nächsten Morgen prüft die Funde wie jede andere Quelle und übernimmt die Korrekturen. Startet GitHub einmal verspätet (das kommt vor), ist das egal: Dann arbeiten die Agenten mit dem Stand vom Vortag.

Ein normaler Morgen auf dem Server dauert etwa **5 bis 15 Minuten**. In den ersten Wochen, solange die Agenten ganz Deutschland einmal durchsuchen, bis zu etwa einer Stunde pro Morgen.

## Was ihr braucht

- eine Linux-VM bei Azure (Ubuntu 24.04 oder Debian 12). Die kleinste Größe reicht, z. B. **B1s** oder **B2ats v2** (1–2 vCPU, 1 GB RAM, 30 GB Platte).
- SSH-Zugang zur VM für eine Person aus dem Team
- Admin-Zugang zum GitHub-Repo `ventureclubmuenster/startup-karte`
- ein Konto in der [Claude Console](https://platform.claude.com) für den VCM, mit hinterlegter Zahlungsart

## Schritt für Schritt

### 1. VM anlegen (falls es noch keine gibt)

Im [Azure-Portal](https://portal.azure.com): *Virtuelle Computer → Erstellen*.
- Image: **Ubuntu Server 24.04 LTS**, Größe: **B1s** (oder die kleinste verfügbare B-Serie)
- Authentifizierung: **SSH-Schlüssel**, Benutzername z. B. `vcm`
- Eingehende Ports: **nur SSH (22)**. Weitere Ports braucht der Server nicht, er ruft nur nach außen.
- Region: z. B. *Germany West Central*

Danach per SSH verbinden: `ssh vcm@<IP-Adresse der VM>`

### 2. Claude-API-Key besorgen

1. In der [Claude Console](https://platform.claude.com) anmelden (am besten ein VCM-Konto, nicht privat).
2. *Billing*: Guthaben kaufen. Es wird im Voraus bezahlt, mindestens 5 $. Für den Start reichen 50–100 $.
3. *Limits*: ein **monatliches Ausgabenlimit** setzen, z. B. 150 $. Das ist die harte Grenze; die Budgets der Pipeline sind nur Schätzungen.
4. *API Keys → Create Key*, Name z. B. `startup-karte-azure`. Den Key **nur** auf dem Server eintragen (Schritt 5), nie ins Repo, nie in Chats oder Mails.

### 3. Installationsskript starten

```bash
git clone https://github.com/ventureclubmuenster/startup-karte.git /tmp/startup-karte
sudo bash /tmp/startup-karte/deploy/azure/install.sh
```

Das Skript erzeugt einen **Deploy-Key** und zeigt ihn an.

### 4. Deploy-Key auf GitHub eintragen

Im Repo: *Settings → Deploy keys → Add deploy key*. Titel `azure-server`, Key einfügen, **Allow write access** anhaken. Der Key darf nur dieses eine Repo lesen und beschreiben.

Danach das Skript ein zweites Mal starten:

```bash
sudo bash /tmp/startup-karte/deploy/azure/install.sh
```

Es klont das Repo nach `/opt/startup-karte/repo`, richtet Python mit dem Anthropic-SDK ein, legt `/etc/startup-karte.env` an und stellt den Wecker auf 7 Uhr.

### 5. Key eintragen und klein testen

```bash
sudo nano /etc/startup-karte.env
```

- bei `ANTHROPIC_API_KEY=` den Key einfügen
- für den ersten Test `SCOUT_ONLY=Münster` setzen: Dann laufen nur 5 Suchaufgaben statt 363

Speichern (Strg+O, Enter, Strg+X) und einen Probelauf starten:

```bash
sudo systemctl start startup-karte.service
journalctl -u startup-karte.service -f
```

Am Ende steht im Log `done: about $… today`. So viel hat der Lauf gekostet. Im Repo erscheint ein Commit „Agenten: neue Funde und Korrekturen“.

### 6. Ganz Deutschland freischalten

Wenn der Test gut aussieht: in `/etc/startup-karte.env` die Zeile `SCOUT_ONLY=` wieder leeren. Ab dem nächsten Morgen arbeiten die Agenten ganz Deutschland ab. Fertig.

## Was die Agenten tun

- **Suchen (Claude Opus, Aufwand low):** Deutschland ist in 363 Aufgaben aufgeteilt (60 Regionen × Quellenart). In der Aufbauphase arbeiten 8 Agenten gleichzeitig 40 Aufgaben pro Morgen ab, bis alles einmal durchsucht ist (mindestens 10 Morgen). Danach 2 Aufgaben pro Morgen.
- **Kontrollieren (Claude Haiku):** Jeder Eintrag auf der Karte wird einmal in 30 Tagen mit dem Text seiner Website verglichen: heute 40 pro Tag, bei 22.000 Einträgen etwa 730. Auffälliges (falscher Ort, geschlossen, kein Startup) prüft Opus mit Web-Suche nach, höchstens 20 pro Tag.
- **Ihr entscheidet:** Unsichere Funde stehen in `review.csv`, Vorschläge der Kontrolle in `checkup.csv`. Dort `ja` oder `nein` eintragen und committen.

## Kosten (Schätzung, Stand Dezember 2026)

| Posten | Kosten |
|---|---|
| Azure-VM (B1s mit kleiner Platte) | etwa 8–15 € im Monat, je nach Region |
| Aufbauphase der Suche (einmalig, ca. 10 Morgen) | grob 200–400 $ |
| Danach pro Tag: 2 Suchaufgaben | etwa 1–2 $ |
| Danach pro Tag: Kontrolle mit Haiku | unter 0,20 $ (auch bei 22.000 Einträgen unter 1 $) |
| Danach pro Tag: bis zu 20 Zweitmeinungen mit Opus | etwa 1 $ |
| **Laufend insgesamt** | **etwa 60–120 $ im Monat** |

Die Zahlen sind aus den Preisen der Claude API berechnet, nicht gemessen. Der Probelauf in Schritt 5 zeigt die echten Kosten pro Aufgabe. Günstiger wird es mit `SCOUT_DAILY_TASKS=1` und `CHECKUP_SECOND=10`.

Bremsen: Ab geschätzt `SCOUT_BUDGET_USD` (25 $) bzw. `CHECKUP_BUDGET_USD` (5 $) pro Morgen startet kein neuer Agent mehr; der Rest läuft am nächsten Tag weiter. Die harte Grenze ist das Ausgabenlimit in der Claude Console.

## Bedienung

| Was | Befehl |
|---|---|
| Nächster geplanter Lauf | `systemctl list-timers startup-karte.timer` |
| Jetzt laufen lassen | `sudo systemctl start startup-karte.service` |
| Log ansehen | `journalctl -u startup-karte.service -n 200` |
| Einstellungen ändern | `sudo nano /etc/startup-karte.env` (gilt ab dem nächsten Lauf) |
| Pausieren | `sudo systemctl disable --now startup-karte.timer` |
| Wieder einschalten | `sudo systemctl enable --now startup-karte.timer` |
| Code aktualisieren | nichts zu tun: jeder Lauf holt den neuesten Stand per `git pull` |

## Wenn etwas schiefgeht

- **Server war um 7 Uhr aus:** Der Lauf startet, sobald er wieder an ist.
- **Ein Test schlägt fehl:** Der Lauf bricht ab, nichts wird gepusht.
- **Tagesbudget erreicht:** Keine neuen Agenten mehr, offene Aufgaben laufen am nächsten Tag weiter.
- **Key fehlt oder ist falsch:** Die Agenten werden übersprungen, die Karte wird trotzdem täglich von GitHub gebaut.
- **Jemand bearbeitet `checkup.csv`, während der Server pusht:** Der Server übernimmt die Änderung; bei Streit um dieselbe Zeile gewinnt die Version auf GitHub.

## Ohne Server

Ohne Server läuft die Karte weiter wie bisher: GitHub baut sie jeden Morgen, nur ohne die Agenten.
