"""Verification and enrichment: website alive, Impressum (legal name, register, address), geocoding, sector."""
import datetime
import html
import re
import urllib.parse

from http_util import get, get_json

# ---------- text helpers ----------

def page_text(markup):
    markup = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", markup, flags=re.S | re.I)
    markup = re.sub(r"<br\s*/?>|</(p|div|li|h\d|tr|address|span)>", "\n", markup, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", markup))
    text = text.replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in text.splitlines()]
    return "\n".join(l for l in lines if l)


def meta_description(markup):
    m = re.search(r'<meta[^>]+(?:name|property)="(?:og:)?description"[^>]+content="([^"]*)"', markup, re.I)
    return html.unescape(m.group(1)).strip() if m else ""


# ---------- founding year ----------

_Y = r"(?P<y>(?:19|20)\d\d)"
FOUNDED = [re.compile(p, re.I) for p in (
    r"\b(?:gegründet|gründung|gründungsjahr|founded|established|incorporated)(?:\s+(?:im|in|jahre?|the|year|of|wurde|anfang|mitte|ende|"
    r"januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember|"
    r"january|february|march|may|june|july|october|december)|\s*:)*\s+" + _Y + r"\b",
    r"\b(?:im jahre?|in|anfang|mitte|ende|seit|wurden?)\s+" + _Y + r"\s+(?:in\s+[A-ZÄÖÜ][\wäöüß.\-]+\s+)?(?:gegründet|founded)",
    r"\b(?:ein|eine|das|die|der)\s+(?:im jahre?\s+)?" + _Y + r"\s+(?:in\s+[A-ZÄÖÜ][\wäöüß.\-]+\s+)?gegründet",
)]


def founding_year(*texts):
    """The year a company says it was founded in, or None. Only when the texts name exactly one such year:
    pages about investors, partners or several companies name more than one."""
    this_year = datetime.date.today().year
    years = {int(m["y"]) for t in texts if t for rx in FOUNDED for m in rx.finditer(t)}
    years = {y for y in years if 1850 <= y <= this_year}
    return years.pop() if len(years) == 1 else None


# ---------- Impressum ----------

IMPRESSUM_LINK = re.compile(r"impressum|imprint|legal[-_ ]?notice|rechtliche|site[-_ ]?notice", re.I)


def find_impressum(home_url, home_markup):
    """Return (url, text) of the Impressum page, or (None, '')."""
    candidates = []
    for href, label in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', home_markup, re.S | re.I):
        if IMPRESSUM_LINK.search(href) or IMPRESSUM_LINK.search(re.sub(r"<[^>]+>", "", label)):
            candidates.append(urllib.parse.urljoin(home_url, html.unescape(href)))
    root = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(home_url))
    candidates += [root + p for p in ("/impressum", "/imprint", "/de/impressum", "/legal-notice")]
    seen = set()
    for url in candidates:
        if url in seen or not url.startswith("http"):
            continue
        seen.add(url)
        final, status, markup = get(url, min_interval=1.0, max_age_days=14)
        if status == 200 and markup:
            text = page_text(markup)
            if re.search(r"\b\d{5}\b", text) and re.search(r"impressum|imprint|angaben gem|§\s*5|verantwortlich|register", text, re.I):
                return final, text
    return None, ""


LEGAL_FORM = r"(?:GmbH\s*&\s*Co\.\s*KG|gGmbH|GmbH|UG\s*\(haftungsbeschränkt\)|UG|AG|SE|eG|KG)"
RE_LEGAL = re.compile(r"([A-Z0-9ÄÖÜ][\w&.\-+'’ ÄÖÜäöüß]{1,60}?\s" + LEGAL_FORM + r")(?![\w])")
RE_REG = re.compile(r"\b(HRB|HRA|GnR|PR|VR)\s*[:.]?\s*(?:Nr\.?\s*)?(\d{1,6}(?:\s?[A-Z]{1,2}\b)?)")
RE_COURT = re.compile(r"(?:Amtsgericht|Registergericht|AG)\s*[:,]?\s*(?:Amtsgericht\s+)?"
                      r"([A-ZÄÖÜ][a-zäöüß]+(?:[- ](?:am|an der|im|\(?[A-ZÄÖÜ][a-zäöüß]+\)?))?)")
