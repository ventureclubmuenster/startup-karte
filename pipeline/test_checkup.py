"""Daily two-stage checkup without the API. Run: python -m unittest discover -s pipeline"""
import csv
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

import checkup
from test_scout import FakeClient, usage


def checks_response(checks):
    return NS(stop_reason="tool_use", usage=usage(), stop_details=None, container=None,
              content=[NS(type="tool_use", name="report_checks", id="t", input={"checks": checks})])


def entry(id_, **kw):
    return {"id": id_, "name": id_.split(".")[0], "website": f"https://{id_}", "city": "Münster",
            "sector": "Software & SaaS", "pitch": "x", "legalName": None, "firstSeen": "2026-01-01", **kw}


def check(id_, verdict="ok", confidence="hoch", **kw):
    return {"id": id_, "verdict": verdict, "sector": None, "city": None, "name": None,
            "confidence": confidence, "reason": "laut Impressum", "sourceUrl": f"https://{id_}/impressum", **kw}


class Checkup(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.old = checkup.AUTO, checkup.PROPOSALS, checkup.SECOND, checkup.page
        checkup.page = lambda s: {"website": "Seitentext", "impressum": ""}
        checkup.AUTO = os.path.join(self.dir.name, "overrides_auto.csv")
        checkup.PROPOSALS = os.path.join(self.dir.name, "checkup.csv")

    def tearDown(self):
        checkup.AUTO, checkup.PROPOSALS, checkup.SECOND, checkup.page = self.old
        self.dir.cleanup()

    def rows(self, path):
        with open(path, encoding="utf-8") as f:
            return list(csv.DictReader(r for r in f if not r.startswith("#")))

    def test_cheap_check_first_second_opinion_decides(self):
        startups = [entry(f"{x}.de") for x in "abcde"]
        client = FakeClient([
            checks_response([                                                        # stage 1: Haiku
                check("a.de", "korrektur", sector="KI & Daten"),                    # sector, confident -> automatic
                check("b.de", "korrektur", city="Telgte"),                          # city -> second opinion
                check("c.de", "inaktiv"),                                           # closing -> second opinion
                check("d.de", "korrektur", sector="Raumfahrt"),                     # not a sector -> dropped
                check("e.de", "inaktiv"),
                check("x.de", "korrektur", sector="KI & Daten"),                    # not asked for -> dropped
            ]),
            checks_response([                                                        # stage 2: Opus
                check("b.de", "korrektur", city="Telgte"),                          # confirmed -> automatic
                check("c.de", "inaktiv"),                                           # confirmed -> a member decides
                check("e.de", "ok"),                                                # first check was wrong -> nothing
            ])])
        state = {}
        self.assertTrue(checkup.run(startups, state, log=lambda *a: None, client=client))
        self.assertEqual([x["model"] for x in client.calls], [checkup.MODEL, checkup.SECOND_MODEL])
        self.assertEqual([t["name"] for t in client.calls[0]["tools"]], ["report_checks"])       # no web search in stage 1
        self.assertIn("web_search", [t["name"] for t in client.calls[1]["tools"]])
        self.assertIn("Seitentext", client.calls[0]["messages"][0]["content"])
        self.assertEqual({(r["domain"], r["field"], r["value"]) for r in self.rows(checkup.AUTO)},
                         {("a.de", "sector", "KI & Daten"), ("b.de", "city", "Telgte")})
        self.assertEqual([(r["id"], r["field"]) for r in self.rows(checkup.PROPOSALS)], [("c.de", "exclude")])
        self.assertEqual(len(state["_checkup"]["checked"]), 5)
        self.assertEqual(state["_checkup"]["queue"], {})

    def test_queue_waits_for_the_next_day(self):
        checkup.SECOND = 1
        state = {}
        checkup.run([entry("a.de"), entry("b.de")], state, log=lambda *a: None, client=FakeClient([
            checks_response([check("a.de", "inaktiv"), check("b.de", "inaktiv")]), checks_response([check("a.de", "ok")])]))
        self.assertEqual(list(state["_checkup"]["queue"]), ["b.de"])

    def test_decisions(self):
        with open(checkup.PROPOSALS, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=checkup.PROPOSAL_HEADER)
            w.writeheader()
            w.writerow({"decision": "ja", "id": "b.de", "field": "city", "proposed": "Telgte"})
            w.writerow({"decision": "nein", "id": "c.de", "field": "exclude", "proposed": "1"})
            w.writerow({"decision": "", "id": "e.de", "field": "name", "proposed": "E"})
        state = {}
        self.assertEqual(checkup.apply_decisions(state, log=lambda *a: None), 1)
        self.assertEqual([(r["domain"], r["value"]) for r in self.rows(checkup.AUTO)], [("b.de", "Telgte")])
        self.assertEqual([r["id"] for r in self.rows(checkup.PROPOSALS)], ["e.de"])
        # a rejected proposal is not made again
        client = FakeClient([checks_response([check("c.de", "inaktiv")])] * 2)
        checkup.run([entry("c.de")], state, log=lambda *a: None, client=client)
        self.assertEqual([r["id"] for r in self.rows(checkup.PROPOSALS)], ["e.de"])

    def test_order_new_then_unchecked_then_oldest(self):
        startups = [entry("old.de"), entry("seen.de"), entry("never.de"), entry("new.de", firstSeen=checkup.TODAY),
                    entry("nosite.de", website=None)]
        checked = {"seen.de": "2026-01-02", "old.de": "2025-12-01"}
        self.assertEqual([s["id"] for s in checkup.pick(startups, checked, 10)], ["new.de", "never.de", "old.de", "seen.de"])

    def test_grows_with_the_map(self):
        self.assertEqual([checkup.per_run(n) for n in (100, 1200, 22000)], [40, 40, 734])
        startups = [entry(f"s{i}.de") for i in range(1500)]
        client = FakeClient([checks_response([])] * 5)
        checkup.run(startups, {}, log=lambda *a: None, client=client)
        self.assertEqual(len(client.calls), 5)                           # 1500 / 30 days = 50 a day = 5 agents

    def test_skipped_without_credentials_keeps_decisions(self):
        old = os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ["ANTHROPIC_API_KEY"] = ""
        try:
            self.assertFalse(checkup.run([entry("a.de")], {}, log=lambda *a: None))
        finally:
            os.environ.pop("ANTHROPIC_API_KEY", None)
            if old is not None:
                os.environ["ANTHROPIC_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()
