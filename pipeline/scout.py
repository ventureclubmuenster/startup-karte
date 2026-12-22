"""Claude scouts: small research agents that look for startups all over Germany on the open web.

Germany is split into tasks: region x source group (hubs, funding, news, research, open web); in the
biggest startup cities the open web is split by sector as well. Each task is one scout = one Claude API
request with Anthropic's server-side web search and web fetch tools. A scout ends by calling
`report_startups` with a schema-checked list. Finds go through the normal pipeline checks (website,
Impressum, geocoding); without a German postcode in the Impressum they wait in review.csv.

Two phases, switching by themselves:
  build  until every task has been done once: SCOUT_BUILD_AGENTS scouts work in parallel and go through
         up to SCOUT_BUILD_TASKS tasks per run. The order covers all regions with the richest source
         group (hubs) first, so the whole country shows up early.
  daily  SCOUT_DAILY_TASKS tasks per run, always the ones done longest ago.

Overlaps between the source groups give an estimate per region of how complete the list is (Chao2).

Files (pipeline/scout/): found.json = all finds, tasks.json = when each task was done. Both are saved
after every task, so an aborted run loses nothing that was already paid for.

Setup: `pip install -r pipeline/requirements-scout.txt`, then `ant auth login` or set ANTHROPIC_API_KEY.
Without the SDK or credentials the scouts are skipped and the rest of the pipeline runs as before.

Settings (environment):
  SCOUT_BUILD_AGENTS  "8"      scouts working in parallel in the build phase
  SCOUT_BUILD_TASKS   "40"     tasks per run in the build phase (0 = all that are left)
  SCOUT_DAILY_TASKS   "2"      tasks per run afterwards
  SCOUT_BUDGET_USD    "25"     no new scout starts once a run is estimated to have cost this much
  SCOUT_MODEL         AGENT_MODEL or "claude-opus-5-5"
  SCOUT_EFFORT        AGENT_EFFORT or "low"
  SCOUT_MAX_SEARCHES  "10"     web searches per scout
  SCOUT_MAX_FETCHES   "12"     page fetches per scout
  SCOUT_ONLY          ""       only these regions, comma-separated (e.g. "Münster" for a cheap first test)
"""
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import urllib.parse

import claude_agent
from claude_agent import describe_error, make_client

HERE = os.path.dirname(os.path.abspath(__file__))
TODAY = dt.date.today().isoformat()

BUILD_AGENTS = int(os.environ.get("SCOUT_BUILD_AGENTS", "8"))
BUILD_TASKS = int(os.environ.get("SCOUT_BUILD_TASKS", "40"))
DAILY_TASKS = int(os.environ.get("SCOUT_DAILY_TASKS", "2"))
BUDGET_USD = float(os.environ.get("SCOUT_BUDGET_USD", "25"))
MODEL = os.environ.get("SCOUT_MODEL") or claude_agent.DEFAULT_MODEL
EFFORT = os.environ.get("SCOUT_EFFORT") or claude_agent.DEFAULT_EFFORT
MAX_SEARCHES = int(os.environ.get("SCOUT_MAX_SEARCHES", "10"))
MAX_FETCHES = int(os.environ.get("SCOUT_MAX_FETCHES", "12"))
ONLY = [x.strip() for x in os.environ.get("SCOUT_ONLY", "").split(",") if x.strip()]
MAX_TRIES = 3                       # a task that keeps failing must not hold up the build phase forever

DIR = os.path.join(HERE, "scout")
FOUND = os.path.join(DIR, "found.json")
TASKS = os.path.join(DIR, "tasks.json")

SECTORS = ["KI & Daten", "Software & SaaS", "Fintech & Insurtech", "Gesundheit & Bio", "Klima & Energie",
           "Mobilität & Logistik", "Industrie & Hardware", "Konsum & Food", "Bildung & HR", "Immobilien & Bau", "Sonstige"]

# ---------- regions ----------
# The biggest startup cities get one open-web scout per sector; one scout alone would only scratch the surface.
BIG_CITIES = ["Berlin", "München", "Hamburg", "Köln", "Frankfurt am Main", "Stuttgart", "Düsseldorf"]
CITIES = ["Münster", "Karlsruhe", "Leipzig", "Dresden", "Aachen", "Hannover", "Heidelberg", "Mannheim", "Darmstadt",
          "Nürnberg", "Bremen", "Potsdam", "Freiburg im Breisgau", "Bonn", "Dortmund", "Essen", "Bochum", "Bielefeld",
          "Paderborn", "Kiel", "Lübeck", "Rostock", "Jena", "Erfurt", "Halle (Saale)", "Magdeburg", "Göttingen",
          "Braunschweig", "Saarbrücken", "Kaiserslautern", "Mainz", "Wiesbaden", "Regensburg", "Augsburg", "Würzburg",
          "Ulm", "Konstanz", "Tübingen", "Osnabrück", "Oldenburg"]
