"""Finds of the local Claude scouts (Claude Code, "scoute weiter", see .claude/skills/scoute/SKILL.md).

    python pipeline/scouted.py status             # what is done, what is open
    python pipeline/scouted.py next [city]        # a scout claims the next open task and gets its instructions
    python pipeline/scouted.py page <url> [from]  # a web page as text plus its links (robots.txt, blocked sites)
    python pipeline/scouted.py save <task>        # stores finds from stdin at once, one per line
    python pipeline/scouted.py done <task>        # task finished
    python pipeline/scouted.py collect            # everything found so far -> scouted.csv (also done by "done")

The queue covers all German cities with more than 100,000 people and the regions around and between them. Every find is on disk right away
(pipeline/.scout/), so a scout that stops at the usage limit loses nothing: its task is free again after
CLAIM_HOURS and the next scout continues it. scouted.csv is the list the map run reads. That run checks every find:
website alive, and the Impressum must name the reported city. Everything else waits in review.csv.
"""
import csv
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from enrich import SECTORS as ROUGH, domain, page_text  # noqa: E402
from sectors import CATEGORIES  # noqa: E402
from http_util import get  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FOUND = os.path.join(HERE, "scouted.csv")
MAP = os.path.join(HERE, "..", "data", "startups.json")
INBOX = os.path.join(HERE, ".scout")
HEADER = ["name", "website", "city", "foundedYear", "sector", "pitch", "source", "foundBy", "region", "date"]
SOURCE = "Claude-Scout"
CLAIM_HOURS = 3
# Social networks, search engines and commercial startup databases
BLOCKED = re.compile(r"(^|\.)(linkedin|xing|startbase|dealroom|crunchbase|pitchbook|tracxn|cbinsights|seedtable|vcbacked|"
                     r"getclera|f6s|startupblink|beststartup|growjo|zoominfo|northdata|google|facebook|instagram|twitter|x|"
                     r"tiktok|youtube)\.[a-z.]{2,6}$", re.I)
STORE = re.compile(r"(^|\.)(apps\.apple|itunes\.apple|play\.google|linktr|deutsche-startups|munich-startup|"
                   r"siliconcanals|ibbventures|ihk)\.[a-z]{2,3}$", re.I)     # a store, news or investor page is no own website
JUNK = {"x", "dummy", "temp", "test", "skip", "placeholder"}        # pitch of lines that a scout only saved to try something

# ---------- queue ----------
# Startup centres: open web split by sector. Then cities with a lively scene: three ways. The rest: one scout each.
CENTRES = ["Berlin", "München", "Hamburg", "Köln", "Frankfurt am Main", "Stuttgart", "Düsseldorf"]
SCENES = ["Leipzig", "Karlsruhe", "Dresden", "Aachen", "Hannover", "Bonn", "Heidelberg", "Mannheim", "Darmstadt",
          "Nürnberg", "Bremen", "Potsdam", "Freiburg im Breisgau", "Dortmund", "Essen"]
CITIES = ["Bochum", "Augsburg", "Bielefeld", "Braunschweig", "Kiel", "Jena", "Regensburg", "Würzburg", "Ulm", "Mainz",
          "Wiesbaden", "Saarbrücken", "Göttingen", "Rostock", "Lübeck", "Magdeburg", "Halle (Saale)", "Erfurt",
          "Paderborn", "Osnabrück", "Oldenburg", "Kassel", "Kaiserslautern", "Erlangen", "Heilbronn", "Wuppertal",
          "Duisburg", "Chemnitz", "Ingolstadt", "Wolfsburg", "Koblenz", "Trier", "Siegen", "Reutlingen", "Offenbach am Main",
          "Leverkusen", "Krefeld", "Mönchengladbach", "Neuss", "Gelsenkirchen", "Oberhausen", "Hagen", "Hamm",
          "Mülheim an der Ruhr", "Ludwigshafen am Rhein", "Solingen", "Herne", "Fürth", "Pforzheim", "Bottrop",
          "Bremerhaven", "Bergisch Gladbach", "Remscheid", "Recklinghausen", "Moers", "Salzgitter", "Gütersloh",
          "Hildesheim", "Hanau", "Cottbus"]
