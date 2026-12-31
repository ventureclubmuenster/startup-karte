"""Startup-Karte data pipeline (all of Germany).

    python pipeline/run.py                  # all steps, writes data/startups.json + data/startups.js
    python pipeline/run.py --limit 50       # quick test with the first 50 portfolio candidates
    python pipeline/run.py --region nrw     # only keep startups in Nordrhein-Westfalen

Steps: discover → enrich → status → build
  discover  portfolio pages (VCM, STARTPLATZ, seeds.csv), new register entries (OpenRegister),
            names from the Startup-Radar newsletter (looked up in the register),
            finds of the local Claude scouts (scouted.csv, see scouted.py)
  enrich    website alive, Impressum (legal name, register, address), geocoding, sector
  status    register announcements (Löschung / Umwandlung)
  build     data/startups.json

No AI runs here. Claude scouts and the Gemini checkup are started by hand (scouted.py, checkup.py); this run
only reads what they wrote: scouted.csv and the sure corrections in overrides_auto.csv.

Standard library only. OpenRegister needs OPENREGISTER_API_KEY (see openregister.py); without it the
run still works with the other sources.
"""
import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import checkup  # noqa: E402
import openregister  # noqa: E402
import scouted  # noqa: E402
from enrich import check_website, classify, domain, founding_year, geocode, name_place, resolve_by_domain  # noqa: E402
from http_util import get_json  # noqa: E402
from sectors import fix_umlauts, refine  # noqa: E402
from sources import SOURCES, news_signals, startupradar_names, submissions  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(os.path.dirname(__file__), "state.json")          # firstSeen per startup + source cursors
OVERRIDES = os.path.join(os.path.dirname(__file__), "overrides.csv")   # manual corrections
REGISTRY_CACHE = os.path.join(os.path.dirname(__file__), "registry.json")  # register finds are paid: keep them
REVIEW = os.path.join(os.path.dirname(__file__), "review.csv")         # unsure register finds, decided by members
OUT_JSON = os.path.join(ROOT, "data", "startups.json")
OUT_JS = os.path.join(ROOT, "data", "startups.js")
TODAY = dt.date.today().isoformat()
REGIONS = {"nrw": "Nordrhein-Westfalen"}
MIN_YEAR = 2016        # older companies are left out; an unknown year is no reason to leave one out


def log(*a):
    print(*a, flush=True)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)


def load_overrides():
    """overrides.csv: domain-or-name,field,value  (field: exclude | sector | pitch | city | name | foundedYear).
    overrides_auto.csv (written by checkup.py) is read first, so manual lines always win."""
    out = {}
    for path in (checkup.AUTO, OVERRIDES):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for row in csv.DictReader(r for r in f if not r.startswith("#")):
                    out.setdefault(row["domain"].strip().lower(), {})[row["field"].strip()] = row["value"].strip()
    return out


def norm_name(name):
    return re.sub(r"\b(gmbh|ug|haftungsbeschränkt|ag|se|co|kg)\b|[^a-z0-9äöüß]", "", (name or "").lower())


def court_city(court):
    return re.sub(r"^Amtsgericht\s+|\s*\(.*\)$", "", court or "").strip().lower()


def norm_reg(number):
    return re.sub(r"\s+", "", number or "").upper()


def reg_key(court, number):
    return f"{court_city(court)}|{norm_reg(number)}" if number else None


# ---------- 1. discover ----------

