"""OpenRegister (https://openregister.de): every new entry in the German commercial register.

This is the source that makes the map complete for Germany: all GmbH, UG, AG and SE incorporated
since the last run are searched, pre-filtered by business purpose (Unternehmensgegenstand) and name,
then scored. Only plausible startups cost a detail lookup.

Needs an API key in the environment variable OPENREGISTER_API_KEY (free plan: 500 credits/month,
enough for testing; daily use for all of Germany needs the Pro plan). Without a key the source is skipped.

Credits: search = 10 per page, company detail = 10. The run stops before BUDGET is used up.
"""
import datetime as dt
import json
import os
import re
import time
import urllib.error
import urllib.request

API = "https://api.openregister.de/v1"
BUDGET = int(os.environ.get("OPENREGISTER_BUDGET", "1500"))   # max credits per run
PER_PAGE = 50
LEGAL_FORMS = ["gmbh", "ug", "ag", "se"]

# Server-side pre-filter: the purpose must contain at least one of these words.
PURPOSE_KEYWORDS = [
    "Software", "Plattform", "App", "Apps", "SaaS", "künstliche", "KI", "Algorithmen", "Daten",
    "digital", "digitalen", "Internet", "online", "Technologie", "Technologien", "Entwicklung",
    "Robotik", "Sensorik", "Drohnen", "Batterie", "Wasserstoff", "Biotechnologie", "Medizintechnik",
    "Diagnostik", "Wirkstoff", "Quanten", "Halbleiter", "Satelliten", "Fintech", "Blockchain",
]

# Scoring on the purpose text. Weights are deliberately simple; tune with real results.
POSITIVE = [
    (r"software|saas|cloud|plattform|platform|\bapps?\b|web-?anwendung", 3),
    (r"künstliche[nr]? intelligenz|\bki\b|machine learning|algorithm|daten(analyse|plattform|verarbeitung)", 3),
    (r"entwicklung und vertrieb|entwicklung, herstellung|forschung und entwicklung|innovativ", 2),
    (r"robotik|sensor|drohne|batterie|wasserstoff|elektrolyse|photonik|quanten|halbleiter|satellit|raumfahrt", 3),
    (r"biotechnolog|medizintechnik|diagnosti|wirkstoff|therapeut|digital(e|en)? gesundheit", 3),
    (r"fintech|zahlungs|blockchain|krypto|versicherungs(technologie|plattform)", 2),
    (r"digital|online|internet|e-commerce|marktplatz", 1),
]
NEGATIVE = [
    (r"verwaltung (des )?eigenen vermögens|beteiligung an anderen|komplementär|holding", -6),
    (r"immobilie|grundstück|grundbesitz|bauträger|hausverwaltung|vermietung", -4),
    (r"gastronomie|restaurant|imbiss|hotel|reinigung|gebäudereinigung|hausmeister|pflegedienst|friseur|kosmetikstudio", -5),
    (r"handel mit (kraftfahrzeugen|waren aller art)|groß- und einzelhandel|import und export", -3),
    (r"bauleistung|hochbau|tiefbau|dachdecker|sanitär|elektroinstallation|malerarbeiten|trockenbau|garten- und landschaftsbau", -5),
    (r"steuerberatung|rechtsanwalt|wirtschaftsprüfung|arztpraxis|zahnarzt|apotheke", -5),
    (r"personalvermittlung|arbeitnehmerüberlassung|sicherheitsdienst|transport von gütern|kurierdienst", -3),
    (r"unternehmensberatung|beratungsleistungen", -1),
]
NAME_EXCLUDE = re.compile(r"holding|verwaltung|beteiligung|immobilien|grundbesitz|vermögens|invest\s*gmbh|bau\b|"
                          r"gastro|pflege|reinigung|komplementär|management gmbh|\bvv\b|projekt\s*\d|objekt", re.I)
THRESHOLD = 4

_used = 0


def key():
    return os.environ.get("OPENREGISTER_API_KEY", "").strip()