WEB_PARTS = {"web1": ["KI & Daten", "Software & SaaS"], "web2": ["Gesundheit & Bio", "Klima & Energie"],
             "web3": ["Fintech & Insurtech", "Immobilien & Bau"], "web4": ["Mobilität & Logistik", "Industrie & Hardware"],
             "web5": ["Konsum & Food", "Bildung & HR"]}
HUBS = ("startup hubs, incubators, accelerators, university founder centres and spin-off lists, EXIST teams, technology "
        "parks, city business development, founder competitions: their portfolio, alumni and cohort pages")
WEB = ("the open web, sector by sector, combined with the city: job pages, trade-fair startup areas, investor portfolios, "
       "'startups in <city>' round-ups")
NEWS = ("startup and local news: deutsche-startups.de, Gründerszene, t3n, startup-insider, local newspapers, press "
        "releases, funding news naming startups of the city")
WAYS = ("hubs", "web", "news")
# Second round: ways the first one hardly used. Lists that already brought finds are named in the task and skipped.
MORE = {"funds": "portfolio pages of venture funds, angel networks, company builders, corporate investors and state investment "
                 "banks that invest in <city>",
        "programs": "accelerators, corporate startup programmes, university and research spin-off lists, founder scholarships, "
                    "startup awards and demo days in <city>",
        "rounds": "reports on funding rounds of startups from <city>, year by year from 2019 to 2026, and lists such as "
                  "'startups to watch'"}
SECTORS_DEEP = [x for pair in WEB_PARTS.values() for x in pair]
COUNTRY = "Deutschland"     # nationwide lists: the scout names the city of every startup
NATION = {"funds-a-k": "portfolio pages of German venture funds whose name starts with A to K",
          "funds-l-z": "portfolio pages of German venture funds whose name starts with L to Z",
          "public": "public programmes: EXIST research transfer, GO-Bio, SPRIND, DeepTech & Climate Fonds, state funds "
                    "(Bayern Kapital, NRW.BANK, IBB, L-Bank, bm|t, Saxony, Hesse)",
          "awards": "startup awards and national competitions: finalists and winners 2017 to 2026",
          "health-bio": "association, cluster and fair lists for health, medtech, biotech, digital health",
          "climate-industry": "association, cluster and fair lists for climate, energy, robotics, space, new materials, mobility",
          "ai-software": "association, cluster and fair lists for AI, software, cybersecurity, legal tech",
          "finance-property": "association, cluster and fair lists for fintech, insurtech, proptech, construction",
          "food-education": "association, cluster and fair lists for food, consumer products, education, HR, sport, games"}

# Third round: the biggest cities once more, one sector at a time, and everything outside the cities above.
DEEP = {"Berlin": 1, "München": 1, "Hamburg": 2}        # sectors per task
DEEP_WEB = ("the open web for this one sector: round-ups ('<sector> startups <city>'), sector associations and their member "
            "lists, trade-fair exhibitor areas, specialised investors and accelerators, funding news 2019 to 2026, sub-topics "
            "of the sector searched one by one")