def discover(state, limit=0):
    found = []
    for name, fn in SOURCES.items():
        try:
            items = fn()
        except Exception as e:  # one broken source must not stop the run
            log(f"  ! source {name} failed: {e}")
            items = []
        log(f"  {name}: {len(items)} candidates")
        found += items
    if limit:
        found = found[:limit]

    try:
        own = submissions()
    except Exception as e:
        log(f"  ! submissions failed: {e}")
        own = []
    log(f"  self-entries (approved): {len(own)}")
    found += own

    # Register sources (paid credits): results are kept in registry.json, so each company is bought once.
    registry = load_json(REGISTRY_CACHE, {})
    try:
        new = openregister.new_incorporations(state)
    except Exception as e:
        log(f"  ! OpenRegister failed: {e}")
        new = []

    # Names from newsletters/news (Startup-Radar, #Brandneu): register lookup with a key,
    # otherwise the free domain + Impressum check. Each name is looked up once (state["_names"]).
    deals, brandneu = news_signals()
    names = [{**n, "via": "Startup-Radar"} for n in startupradar_names()] + [{**n, "via": "deutsche-startups.de #Brandneu"} for n in brandneu]
    looked = state.setdefault("_names", {})
    todo = [n for n in names if norm_name(n["name"]) not in looked]
    log(f"  names from newsletters: {len(names)} ({len(todo)} new to look up)")
    via_register = []

    def lookup(n):
        src = {"name": n["via"], "url": n["url"]}
        if openregister.key():
            res = openregister.resolve_names([n["name"]], src)
            if res:
                return n, res[0], None
        return n, None, resolve_by_domain(n["name"])

    with cf.ThreadPoolExecutor(8) as pool:
        for n, reg_hit, site in pool.map(lookup, todo):
            if reg_hit:
                via_register.append(reg_hit)
            looked[norm_name(n["name"])] = {"website": site or "", "via": n["via"], "url": n["url"], "name": n["name"]}
    for v in looked.values():
        if isinstance(v, dict) and v.get("website"):
            found.append({"name": v["name"], "website": v["website"], "city": "", "source": {"name": v["via"], "url": v["url"]}})
    log(f"  names found free via website + Impressum: {sum(1 for v in looked.values() if isinstance(v, dict) and v.get('website'))}")

    for c in new + via_register:
        registry[reg_key(c["registry"]["court"], c["registry"]["number"]) or norm_name(c["name"])] = c
    save_json(REGISTRY_CACHE, registry)
    found += list(registry.values())
    log(f"  register (OpenRegister, cumulative): {len(registry)} companies")
    state["_deals"] = deals

    # Finds of the local Claude scouts
    try:
        finds = scouted.candidates()
    except Exception as e:
        log(f"  ! scouted.csv failed: {e}")
        finds = []
    log(f"  Claude scouts (cumulative): {len(finds)} candidates")
    found += finds

    # merge: same website domain, else same register entry, else same name
    merged = {}
    for c in found:
        keys = [k for k in (
            c.get("website") and "d:" + domain(c["website"]),
            c.get("registry") and reg_key(c["registry"].get("court"), c["registry"].get("number")) and
            "r:" + reg_key(c["registry"]["court"], c["registry"]["number"]),
            "n:" + norm_name(c["name"]),
        ) if k]
        hit = next((merged[k] for k in keys if k in merged), None)
        if hit:
            hit["sources"].append(c["source"])
            for k in ("website", "pitch", "industry", "branche", "foundedYear", "city", "registry", "sectorHint", "geoHint"):
                hit[k] = hit.get(k) or c.get(k)
            hit["funding"] = hit.get("funding", []) + c.get("funding", [])
            hit["review"] = hit.get("review", False) and c.get("review", False)
        else:
            hit = {**c, "sources": [c["source"]]}
        for k in keys:
            merged[k] = hit
    uniq = list({id(v): v for v in merged.values()}.values())
    for c in uniq:
        c["id"] = domain(c["website"]) if c.get("website") else (
            "hr-" + re.sub(r"[^a-z0-9]+", "-", reg_key(c["registry"]["court"], c["registry"]["number"]))
            if c.get("registry") else "n-" + norm_name(c["name"]))
    return uniq


# ---------- 2. enrich ----------

def enrich(c):
    web = check_website(c["website"]) if c.get("website") else {"alive": False}
    c["web"] = web
    reg = c.get("registry") or {}
    if not web.get("alive") and not reg and not c.get("geoHint"):
        return c
    # location: Impressum address, else register address, else source city
    if web.get("plz"):
        c["geo"] = geocode(web.get("street"), web.get("plz"), web.get("city"))
    elif reg.get("plz") or reg.get("city"):
        c["geo"] = geocode(reg.get("street"), reg.get("plz"), reg.get("city"))
    if not c.get("geo") and c.get("geoHint"):
        c["geo"] = c["geoHint"]                     # e.g. CORDIS ships coordinates, but writes "Munchen" and no state
        if not c["geo"].get("state"):
            c["geo"] = name_place(c["geo"])
    if not c.get("geo") and c.get("city"):
        c["geo"] = geocode(city=c["city"])
    c["sector"] = c.get("sectorHint") or classify(c["name"], c.get("industry"), c.get("pitch"), web.get("description"), reg.get("purpose"),
                           branche=c.get("branche"))
    return c


# ---------- 3. status: register announcements (daily snapshots by coezbek/registerbekanntmachungen) ----------

