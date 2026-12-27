"""Discovery: where candidate startups come from.

Every source returns a list of dicts with at least: name, website (may be None), city (may be ''),
plus optional pitch, industry, foundedYear, source {name, url}.
Add new portfolio pages here (accelerators, VCs, hubs, event exhibitor lists).
"""
import html
import json
import re

from http_util import get

# Used by --region nrw to skip profile fetches outside NRW; the final check uses the geocoded address.
NRW_HINT = re.compile(
    r"köln|cologne|düsseldorf|dusseldorf|aachen|bonn|essen|dortmund|bochum|duisburg|münster|munster|"
    r"bielefeld|wuppertal|gelsenkirchen|mönchengladbach|krefeld|oberhausen|hagen|hamm|mülheim|leverkusen|"
    r"solingen|herne|neuss|paderborn|bottrop|recklinghausen|remscheid|bergisch|siegen|gütersloh|witten|"
    r"iserlohn|lünen|marl|velbert|minden|ratingen|hürth|troisdorf|kerpen|frechen|pulheim|dormagen|"
    r"hilden|langenfeld|bergheim|brühl|euskirchen|siegburg|sankt augustin|königswinter|meerbusch|"
    r"kaarst|grevenbroich|viersen|moers|wesel|kleve|borken|bocholt|coesfeld|steinfurt|rheine|warendorf|"
    r"ahlen|greven|emsdetten|ibbenbüren|lippstadt|soest|arnsberg|unna|schwerte|detmold|herford|lemgo|"
    r"bad oeynhausen|höxter|olpe|lüdenscheid|gummersbach|wermelskirchen|haan|erkrath|mettmann|"
    r"monheim|dinslaken|dorsten|gladbeck|castrop|herten|datteln|haltern|kamen|bergkamen|nrw|"
    r"nordrhein|rheinland|ruhr|münsterland|owl",
    re.I,
)


def vcm():
    """Startups listed by the Venture Club Münster itself (members and spin-offs)."""
    url = "https://www.ventureclub.ms/startups/"
    _, status, text = get(url, max_age_days=1)
    out = []
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, re.S):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for node in data.get("@graph", [data]):
            if node.get("@type") != "ItemList":
                continue
            for item in node.get("itemListElement", []):
                org = item.get("item", {})
                if org.get("url"):
                    out.append({
                        "name": org["name"], "website": org["url"], "city": "",
                        "source": {"name": "Venture Club Münster", "url": url},
                    })
    return out


def startplatz():
    """STARTPLATZ (Köln/Düsseldorf) startup directory. The page embeds all entries as JSON;
    the website is only on the profile page, so profiles are fetched for NRW entries only."""
    base = "https://www.startplatz.de"
    _, status, text = get(base + "/startups", max_age_days=1)
    start = text.find('[{"id":')
    if start < 0:
        return []
    entries, _ = json.JSONDecoder().raw_decode(text, start)
    out = []
    for e in entries:
        city = (e.get("city") or "").replace("Cologne", "Köln").replace("Munich", "München").split(",")[0].strip()
        # entries abroad (Tel Aviv, Zürich, ...) drop out later because geocoding only searches Germany
        profile = base + e["url"]
        _, st, page = get(profile, max_age_days=30)
        website = None
        if st == 200:
            # the external website is the first link that does not point to startplatz or social media
            for href in re.findall(r'href="(https?://[^"]+)"[^>]*>[^<]*↗', page) or re.findall(r'href="(https?://[^"]+)"', page):
                host = re.sub(r"^https?://(www\.)?", "", href).split("/")[0]
                if not re.search(r"startplatz|rheinlandpitch|google|facebook|instagram|linkedin|youtube|twitter|x\.com|cloudinary|no-website", host):
                    website = html.unescape(href)
                    break
        out.append({
            "name": html.unescape(e["name"]).strip(), "website": website, "city": city,
            "pitch": html.unescape(e.get("pitch") or ""), "industry": e.get("industry") or "",
            "branche": e.get("branche") or "", "foundedYear": e.get("year"),
            "source": {"name": "STARTPLATZ", "url": profile},
        })
    return out


def seeds():
    """Hand-maintained list (pipeline/seeds.csv): VCM contacts, event exhibitors, anything without a page."""
    import csv
    import os
    path = os.path.join(os.path.dirname(__file__), "seeds.csv")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(r for r in f if not r.startswith("#")))
    return [{"name": r["name"].strip(), "website": r["website"].strip() or None, "city": r.get("city", "").strip(),
             "pitch": r.get("pitch", "").strip(), "source": {"name": r.get("source", "").strip() or "VCM", "url": ""}}
            for r in rows if r.get("name")]