REGIONS = {
    "Neckar-Alb": "Tübingen, Rottenburg, Balingen, Albstadt, Metzingen",
    "Bodensee-Oberschwaben": "Konstanz, Friedrichshafen, Ravensburg, Weingarten, Singen, Biberach",
    "Umland Stuttgart": "Esslingen, Ludwigsburg, Böblingen, Sindelfingen, Göppingen, Waiblingen, Filderstadt, Leonberg",
    "Ostwürttemberg-Hohenlohe": "Aalen, Heidenheim, Schwäbisch Gmünd, Schwäbisch Hall, Künzelsau",
    "Südbaden-Schwarzwald": "Offenburg, Lahr, Lörrach, Villingen-Schwenningen, Furtwangen, Tuttlingen, Emmendingen",
    "Umland Karlsruhe-Mannheim": "Bruchsal, Ettlingen, Rastatt, Baden-Baden, Walldorf, Weinheim, Sinsheim, Wiesloch",
    "Umland München Nord": "Garching, Unterföhring, Ismaning, Freising, Dachau, Erding, Oberschleißheim",
    "Umland München Süd": "Planegg-Martinsried, Ottobrunn, Taufkirchen, Grünwald, Gilching, Starnberg, Gauting, Oberpfaffenhofen",
    "Oberbayern": "Rosenheim, Traunstein, Landsberg am Lech, Weilheim, Bad Tölz, Pfaffenhofen",
    "Niederbayern": "Landshut, Passau, Deggendorf, Straubing",
    "Oberpfalz": "Amberg, Weiden, Cham, Neumarkt, Schwandorf",
    "Oberfranken": "Bayreuth, Bamberg, Coburg, Hof, Kulmbach",
    "Unter- und Mittelfranken": "Aschaffenburg, Schweinfurt, Ansbach, Herzogenaurach, Schwabach",
    "Bayerisch Schwaben": "Kempten, Memmingen, Neu-Ulm, Kaufbeuren, Donauwörth, Friedberg",
    "Mittelhessen": "Gießen, Marburg, Wetzlar, Friedberg, Limburg",
    "Umland Frankfurt": "Eschborn, Bad Homburg, Rüsselsheim, Langen, Dreieich, Oberursel, Neu-Isenburg, Bensheim",
    "Nord- und Osthessen": "Fulda, Bad Hersfeld, Witzenhausen, Eschwege, Baunatal",
    "Pfalz-Rheinhessen": "Landau, Speyer, Worms, Bingen, Neustadt an der Weinstraße, Pirmasens, Zweibrücken",
    "Mittelrhein-Westerwald": "Neuwied, Montabaur, Andernach, Remagen, Höhr-Grenzhausen, Bad Kreuznach, Birkenfeld",
    "Saarland ohne Saarbrücken": "Homburg, St. Ingbert, Neunkirchen, Saarlouis, Merzig, St. Wendel",
    "Münsterland": "Steinfurt, Rheine, Bocholt, Coesfeld, Greven, Ahaus, Warendorf, Gronau, Borken, Ahlen",
    "Ostwestfalen-Lippe": "Herford, Minden, Detmold, Lemgo, Höxter, Bünde, Rheda-Wiedenbrück, Bad Oeynhausen",
    "Südwestfalen": "Iserlohn, Lüdenscheid, Arnsberg, Meschede, Olpe, Soest, Lippstadt",
    "Niederrhein": "Kleve, Wesel, Viersen, Kempen, Kamp-Lintfort, Geldern, Emmerich",
    "Umland Düsseldorf": "Ratingen, Meerbusch, Hilden, Monheim, Langenfeld, Erkrath, Mettmann, Velbert, Haan",
    "Umland Köln-Bonn": "Hürth, Brühl, Frechen, Troisdorf, Siegburg, Sankt Augustin, Rheinbach, Gummersbach",
    "Umland Aachen": "Jülich, Düren, Eschweiler, Herzogenrath, Alsdorf, Würselen, Baesweiler",
    "Kleinere Ruhrgebietsstädte": "Witten, Marl, Gladbeck, Dinslaken, Unna, Lünen, Castrop-Rauxel, Hattingen, Schwerte",
    "Lüneburg und Umland": "Lüneburg, Stade, Buxtehude, Celle, Winsen, Buchholz, Uelzen",
    "Weser-Ems": "Emden, Leer, Wilhelmshaven, Papenburg, Lingen, Vechta, Cloppenburg, Nordhorn, Delmenhorst",
    "Südniedersachsen-Harz": "Hameln, Goslar, Clausthal-Zellerfeld, Peine, Gifhorn, Wolfenbüttel, Garbsen, Einbeck",
    "Schleswig-Holstein Nord": "Flensburg, Heide, Husum, Schleswig, Rendsburg, Neumünster, Eckernförde",
    "Umland Hamburg Nord": "Norderstedt, Elmshorn, Itzehoe, Wedel, Ahrensburg, Geesthacht, Pinneberg, Quickborn",
    "Mecklenburg-Vorpommern ohne Rostock": "Greifswald, Stralsund, Wismar, Schwerin, Neubrandenburg, Güstrow",
    "Umland Berlin": "Teltow, Wildau, Hennigsdorf, Luckenwalde, Schönefeld, Oranienburg, Falkensee, Kleinmachnow",
    "Brandenburg": "Frankfurt (Oder), Eberswalde, Brandenburg an der Havel, Senftenberg, Neuruppin",
    "Sachsen ohne Großstädte": "Freiberg, Mittweida, Zwickau, Görlitz, Zittau, Bautzen, Radebeul, Plauen",
    "Sachsen-Anhalt ohne Großstädte": "Dessau, Merseburg, Wernigerode, Stendal, Bitterfeld-Wolfen, Köthen, Bernburg",
    "Thüringen ohne Großstädte": "Ilmenau, Weimar, Gera, Nordhausen, Schmalkalden, Eisenach, Gotha, Suhl"}