# The rest of each state, so places without their own scout are covered too
STATES = ["Baden-Württemberg", "Bayern", "Brandenburg", "Hessen", "Mecklenburg-Vorpommern", "Niedersachsen",
          "Nordrhein-Westfalen", "Rheinland-Pfalz", "Saarland", "Sachsen", "Sachsen-Anhalt", "Schleswig-Holstein",
          "Thüringen"]


def slug(text):
    t = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


# ---------- prompts ----------

# In this order: the first round covers every region with the source group that lists the most startups.
SOURCE_GROUPS = {
    "hubs": "startup hubs, incubators, accelerators and support organisations of the region: their portfolio and "
            "alumni pages, cohort and demo-day announcements, coworking and startup-building member lists, "
            "the city's business development pages, chamber of commerce (IHK) startup pages and competitions",
    "funding": "funding and investors: portfolio pages of seed funds, business-angel networks and regional banks, "
               "public programmes (EXIST, Gründerstipendium NRW, start-up transfer.NRW, EU EIC via CORDIS), "
               "and funding news ('Seed-Runde', 'Finanzierungsrunde', 'Millionen') naming startups of the region",
    "news": "news and media: local newspapers and radio, startup media (deutsche-startups.de, Gründerszene, "
            "startup-insider, t3n), press portals and university press releases about newly founded companies",
    "research": "university and research spin-offs: transfer offices and founder services of the region's "
                "universities and universities of applied sciences, university hospital and research institute "
                "spin-off lists, technology and research-park tenants",
    "web": "the long tail on the open web: sector-by-sector searches (AI, SaaS, fintech, health, climate, mobility, "
           "food, education, proptech, hardware) combined with the region, job boards, app stores, trade-fair "
           "startup areas and 'startups in <region>' round-ups",
}

REGION_HINTS = {
    "muenster": "Known starting points in Münster: Digital Hub münsterLAND (digitalhub.ms/startups), REACH – EUREGIO "
                "Start-up Center (Universität Münster / FH Münster), Technologiehof and CeNTech (tfm-muenster.de), "
                "muenster-gruendet.de ('Gründung des Monats'), IHK Nord Westfalen start-up pages, Venture Club Münster "
                "(ventureclub.ms, 'Startup Contacts'), campus-start-ups.nrw. Startup addresses: Hafenweg 16 and 46, "
                "Mendelstraße 11, Heisenbergstraße 11.",
}

SYSTEM = (
    "You are a research scout for a public map of startups, run by a student venture club. You find young companies "
    "and report only company data.\n"
    "Rules:\n"
    "- Never record names of founders, employees or other people.\n"
    "- Social networks and commercial startup databases are blocked for you; use public pages.\n"
    "- Check the company's own website and Impressum (legal notice) for its city and postcode whenever you can.\n"
    "- Do not guess. Leave a field null if you could not find it. Write pitches in your own words.\n"
    "- When you are done, or when your search budget runs low, call report_startups once with everything you found."
)


def prompt(task):
    region, group, sector = task
    if region in STATES:
        own = [c for c in BIG_CITIES + CITIES]
        where = (f"in the German state of {region}, outside the larger cities that have their own scout "
                 f"({', '.join(own)})")
    else:
        where = f"in the city of {region}, Germany"
    focus = f"Only look for startups of the sector '{sector}'.\n" if sector else ""
    return (
        f"Today is {TODAY}. Find startups based {where}.\n\n"
        f"Your source group: {SOURCE_GROUPS[group]}.\n{focus}{REGION_HINTS.get(slug(region), '')}\n\n"
        "A startup here is founded 2016 or later, with an innovative tech product or a scalable business model and "
        "growth plans. Not: agencies, consultancies, freelancers, craft or service businesses, shops, restaurants, "
        "investors, established companies. Mark genuinely borderline cases as 'grenzfall'.\n"
        "inRegion is true only if the registered office or main site is in that region. Startups elsewhere in Germany "
        "that you come across may be reported with inRegion false; leave out startups from other countries.\n"
        "Report every startup you find in your source group, also well-known ones: the overlap between scouts is "
        "used to estimate how complete the list is. Report at most 80, the ones in the region first. You have a "
        "limited number of searches and page fetches; prefer pages that list many startups at once."
    )


