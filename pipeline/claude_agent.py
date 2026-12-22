"""Shared helper for the pipeline's Claude agents (scouts, checkup).

One agent = one Claude API request with Anthropic's server-side web search / web fetch tools and one
custom tool the agent calls at the end to report its result in a fixed schema. The search loop runs on
Anthropic's side; the helper only resumes paused turns and reminds the agent once to report.

Credentials: ANTHROPIC_API_KEY (or `ant auth login` locally). Needs the anthropic SDK
(pip install -r pipeline/requirements-scout.txt); without it the agents are skipped.
"""
import os
import threading

# Not named CLAUDE_*: Claude Code sets CLAUDE_EFFORT itself, which would silently make every agent expensive.
DEFAULT_MODEL = os.environ.get("AGENT_MODEL") or "claude-opus-5-5"
DEFAULT_EFFORT = os.environ.get("AGENT_EFFORT") or "low"

# The project's rules: no social networks and no commercial startup databases.
BLOCKED_DOMAINS = ["linkedin.com", "xing.com", "startbase.de", "dealroom.co", "crunchbase.com", "pitchbook.com",
                   "tracxn.com", "northdata.de", "northdata.com", "wellfound.com", "angel.co", "implisense.com"]

# Models with server-side refusal fallbacks ("default" routes by refusal category).
FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5")


# USD per million tokens: input, cache write (5 min), cache read, output. Source: Claude pricing page, December 2026.
# Only used for the daily budget and the log; the invoice is what counts.
PRICES = {
    "claude-fable-5-2": (8.0, 10.0, 0.20, 40.0),
    "claude-opus-5-5": (4.0, 5.0, 0.20, 20.0),
    "claude-sonnet-5-5": (2.0, 2.5, 0.10, 10.0),
    "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),     # prompts up to 100,000 tokens
}
USD_PER_SEARCH = 0.01


def cost(usage, model):
    """Estimated USD for a usage dict. Unknown models are counted at the highest price, to stay on the safe side."""
    inp, write, read, out = PRICES.get(model, PRICES["claude-fable-5-2"])
    return ((usage.get("input_tokens", 0) * inp + usage.get("cache_write_tokens", 0) * write
             + usage.get("cache_read_tokens", 0) * read + usage.get("output_tokens", 0) * out) / 1e6
            + usage.get("web_search_requests", 0) * USD_PER_SEARCH)


class Budget:
    """Stops new agents once the estimated spend of this run reaches the limit. Agents already running finish."""

    def __init__(self, limit_usd):
        self.limit, self.spent, self.usage, self._lock = limit_usd, 0.0, {}, threading.Lock()

    def add(self, usage, model):
        with self._lock:
            self.spent += cost(usage, model)
            add_usage(self.usage, usage)

    def left(self):
        with self._lock:
            return self.spent < self.limit


def web_tools(max_searches, max_fetches):
    return [
        {"type": "web_search_20260318", "name": "web_search", "max_uses": max_searches, "blocked_domains": BLOCKED_DOMAINS},
        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": max_fetches, "blocked_domains": BLOCKED_DOMAINS},
    ]


def request_args(model, effort, system, messages, tools, container, cache=False):
    args = dict(model=model, max_tokens=20000, system=system, messages=messages, tools=tools,
                output_config={"effort": effort})
    if model.startswith(FALLBACK_MODELS):
        args.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if cache:
        args["cache_control"] = {"type": "ephemeral"}   # every search re-reads the growing context: read it from cache
    if container:
        args["container"] = container            # web tools filter in a container; keep it across pauses
    return args


def run_agent(client, *, system, prompt, tools, report_name, model=DEFAULT_MODEL, effort=DEFAULT_EFFORT,
              label="agent", log=print, max_turns=8, budget=None):
    """Runs one agent until it calls `report_name`. Returns (report input dict or None, usage dict)."""
    messages = [{"role": "user", "content": prompt}]
    cache = any(t.get("name") == "web_search" for t in tools)      # one-shot agents would only pay for the write
    usage = {"requests": 0, "input_tokens": 0, "cache_write_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0,
             "web_search_requests": 0, "web_fetch_requests": 0}
    container = None
    for _ in range(max_turns):
        resp = client.beta.messages.create(**request_args(model, effort, system, messages, tools, container, cache))
        step = read_usage(resp.usage)
        add_usage(usage, step)
        if budget:
            budget.add(step, model)             # per request, so a later error does not hide what was spent
        if getattr(resp, "container", None):
            container = resp.container.id

        if resp.stop_reason == "refusal":
            log(f"    {label}: declined ({getattr(resp.stop_details, 'category', None)})")
            return None, usage
        for block in resp.content:
            if block.type == "tool_use" and block.name == report_name:
                return block.input, usage
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason == "pause_turn":
            continue                            # server-side search loop paused: send it back unchanged to resume
        # Finished without reporting (end_turn / max_tokens): ask once more for the report.
        messages.append({"role": "user", "content": f"Bitte melde das Ergebnis jetzt mit {report_name}."})
    log(f"    {label}: no report after {max_turns} requests")
    return None, usage


def read_usage(u):
    stu = getattr(u, "server_tool_use", None)
    return {"requests": 1, "input_tokens": u.input_tokens or 0, "output_tokens": u.output_tokens or 0,
            "cache_write_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
            "cache_read_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
            "web_search_requests": getattr(stu, "web_search_requests", 0) or 0,
            "web_fetch_requests": getattr(stu, "web_fetch_requests", 0) or 0}


def add_usage(total, usage):
    for k, v in (usage or {}).items():
        total[k] = total.get(k, 0) + v
    return total


def make_client():
    """The Anthropic client, or (None, reason) when the SDK or credentials are missing."""
    try:
        import anthropic
    except ImportError:
        return None, "anthropic SDK not installed (pip install -r pipeline/requirements-scout.txt)"
    if os.environ.get("ANTHROPIC_API_KEY") == "":
        # an empty line in the env file would shadow other credentials; treat it as "no key"
        del os.environ["ANTHROPIC_API_KEY"]
        if not (os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE")):
            return None, "ANTHROPIC_API_KEY is empty"
    try:
        return anthropic.Anthropic(), None
    except Exception as e:  # no API key, auth token or `ant auth login` profile
        return None, f"no credentials ({e.__class__.__name__})"


def describe_error(e, model=DEFAULT_MODEL):
    """Readable reason for a failed agent, most specific SDK error first."""
    try:
        import anthropic
    except ImportError:
        return f"{e.__class__.__name__}: {e}"
    if isinstance(e, anthropic.AuthenticationError):
        return "authentication failed - check ANTHROPIC_API_KEY"
    if isinstance(e, anthropic.PermissionDeniedError):
        return f"the key lacks permission for {model} or the web tools"
    if isinstance(e, anthropic.RateLimitError):
        return "still rate limited after retries - tries again next run"
    if isinstance(e, anthropic.BadRequestError):
        return f"request rejected: {e.message}"
    if isinstance(e, anthropic.APIStatusError):
        return f"API error {e.status_code} (request {getattr(e, 'request_id', '')})"
    if isinstance(e, anthropic.APIConnectionError):
        return "network error"
    return f"{e.__class__.__name__}: {e}"