REGION_SOURCES = (f"first {HUBS} of the region's universities, colleges and districts; then the open web, town by town; then local "
                  "newspapers and regional startup awards")

# Fourth round, only North Rhine-Westphalia: statewide lists by name, then each city with the places the earlier rounds missed.
STATE = "Nordrhein-Westfalen"
STATE_LISTS = {
    "directories": "public startup directories and maps (search for them first: city, chamber, ministry, cluster, university "
                   "ecosystem maps in NRW), such as the ones of the six DWNRW hubs, exzellenz-start-up.nrw, startercenter.nrw",
    "funds": "portfolios of NRW investors: NRW.BANK, NRW.SeedCap, Gründerfonds Ruhr, TechVision Fonds, Capnamic, Neoteq, coparion, "
             "Seed Capital Dortmund, Sirius Seedfonds, business angel networks, corporate investors of the Rhine and Ruhr",
    "programs": "Gründerstipendium.NRW, Start-up Transfer.NRW, EXIST teams of NRW universities, SCALE-UP.NRW, HIGH-TECH.NRW, "
                "HIGH.TECH accelerators, Startplatz, InsurLab, Food Hub NRW, Greentech.Ruhr, Garage DU, KUER",
    "awards": "GRÜNDERPREIS NRW, OUT OF THE BOX.NRW, Rheinland-Pitch, RuhrSummit, start2grow, Senkrechtstarter, AC2, NUK, "
              "Effizienz-Preis, regional chamber awards: finalists and winners 2017 to 2026",
    "rounds": "reports on funding rounds of startups from NRW, year by year 2019 to 2026, and 'startups to watch' lists per city",
    "bio-health": "BIO.NRW, LifeTecs, BioRiver, BioCampus Cologne, Life Science Center Düsseldorf, medtech clusters, digital health",
    "energy-industry": "NRW.Energy4Climate, IN4climate, it's OWL, ProduktionNRW, robotics, new materials, chemistry, hydrogen, mobility",
    "ai-software": "KI.NRW, eurobits, cybersecurity cluster Bochum and Bonn, networker NRW, gaming and creative tech lists"}