# PLZ + city on the same line. Multi-word cities only for "Frankfurt am Main", "Bad Homburg", "Bergisch Gladbach" etc.,
# so the next word ("Deutschland", "Telefon", ...) is never taken as part of the city.
RE_PLZ = re.compile(r"(?<!\d)(?:D-[ \t]?)?(\d{5})[ \t]+((?:(?:Bad|Sankt|St\.|Bergisch|Neu|Hansestadt|Lutherstadt)[ \t])?"
                    r"[A-ZÄÖÜ][A-Za-zÄÖÜäöüß.\-]+(?:[ \t](?:am|an der|im|ob der|a\.[ \t]?d\.|in)[ \t][A-ZÄÖÜ][a-zäöüß.\-]+)?)")
RE_STREET = re.compile(r"([A-ZÄÖÜ][A-Za-zÄÖÜäöüß.\-]+(?:[ \-][A-Za-zÄÖÜäöüß.\-]+){0,3}\s\d{1,4}\s?[a-zA-Z]?(?:\s?[-–]\s?\d{1,4}[a-z]?)?)\s*[,\n]?\s*$")


# RE_LEGAL also catches text in front of the name: "Kontrolle. Die X GmbH", "Zustimmung der X GmbH",
# "© 2017 - 2026 X GmbH", "all rights reserved by X GmbH". clean_legal() cuts that off, but only where the
# words in front are clearly not part of the name ("Haus der Zukunft GmbH", "2020 Capital GmbH" stay whole).

# Abbreviations that end in a full stop without ending a sentence
ABBREVIATIONS = {"prof", "gebr", "dipl", "ing", "ges", "inh", "verw", "med", "nat", "phil", "jur", "tech", "allg", "vgl", "bzw", "str"}
# Words that, right before "der/die/by/von ...", mean the company name starts after the article
LEAD_WORDS = set("""
    zustimmung genehmigung impressum imprint copyright marke marken unionsmarke produktmarke bildmarke warenzeichen kennzeichen
    angebot angebote angeboten web-angebote inhalt inhalte website webseite webseiten internetseite internetseiten internet-seiten
    internetauftritt plattform portal produkt produkte service kundenservice eigentum registernummer handelsregister
    geschäftsführer geschäftsführung geschäftsleitung geschäftsbetrieb vertreter verantwortlicher betreiber anbieter mitarbeiter
    vorstandsmitglied aufsichtsratsvorsitzender tochtergesellschaft rechtsnachfolgerin mehrheitsgesellschafterin gründung
    grundsatzerklärung datenschutzerklärung haftung haftungsdach vermittler newsletter kontaktdaten kontaktdatenblatt
    firmeninformationen hinweise anschrift einfluss kontrolle nutzung interessen fahrlässigkeit verantwortungsbereiches auftrag
    social-media-profile social-media-auftritte
    ist sind wird werden kann darf bietet übernimmt erklärt verarbeitet betrieben
    für über bei mit von durch gegen auf unter an zwischen weder
    reserved powered provided operated issued owned trademark behalf offerings
""".split())
JOINERS = {"für", "und", "and", "of", "for", "the", "der", "die", "des", "den", "dem", "by", "von"}
RE_ARTICLE = re.compile(r"(?<!\S)(?:der|die|des|den|dem|by|von|of)\s+")
RE_YEARS = re.compile(r"^(?:19|20)\d\d(\s*-\s*(?:19|20)\d\d)?\s+")
RE_COPYRIGHT = re.compile(r"(?:©|\(c\)|copyright)[^\n]{0,15}$", re.I)
RE_NO_NAME = re.compile(r"(?:^|\s)(?:[Dd](?:er|ie|as|es|en|em)|by|von|of)\s+" + LEGAL_FORM + r"$|^" + LEGAL_FORM + r"$")


def _squash(s):
    return re.sub(r"\s+", " ", s).strip(" ,.-©")


def _is_lead(lead):
    """Is this text in front of an article a lead-in (True) or the start of a company name (False)?"""
    words = lead.lower().split()
    if not words or re.fullmatch(r"(?:copyright)?[\d\s\-]*", lead, re.I):   # "2020 - 2026 by X"
        return True
    plain = [w for w in lead.split() if w.isalpha() and w.islower() and w not in JOINERS]
    return words[-1].strip(".,") in LEAD_WORDS or len(plain) >= 2   # two ordinary lowercase words: a sentence


