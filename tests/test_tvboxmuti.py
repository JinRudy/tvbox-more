"""Validate the public files together, including the client’s default first child."""
import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import generate as gen


class PublishedConfig(unittest.TestCase):
    def setUp(self):
        self.depot = gen.read(ROOT / "tvboxmuti.json")
        self.sites = gen.candidates(gen.read(ROOT / gen.POOL))
        self.record = gen.read(ROOT / gen.HOME)

    def test_default_depot_and_lives(self):
        self.assertEqual(set(self.depot), {"urls", "lives"})
        self.assertEqual([e["url"] for e in self.depot["urls"]], ["./tvboxvod.json", "./tvboxbackup.json"])
        self.assertEqual(self.depot["lives"], gen.LIVE)
        self.assertEqual(gen.LIVE[0]["url"], "https://tvbox.wushui.fun/tvboxlive.txt")
        for base in ("https://raw.githubusercontent.com/JinRudy/tvbox-more/main/", "https://tvbox.wushui.fun/"):
            for item in self.depot["urls"]:
                self.assertEqual(urljoin(base + "tvboxmuti.json", item["url"]), base + item["url"][2:])

    def test_configs_match_known_sites_in_candidate_order(self):
        self.assertEqual(set(self.record), {"date", "verified"})
        self.assertLessEqual(dt.date.fromisoformat(self.record["date"]), dt.datetime.now(gen.CN).date())
        allowed = gen.trusted(self.sites, self.record)
        self.assertEqual(len(allowed), len(self.record["verified"]), "接口变更后请重新验证家宽")
        actual = {"tvboxmuti.json": self.depot}
        deployed = []
        for entry in self.depot["urls"]:
            name = entry["url"][2:]
            config = gen.read(ROOT / name)
            self.assertTrue(config["sites"])
            self.assertEqual(set(config), {"sites", "lives"})
            for site in config["sites"]:
                self.assertIn(site, allowed)
                self.assertEqual(site["type"], 1)
                self.assertEqual(site["searchable"], 1)
                self.assertEqual(urlsplit(site["api"]).scheme, "https")
                self.assertFalse({"jar", "ext", "playUrl", "header"} & site.keys())
            deployed.extend(config["sites"])
            actual[name] = config
        self.assertEqual(len(deployed), len({urlsplit(s["api"]).hostname for s in deployed}))
        self.assertEqual(deployed, [s for s in allowed if s in deployed])
        self.assertEqual(actual, gen.compose(deployed, len(allowed)))
        for term in ("?key=", "token.json", "spider", "cookie", "proxy", "parses", "doh", "hosts", "99188.json", "9918.json"):
            self.assertNotIn(term, json.dumps(actual, ensure_ascii=False).lower())


if __name__ == "__main__":
    unittest.main()