STATE_CITIES = {  # city: its own places to look at
    "Münster": "REACH EUREGIO, Digital Hub münsterLAND, Technologiepark, FH and University of Münster, Startup Contacts exhibitors",
    "Aachen": "RWTH Innovation, digitalHUB Aachen, collective incubator, FH Aachen, RWTH spin-off lists, Melaten campus",
    "Bochum": "WORLDFACTORY, CUBE 5, Ruhr University spin-offs, Hochschule Bochum, O-Werk, BioMedizinZentrum",
    "Dortmund": "TU Dortmund CET, TechnologieZentrumDortmund, Fraunhofer IML and logistics startups, start2grow, FH Dortmund",
    "Essen": "Triple Z, University of Duisburg-Essen GUIDE, ruhr:HUB, health startups around the university hospital, Folkwang",
    "Duisburg": "tec-center, startport, University of Duisburg-Essen, Duisburg business development",
    "Bielefeld": "Founders Foundation, Hinterland of Things, Bielefeld University, HSBI, Campus Bielefeld",
    "Paderborn": "garage33, TecUP, Paderborn University, zukunft meilenwerk, SICP",
    "Wuppertal": "Circular Valley cohorts, University of Wuppertal, Technologiezentrum W-tec, Freiraum",
    "Siegen": "University of Siegen Gründerbüro, Summit, Startpunkt57, Entrepreneurship Center",
    "Bonn": "Digital Hub Bonn, University of Bonn enaCom, Fraunhofer spin-offs, Hochschule Bonn-Rhein-Sieg, Life Science campus",
    "Mönchengladbach": "nextMG, Hochschule Niederrhein, textile technology, wfmg founders; also Krefeld, Viersen and Neuss",
    "Gelsenkirchen": "Westfälische Hochschule, Wissenschaftspark, Ruhr towns Bottrop, Oberhausen, Mülheim, Herne, Recklinghausen, Hagen, Hamm"}


def slug(text):
    t = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def tasks():
    """{key: (city, way, sources, searches)}, the most productive ones first."""
    out = {}

    def put(city, way, sources, searches):
        out[f"{slug(city)}-{way}"] = (city, way, sources, searches)
    for c in CENTRES:
        put(c, "hubs", HUBS, 40)
    for part, sectors in WEB_PARTS.items():
        for c in CENTRES:
            put(c, part, f"{WEB}. Only these sectors: {' and '.join(sectors)}", 40)
    for c in SCENES:
        put(c, "hubs", HUBS, 30)
    for c in SCENES:
        put(c, "web", WEB, 40)
    for c in CITIES:
        put(c, "all", f"first {HUBS}; then {WEB}; then local news", 25)
    for c in CENTRES + SCENES:
        put(c, "news", NEWS, 30)
    for way, sources in MORE.items():
        for c in CENTRES:
            put(c, way, sources, 35)
    for way, sources in NATION.items():
        put(COUNTRY, way, sources, 40)
    for c, size in DEEP.items():
        for i in range(0, len(SECTORS_DEEP), size):
            part = SECTORS_DEEP[i:i + size]
            put(c, "sector-" + "-".join(slug(x) for x in part), f"{DEEP_WEB}. Only: {' and '.join(part)}", 40)
    for region in REGIONS:
        put(region, "region", REGION_SOURCES, 35)
    for c in SCENES:
        put(c, "more", f"{MORE['funds']}; {MORE['programs']}; {MORE['rounds']}", 35)
    for way, sources in STATE_LISTS.items():
        put(STATE, way, sources, 40)
    for c, places in STATE_CITIES.items():
        put(c, "nrw-places", f"{places}: their startup, tenant, alumni and cohort pages, one by one", 30)
    for c in ("Münster", "Köln", "Düsseldorf"):
        for part, sectors in WEB_PARTS.items():
            put(c, f"nrw-{part}", f"{DEEP_WEB}. Only: {' and '.join(sectors)}", 30)
    for c in list(STATE_CITIES)[1:]:
        put(c, "nrw-web", f"{WEB}; then local newspapers and funding news 2019 to 2026", 30)
    return out


def used_lists(city, limit=25):
    """Pages that already brought several finds for this city (or anywhere, for a nationwide task)."""
    n = {}
    for row in load():
        if row["source"] and city in (row["city"], COUNTRY):
            n[row["source"]] = n.get(row["source"], 0) + 1
    return [u for u, k in sorted(n.items(), key=lambda x: -x[1]) if k >= 4][:limit]


def _path(key, kind):
    return os.path.join(INBOX, f"{key}.{kind}")


def _state(key):
    if os.path.exists(_path(key, "done")):
        return "done"
    try:
        fresh = time.time() - os.path.getmtime(_path(key, "claim")) < CLAIM_HOURS * 3600
    except OSError:
        return "open"
    return "running" if fresh else "open"