NULLABLE_STR = {"type": ["string", "null"]}
REPORT_TOOL = {
    "name": "report_startups",
    "description": "Report the startups you found. Call this once at the end, with all finds.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["startups"],
        "properties": {"startups": {"type": "array", "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["name", "website", "city", "plz", "inRegion", "foundedYear", "sector", "pitch",
                         "isStartup", "status", "funding", "sourceUrls"],
            "properties": {
                "name": {"type": "string"},
                "website": NULLABLE_STR,
                "city": NULLABLE_STR,
                "plz": NULLABLE_STR,
                "inRegion": {"type": ["boolean", "null"]},
                "foundedYear": {"type": ["integer", "null"]},
                "sector": {"type": "string", "enum": SECTORS},
                "pitch": NULLABLE_STR,
                "isStartup": {"type": "string", "enum": ["ja", "grenzfall"]},
                "status": {"type": "string", "enum": ["aktiv", "inaktiv", "unklar"]},
                "funding": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "required": ["what", "amountEUR", "date", "url"],
                    "properties": {"what": {"type": "string"}, "amountEUR": {"type": ["number", "null"]},
                                   "date": NULLABLE_STR, "url": {"type": "string"}}}},
                "sourceUrls": {"type": "array", "items": {"type": "string"}},
            },
        }}},
    },
}


def tools():
    return claude_agent.web_tools(MAX_SEARCHES, MAX_FETCHES) + [REPORT_TOOL]


# ---------- tasks ----------

def key(task):
    return "|".join(x or "" for x in task)


def all_tasks():
    """Every (region, group, sector) once, all regions per source group before the next group starts."""
    regions = [x for x in BIG_CITIES + CITIES + STATES if not ONLY or x in ONLY]
    out = []
    for group in SOURCE_GROUPS:
        for region in regions:
            if group == "web" and region in BIG_CITIES:
                out += [(region, group, sector) for sector in SECTORS if sector != "Sonstige"]
            else:
                out.append((region, group, None))
    return out


def plan(log_book):
    """(phase, tasks of this run, tasks still open after it) from the book of done tasks."""
    tasks = all_tasks()
    is_open = [t for t in tasks if not log_book.get(key(t), {}).get("done")
               and log_book.get(key(t), {}).get("tries", 0) < MAX_TRIES]
    if is_open:
        n = BUILD_TASKS or len(is_open)
        return "build", is_open[:n], len(is_open) - len(is_open[:n])
    oldest = sorted(tasks, key=lambda t: log_book.get(key(t), {}).get("done") or "")
    return "daily", oldest[:DAILY_TASKS], 0


def run_scout(client, task, log=print, budget=None):
    """Runs one scout until it reports. Returns (startups, usage dict), or (None, usage) without a report."""
    report, usage = claude_agent.run_agent(client, system=SYSTEM, prompt=prompt(task), tools=tools(),
                                           report_name="report_startups", model=MODEL, effort=EFFORT,
                                           label=f"scout {key(task)}", log=log, budget=budget)
    if report is None:
        return None, usage
    return clean(report.get("startups"), task[0], task[1]), usage


def clean(items, region, group):
    """Keep well-formed entries only; the schema is strict, but the content is still the model's."""
    out = []
    for it in items or []:
        if not isinstance(it, dict) or not str(it.get("name") or "").strip():
            continue
        web = (it.get("website") or "").strip()
        if web and not web.startswith("http"):
            web = "https://" + web
        it = {**it, "name": it["name"].strip(), "website": web or None,
              "sourceUrls": [u for u in it.get("sourceUrls") or [] if isinstance(u, str) and u.startswith("http")],
              "funding": [f for f in it.get("funding") or [] if isinstance(f, dict) and str(f.get("url", "")).startswith("http")]}
        it["seenBy"] = [group]
        it["region"] = region if it.get("inRegion") is True else None
        out.append(it)
    return out


# ---------- cumulative list + coverage ----------

def _domain(url):
    if not url:
        return ""
    return re.sub(r"^www\.", "", urllib.parse.urlsplit(url if "//" in url else "//" + url).netloc.lower())


def _key(name):
    n = (name or "").lower().replace("ä", "a").replace("ö", "o").replace("ü", "u").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(gmbh|ug|haftungsbeschrankt|ag|se|kg)\b", "", n))


def merge(found, new):
    """Adds new finds to the cumulative list (matched by website domain, else by name)."""
    index = {}
    for i, f in enumerate(found):
        for k in ("d:" + _domain(f.get("website")), "n:" + _key(f.get("name"))):
            if len(k) > 2:
                index[k] = i
    for it in new:
        keys = [k for k in ("d:" + _domain(it.get("website")), "n:" + _key(it.get("name"))) if len(k) > 2]
        hit = next((index[k] for k in keys if k in index), None)
        if hit is None:
            found.append({**it, "firstSeen": TODAY, "lastSeen": TODAY})
            hit = len(found) - 1
        else:
            f = found[hit]
            for k, v in it.items():
                if k in ("seenBy", "sourceUrls", "funding"):
                    continue
                if v not in (None, "", []):
                    f[k] = v               # newest scout wins for facts like status or website
            f["seenBy"] = sorted(set(f.get("seenBy", [])) | set(it["seenBy"]))
            f["sourceUrls"] = list(dict.fromkeys(f.get("sourceUrls", []) + it["sourceUrls"]))[:10]
            f["funding"] = f.get("funding", []) + [x for x in it["funding"] if x not in f.get("funding", [])]
            f["lastSeen"] = TODAY
        for k in keys:
            index[k] = hit
    return found


