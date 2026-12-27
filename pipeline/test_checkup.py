"""Gemini checkup without network and without a key. Run: python -m unittest discover -s pipeline"""
import io
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

import checkup

PAGE = "Acme baut Sensoren. Acme wurde 2012 in Köln gegründet."


def entry(sid="acme.de", source="STARTPLATZ", **kw):
    return {"id": sid, "name": sid, "legalName": None, "sector": "Sonstige", "pitch": "", "website": "https://" + sid,
            "foundedYear": None, "sources": [{"name": source, "url": ""}], **kw}


def answer(sid="acme.de", **kw):
    return {"id": sid, "verdict": "startup", "confidence": "hoch", "sector": "Sonstige", "foundedYear": None,
            "foundedQuote": None, "reason": "Grund", **kw}


def reply(checks, status="completed"):
    return io.BytesIO(json.dumps({"status": status, "steps": [
        {"type": "thought"},
        {"type": "model_output", "content": [{"type": "text", "text": json.dumps({"checks": checks})}]}]}).encode())


def refused(status, code):
    return urllib.error.HTTPError("u", status, "", {}, io.BytesIO(json.dumps({"error": {"code": code, "message": "m"}}).encode()))


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for name in ("AUTO", "PROPOSALS", "STATE"):
            p = mock.patch.object(checkup, name, os.path.join(self.dir.name, name))
            p.start()
            self.addCleanup(p.stop)

    def run_with(self, startups, checks, key="k"):
        self.logs = []
        with mock.patch.object(checkup, "pages", lambda s: PAGE), \
                mock.patch.object(checkup, "ask", side_effect=checks) as ask:
            checkup.run(startups, key, log=self.logs.append, sleep=lambda s: None)
        return ask


class Judge(Files):
    def test_sure_no_startup_leaves_only_filtered_sources(self):
        no = answer(verdict="kein_startup")
        self.assertEqual([r["field"] for r in checkup.judge(no, entry(), PAGE, set())[0]], ["exclude"])
        for source in ("High-Tech Gründerfonds", "VCM Startup Contacts"):
            auto, props = checkup.judge(no, entry(source=source), PAGE, set())
            self.assertEqual((auto, len(props)), ([], 1))
        both = entry()
        both["sources"].append({"name": "Startup-Radar", "url": ""})
        self.assertEqual(checkup.judge(no, both, PAGE, set())[0], [])

    def test_unsure_or_inactive_is_only_proposed(self):
        for a in (answer(verdict="kein_startup", confidence="mittel"), answer(verdict="inaktiv")):
            auto, props = checkup.judge(a, entry(), PAGE, set())
            self.assertEqual((auto, props[0]["proposed"]), ([], "1"))
        self.assertEqual(checkup.judge(answer(verdict="kein_startup", confidence="niedrig"), entry(), PAGE, set()), ([], []))

    def test_year_needs_a_real_quote(self):
        good = answer(foundedYear=2012, foundedQuote="Acme wurde 2012 in  Köln gegründet")
        self.assertEqual(checkup.judge(good, entry(), PAGE, set())[0][0]["value"], "2012")
        for bad in (answer(foundedYear=2012, foundedQuote="gegründet im Jahr 2012"),      # not on the page
                    answer(foundedYear=2013, foundedQuote="Acme wurde 2012 in Köln gegründet"),
                    answer(foundedYear=2012, foundedQuote=None),
                    answer(foundedYear="2012", foundedQuote="Acme wurde 2012 in Köln gegründet")):
            self.assertEqual(checkup.judge(bad, entry(), PAGE, set())[0], [])
        self.assertEqual(checkup.judge(good, entry(foundedYear=2018), PAGE, set())[0], [])    # known year stays

    def test_rejected_is_not_proposed_again(self):
        self.assertEqual(checkup.judge(answer(verdict="inaktiv"), entry(), PAGE, {"acme.de|exclude|1"}), ([], []))