def claim(city=None):
    """Key of the next open task, now reserved for the caller, or None. Safe with several scouts at once."""
    os.makedirs(INBOX, exist_ok=True)
    for key, t in tasks().items():
        if (city and slug(t[0]) != slug(city)) or _state(key) != "open":
            continue
        try:
            os.remove(_path(key, "claim"))          # left behind by a scout that stopped long ago
        except OSError:
            pass
        try:
            os.close(os.open(_path(key, "claim"), os.O_CREAT | os.O_EXCL))
            return key
        except FileExistsError:
            continue
    return None


def instructions(key):
    city, way, sources, searches = tasks()[key]
    old = sorted({r["name"] for r in read_task(key)})
    nation = city == COUNTRY
    where = "anywhere in Germany. The city is required for each one, read from the page" if nation else f"in {city}, Germany"
    if city in REGIONS:
        where = f"in the region {city}: {REGIONS[city]} and the towns around them. The city is required for each one, read from the page"
    if city == STATE:
        where = "anywhere in North Rhine-Westphalia, small towns included. The city is required for each one, read from the page"
    if nation or city == STATE:
        used = used_lists(COUNTRY, 60)
    else:
        used = used_lists(city) if way in MORE or way == "more" or way.startswith(("sector-", "nrw-")) else []
    return (f"TASK {key}\nFind startups based {where}.\nYour sources: {sources.replace('<city>', city)}.\n"
            f"Budget: about {searches} searches. Stop earlier when new searches hardly bring new names.\n"
            "Take the website address from a page or search result, never from memory; no address found = leave the startup out.\n"
            "Startups that are already known help nobody: after each save you see how many were new. Few new ones: change the source.\n"
            "Tenant lists of technology parks also name old firms, institutes and service companies: only take what is clearly a startup.\n"
            + (f"Already evaluated, skip these pages: {' '.join(used)}\n" if used else "")
            + (f"An earlier scout stopped halfway. Already saved, do not look these up again: {', '.join(old)}\n" if old else "")
            + f"Save every 5 to 10 startups:  python pipeline/scouted.py save {key}\n"
              f"At the end:  python pipeline/scouted.py done {key}")


# ---------- finds ----------

def clean(item, way, region):
    """One reported startup as a row, or None if name or website are unusable."""
    text = lambda k, n: re.sub(r"\s+", " ", str(item.get(k) or "")).strip()[:n]
    name, web = text("name", 80), text("website", 200)
    if web and not re.match(r"https?://", web):
        web = "https://" + web
    if not name or not re.match(r"https?://[^/\s]+\.[a-z]{2,}", web, re.I) or BLOCKED.search(domain(web)) or STORE.search(domain(web)):
        return None
    year, source = text("foundedYear", 4), text("source", 300)
    if source.startswith("http") and BLOCKED.search(domain(source)):
        return None
    return {"name": name, "website": web, "city": text("city", 60),
            "foundedYear": year if re.fullmatch(r"(19|20)\d\d", year) else "",
            "sector": item.get("sector") if item.get("sector") in ROUGH + CATEGORIES else "", "pitch": text("pitch", 300),
            "source": source if source.startswith("http") else "", "foundBy": way, "region": region,
            "date": dt.date.today().isoformat()}


FIELDS = ["name", "website", "city", "foundedYear", "sector", "pitch", "source"]


def parse(line, key):
    """name | website | city | year | sector | pitch | source"""
    parts = [p.strip() for p in line.split("|")]
    if len(parts) != len(FIELDS):
        return None
    city, way = tasks()[key][:2]
    return clean(dict(zip(FIELDS, parts)), way[:3] if way.startswith("web") else way, city)


def known_domains(key):
    """Websites that are on the map or in scouted.csv: tells a scout how much of its list is really new.
    Finds of its own task do not count, "collect" may already have picked them up."""
    own = tasks()[key][:2]
    out = {domain(r["website"]) for r in load() if (r["region"], r["foundBy"]) != own}
    try:
        with open(MAP, encoding="utf-8") as f:
            out |= {domain(s["website"]) for s in json.load(f)["startups"] if s.get("website")}
    except (OSError, ValueError):
        pass
    return out


