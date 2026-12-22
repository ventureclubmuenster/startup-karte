"""Polite HTTP helper: disk cache, robots.txt, per-host rate limit. Standard library only."""
import hashlib
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

USER_AGENT = "VCM-Startup-Karte/0.1 (+https://www.ventureclub.ms)"
CACHE_DIR = os.path.join(os.path.dirname(__file__), ".cache", "http")
TIMEOUT = 20

_robots = {}
_last_hit = {}
_lock = threading.Lock()
_ctx = ssl.create_default_context()


def _host(url):
    return urllib.parse.urlsplit(url).netloc.lower()


def allowed(url):
    """True if robots.txt of the host permits our user agent."""
    parts = urllib.parse.urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    with _lock:
        rp = _robots.get(base)
    if rp is None:
        rp = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=10, context=_ctx) as r:
                rp.parse(r.read().decode("utf-8", "replace").splitlines())
        except Exception:
            rp.parse([])  # no robots.txt → everything allowed
        with _lock:
            _robots[base] = rp
    return rp.can_fetch(USER_AGENT, url)


def _wait(host, min_interval):
    while True:
        with _lock:
            now = time.monotonic()
            last = _last_hit.get(host, 0)
            if now - last >= min_interval:
                _last_hit[host] = now
                return
        time.sleep(min_interval - (now - last))


def transient(status):
    """Errors that say nothing about the page: network trouble, rate limits, server hiccups."""
    return status == 0 or status == 429 or status >= 500


def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def get(url, *, min_interval=1.0, max_age_days=7, respect_robots=True, accept="text/html,*/*"):
    """Fetch url and return (final_url, status, text). Cached on disk for max_age_days.

    Returns status 0 for network errors and -1 when robots.txt disallows the URL.
    A passing error (timeout, 429, 5xx) is never cached: the next run tries again, and until then the last
    good copy is used, even if it is older than max_age_days. Otherwise one bad night would remove
    startups from the map for weeks."""
    key = hashlib.sha1(url.encode()).hexdigest()
    path = os.path.join(CACHE_DIR, key[:2], key + ".json")
    cached = _read_cache(path) if os.path.exists(path) else None
    if cached and transient(cached["status"]):
        cached = None                                   # error stored by an older version: ask again
    if cached and time.time() - os.path.getmtime(path) < max_age_days * 86400:
        return cached["final_url"], cached["status"], cached["text"]

    if respect_robots and not allowed(url):
        return url, -1, ""

    _wait(_host(url), min_interval)
    headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Language": "de,en;q=0.8"}
    # GitHub API allows 60 calls/hour without a token; the Action's GITHUB_TOKEN raises that to 1000+
    if _host(url) == "api.github.com" and os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ctx) as r:
            raw = r.read(3_000_000)
            charset = r.headers.get_content_charset() or "utf-8"
            final_url, status = r.geturl(), r.status
            text = raw.decode(charset, "replace")
    except urllib.error.HTTPError as e:
        final_url, status, text = url, e.code, ""
    except Exception:
        final_url, status, text = url, 0, ""

    if transient(status):
        if cached:
            return cached["final_url"], cached["status"], cached["text"]   # last good copy
        return final_url, status, text                                      # nothing to fall back on, not stored
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"url": url, "final_url": final_url, "status": status, "text": text}, f)
    return final_url, status, text


def download(url, max_age_days=30):
    """Download a (large, binary) file into the cache; returns its local path or None."""
    name = hashlib.sha1(url.encode()).hexdigest() + "-" + os.path.basename(urllib.parse.urlsplit(url).path)
    path = os.path.join(CACHE_DIR, "files", name)
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age_days * 86400:
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=300, context=_ctx) as r, open(path + ".part", "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        os.replace(path + ".part", path)
        return path
    except Exception as e:
        print(f"    ! download failed {url}: {e}")
        return path if os.path.exists(path) else None


def get_json(url, **kw):
    final_url, status, text = get(url, accept="application/json", **kw)
    if status != 200 or not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None