class Run(Files):
    def test_foreign_ids_and_garbage_are_ignored(self):
        self.run_with([entry()], [[answer("other.de", verdict="kein_startup"), "x", {"id": None}]])
        self.assertEqual(checkup._read(checkup.AUTO), [])
        self.assertEqual(checkup.load_state()["checked"], {})

    def test_quota_stops_and_next_run_continues(self):
        many = [entry(f"s{i:02}.de") for i in range(15)]
        self.run_with(many, [[answer(s["id"]) for s in many[:10]], checkup.Stop("quota")])
        self.assertEqual(len(checkup.load_state()["checked"]), 10)
        ask = self.run_with(many, [[answer(s["id"]) for s in many[10:]]])
        self.assertEqual([e["id"] for e in ask.call_args[0][0]], [s["id"] for s in many[10:]])

    def test_filtered_sources_come_first(self):
        order = checkup.due([entry("a.de", "Startup-Radar"), entry("b.de"), entry("c.de", website=None)], {})
        self.assertEqual([s["id"] for s in order], ["b.de", "a.de"])

    def test_decisions(self):
        self.run_with([entry("a.de"), entry("b.de")], [[answer("a.de", verdict="inaktiv"), answer("b.de", verdict="inaktiv")]])
        rows = checkup._read(checkup.PROPOSALS)
        rows[0]["decision"], rows[1]["decision"] = "ja", "Nein"
        checkup._write(checkup.PROPOSALS, checkup.PROPOSAL_HEADER, rows, checkup.PROPOSAL_COMMENT)
        self.assertEqual(checkup.apply_decisions(checkup.load_state()), 1)
        self.assertEqual([r["domain"] for r in checkup._read(checkup.AUTO)], ["a.de"])
        self.assertEqual(checkup.load_state()["rejected"], ["b.de|exclude|1"])
        self.assertEqual(checkup._read(checkup.PROPOSALS), [])

    def test_without_key_nothing_is_sent(self):
        self.assertFalse(self.run_with([entry()], [], key="").called)


class Ask(unittest.TestCase):
    def ask(self, *answers):
        self.waits = []
        with mock.patch("urllib.request.urlopen", side_effect=answers) as self.open:
            return checkup.ask([{"id": "acme.de"}], "secret", self.waits.append)

    def test_request_and_answer(self):
        self.assertEqual(self.ask(reply([answer()]))[0]["id"], "acme.de")
        req = self.open.call_args[0][0]
        body = json.loads(req.data)
        self.assertNotIn("secret", req.full_url + req.data.decode())
        self.assertIs(body["store"], False)
        self.assertNotIn("tools", body)             # no Google Search: its terms forbid this use

    def test_busy_is_retried_quota_is_not(self):
        self.assertTrue(self.ask(refused(429, "rate_limit_exceeded"), refused(503, ""), reply([answer()])))
        self.assertEqual(len(self.waits), 2)
        for error in (refused(429, "quota_exceeded"), refused(401, "authentication"), refused(400, "invalid_request")):
            with self.assertRaises(checkup.Stop):
                self.ask(error)
            self.assertEqual(self.waits, [])

    def test_incomplete_answer_is_not_used(self):
        self.assertIsNone(self.ask(reply([answer()], status="incomplete")))


class Text(unittest.TestCase):
    def test_contact_data_is_removed(self):
        out = checkup.redact("Mail info@acme.de oder info (at) acme.de, Tel. +49 251 1234567 oder 0251/123 45 67. Seit 2012, 48149 Münster")
        self.assertNotRegex(out, r"acme\.de|1234567|45 67")
        self.assertIn("Seit 2012, 48149 Münster", out)

    def test_pdf_behind_the_about_link_is_skipped(self):
        site = {"https://acme.de": '<html><a href="/ueber-uns.pdf">Über uns</a> Acme baut Sensoren</html>',
                "https://acme.de/ueber-uns.pdf": "%PDF \ufffd\ufffd\x00<p "}
        with mock.patch.object(checkup, "get", lambda url, **kw: (url, 200, site[url])):
            self.assertEqual(checkup.pages(entry()), "Über uns Acme baut Sensoren")

    def test_key_file(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(checkup, "HERE", d), mock.patch.dict(os.environ):
            os.environ.pop("GEMINI_API_KEY", None)
            self.assertEqual(checkup.api_key(), "")
            with open(os.path.join(d, ".env"), "w", encoding="utf-8-sig") as f:
                f.write('GEMINI_API_KEY="abc"\n')
            self.assertEqual(checkup.api_key(), "abc")


if __name__ == "__main__":
    unittest.main()