def register_events(months=3):
    """Löschungsankündigungen and Umwandlungen of the last months, keyed by register."""
    api = "https://api.github.com/repos/coezbek/registerbekanntmachungen/contents/db/"
    events = {}
    today = dt.date.today()
    for i in range(months):
        y, m = today.year, today.month - i
        while m <= 0:
            y, m = y - 1, m + 12
        listing = get_json(f"{api}{y}-{m:02d}", max_age_days=1, respect_robots=False) or []
        for f in listing:
            day = get_json(f["download_url"], max_age_days=60, respect_robots=False) or {}
            for a in day.get("announcements", []):
                if a.get("type") in ("Löschungsankündigung", "Registerbekanntmachung nach dem Umwandlungsgesetz"):
                    court = a.get("amtsgericht") or a.get("court", "")
                    number = a.get("registernummer") or a.get("registernumber", "")
                    events[reg_key(court, number)] = {"type": a["type"], "date": a.get("date")}
    return events


# ---------- 4. build ----------

def load_review():
    rows = {}
    if os.path.exists(REVIEW):
        with open(REVIEW, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rows[r["id"]] = r
    return rows


def save_review(rows):
    with open(REVIEW, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["decision", "id", "name", "city", "score", "incorporatedAt", "purpose"])
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: (r.get("decision") or "", r.get("incorporatedAt") or ""), reverse=True):
            w.writerow({k: r.get(k, "") for k in w.fieldnames})


def excluded(o):
    return (o.get("exclude") or "0") != "0"         # "exclude,0" in overrides.csv brings an entry back


def year_of(o, *known):
    """Founding year: correction first, then the first known one."""
    for y in (o.get("foundedYear"), *known):
        if re.fullmatch(r"(18|19|20)\d\d", str(y or "")):
            return int(y)
    return None


# "Software-Startup aus Hamburg", "Vom IFB-Programm gefördertes Startup": says nothing about the product
EMPTY_PITCH = re.compile(r"(start-?ups?|spin-?offs?|ausgründung|jungunternehmen|gründerteam|gefördertes unternehmen)\b", re.I)


def pitch_of(pitch, description):
    """The pitch, but the website's own description if the pitch says nothing about the product."""
    if pitch and description and len(pitch) < 90 and EMPTY_PITCH.search(pitch):
        return description
    return pitch or description


def left_out(name, year, o):
    """Reason why a startup is deliberately not on the map, or None. exclude,0 overrules the rules."""
    if excluded(o):
        return "excluded"
    if o.get("exclude") == "0":
        return None
    if re.search(r"\(\s*exit\s*\)", name or "", re.I):
        return "sold (Exit)"                        # High-Tech Gründerfonds marks sold companies like this
    if year and year < MIN_YEAR:
        return f"founded before {MIN_YEAR}"
    return None


def same_place(claimed, *actual):
    """"Frankfurt" = "Frankfurt am Main"; an unknown city never matches."""
    a = (claimed or "").strip().lower()
    return bool(a) and any(b and (b.lower().startswith(a) or a.startswith(b.lower())) for b in actual)


def same_name(legal, name, site):
    """Is the company in the Impressum the startup itself? "ONELAKE" / onelake.ai = "oneLake GmbH"."""
    plain = lambda t: re.sub(r"[^a-z0-9äöüß]", "", (t or "").lower())  # noqa: E731
    firm = plain(re.sub(r"\b(gmbh|ug|ag|kg|se|gbr|ohg|e\.? ?k\.?|co\.?|haftungsbeschränkt|mbh|gesellschaft)\b", " ", legal or "", flags=re.I))
    known = [plain(name), plain((site or "").split(".")[0])]
    return len(firm) > 2 and any(len(k) > 2 and (firm.startswith(k) or k.startswith(firm)) for k in known)


