import os
import re
import unittest

from sectors import CATEGORIES, UNKNOWN, fix_umlauts, refine


class Categories(unittest.TestCase):
    def test_rough_ones_become_finer(self):
        for rough, pitch, want in [
            ("Industrie & Hardware", "Modulare Roboter für den Mittelstand.", "Robotik"),
            ("Industrie & Hardware", "Sensorik mit Echtzeitdaten für Schweißprozesse.", "Industrie & Hardware"),
            ("Software & SaaS", "Sicherheitssoftware für digitale Identitäten.", "IT-Sicherheit"),
            ("Konsum & Food", "Gewürzte Sonnenblumenkerne als Snack.", "Food & Getränke"),
            ("Gesundheit & Bio", "Begleitet Menschen nach einem Psychiatrieaufenthalt.", "Gesundheit & Pflege"),
            ("Bildung & HR", "Matching-Plattform für passende Jobs und Bewerber.", "HR & Recruiting"),
            ("Bildung & HR", "Lernplattform für Studierende.", "Bildung"),
        ]:
            self.assertEqual(refine(rough, "Acme", pitch), want, pitch)

    def test_where_it_was_found_is_not_what_it_does(self):
        self.assertEqual(refine("Software & SaaS", "Acme", "Team aus dem Accelerator CyberLab in Karlsruhe."), "Software & SaaS")
        self.assertEqual(refine("Sonstige", "Acme", "Startup aus dem Netzwerk Bamberg Startups."), UNKNOWN)

    def test_fine_ones_stay(self):
        for c in ("Robotik", "Bildung", "Medizintechnik"):
            self.assertEqual(refine(c, "Acme", "Snacks"), c)

    def test_every_category_has_an_icon(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "app.js"), encoding="utf-8") as f:
            block = re.search(r"const SECTORS = \{(.*?)\};", f.read(), re.S).group(1)
        self.assertEqual(set(re.findall(r"'([^']+)': '", block)), set(CATEGORIES))

    def test_broken_umlauts(self):
        self.assertEqual(fix_umlauts("Infrastruktur fÃ¼r GeschÃ¤fte"), "Infrastruktur für Geschäfte")
        self.assertEqual(fix_umlauts("SÃO PAULO für Über"), "SÃO PAULO für Über")


if __name__ == "__main__":
    unittest.main()
