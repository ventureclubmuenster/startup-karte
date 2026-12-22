"""Claude scouts without the API: a fake client plays the responses. Run: python -m unittest discover -s pipeline"""
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace as NS

import claude_agent
import scout


def usage(searches=0):
    return NS(input_tokens=100, output_tokens=50, cache_read_input_tokens=0,
              server_tool_use=NS(web_search_requests=searches, web_fetch_requests=0))


def response(stop, content, container=None, searches=0):
    return NS(stop_reason=stop, content=content, usage=usage(searches), stop_details=None,
              container=NS(id=container) if container else None)


def report(items):
    return NS(type="tool_use", name="report_startups", id="t1", input={"startups": items})


def startup(name, site, plz="48155", seen="hubs", **kw):
    return {"name": name, "website": site, "city": "Münster", "plz": plz, "inRegion": True, "foundedYear": 2021,
            "sector": "Software & SaaS", "pitch": "x", "isStartup": "ja", "status": "aktiv", "funding": [],
            "sourceUrls": ["https://example.org/list"], **kw}


class FakeClient:
    def __init__(self, responses):
        self.responses, self.calls, self.lock = list(responses), [], threading.Lock()
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        with self.lock:
            self.calls.append(kw)
            r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


TASK = ("Münster", "hubs", None)
quiet = {"log": lambda *a: None}


class OneScout(unittest.TestCase):
    def test_resumes_pause_then_reports(self):
        client = FakeClient([
            response("pause_turn", [NS(type="text", text="…")], container="c1", searches=5),
            response("tool_use", [report([startup("Acme", "acme.de")])], searches=3),
        ])
        items, use = scout.run_scout(client, TASK, **quiet)
        self.assertEqual([(i["name"], i["website"], i["region"]) for i in items], [("Acme", "https://acme.de", "Münster")])
        self.assertEqual(use["web_search_requests"], 8)
        second = client.calls[1]
        self.assertEqual(second["container"], "c1")                       # container kept across the pause
        self.assertEqual(second["messages"][-1]["role"], "assistant")      # paused turn sent back unchanged
        self.assertEqual(second["output_config"], {"effort": scout.EFFORT})
        self.assertIn("linkedin.com", second["tools"][0]["blocked_domains"])
        self.assertIn("crunchbase.com", second["tools"][1]["blocked_domains"])

    def test_reminds_once_when_it_ends_without_report(self):
        client = FakeClient([response("end_turn", [NS(type="text", text="Fertig.")]), response("tool_use", [report([])])])
        self.assertEqual(scout.run_scout(client, TASK, **quiet)[0], [])
        self.assertEqual(client.calls[1]["messages"][-1]["role"], "user")

    def test_refusal_is_no_report(self):
        self.assertIsNone(scout.run_scout(FakeClient([response("refusal", [])]), TASK, **quiet)[0])

    def test_bad_entries_and_links_are_dropped(self):
        items = scout.clean([{"name": ""}, "x", startup("Ok", None, sourceUrls=["javascript:alert(1)", "https://a.de"],
                                                         funding=[{"what": "Seed", "amountEUR": 1, "date": None, "url": "nope"}])],
                            "Münster", "web")
        self.assertEqual([(i["sourceUrls"], i["funding"]) for i in items], [(["https://a.de"], [])])


class Plan(unittest.TestCase):
    def test_whole_country_first_with_the_richest_source(self):
        tasks = scout.all_tasks()
        regions = scout.BIG_CITIES + scout.CITIES + scout.STATES
        self.assertEqual([t[0] for t in tasks[:len(regions)]], regions)
        self.assertEqual({t[1] for t in tasks[:len(regions)]}, {"hubs"})
        self.assertEqual(len(tasks), len({scout.key(t) for t in tasks}))
        self.assertIn(("Berlin", "web", "KI & Daten"), tasks)
        self.assertIn(("Münster", "web", None), tasks)

    def test_build_until_all_done_then_two_a_day(self):
        tasks = scout.all_tasks()
        phase, today, later = scout.plan({})
        self.assertEqual((phase, len(today), later), ("build", scout.BUILD_TASKS, len(tasks) - scout.BUILD_TASKS))
        book = {scout.key(t): {"done": "2026-12-10"} for t in tasks}
        book[scout.key(tasks[7])] = {"tries": scout.MAX_TRIES}           # given up: must not block the daily phase
        book[scout.key(tasks[5])] = {"done": "2026-12-01"}
        phase, today, _ = scout.plan(book)
        self.assertEqual((phase, today), ("daily", [tasks[7], tasks[5]]))