def build(cands, events, overrides, state, region=None):
    out = []
    review = load_review()
    deals, reasons = {}, {}
    for d in state.get("_deals", []):
        deals.setdefault(norm_name(d["name"]), []).append(
            {"kind": "Finanzierungsrunde", "amountEUR": d["amountEUR"], "date": d["date"], "title": d["title"], "url": d["url"]})
    for c in cands:
        o = overrides.get(c["id"], {}) or overrides.get(norm_name(c["name"]), {})
        web, geo, reg = c.get("web", {}), c.get("geo"), c.get("registry") or {}
        # a manual city fix also moves the pin (the Impressum address can be a production site or partner firm)
        if o.get("city") and o["city"].lower() != ((geo or {}).get("city") or "").lower():
            geo = geocode(city=o["city"]) or geo
        # on the map: website alive (portfolio sources) or confirmed register entry (OpenRegister)
        if not geo or not (web.get("alive") or reg or c.get("geoHint")):
            continue
        year = year_of(o, c.get("foundedYear"), (reg.get("incorporatedAt") or "")[:4], founding_year(c.get("pitch")))
        why = left_out(c["name"], year, o)
        if why:
            reasons[why] = reasons.get(why, 0) + 1
            continue
        # Finds that only the Claude scouts report: the Impressum needs a German address and must name the reported city
        # or the startup itself (then its address counts, the scout only assumed the city). Otherwise a member decides.
        if all(s["name"] == scouted.SOURCE for s in c["sources"]) and not reg:
            c["review"] = not (web.get("plz") and (
                same_place(c.get("city"), web.get("city"), geo.get("city")) or same_name(web.get("legalName"), c["name"], c["id"])))
        # unsure register finds wait for a member's "ja" in review.csv
        decision = (review.get(c["id"], {}).get("decision") or "").strip().lower()
        if c.get("review"):
            if c["id"] not in review:
                review[c["id"]] = {"decision": "", "id": c["id"], "name": c["name"],
                                   "city": reg.get("city", "") or web.get("city") or c.get("city", ""),
                                   "score": reg.get("score", ""), "incorporatedAt": reg.get("incorporatedAt", ""),
                                   "purpose": reg.get("purpose", "") or
                                   (f"Claude-Scout: {c.get('pitch') or ''} ({c['sources'][0].get('url', '')})"
                                    if c["sources"][0]["name"] == scouted.SOURCE else "")}
            if decision != "ja":
                continue
        if decision == "nein":
            continue
        if region and geo.get("state") != region and not o.get("city"):
            continue
        register = None
        if web.get("registerNumber"):
            register = {"court": web.get("registerCourt"), "number": web["registerNumber"]}
        elif reg.get("number"):
            register = {"court": reg.get("court"), "number": reg["number"]}
        status = "aktiv"
        if register:
            ev = events.get(reg_key(register["court"], register["number"]))
            if ev:
                status = "Löschung angekündigt" if ev["type"] == "Löschungsankündigung" else "Umwandlung"
        first = state.setdefault(c["id"], TODAY)
        purpose = reg.get("purpose") or ""
        pitch = o.get("pitch") or fix_umlauts(pitch_of(c.get("pitch"), web.get("description"))
                                              or (purpose[:220] + "…" if len(purpose) > 220 else purpose))
        out.append({
            "id": c["id"],
            "name": o.get("name") or c["name"],
            "legalName": web.get("legalName") or reg.get("legalName") or (c["name"] if reg else None),
            "sector": o.get("sector") or refine(c.get("sector") or "Sonstige", o.get("name") or c["name"], pitch),
            "city": o.get("city") or geo.get("city") or c.get("city"),
            "state": geo.get("state"),
            # ~100 m precision on purpose: small founders often use their home address
            "lat": round(geo["lat"], 3), "lng": round(geo["lng"], 3),
            "locationPrecision": geo["precision"],
            "website": web.get("website") if web.get("alive") else None,
            "pitch": pitch,
            "foundedYear": year,
            "incorporatedAt": reg.get("incorporatedAt"),
            "register": register,
            "verified": bool(register),   # a commercial register entry is known
            "status": status,
            "firstSeen": first,
            "sources": c["sources"],
            "funding": sorted({(f["amountEUR"], f.get("date"), f["url"]): f for f in
                               c.get("funding", []) + deals.get(norm_name(c["name"]), []) +
                               (deals.get(norm_name(web.get("legalName")), []) if web.get("legalName") else [])}.values(),
                              key=lambda f: f.get("date") or "", reverse=True),
        })
    out.sort(key=lambda s: s["name"].lower())
    save_review(review)
    if reasons:
        log("    left out on purpose: " + ", ".join(f"{n} {why}" for why, n in sorted(reasons.items())))
    open_cases = sum(1 for r in review.values() if not r.get("decision"))
    if open_cases:
        log(f"    {open_cases} unsure finds (register, Claude scouts) wait in pipeline/review.csv (decision: ja / nein)")
    return out


KEEP_DAYS = int(os.environ.get("KEEP_DAYS", "7"))