def startupradar_names():
    """Startup-Radar (weekly DACH newsletter by deutsche-startups.de). The free RSS teaser lists about
    ten names per issue; they are looked up in the register by openregister.resolve_names()."""
    _, status, xml = get("https://startupradar.substack.com/feed", max_age_days=1, accept="application/rss+xml")
    out = []
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
        link = re.search(r"<link>(.*?)</link>", item)
        body = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", item))
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))
        m = re.search(r"Schnelldurchlauf:\s*(.*?)(?:…|\.\.\.|Read more|Lesen Sie)", text)
        if not m:
            continue
        names = [n.strip() for n in m.group(1).split(",")]
        if names and text[m.end(1):m.end(1) + 3] in ("…", "...") or text[m.end(1):m.end(1) + 1] == "…":
            names = names[:-1]          # last name is cut off by the teaser ("The…")
        url = link.group(1).strip() if link else "https://startupradar.substack.com"
        out += [{"name": n, "url": url} for n in names if 1 < len(n) < 60]
    return out


HTGF_SECTOR = {
    "digital-health": "Gesundheit & Bio", "medical-technology": "Gesundheit & Bio", "diagnostic": "Gesundheit & Bio",
    "industrial-biotech": "Gesundheit & Bio", "cardiology": "Gesundheit & Bio", "rehabilitation": "Gesundheit & Bio",
    "energy": "Klima & Energie", "circular-economy": "Klima & Energie", "mobility": "Mobilität & Logistik",
    "new-space": "Industrie & Hardware", "robotics": "Industrie & Hardware", "semiconductors": "Industrie & Hardware",
    "sensor-tech": "Industrie & Hardware", "optics-photonics": "Industrie & Hardware", "advanced-materials": "Industrie & Hardware",
    "artificial-intelligence": "KI & Daten", "big-data": "KI & Daten", "edtech": "Bildung & HR",
    "proptech": "Immobilien & Bau", "agriculture": "Konsum & Food", "fintech": "Fintech & Insurtech",
}


def htgf():
    """High-Tech Gründerfonds portfolio (~500 companies) via the website's public WordPress API.
    The company website is on the profile page."""
    out, page = [], 1
    while True:
        api = f"https://www.htgf.de/wp-json/wp/v2/portfolio?per_page=100&page={page}&lang=de&_fields=title,link,class_list,yoast_head_json"
        final, status, text = get(api, max_age_days=7, accept="application/json")
        try:
            items = json.loads(text) if status == 200 else []
        except ValueError:
            items = []
        if not items:
            break
        for it in items:
            if "/en/" in it.get("link", ""):
                continue
            classes = " ".join(it.get("class_list", []))
            sector = next((s for k, s in HTGF_SECTOR.items() if k in classes), None)
            _, st, prof = get(it["link"], max_age_days=30)
            website = None
            for href in re.findall(r'href="(https?://[^"]+)"', prof):
                host = re.sub(r"^https?://(www\.)?", "", href).split("/")[0]
                if not re.search(r"htgf|linkedin|facebook|instagram|youtube|twitter|x\.com|xing|google|wordpress|w\.org|vimeo", host):
                    website = html.unescape(href)
                    break
            out.append({
                "name": html.unescape(it["title"]["rendered"]).strip(), "website": website, "city": "",
                # HTGF descriptions end in "✓ Teil der #HTGFFamily ✓ HTGF Manager: <name>": keep only the first part
                "pitch": html.unescape((it.get("yoast_head_json") or {}).get("description") or "").split("✓")[0].split("HTGF Manager")[0].strip(" |"),
                "sectorHint": sector, "source": {"name": "High-Tech Gründerfonds", "url": it["link"]},
            })
        page += 1
    return out


def cordis_eic():
    """German SMEs funded by the EIC (EU Horizon Europe) from the CORDIS open-data download.
    Location comes with the data, so these need no website to be placed on the map."""
    import csv
    import io
    import zipfile
    from http_util import download
    path = download("https://cordis.europa.eu/data/cordis-HORIZONprojects-csv.zip", max_age_days=30)
    if not path:
        return []
    csv.field_size_limit(10 ** 8)
    z = zipfile.ZipFile(path)
    read = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), encoding="utf-8", errors="replace"), delimiter=";")
    projects = {p["id"]: p for p in read("project.csv") if p["fundingScheme"].startswith("HORIZON-EIC")}
    out = {}
    for o in read("organization.csv"):
        p = projects.get(o["projectID"])
        if not p or o["country"] != "DE" or o["SME"] != "true" or o["activityType"] != "PRC":
            continue
        lat, _, lng = (o.get("geolocation") or "").partition(",")
        c = out.setdefault(o["organisationID"], {
            "name": o["name"].title().replace(" Gmbh", " GmbH").replace(" Ag", " AG").replace(" Ug", " UG"),
            "website": o["organizationURL"] or None, "city": o["city"].title(),
            "geoHint": {"lat": float(lat), "lng": float(lng), "precision": "address", "city": o["city"].title(),
                        "plz": (re.findall(r"\b\d{5}\b", o.get("postCode") or "") or [""])[0], "state": ""} if lat and lng else None,
            "pitch": p["title"], "funding": [],
            "source": {"name": "EU-Förderung (EIC, CORDIS)", "url": f"https://cordis.europa.eu/project/id/{p['id']}"},
        })
        amount = float((o.get("ecContribution") or "0").replace(",", ".") or 0)
        c["funding"].append({"kind": "EU-Förderung", "amountEUR": round(amount), "date": p["startDate"],
                             "title": f"EIC: {p['acronym']}", "url": f"https://cordis.europa.eu/project/id/{p['id']}"})
    return list(out.values())