def usable(row):
    """Leaves out finds from blocked sites and repairs umlauts that a wrong console encoding destroyed."""
    if not row.get("website") or BLOCKED.search(domain(row["website"])) or STORE.search(domain(row["website"])) \
            or "\ufffd" in row["name"]:
        return False
    if row["source"] and BLOCKED.search(domain(row["source"])) or row["pitch"].strip(" .").lower() in JUNK:
        return False
    if "\ufffd" in row["city"]:
        pattern = re.escape(row["city"]).replace("\ufffd", ".")
        row["city"] = next((c for c in CENTRES + SCENES + CITIES if re.fullmatch(pattern, c)), "")
    if "\ufffd" in row["pitch"]:
        row["pitch"] = ""                           # the map then shows the description of the website
    return True


def read_task(key):
    try:
        with open(_path(key, "csv"), encoding="utf-8", newline="") as f:
            return [r for r in csv.DictReader(f) if usable(r)]
    except FileNotFoundError:
        return []


def decode(data):
    """Console input: UTF-8 from Git Bash, the Windows code page from other shells."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def save_finds(key, lines):
    """Appends the finds to the task's file. Returns (saved, lines that could not be used)."""
    if key not in tasks():
        raise SystemExit(f"unknown task: {key}")
    os.makedirs(INBOX, exist_ok=True)
    known, new, bad = {domain(r["website"]) for r in read_task(key)}, [], []
    for line in lines:
        if not line.strip():
            continue
        row = parse(line, key)
        if row is None:
            bad.append(line.strip())
        elif domain(row["website"]) not in known:
            known.add(domain(row["website"]))
            new.append(row)
    path = _path(key, "csv")
    fresh = not os.path.exists(path)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        if fresh:
            w.writeheader()
        w.writerows(new)
    if os.path.exists(_path(key, "claim")):
        os.utime(_path(key, "claim"))               # still at work
    return len(new), bad


