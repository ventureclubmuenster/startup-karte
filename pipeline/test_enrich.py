"""Company names from the Impressum. Run: python -m unittest discover -s pipeline"""
import unittest

from enrich import best_legal_name, clean_legal


class CleanLegal(unittest.TestCase):
    def check(self, cases):
        for raw, want in cases.items():
            with self.subTest(raw):
                self.assertEqual(clean_legal(raw), want)

    def test_text_in_front_is_cut(self):
        self.check({
            "Kontrolle. Die softgarden e-recruiting GmbH": "softgarden e-recruiting GmbH",
            "Zustimmung der softgarden e-recruiting GmbH": "softgarden e-recruiting GmbH",
            "Inhalte. Darüber hinaus übernimmt die Studydrive GmbH": "Studydrive GmbH",
            "Grafikelemente auf dieser Webseite liegen bei der skyXwash GmbH": "skyXwash GmbH",
            "Vertreter von agriportance GmbH": "agriportance GmbH",
            "Siemens Xcelerator Marketplace wird betrieben von der Siemens AG": "Siemens AG",
            "Für die woogency GmbH": "woogency GmbH",
            "Die anny GmbH": "anny GmbH",
            "Erfahrt mehr über das Unternehmen immersight GmbH": "immersight GmbH",
            "Impressum - Nebula Biocides GmbH": "Nebula Biocides GmbH",
            "2017 - 2026 emteria GmbH": "emteria GmbH",
            "2019 by kivili UG": "kivili UG",
            "2025 all rights reserved by suena GmbH": "suena GmbH",
            "Copyright 2015 - 2026 finative GmbH": "finative GmbH",
            "Copyright 2026 by Spherity GmbH": "Spherity GmbH",
        })

    def test_real_names_stay_whole(self):
        self.check({n: n for n in (
            "Haus der Zukunft GmbH", "Pets by Nature GmbH", "World of VR GmbH", "Gebr. Schmidt GmbH", "Prof. Müller GmbH",
            "Dr. Oetker GmbH", "2020 Capital GmbH", "Muster GmbH & Co. KG", "Agentur für digitale Wertschöpfung GmbH",
            "DGD Deutsche Gesellschaft für Datenschutz GmbH", "Better Bites UG (haftungsbeschränkt)", "24.de GmbH & Co. KG")})

    def test_no_name(self):
        self.check({n: None for n in (
            "Registernummer der GmbH", "Registernummer der GmbH & Co. KG", "Der GmbH & Co. KG", "Die GmbH", "Die AG", "Das UG")})


class BestLegalName(unittest.TestCase):
    def test_copyright_year(self):
        self.assertEqual(best_legal_name("© 2026 ad.nio GmbH"), "ad.nio GmbH")
        self.assertEqual(best_legal_name("Impressum\n2020 Capital GmbH\nBerlin"), "2020 Capital GmbH")
        self.assertEqual(best_legal_name("Datenschutz\n2026 SONNTAG Energy GmbH\nAnbieter: SONNTAG Energy GmbH"), "SONNTAG Energy GmbH")

    def test_article_in_name(self):
        self.assertEqual(best_legal_name("Impressum\nDie Digitalisten GmbH\nBerlin"), "Die Digitalisten GmbH")

    def test_spellings_count_together(self):
        self.assertEqual(best_legal_name("Vytal Global GmbH\nHetzner AG\nVYTAL Global GmbH"), "Vytal Global GmbH")

    def test_domain_beats_frequency(self):
        self.assertEqual(best_legal_name("AlsterScience GmbH\n4 Animals AlsterScience GmbH\n4 Animals AlsterScience GmbH",
                                         "https://alsterscience.com/"), "AlsterScience GmbH")
        self.assertEqual(best_legal_name("Medien Union GmbH\nMedien Union GmbH\n© 2026 get in GmbH", "https://www.get-in-it.de/"), "get in GmbH")

    def test_ties(self):
        self.assertEqual(best_legal_name("4 Animals AlsterScience GmbH\nAlsterScience GmbH"), "AlsterScience GmbH")
        self.assertEqual(best_legal_name("Medien Union GmbH\n© 2026 get in GmbH", "https://www.get-in-it.de/"), "get in GmbH")
        self.assertEqual(best_legal_name("Ivory Verwaltung GmbH\nIvory GmbH & Co. KG", "https://ivory.de"), "Ivory GmbH & Co. KG")


class HalfName(unittest.TestCase):
    def test_tail_of_a_name_is_no_name(self):
        from enrich import clean_legal
        self.assertIsNone(clean_legal("Technologies GmbH"))
        self.assertEqual(clean_legal("Beep Technologies GmbH"), "Beep Technologies GmbH")


if __name__ == "__main__":
    unittest.main()
