"""Verification and enrichment: website alive, Impressum (legal name, register, address), geocoding, sector."""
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


# Text a name match drags in from before the name: "Kontrolle. Die X GmbH", "Zustimmung der X GmbH",
# "© 2017 - 2026 X GmbH", "all rights reserved by X GmbH". Each is cut off up to the name.
LEGAL_CUTS = [
    r"^.*[a-zäöüß]{3}[.:;]\s+",                          # earlier sentence ("Dr.", "Co." are no sentence end)
    r"^.*?\b(?:der|die|des|den|dem|by)\s+",              # "... der X GmbH", "... by X GmbH"
    r"^(?:Die|Der|Das)\s+",
    r"^(?:Copyright|Impressum|Imprint)\b\s*[-–:]?\s*",
    r"^.*?\bdas Unternehmen\s+",
    r"^©?\s*(?:19|20)\d\d(?:\s*[-–]\s*(?:19|20)\d\d)?\s+",  # copyright years
]


def clean_legal(name):
    name = re.sub(r"\s+", " ", name).strip(" ,.-©")
    changed = True
    while changed:
        changed = False
        for cut in LEGAL_CUTS:
            rest = re.sub(cut, "", name, count=1)
            # keep at least one word in front of the legal form
            if rest != name and re.search(r"\S\s+" + LEGAL_FORM + r"$", rest):
                name, changed = rest.strip(" ,.-©"), True
    # a bare legal form ("GmbH") or a sentence fragment is no name
    if not re.search(r"\S\s+" + LEGAL_FORM + r"$", name) or re.search(r"\b(?:der|die|des|den|dem|by)\s+" + LEGAL_FORM + r"$", name):
        return None
    return name


def best_legal_name(text):
    """Most frequent legal name in the text. Spellings that differ only in case count together;
    ties go to the one that appears first. Deterministic, so the name doesn't flip between runs."""
    groups = {}
    for i, raw in enumerate(RE_LEGAL.findall(text)):
        name = clean_legal(raw)
        if not name:
            continue
        g = groups.setdefault(name.lower(), {"n": 0, "first": i, "spell": {}})
        g["n"] += 1
        sp = g["spell"].setdefault(name, [0, i])
        sp[0] += 1
    if not groups:
        return None
    g = min(groups.values(), key=lambda g: (-g["n"], g["first"]))
    return min(g["spell"], key=lambda s: (-g["spell"][s][0], g["spell"][s][1]))


def parse_impressum(text):
    info = {}
    name = best_legal_name(text)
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
        out.update(parse_impressum(imp_text))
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
            return {
                "lat": float(res[0]["lat"]), "lng": float(res[0]["lon"]), "precision": precision,
                "city": a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or city,
                "state": a.get("state", ""),
            }
    return None


# ---------- sector ----------
# Map sectors (must match the icons in app.js). A specific source category wins (STARTPLATZ "branche");
# otherwise the first matching keyword rule. Word boundaries matter: "bank" must not hit "Datenbank".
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