def merge_same_company(startups):
    """Two websites of one company (same legal name) are one entry: the one named like the company stays.
    If none is named like it, the Impressum belongs to a host (incubator, insurer): nothing is merged."""
    groups = {}
    for s in startups:
        if s.get("legalName"):
            groups.setdefault(s["legalName"].lower(), []).append(s)
    gone = set()
    for legal, group in groups.items():
        own = [s for s in group if same_name(legal, s["name"], s["id"])]
        if len(group) < 2 or not own:
            continue
        main = max(own, key=lambda s: (len(s["sources"]), -len(s["name"])))
        for s in group:
            if s is main:
                continue
            main["sources"] += [x for x in s["sources"] if x not in main["sources"]]
            main["funding"] += [f for f in s["funding"] if f not in main["funding"]]
            main["foundedYear"] = main["foundedYear"] or s["foundedYear"]
            main["firstSeen"] = min(main["firstSeen"], s["firstSeen"])
            gone.add(s["id"])
    if gone:
        log(f"    {len(gone)} second websites merged into their company")
    return [s for s in startups if s["id"] not in gone]


def keep_known(startups, previous, overrides, state):
    """A startup that was on the map stays for KEEP_DAYS days when it cannot be confirmed (website or
    Impressum briefly unreachable, a source page missing a day). A register number that was once known
    is kept as well. Deliberate removals (left_out) apply at once."""
    seen = state.setdefault("_seen", {})
    now = {s["id"]: s for s in startups}
    names = {norm_name(s["name"]) for s in startups}        # same startup under a new website: no double entry
    for s in startups:
        seen[s["id"]] = TODAY
        old = previous.get(s["id"])
        if old and old.get("register") and not s.get("register"):
            s["register"], s["verified"] = old["register"], True
            s["legalName"] = s.get("legalName") or old.get("legalName")
    kept = 0
    for sid, old in previous.items():
        if sid in now or norm_name(old.get("name")) in names:
            continue
        o = overrides.get(sid, {}) or overrides.get(norm_name(old.get("name")), {})
        last = seen.setdefault(sid, TODAY)          # first time missing: counts from today
        year = year_of(o, old.get("foundedYear"), (old.get("incorporatedAt") or "")[:4], founding_year(old.get("pitch")))
        if left_out(old.get("name"), year, o) or (dt.date.fromisoformat(TODAY) - dt.date.fromisoformat(last)).days > KEEP_DAYS:
            seen.pop(sid, None)
            continue
        startups.append(old)
        kept += 1
    if kept:
        log(f"    {kept} startups kept although not confirmed today (gone after {KEEP_DAYS} days without confirmation)")
    startups.sort(key=lambda s: s["name"].lower())
    return startups


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="only the first N portfolio candidates (testing)")
    ap.add_argument("--workers", type=int, default=int(os.environ.get("PIPELINE_WORKERS", "6")),
                    help="websites checked in parallel (each host still gets at most 1 request per second)")
    ap.add_argument("--region", choices=sorted(REGIONS), help="only keep one federal state")
    args = ap.parse_args()
    region = REGIONS.get(args.region)
    state = load_json(STATE, {})

    log("1/4 discover")
    cands = discover(state, args.limit)
    log(f"    {len(cands)} unique candidates")

    log("2/4 enrich (website, Impressum, geocode)")
    with cf.ThreadPoolExecutor(args.workers) as pool:
        for i, _ in enumerate(pool.map(enrich, cands), 1):
            if i % 50 == 0:
                log(f"    {i}/{len(cands)}")

    log("3/4 status (register announcements)")
    events = register_events()
    log(f"    {len(events)} Löschungen/Umwandlungen in the last months")

    log("4/4 build")
    checkup.apply_decisions(checkup.load_state())       # "ja"/"nein" written into checkup.csv
    overrides = load_overrides()
    startups = build(cands, events, overrides, state, region)
    previous = {s["id"]: s for s in load_json(OUT_JSON, {}).get("startups", [])} if not (args.limit or region) else {}
    startups = merge_same_company(keep_known(startups, previous, overrides, state))

    data = {
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "mock": False,
        "region": region or "Deutschland",
        "sources": sorted({s["name"] for c in cands for s in c["sources"]}),
        "startups": startups,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    with open(OUT_JS, "w", encoding="utf-8") as f:
        f.write("// Generated by pipeline/run.py so index.html also works when opened from disk.\n")
        f.write("window.SM_DATA = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n")
    save_json(STATE, state)

    dead = sum(1 for c in cands if c.get("website") and not c.get("web", {}).get("alive"))
    log(f"done: {len(startups)} startups on the map ({sum(s['verified'] for s in startups)} with register entry); "
        f"{dead} websites offline; {len(cands) - len(startups)} candidates left out in total")


if __name__ == "__main__":
    main()
