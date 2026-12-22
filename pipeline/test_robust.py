"""A bad night must not remove startups: passing errors are not cached, known entries are kept a while.
Run: python -m unittest discover -s pipeline"""
import datetime as dt
import io
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

import http_util
import run


class Reply(io.BytesIO):
    def __init__(self, url, body, status=200):
        super().__init__(body.encode())
        self.status, self._url = status, url
        self.headers = mock.Mock(get_content_charset=lambda: "utf-8")

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Cache(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.old = http_util.CACHE_DIR, http_util._wait
        http_util.CACHE_DIR, http_util._wait = self.dir.name, (lambda *a: None)

    def tearDown(self):
        http_util.CACHE_DIR, http_util._wait = self.old
        self.dir.cleanup()

    def fetch(self, answer, max_age_days=7):
        def urlopen(req, **kw):
            if isinstance(answer, Exception):
                raise answer
            return Reply(req.full_url, answer)
        with mock.patch("urllib.request.urlopen", urlopen):
            return http_util.get("https://acme.de/impressum", respect_robots=False, max_age_days=max_age_days)

    def test_timeout_is_not_stored(self):
        self.assertEqual(self.fetch(TimeoutError())[1], 0)
        self.assertEqual(self.fetch("HRB 123")[2], "HRB 123")           # next run asks again

    def test_last_good_copy_survives_a_bad_night(self):
        self.fetch("HRB 123")
        server_error = urllib.error.HTTPError("u", 503, "busy", {}, None)
        self.assertEqual(self.fetch(server_error, max_age_days=0)[2], "HRB 123")
        self.assertEqual(self.fetch(TimeoutError(), max_age_days=0)[2], "HRB 123")

    def test_real_answers_are_stored(self):
        self.fetch(urllib.error.HTTPError("u", 404, "gone", {}, None))
        self.assertEqual(self.fetch("too late")[1], 404)                # a 404 counts until it expires

    def test_old_stored_errors_are_asked_again(self):
        path = os.path.join(self.dir.name, "x.json")
        os.makedirs(self.dir.name, exist_ok=True)
        key = __import__("hashlib").sha1(b"https://acme.de/impressum").hexdigest()
        os.makedirs(os.path.join(self.dir.name, key[:2]))
        with open(os.path.join(self.dir.name, key[:2], key + ".json"), "w", encoding="utf-8") as f:
            f.write('{"url": "", "final_url": "", "status": 0, "text": ""}')
        self.assertEqual(self.fetch("HRB 123")[2], "HRB 123")


def entry(id_, name=None, register=None):
    return {"id": id_, "name": name or id_.split(".")[0], "register": register, "verified": bool(register), "legalName": None}


class KeepKnown(unittest.TestCase):
    def setUp(self):
        self.old_log, run.log = run.log, (lambda *a: None)

    def tearDown(self):
        run.log = self.old_log

    def test_briefly_missing_startup_stays_then_goes(self):
        previous = {"a.de": entry("a.de"), "b.de": entry("b.de")}
        state = {}
        out = run.keep_known([entry("a.de")], previous, {}, state)
        self.assertEqual([s["id"] for s in out], ["a.de", "b.de"])
        state["_seen"]["b.de"] = (dt.date.fromisoformat(run.TODAY) - dt.timedelta(days=run.KEEP_DAYS + 1)).isoformat()
        out = run.keep_known([entry("a.de")], previous, {}, state)
        self.assertEqual([s["id"] for s in out], ["a.de"])
        self.assertNotIn("b.de", state["_seen"])

    def test_known_register_number_is_kept(self):
        reg = {"court": "Amtsgericht Münster", "number": "HRB 1"}
        out = run.keep_known([entry("a.de")], {"a.de": entry("a.de", register=reg)}, {}, {})
        self.assertEqual((out[0]["register"], out[0]["verified"]), (reg, True))

    def test_manual_removal_applies_at_once(self):
        out = run.keep_known([], {"b.de": entry("b.de")}, {"b.de": {"exclude": "1"}}, {})
        self.assertEqual(out, [])

    def test_new_website_no_double_entry(self):
        out = run.keep_known([entry("acme.com", "Acme")], {"acme.de": entry("acme.de", "Acme")}, {}, {})
        self.assertEqual([s["id"] for s in out], ["acme.com"])


if __name__ == "__main__":
    unittest.main()