def news_signals(pages=10):
    """deutsche-startups.de main feed (free teasers). Returns (deals, names):
    deals  [{name, amountEUR, date, title, url}] from "+++ X sammelt 5 Millionen ein +++" lines
    names  [{name, url}] from "#Brandneu - 5 neue Startups: A, B, C" (looked up in the register)."""
    import email.utils
    verbs = r"(?:sammelt|erhält|bekommt|kassiert|holt sich|holt|streicht|sichert sich|fährt|bekommt weitere|erhält weitere)"
    pat = re.compile(r"^(.{2,60}?)\s+" + verbs + r"\s+(?:(?:rund|knapp|über|mehr als|weitere|noch einmal|fast)\s+)?"
                     r"([\d.,]+)\s*(Millionen|Mio\.?|Milliarden?|Mrd\.?)")
    deals, names, seen = [], [], set()
    for page in range(1, pages + 1):
        url = "https://www.deutsche-startups.de/feed/" + (f"?paged={page}" if page > 1 else "")
        _, status, xml = get(url, max_age_days=1 if page <= 2 else 14, accept="application/rss+xml")
        items = re.findall(r"<item>(.*?)</item>", xml or "", re.S)
        if not items:
            break
        for it in items:
            link = (re.search(r"<link>(.*?)</link>", it) or [None, ""])[1].strip()
            date = re.search(r"<pubDate>(.*?)</pubDate>", it)
            day = email.utils.parsedate_to_datetime(date.group(1)).date().isoformat() if date else None
            title = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", (re.search(r"<title>(.*?)</title>", it, re.S) or [None, ""])[1]))
            desc = re.search(r"<description>(.*?)</description>", it, re.S)
            text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<!\[CDATA\[|\]\]>", "", desc.group(1) if desc else ""))))
            m = re.search(r"#Brandneu\s*[-–]\s*\d+ neue Startups:\s*(.+)$", title)
            if m:
                names += [{"name": n.strip(), "url": link} for n in m.group(1).split(",") if 1 < len(n.strip()) < 60]
            for part in re.split(r"\+\+\+| – | - ", title + " +++ " + text):
                d = pat.search(part.strip())
                if d:
                    num = float(d.group(2).replace(".", "").replace(",", "."))
                    amount = round(num * (1e9 if d.group(3).startswith(("Milliard", "Mrd")) else 1e6))
                    name = re.sub(r"^#\w+\s*", "", d.group(1)).strip(" #:")
                    if (name.lower(), amount) not in seen:
                        seen.add((name.lower(), amount))
                        deals.append({"name": name, "amountEUR": amount, "date": day, "title": part.strip()[:140], "url": link})
    return deals, names


def submissions():
    """Self-entries: founders fill in the GitHub issue form "Startup eintragen"; a member checks the entry
    and adds the label "freigegeben". Repo from SM_REPO or, inside GitHub Actions, GITHUB_REPOSITORY."""
    import os
    repo = os.environ.get("SM_REPO") or os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        return []
    url = f"https://api.github.com/repos/{repo}/issues?labels=freigegeben&state=all&per_page=100"
    _, status, text = get(url, max_age_days=0, respect_robots=False, accept="application/vnd.github+json")
    try:
        issues = json.loads(text) if status == 200 else []
    except ValueError:
        issues = []
    out = []
    for it in issues:
        fields = dict(re.findall(r"### ([^\n]+)\n+(.*?)(?=\n### |\Z)", it.get("body") or "", re.S))
        val = lambda k: next((v.strip() for f, v in fields.items() if f.strip().lower().startswith(k)), "")
        name, website = val("name"), val("website")
        if not name or website in ("", "_No response_"):
            continue
        out.append({"name": name, "website": website, "city": val("ort").replace("_No response_", ""),
                    "pitch": val("kurz").replace("_No response_", ""),
                    "source": {"name": "Selbsteintrag", "url": it.get("html_url", "")}})
    return out


SOURCES = {"vcm": vcm, "startplatz": startplatz, "htgf": htgf, "cordis_eic": cordis_eic, "seeds": seeds}