def load():
    if not os.path.exists(FOUND):
        return []
    with open(FOUND, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def merge(rows, new):
    """Adds new finds, matched by website domain. Known ones only gain missing fields and the way they were found."""
    index = {domain(r["website"]): r for r in rows}
    for n in new:
        old = index.get(domain(n["website"]))
        if old is None:
            index[domain(n["website"])] = n
            rows.append(n)
            continue
        for k in HEADER:
            old[k] = old.get(k) or n[k]
        old["foundBy"] = " ".join(sorted(set(old["foundBy"].split()) | set(n["foundBy"].split())))
    return rows


def collect():
    """All task files -> scouted.csv. One at a time, several scouts may finish at once."""
    os.makedirs(INBOX, exist_ok=True)
    lock = os.path.join(INBOX, "collect.lock")
    for _ in range(100):
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except OSError:
            if os.path.exists(lock) and time.time() - os.path.getmtime(lock) > 60:
                os.remove(lock)
            time.sleep(0.2)
    else:
        raise SystemExit("scouted.csv is locked, try again")
    try:
        rows = [r for r in load() if usable(r)]
        for key in tasks():
            merge(rows, read_task(key))
        part = FOUND + ".part"
        with open(part, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=HEADER, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        for attempt in range(20):                   # Windows: a virus scanner may hold the file for a moment
            try:
                os.replace(part, FOUND)
                break
            except OSError:
                if attempt == 19:
                    raise
                time.sleep(0.3)
        return rows
    finally:
        os.remove(lock)


def coverage(rows, region):
    """(found, estimated total) for a region, Chao2 over the three ways. Rough: only three samples."""
    n = [len(set(r["foundBy"].split()) & set(WAYS)) for r in rows if r["region"] == region]
    f1, f2, k = n.count(1), n.count(2), len(WAYS)
    return len(n), round(len(n) + (k - 1) / k * (f1 * f1 / (2 * f2) if f2 else f1 * (f1 - 1) / 2))


def candidates():
    """The finds as pipeline candidates."""
    return [{"name": r["name"], "website": r["website"], "city": r["city"], "pitch": r["pitch"],
             "foundedYear": int(r["foundedYear"]) if r["foundedYear"] else None,
             "sectorHint": r["sector"] if r["sector"] not in ("", "Sonstige") else None,
             "source": {"name": SOURCE, "url": r["source"]}} for r in load()]


# ---------- pages ----------

def page(url, start=0, size=9000):
    """Text and links of a web page. Never opens blocked sites and respects robots.txt."""
    if BLOCKED.search(domain(url)):
        return "BLOCKED: this site must not be used."
    final, status, markup = get(url, max_age_days=14)
    if status != 200 or not markup or "\x00" in markup:
        return f"NOT READABLE (status {status}, 0 = no answer or forbidden by robots.txt). Use another source."
    text, own, ext, inner = page_text(markup), domain(final), {}, {}
    for href, label in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', markup, re.S | re.I):
        u = urllib.parse.urljoin(final, html.unescape(href)).split("?utm")[0]
        if not u.startswith("http") or BLOCKED.search(domain(u)):
            continue
        label = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", label))).strip()[:50]
        (inner if domain(u) == own else ext).setdefault(u, label)
    out = [f"{final}\n", text[start:start + size]]
    if len(text) > start + size:
        out.append(f"\n[... {len(text)} characters in total, continue with: page <url> {start + size}]")
    if not start:
        if len(text) < 300:
            out.append("\n[hardly any text: this page needs JavaScript, use another source]")
        out.append("\nLINKS TO OTHER SITES:\n" + "\n".join(f"{b} -> {u}" for u, b in list(ext.items())[:150]))
        out.append("\nLINKS ON THIS SITE:\n" + "\n".join(f"{b} -> {u}" for u, b in list(inner.items())[:70]))
    return "\n".join(out)


def status(log=print):
    states, rows = {k: _state(k) for k in tasks()}, load()
    count = lambda s: sum(v == s for v in states.values())
    log(f"{count('done')} of {len(states)} tasks done, {count('running')} running, {count('open')} open; "
        f"{len(rows)} startups in scouted.csv")
    for c in CENTRES + SCENES + CITIES + ['Münster'] + list(REGIONS) + [STATE]:
        keys = [k for k, t in tasks().items() if t[0] == c]
        if any(states[k] != "open" for k in keys):
            found, total = coverage(rows, c)
            full = all(states[k] == "done" for k in keys) and len(keys) > 1
            log(f"  {c}: {sum(states[k] == 'done' for k in keys)}/{len(keys)} tasks, {sum(r['region'] == c for r in rows)} startups"
                + (f", roughly {total} estimated" if full else ""))


def main(args):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cmd, rest = (args[0] if args else ""), args[1:]
    if cmd == "status":
        status()
    elif cmd == "next":
        key = claim(" ".join(rest) or None)
        print(instructions(key) if key else "NO OPEN TASK. You are finished.")
    elif cmd == "page" and rest:
        print(page(rest[0], int(rest[1]) if len(rest) > 1 else 0))
    elif cmd == "save" and rest:
        n, bad = save_finds(rest[0], decode(sys.stdin.buffer.read()).splitlines())
        mine = {domain(r["website"]) for r in read_task(rest[0])}
        print(f"{n} saved, {len(mine)} in this task, {len(mine - known_domains(rest[0]))} of them not known before")
        for line in bad:
            print("NOT SAVED (need: name | website | city | year | sector | pitch | source; no blocked site as source):", line[:120])
    elif cmd == "done" and rest and rest[0] in tasks():
        collect()
        with open(_path(rest[0], "done"), "w", encoding="utf-8") as f:
            f.write(dt.datetime.now().isoformat(timespec="minutes"))
        print(f"{rest[0]} done with {len(read_task(rest[0]))} startups")
    elif cmd == "collect":
        print(f"{len(collect())} startups in scouted.csv")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
