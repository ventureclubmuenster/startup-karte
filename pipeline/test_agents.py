"""The split between the GitHub run (map) and the Azure server (agents). Run: python -m unittest discover -s pipeline"""
import json
import os
import tempfile
import unittest

import agents
import checkup
import openregister
import run
import scout
from test_checkup import checks_response, check, entry
from test_scout import FakeClient, report, response, startup


class ServerRun(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = self.dir.name
        self.old = (agents.STATE, agents.MAP, scout.FOUND, scout.TASKS, scout.BUILD_TASKS,
                    checkup.AUTO, checkup.PROPOSALS, checkup.page)
        agents.STATE, agents.MAP = os.path.join(d, "agents_state.json"), os.path.join(d, "startups.json")
        scout.FOUND, scout.TASKS = os.path.join(d, "found.json"), os.path.join(d, "tasks.json")
        checkup.AUTO, checkup.PROPOSALS = os.path.join(d, "overrides_auto.csv"), os.path.join(d, "checkup.csv")
        checkup.page = lambda s: {"website": "Seitentext", "impressum": ""}
        scout.BUILD_TASKS = 1
        with open(agents.MAP, "w", encoding="utf-8") as f:
            json.dump({"startups": [entry("a.de")]}, f)

    def tearDown(self):
        (agents.STATE, agents.MAP, scout.FOUND, scout.TASKS, scout.BUILD_TASKS,
         checkup.AUTO, checkup.PROPOSALS, checkup.page) = self.old
        self.dir.cleanup()

    def test_writes_only_its_own_files(self):
        with open(agents.MAP, encoding="utf-8") as f:
            before = f.read()
        client = FakeClient([response("tool_use", [report([startup("Neu", "neu.de")])]),
                             checks_response([check("a.de", "korrektur", sector="KI & Daten")])])
        agents.log = lambda *a: None
        agents.main(client=client)
        self.assertEqual(sorted(os.listdir(self.dir.name)),
                         ["agents_state.json", "checkup.csv", "found.json", "overrides_auto.csv", "startups.json", "tasks.json"])
        with open(agents.MAP, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)                              # the map is the GitHub run's file
        state = scout.load(agents.STATE, {})
        self.assertIn("_scout", state)
        self.assertIn("_checkup", state)


class GitHubRun(unittest.TestCase):
    def test_reads_scout_finds_but_never_starts_agents(self):
        with tempfile.TemporaryDirectory() as d:
            old = (scout.FOUND, scout.run, run.REGISTRY_CACHE, run.SOURCES, run.submissions, run.news_signals,
                   run.startupradar_names, openregister.new_incorporations, run.log)
            try:
                scout.FOUND = os.path.join(d, "found.json")
                scout.save(scout.FOUND, scout.merge([], scout.clean([startup("Neu", "neu.de")], "Münster", "hubs")))

                def no_agents(*a, **k):
                    raise AssertionError("the GitHub run must not start Claude agents")
                scout.run = no_agents
                run.REGISTRY_CACHE = os.path.join(d, "registry.json")
                run.SOURCES, run.submissions, run.news_signals = {}, (lambda: []), (lambda: ([], []))
                run.startupradar_names, openregister.new_incorporations = (lambda: []), (lambda s: [])
                run.log = lambda *a: None
                cands = run.discover({})
                self.assertEqual([c["name"] for c in cands], ["Neu"])
                self.assertEqual(cands[0]["sources"][0]["name"], "Claude-Scout")
            finally:
                (scout.FOUND, scout.run, run.REGISTRY_CACHE, run.SOURCES, run.submissions, run.news_signals,
                 run.startupradar_names, openregister.new_incorporations, run.log) = old


if __name__ == "__main__":
    unittest.main()