# Only the tail of a name was caught: "Beep! Technologies GmbH" -> "Technologies GmbH"
RE_HALF_NAME = re.compile(r"(?:technologies|technology|software|solutions|systems|group|labs|ai|digital|services|holding)\s+"
                          r"(?:gmbh|ug|ag|se|kg)\b", re.I)


def clean_legal(name, before="", text=""):
    """Company name without the text in front of it, or None if no name is left.
    before: the characters right before the match; text: the whole page. Both only help to decide."""
    name = _squash(name)
    lines = {_squash(l) for l in text.splitlines()}

    def cut(rest):
        nonlocal name
        rest = _squash(rest)
        if rest != name and not RE_NO_NAME.search(rest):
            name = rest

    for m in reversed(list(re.finditer(r"([A-Za-zÄÖÜäöüß]{3,})[.:;]\s+", name))):
        if m.group(1)[-3:].islower() and m.group(1).lower() not in ABBREVIATIONS:
            cut(name[m.end():])
            break
    for m in reversed(list(RE_ARTICLE.finditer(name))):
        if _is_lead(name[:m.start()]):
            cut(name[m.end():])
            break
    cut(re.sub(r"^.*?\b[Dd]as Unternehmen\s+", "", name))
    own_copyright = re.match(r"^Copyright\b", name)
    cut(re.sub(r"^(?:Copyright|Impressum|Imprint)\b\s*[-:]?\s*", "", name))
    if name not in lines:                                  # "Die Digitalisten GmbH" on a line of its own is the name
        cut(re.sub(r"^(?:Die|Der|Das)\s+", "", name))
    years = RE_YEARS.match(name)
    if years:
        rest = name[years.end():]
        alone = re.search(r"(?<!\d\d\d\d )(?<!\w)" + re.escape(rest), re.sub(r"\s+", " ", text))
        if years.group(1) or own_copyright or RE_COPYRIGHT.search(before) or alone:
            cut(rest)
    return None if RE_NO_NAME.search(name) or RE_HALF_NAME.match(name) else name


def _compact(s):
    s = s.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]", "", s)


def best_legal_name(text, site=""):
    """The site owner's legal name. An Impressum also names agencies, hosters and parent companies, so the name
    that fits the site's domain wins, then the most frequent one (spellings that differ only in case count
    together). Ties: a name that other matches only extend to the left ("4 Animals X GmbH" / "X GmbH"),
    then the first. Same input, same result."""
    groups = {}
    for i, m in enumerate(RE_LEGAL.finditer(text)):
        name = clean_legal(m.group(1), text[max(0, m.start() - 30): m.start()], text)
        if not name:
            continue
        g = groups.setdefault(name.lower(), {"n": 0, "first": i, "spell": {}})
        g["n"] += 1
        sp = g["spell"].setdefault(name, [0, i])
        sp[0] += 1
    if not groups:
        return None
    label = _compact((domain(site).split(".")[-2:] or [""])[0]) if site else ""

    def fits(low):
        """2: name is the domain, 1: one contains the other, 0: unrelated"""
        base = _compact(re.sub(r"\s" + LEGAL_FORM + r"$", "", low, flags=re.I))
        if base == label:
            return 2
        return int(min(len(base), len(label)) >= 4 and (base in label or label in base))

    low = min(groups, key=lambda k: (-fits(k), -groups[k]["n"],
                                     not any(o.endswith(" " + k) for o in groups), groups[k]["first"]))
    spell = groups[low]["spell"]
    return min(spell, key=lambda s: (-spell[s][0], spell[s][1]))


def parse_impressum(text, site=""):
    info = {}
    name = best_legal_name(text, site)
    if name:
        info["legalName"] = name
    reg = RE_REG.search(text)
    if reg:
        info["registerNumber"] = f"{reg.group(1)} {reg.group(2).strip()}"
        court = RE_COURT.search(text[max(0, reg.start() - 160): reg.end() + 160])
        if court:
            info["registerCourt"] = "Amtsgericht " + court.group(1).strip()
    for m in RE_PLZ.finditer(text):
        before = text[max(0, m.start() - 90): m.start()]
        street = RE_STREET.search(before)
        if street or "plz" not in info:
            info.update({"plz": m.group(1), "city": m.group(2).strip(" ,.")})
            if street:
                info["street"] = street.group(1).strip()
                break
    return info


# ---------- website ----------