class MergeAndCoverage(unittest.TestCase):
    def test_same_startup_from_two_scouts(self):
        found = scout.merge([], scout.clean([startup("Acme GmbH", "https://www.acme.de")], "Münster", "hubs"))
        found = scout.merge(found, scout.clean([startup("Acme", "acme.de/about")], "Münster", "news"))
        self.assertEqual([f["seenBy"] for f in found], [["hubs", "news"]])

    def test_coverage_per_region(self):
        found = []
        for name, seen in [("A", "hubs"), ("B", "hubs"), ("C", "news"), ("D", "hubs"), ("D", "news"), ("E", "hubs"),
                           ("E", "web"), ("F", "hubs"), ("F", "news"), ("F", "web")]:
            found = scout.merge(found, scout.clean([startup(name, None)], "Münster", seen))
        found = scout.merge(found, scout.clean([startup("Far", "far.de", inRegion=False)], "Münster", "hubs"))
        cov = scout.coverage(found, "Münster")
        self.assertEqual((cov["found"], cov["estimate"]), (6, round(6 + 4 / 5 * 9 / 4)))       # Chao2: 3 once, 2 twice


class Candidates(unittest.TestCase):
    def test_only_plausible_finds_become_candidates(self):
        found = [startup("Ok", "https://ok.de"), startup("Old", "https://old.de", status="inaktiv"),
                 startup("NoSite", None), startup("Edge", "https://edge.de", isStartup="grenzfall"),
                 startup("OtherCity", "https://o.de", inRegion=False)]
        c = scout.candidates(found)
        self.assertEqual([x["name"] for x in c], ["Ok", "OtherCity"])
        self.assertEqual((c[0]["source"]["name"], c[0]["sectorHint"]), ("Claude-Scout", "Software & SaaS"))


class Run(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.old = scout.FOUND, scout.TASKS, scout.BUILD_TASKS, scout.BUDGET_USD, scout.BUILD_AGENTS
        scout.FOUND, scout.TASKS = (os.path.join(self.dir.name, f) for f in ("found.json", "tasks.json"))
        scout.BUILD_TASKS = 3

    def tearDown(self):
        scout.FOUND, scout.TASKS, scout.BUILD_TASKS, scout.BUDGET_USD, scout.BUILD_AGENTS = self.old
        self.dir.cleanup()

    def test_failed_task_stays_open(self):
        client = FakeClient([response("tool_use", [report([startup("A", "a.de")])]), RuntimeError("down"),
                             response("tool_use", [report([startup("B", "b.de")])])])
        state = {}
        self.assertEqual(len(scout.run(state, client=client, **quiet)), 2)
        book = scout.load(scout.TASKS, {})
        self.assertEqual(sorted(bool(e.get("done")) for e in book.values()), [False, True, True])
        failed = next(k for k, e in book.items() if not e.get("done"))
        self.assertIn(failed, [scout.key(t) for t in scout.plan(book)[1]])            # tried again tomorrow
        self.assertEqual(len(scout.run(state, client=FakeClient([]), **quiet)), 2)     # second run today: nothing sent

    def test_budget_stops_new_scouts(self):
        scout.BUILD_AGENTS, scout.BUDGET_USD = 1, 0.05                                  # 10 searches = $0.10
        client = FakeClient([response("tool_use", [report([startup("A", "a.de")])], searches=10)] * 3)
        scout.run({}, client=client, **quiet)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(len(scout.load(scout.TASKS, {})), 1)                          # the others stay open, no failed try

    def test_damaged_task_list_does_not_restart_the_build_phase(self):
        with open(scout.TASKS, "w", encoding="utf-8") as f:
            f.write("{broken")
        with self.assertRaises(ValueError):
            scout.run({}, client=FakeClient([]), **quiet)


class Cost(unittest.TestCase):
    def test_cost(self):
        u = {"input_tokens": 1_000_000, "output_tokens": 100_000, "web_search_requests": 10}
        self.assertAlmostEqual(claude_agent.cost(u, "claude-opus-5-5"), 4 + 2 + 0.1)
        self.assertAlmostEqual(claude_agent.cost(u, "claude-haiku-5-5"), 0.1 + 0.05 + 0.1)


if __name__ == "__main__":
    unittest.main()
