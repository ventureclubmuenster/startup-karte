"""What is on the map and what is not; scouted.csv. Run: python -m unittest discover -s pipeline"""
import os
import tempfile
import unittest
from unittest import mock

import enrich
import run
import scouted


def cand(name="Acme", source="STARTPLATZ", **kw):
    c = {"id": "acme.de", "name": name, "website": "https://acme.de", "city": "Köln",
         "sources": [{"name": source, "url": ""}], "web": {"alive": True, "website": "https://acme.de", "plz": "50667", "city": "Köln"},
         "geo": {"lat": 50.9, "lng": 6.9, "city": "Köln", "state": "Nordrhein-Westfalen", "precision": "address"}}
    return {**c, **kw}


class Map(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for p in (mock.patch.object(run, "REVIEW", os.path.join(self.dir.name, "review.csv")), mock.patch.object(run, "log")):
            p.start()
            self.addCleanup(p.stop)

    def on_map(self, c, **override):
        return run.build([c], {}, {"acme.de": override} if override else {}, {})

    def test_exits_and_old_companies_are_left_out(self):
        self.assertFalse(self.on_map(cand("Acme (Exit)")))
        self.assertFalse(self.on_map(cand(foundedYear=2015)))
        self.assertFalse(self.on_map(cand(pitch="Acme wurde 2011 gegründet.")))
        self.assertFalse(self.on_map(cand(), foundedYear="2009"))
        self.assertTrue(self.on_map(cand(foundedYear=2016)))
        self.assertIsNone(self.on_map(cand())[0]["foundedYear"])        # unknown year stays

    def test_manual_line_brings_an_entry_back(self):
        self.assertTrue(self.on_map(cand("Acme (Exit)"), exclude="0"))
        self.assertFalse(self.on_map(cand(), exclude="1"))

    def test_left_out_entries_are_not_kept_for_a_week(self):
        def kept(old, **o):
            return run.keep_known([], {"acme.de": {"id": "acme.de", "name": "Acme", **old}}, {"acme.de": o}, {})
        self.assertTrue(kept({}))
        self.assertFalse(kept({"name": "Acme (Exit)"}))
        self.assertFalse(kept({"foundedYear": 2010}))
        self.assertFalse(kept({}, foundedYear="2010"))
        self.assertFalse(kept({}, exclude="1"))

    def test_scout_find_needs_the_reported_city_in_the_impressum(self):
        self.assertTrue(self.on_map(cand(source=scouted.SOURCE)))
        self.assertFalse(self.on_map(cand(source=scouted.SOURCE, city="Berlin")))
        self.assertIn("acme.de", run.load_review())
        both = cand(source=scouted.SOURCE, city="Berlin")
        both["sources"].append({"name": "Startup-Radar", "url": ""})
        self.assertTrue(self.on_map(both))


class Year(unittest.TestCase):
    def test_founding_year(self):
        for text, year in (("Das 2021 gegründete Startup", 2021), ("Acme was founded in July 2017 in Munich", 2017),
                           ("Gründungsjahr: 2019", 2019), ("im Jahr 2015 in Köln gegründet", 2015),
                           ("Gegründet 2018. Partner, gegründet 1991.", None), ("Umsatz 2020 verdoppelt", None),
                           ("founded in 2999", None), (None, None)):
            self.assertEqual(enrich.founding_year(text), year, text)


class Place(unittest.TestCase):
    def test_postcode_beats_wrong_coordinates(self):
        places = {"48149": ("Münster", 51.96, 7.6), "15236": ("Frankfurt (Oder)", 52.32, 14.49), "82152": ("Planegg", 48.1, 11.43)}

        def geocode(plz=None, city=None):
            if city == "Frankfurt":                 # like Nominatim: the city name wins over the postcode
                return {"city": "Frankfurt am Main", "state": "x", "lat": 50.11, "lng": 8.68, "precision": "plz"}
            if plz in places and city != "Planegg Martinsried":
                name, lat, lng = places[plz]
                return {"city": name, "state": "x", "lat": lat, "lng": lng, "precision": "plz"}
        with mock.patch.object(enrich, "geocode", geocode):
            hint = {"precision": "address", "state": ""}
            wrong = enrich.name_place({**hint, "lat": 52.52, "lng": 13.39, "city": "Muenster", "plz": "48149"})
            self.assertEqual((wrong["city"], wrong["lat"], wrong["precision"]), ("Münster", 51.96, "plz"))
            right = enrich.name_place({**hint, "lat": 52.317, "lng": 14.495, "city": "Frankfurt", "plz": "15236"})
            self.assertEqual((right["city"], right["lat"], right["precision"]), ("Frankfurt (Oder)", 52.317, "address"))
            self.assertEqual(enrich.name_place({**hint, "lat": 48.1, "lng": 11.4, "city": "Planegg Martinsried", "plz": "82152"})["city"], "Planegg")
            unknown = {**hint, "lat": 1, "lng": 1, "city": "Nowhere", "plz": ""}
            self.assertEqual(enrich.name_place(unknown), unknown)


class Scouted(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for p in (mock.patch.object(scouted, "INBOX", self.dir.name),
                  mock.patch.object(scouted, "FOUND", os.path.join(self.dir.name, "scouted.csv"))):
            p.start()
            self.addCleanup(p.stop)

    def test_queue(self):
        first, second = scouted.claim(), scouted.claim()
        self.assertEqual((first, second), ("berlin-hubs", "muenchen-hubs"))
        self.assertEqual(scouted.claim("Bonn"), "bonn-hubs")
        os.utime(scouted._path(first, "claim"), (1, 1))              # that scout stopped long ago
        self.assertEqual(scouted.claim(), first)
        with open(scouted._path(first, "done"), "w"):
            pass
        os.utime(scouted._path(first, "claim"), (1, 1))
        self.assertNotEqual(scouted.claim(), first)

    def test_finds_are_saved_and_merged(self):
        a = "Acme | acme.de | Köln | | KI & Daten | Prüft Bauteile. | https://hub.de"
        self.assertEqual(scouted.save_finds("koeln-hubs", [a, a, "No site | | | | | |", "x", "",
                                                           "L | linkedin.com/acme | Köln | | | | "])[0], 1)
        n, bad = scouted.save_finds("koeln-web2", [a.replace("acme.de", "https://www.acme.de/en").replace("Köln | |", "Köln | 2021 |"),
                                                   "B | b.de | Köln | ca. 2020 | Quatsch | | "])
        self.assertEqual((n, bad), (2, []))
        scouted.collect()
        rows = scouted.collect()                                     # twice changes nothing
        self.assertEqual([(r["name"], r["foundBy"], r["foundedYear"], r["sector"]) for r in rows],
                         [("Acme", "hubs web", "2021", "KI & Daten"), ("B", "web", "", "")])
        self.assertEqual(scouted.candidates()[0]["foundedYear"], 2021)
        self.assertIn("Already saved, do not look these up again: Acme", scouted.instructions("koeln-hubs"))

    def test_blocked_sources_and_broken_umlauts(self):
        self.assertEqual(scouted.save_finds("muenchen-hubs", ["A | a.de | M\ufffdnchen | | | f\ufffdr | https://hub.de",
                                                              "B | b.de | München | | | | https://www.startbase.de/news/x"])[0], 1)
        row = scouted.read_task("muenchen-hubs")[0]
        self.assertEqual((row["city"], row["pitch"]), ("München", ""))
        self.assertEqual([scouted.decode("Köln für".encode(e)) for e in ("utf-8", "cp1252")], ["Köln für"] * 2)

    def test_blocked_sites_are_never_opened(self):
        with mock.patch.object(scouted, "get") as get:
            for url in ("https://www.linkedin.com/company/x", "https://app.dealroom.co/x", "https://x.com/a"):
                self.assertIn("BLOCKED", scouted.page(url))
            self.assertFalse(get.called)
        self.assertFalse(scouted.BLOCKED.search("netflix.com"))

    def test_no_file_no_finds(self):
        self.assertEqual(scouted.candidates(), [])


class SameName(unittest.TestCase):
    def test_company_in_the_impressum(self):
        self.assertTrue(run.same_name("oneLake GmbH", "ONELAKE", "onelake.ai"))
        self.assertTrue(run.same_name("CoArchitect UG (haftungsbeschränkt)", "CoArchitect", "coarchitect.de"))
        self.assertTrue(run.same_name("Fablon Technologies GmbH", "Fablon", "fablon.io"))
        self.assertFalse(run.same_name("Müller Webdesign GmbH", "Fablon", "fablon.io"))
        self.assertFalse(run.same_name(None, "Fablon", "fablon.io"))
        self.assertFalse(run.same_name("GmbH", "Fablon", "fablon.io"))


class Merge(unittest.TestCase):
    def entry(self, name, site, legal, source="A"):
        return {"id": site, "name": name, "legalName": legal, "sources": [{"name": source}], "funding": [],
                "foundedYear": None, "firstSeen": "2026-12-27"}

    def test_two_websites_of_one_company(self):
        out = run.merge_same_company([self.entry("Adap", "adap.com", "Flower Labs GmbH"),
                                      self.entry("Flower Labs", "flower.ai", "Flower Labs GmbH", "B")])
        self.assertEqual([s["name"] for s in out], ["Flower Labs"])
        self.assertEqual(len(out[0]["sources"]), 2)

    def test_host_in_the_impressum_merges_nothing(self):
        out = run.merge_same_company([self.entry("Vreed", "vreed.de", "ERGO Versicherung AG"),
                                      self.entry("Depot", "depot.de", "ERGO Versicherung AG")])
        self.assertEqual(len(out), 2)


class ScoutLines(unittest.TestCase):
    def row(self, website, pitch="Software für Labore."):
        return {"name": "Acme", "website": website, "source": "", "city": "Berlin", "pitch": pitch}

    def test_only_real_websites(self):
        self.assertTrue(scouted.usable(self.row("https://acme.de")))
        self.assertFalse(scouted.usable(self.row("https://apps.apple.com/us/app/acme/id1")))
        self.assertFalse(scouted.usable(self.row("https://www.deutsche-startups.de/tag/acme/")))

    def test_trial_lines_do_not_count(self):
        self.assertFalse(scouted.usable(self.row("https://acme.de", "dummy")))


class Pitch(unittest.TestCase):
    def test_empty_pitch_gives_way_to_the_website(self):
        self.assertEqual(run.pitch_of("Software-Startup aus Hamburg.", "Wir planen Touren."), "Wir planen Touren.")
        self.assertEqual(run.pitch_of("Software-Startup aus Hamburg.", None), "Software-Startup aus Hamburg.")
        self.assertEqual(run.pitch_of("Plant Touren für Handwerker.", "Startseite"), "Plant Touren für Handwerker.")


if __name__ == "__main__":
    unittest.main()