def check_website(url):
    """Fetch the homepage; returns dict with alive flag, final url, description and Impressum data."""
    if not url:
        return {"alive": False}
    if not url.startswith("http"):
        url = "https://" + url
    final, status, markup = get(url, min_interval=1.0, max_age_days=7)
    if status != 200 or len(markup) < 300:
        return {"alive": False, "httpStatus": status}
    out = {"alive": True, "website": final, "description": meta_description(markup)}
    imp_url, imp_text = find_impressum(final, markup)
    if imp_url:
        out["impressumUrl"] = imp_url
        out.update(parse_impressum(imp_text, final))
    return out


def domain(url):
    return re.sub(r"^www\.", "", urllib.parse.urlsplit(url if "//" in url else "//" + url).netloc.lower())


# ---------- geocoding (OpenStreetMap Nominatim, max 1 request per second) ----------

NOMINATIM = "https://nominatim.openstreetmap.org/search"


def geocode(street=None, plz=None, city=None):
    """Returns {lat, lng, city, state, precision} or None. precision: 'address' | 'plz' | 'city'."""
    tries = []
    if street and (plz or city):
        tries.append(({"street": street, "postalcode": plz or "", "city": city or ""}, "address"))
    if plz:
        tries.append(({"postalcode": plz, "city": city or ""}, "plz"))
    if city:
        tries.append(({"city": city}, "city"))
    for params, precision in tries:
        q = {k: v for k, v in params.items() if v}
        q.update({"country": "de", "format": "jsonv2", "addressdetails": 1, "limit": 1})
        res = get_json(NOMINATIM + "?" + urllib.parse.urlencode(q), min_interval=1.1,
                       max_age_days=365, respect_robots=False)
        if res:
            a = res[0].get("address", {})
            place = a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or city
            return {
                "lat": float(res[0]["lat"]), "lng": float(res[0]["lon"]), "precision": precision, "city": place,
                "state": a.get("state") or (place if place in ("Berlin", "Hamburg") else ""),    # city states
            }
    return None


def _near(a, b):
    return abs(a["lat"] - b["lat"]) < 0.3 and abs(a["lng"] - b["lng"]) < 0.5       # ~35 km


def name_place(hint):
    """City, state and pin for a source that ships coordinates (CORDIS). Its city names lack umlauts and some of its
    coordinates are simply wrong, so the postcode decides: 15236 "Frankfurt" is Frankfurt (Oder). City name and
    coordinates only count when they are near the postcode."""
    place = geocode(plz=hint.get("plz"), city=hint.get("city"))
    by_plz = geocode(plz=hint["plz"]) if hint.get("plz") else None
    if by_plz and not (place and _near(place, by_plz)):
        place = by_plz
    if not place:
        return hint
    if _near(place, hint):
        place = {**place, "lat": hint["lat"], "lng": hint["lng"], "precision": hint["precision"]}
    return {**place, "city": place["city"] or hint.get("city")}


# ---------- sector ----------
# Rough sectors; sectors.py turns them into the finer categories on the map. A specific source category wins (STARTPLATZ "branche");
# otherwise the first matching keyword rule. Word boundaries matter: "bank" must not hit "Datenbank".
SECTORS = ["KI & Daten", "Software & SaaS", "Fintech & Insurtech", "Gesundheit & Bio", "Klima & Energie",
           "Mobilität & Logistik", "Industrie & Hardware", "Konsum & Food", "Bildung & HR", "Immobilien & Bau", "Sonstige"]