def _call(method, path, body=None, cost=10):
    """Returns parsed JSON or None. Raises BudgetExceeded when the next call would pass BUDGET."""
    global _used
    if _used + cost > BUDGET:
        raise BudgetExceeded()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers={
        "Authorization": f"Bearer {key()}", "Content-Type": "application/json", "Accept": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                _used += cost
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(5 * (attempt + 1))
                continue
            if e.code == 402:
                raise BudgetExceeded("OpenRegister: no credits left")
            print(f"    ! OpenRegister {method} {path}: HTTP {e.code}")
            return None
        except Exception as e:
            print(f"    ! OpenRegister {method} {path}: {e}")
            return None
    return None


class BudgetExceeded(Exception):
    pass


def score(purpose):
    text = (purpose or "").lower()
    s = sum(w for p, w in POSITIVE if re.search(p, text)) + sum(w for p, w in NEGATIVE if re.search(p, text))
    return s


def area_filter():
    """OPENREGISTER_AREA="lat,lng,radius_km" limits the search, e.g. Münsterland: "51.96,7.63,45".
    That keeps the free plan (500 credits/month) enough; leave it empty for all of Germany."""
    raw = os.environ.get("OPENREGISTER_AREA", "").strip()
    if not raw:
        return None
    lat, lng, radius = (float(x) for x in raw.split(","))
    return {"latitude": lat, "longitude": lng, "radius": radius}


def search_range(first, last):
    """All companies incorporated between two days (inclusive) matching legal form + purpose keywords."""
    out, page = [], 1
    while True:
        body = {
            "filters": [
                {"field": "incorporated_at", "min": first, "max": last},
                {"field": "legal_form", "values": LEGAL_FORMS},
                {"field": "purpose", "keywords": PURPOSE_KEYWORDS},
                {"field": "active", "value": "true"},
            ],
            "pagination": {"page": page, "per_page": PER_PAGE},
        }
        if area_filter():
            body["location"] = area_filter()
        res = _call("POST", "/search/company", body)
        if not res:
            break
        out += res.get("results", [])
        pg = res.get("pagination", {})
        if page >= pg.get("total_pages", 1):
            break
        page += 1
    return out


def details(company_id):
    return _call("GET", f"/company/{company_id}")


def to_candidate(d, source):
    addr = d.get("address") or {}
    purpose = (d.get("purpose") or {}).get("purpose", "")
    contact = d.get("contact") or {}
    website = (contact.get("website_url") or "").strip() or None
    court = d.get("register_court") or ""
    return {
        "name": d.get("name", "").strip(),
        "website": website,
        "city": addr.get("city", ""),
        "registry": {
            "companyId": d.get("company_id"),
            "court": "Amtsgericht " + court if court and not court.startswith("Amtsgericht") else court,
            "number": f"{d.get('register_type', '')} {d.get('register_number', '')}".strip(),
            "street": addr.get("street"), "plz": addr.get("postal_code"), "city": addr.get("city"),
            "incorporatedAt": d.get("incorporated_at"),
            "purpose": purpose,
        },
        "foundedYear": int(d["incorporated_at"][:4]) if d.get("incorporated_at") else None,
        "pitch": "",
        "source": source,
    }


REVIEW_MIN = 1   # scores from REVIEW_MIN to THRESHOLD-1 go to the weekly review list (review.csv)


def new_incorporations(state):
    """Search all days since the last run (first run: last 14 days) in chunks of up to 7 days,
    so a week of the Münsterland costs one search. Returns candidates; unsure ones carry review=True."""
    if not key():
        print("    (OpenRegister skipped: OPENREGISTER_API_KEY not set)")
        return []
    meta = state.setdefault("_openregister", {})
    yesterday = dt.date.today() - dt.timedelta(days=1)
    start = dt.date.fromisoformat(meta["lastDay"]) + dt.timedelta(days=1) if meta.get("lastDay")         else yesterday - dt.timedelta(days=13)
    every = int(os.environ.get("OPENREGISTER_EVERY_DAYS", "7"))
    if meta.get("lastDay") and (yesterday - dt.date.fromisoformat(meta["lastDay"])).days < every:
        print(f"    (OpenRegister: next search when {every} days have passed since {meta['lastDay']})")
        return []
    seen = set(meta.get("checked", []))
    out = []
    day = start
    try:
        while day <= yesterday:
            last = min(day + dt.timedelta(days=6), yesterday)
            hits = search_range(day.isoformat(), last.isoformat())
            fresh = [h for h in hits if h["company_id"] not in seen and not NAME_EXCLUDE.search(h.get("name", ""))]
            print(f"    {day} – {last}: {len(hits)} with matching purpose, {len(fresh)} after name filter")
            for h in fresh:
                d = details(h["company_id"])
                seen.add(h["company_id"])
                if not d:
                    continue
                s = score((d.get("purpose") or {}).get("purpose"))
                if s >= REVIEW_MIN:
                    c = to_candidate(d, {"name": "Handelsregister (OpenRegister)", "url": ""})
                    c["registry"]["score"] = s
                    c["review"] = s < THRESHOLD
                    out.append(c)
            meta["lastDay"] = last.isoformat()
            day = last + dt.timedelta(days=1)
    except BudgetExceeded as e:
        print(f"    OpenRegister budget reached ({_used} credits) – continues next run from {day}. {e}")
    meta["checked"] = sorted(seen)[-20000:]
    print(f"    OpenRegister: {sum(not c['review'] for c in out)} likely startups, "
          f"{sum(c['review'] for c in out)} for review, {_used} credits used")
    return out


def resolve_names(names, source):
    """Look up names from newsletters/press in the register (search 10 + detail 10 credits each)."""
    if not key():
        return []
    out = []
    try:
        for name in names:
            res = _call("POST", "/search/company", {
                "query": {"value": name},
                "filters": [{"field": "legal_form", "values": LEGAL_FORMS}, {"field": "active", "value": "true"}],
                "pagination": {"page": 1, "per_page": 5},
            })
            hits = (res or {}).get("results", [])
            if not hits:
                continue
            d = details(hits[0]["company_id"])
            if d:
                c = to_candidate(d, source)
                c["name"] = name   # brand name from the newsletter, legal name stays in registry
                c["registry"]["legalName"] = d.get("name")
                out.append(c)
    except BudgetExceeded:
        pass
    return out