def coverage(found, region):
    """Chao2 estimate over the source groups: how many startups the region has, and which share is found."""
    counted = [f for f in found if f.get("region") == region and f.get("isStartup") == "ja" and f.get("status") != "inaktiv"]
    inc = [len(set(f.get("seenBy", [])) & set(SOURCE_GROUPS)) for f in counted]
    s, f1, f2, k = len(inc), inc.count(1), inc.count(2), len(SOURCE_GROUPS)
    if s == 0:
        return {"found": 0, "estimate": None, "coverage": None}
    est = s + (k - 1) / k * (f1 * f1 / (2 * f2) if f2 else f1 * (f1 - 1) / 2)
    return {"found": s, "estimate": round(est), "coverage": round(s / est, 3)}


# ---------- pipeline step ----------

def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default              # a damaged file must stop the scouts, not start the paid build phase again


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(path + ".part", path)


def run(state, log=print, client=None):
    """Sends today's scouts (once per day). Returns the cumulative list of finds."""
    found, book = load(FOUND, []), load(TASKS, {})
    meta = state.setdefault("_scout", {})
    if meta.get("lastRun") == TODAY:
        log("    (scouts already ran today)")
        return found
    if client is None:
        client, why = make_client()
        if client is None:
            log(f"    (scouts skipped: {why})")
            return found

    phase, tasks, later = plan(book)
    if not tasks:
        return found
    budget = claude_agent.Budget(BUDGET_USD)
    before, done = len(found), 0
    log(f"    scouts, {phase} phase: {len(tasks)} tasks with {min(BUILD_AGENTS, len(tasks))} agents in parallel, "
        f"{later} tasks left for later runs ({MODEL}, effort {EFFORT}, at most ~${BUDGET_USD:.0f})")

    def one(task):
        if not budget.left():
            return task, None, "budget"
        try:
            items, _ = run_scout(client, task, log, budget)
            return task, items, None if items is not None else "no report"
        except Exception as e:      # one failing scout must not stop the others or the pipeline
            return task, None, describe_error(e, MODEL)

    with cf.ThreadPoolExecutor(BUILD_AGENTS) as pool:
        for fut in cf.as_completed([pool.submit(one, t) for t in tasks]):
            task, items, error = fut.result()
            if error == "budget":
                continue                                # not started: stays open for the next run
            entry = book.setdefault(key(task), {})
            if error:
                entry["tries"] = entry.get("tries", 0) + 1
                log(f"    scout {key(task)}: {error}")
            else:
                n = len(found)
                found = merge(found, items)
                entry.update(done=TODAY, finds=len(items), new=len(found) - n, tries=0)
                done += 1
                log(f"    scout {key(task)}: {len(items)} finds, {len(found) - n} new")
                save(FOUND, found)
            save(TASKS, book)

    regions = {t[0] for t in all_tasks()}
    meta.update(phase=phase, usage=budget.usage, usd=round(budget.spent, 2), coverage={x: coverage(found, x) for x in sorted(regions)})
    if done:
        meta["lastRun"] = TODAY
    log(f"    scouts: {done} of {len(tasks)} tasks done, {len(found) - before} new startups, {len(found)} in total; "
        f"{budget.usage.get('web_search_requests', 0)} searches, about ${budget.spent:.2f}")
    if not budget.left():
        log("    scouts: budget of this run used up - the open tasks continue tomorrow")
    return found


def candidates(found):
    """Finds as pipeline candidates. Only plausible startups; the pipeline still checks website and Impressum."""
    out = []
    for f in found:
        if f.get("isStartup") != "ja" or f.get("status") == "inaktiv" or not f.get("website"):
            continue
        sources = f.get("sourceUrls") or []
        out.append({
            "name": f["name"], "website": f["website"], "city": f.get("city") or "",
            "pitch": f.get("pitch") or "", "foundedYear": f.get("foundedYear"),
            "sectorHint": f.get("sector") if f.get("sector") in SECTORS and f.get("sector") != "Sonstige" else None,
            "funding": [{"kind": x.get("what") or "Finanzierung", "amountEUR": x.get("amountEUR"), "date": x.get("date"),
                         "title": x.get("what") or "", "url": x["url"]} for x in f.get("funding") or []],
            "source": {"name": "Claude-Scout", "url": sources[0] if sources else ""},
            "scoutPlz": ["01000", "99999"],
        })
    return out