BRANCHE = {
    "Fintech, Legal & Versicherung": "Fintech & Insurtech",
    "Health & Life Science": "Gesundheit & Bio",
    "Mobilität & Logistik": "Mobilität & Logistik",
    "Bildung & HR": "Bildung & HR",
    "Immobilien": "Immobilien & Bau",
    "Handel & Konsum": "Konsum & Food",
    "Medien, Mode & Sport": "Konsum & Food",
}
SECTOR_RULES = [
    ("Fintech & Insurtech", r"fintech|insurtech|legal ?tech|\bbank(ing)?\b|neobank|\bpayments?\b|zahlungs(verkehr|lösung|abwicklung|dienst)|"
                            r"versicherung|insurance|geldanlage|vermögensverwaltung|\bbroker|trading|\baktien|\betfs?\b|krypto|crypto|"
                            r"blockchain|web3|\bkredit|lending|buchhaltung|accounting|steuererklärung|steuerberat|\btax(es)?\b|"
                            r"rechtsberatung|\bjurist|kanzlei|financial|\bfinance\b|finanzplanung"),
    ("Gesundheit & Bio", r"health|gesundheit|medizin|medical|klinik|clinic|pflege|therap|patient|\barzt|ärzt|arztpraxis|biotech|"
                         r"pharma|life science|diagnos|psycholog|mental|fitness|wellbeing|ernährungsberatung"),
    ("Klima & Energie", r"klima|climate|energie|energy|solar|photovolt|wärmepumpe|heizung|batter|wasserstoff|hydrogen|\bco2|carbon|"
                        r"nachhaltig|sustainab|recycl|circular|kreislauf|cleantech|greentech|emission|ladeinfrastruktur|charging"),
    ("Mobilität & Logistik", r"mobilit|logisti|transport|fahrzeug|vehicle|e-?bikes?|\bautos?\b|automobil|carsharing|flotte|\bfleet|"
                             r"lieferung|delivery|versand|shipping|\bparken|parking|drohne|drone|\bbahn\b|\brail|spedition|fracht"),
    ("Immobilien & Bau", r"immobilie|real estate|proptech|\bwohnung|\bmiete|vermietung|makler|\bbau(en|branche|stelle)?\b|construction|facility"),
    ("Bildung & HR", r"bildung|education|e-?learning|\blernen|learning|schule|school|universit|studier|nachhilfe|weiterbildung|upskill|"
                     r"recruit|bewerb|personalwesen|human resources|\bhr\b|\bjobs?\b|karriere|mitarbeiter|employee|talent"),
    ("Industrie & Hardware", r"industr|hardware|maschinenbau|produktion|manufactur|robot|sensor|\biot\b|3d-?druck|3d print|werkstoff|"
                             r"chemie|engineering|halbleiter|elektronik|automatisierungstechnik"),
    ("KI & Daten", r"\bki\b|künstliche intelligenz|\bai\b|ai-|artificial intelligence|machine learning|\bml\b|\bllms?\b|"
                   r"\bagent(s|en|ic)?\b|computer vision|\bdaten|\bdata\b|analytics"),
    ("Konsum & Food", r"food|lebensmittel|getränk|drinks?\b|\bwein|kaffee|coffee|restaurant|gastro|kosmetik|cosmetic|\bmode\b|fashion|"
                      r"e-?commerce|onlineshop|online-shop|marketplace|marktplatz|consumer|retail|einzelhandel|\bsport|reise|travel|"
                      r"\bevents?\b|medien|\bmedia\b|musik|music|gaming|\bgames?\b|haustier|\bpet"),
    ("Software & SaaS", r"software|saas|\bapps?\b|plattform|platform|cloud|digital|\btools?\b|\bapi\b|cyber|security|\bweb\b|\bit\b"),
]


def classify(*texts, branche=None):
    if branche in BRANCHE:
        return BRANCHE[branche]
    blob = " ".join(t for t in texts if t).lower()
    for sector, pattern in SECTOR_RULES:
        if re.search(pattern, blob):
            return sector
    return "Sonstige"


# ---------- free name → website lookup (for names from newsletters, no paid register needed) ----------

def _slugs(name):
    base = re.sub(r"\s+(gmbh|ug|ag|se)\b.*$", "", name.strip(), flags=re.I).lower()
    base = base.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    if re.search(r"\.(ai|io|de|com|app|tech|eu)$", base):
        return [base]                                   # name already is a domain, e.g. "voicehook.ai"
    joined = re.sub(r"[^a-z0-9]", "", base)
    dashed = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    out = []
    for s in dict.fromkeys([joined, dashed]):
        if len(s) >= 3:
            out += [f"{s}.de", f"{s}.com", f"{s}.io", f"{s}.ai", f"{s}.app", f"get{s}.com"]
    return out


def resolve_by_domain(name):
    """Try likely domains for a startup name. Accept one only if the Impressum names a company whose
    name contains the startup name, so a parked domain or a namesake is not taken."""
    key = re.sub(r"[^a-z0-9]", "", name.lower().replace("ä", "a").replace("ö", "o").replace("ü", "u"))
    if len(key) < 3:
        return None
    for dom in _slugs(name):
        web = check_website("https://" + dom)
        legal = re.sub(r"[^a-z0-9]", "", (web.get("legalName") or "").lower()
                       .replace("ä", "a").replace("ö", "o").replace("ü", "u"))
        if web.get("alive") and web.get("plz") and key in legal:
            return web["website"]
    return None
