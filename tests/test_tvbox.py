import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import discover
import generate as gen
import run_all_cleaners
from check_dns import Network, ProbeError


class Publication(unittest.TestCase):
    def setUp(self):
        # 合成样本与正式候选数量无关，避免测试样本数变成线上发布下限。
        rows = [{"key": f"site{i}", "name": f"测试{i}", "categories": ["国产剧"],
                 "api": f"https://site{i}.example/api.php/provide/vod/"} for i in range(5)]
        self.rows = rows
        self.sites = gen.candidates(rows)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "config").mkdir()
        gen.write_all(self.root, {gen.POOL: rows, gen.HOME: gen.home_record(self.sites[:4]),
                                  **gen.compose(self.sites[:4], 4)})
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.root.rglob("*.json")}

    def run_with(self, passed, **kwargs):
        with patch.object(gen, "probe", side_effect=lambda site, *_: site in passed):
            return gen.run(Network(), root=self.root, **kwargs)

    def test_failed_site_removed_and_later_recovered(self):
        self.run_with(self.sites[1:], publish=True)
        self.assertEqual(gen.read(self.root / "tvboxvod.json")["sites"], self.sites[1:3])
        self.assertEqual(gen.read(self.root / "tvboxbackup.json")["sites"], self.sites[3:4])
        self.assertEqual(gen.read(self.root / gen.POOL), self.rows)
        self.run_with(self.sites, publish=True)
        self.assertEqual(gen.read(self.root / "tvboxvod.json")["sites"], self.sites[:3])
        self.assertEqual(gen.read(self.root / "tvboxbackup.json")["sites"], self.sites[3:4])

    def test_cross_check_excludes_failures_even_when_primary_resolver_passes(self):
        with patch.object(gen, "probe", return_value=True), patch.object(
                gen, "audit", side_effect=lambda site, *_: (site != self.sites[0], "sample")):
            files = gen.run(Network(), cross_checks=[Network()], root=self.root)
        self.assertEqual(files["tvboxvod.json"]["sites"], self.sites[1:3])
        self.assertEqual(files["tvboxbackup.json"]["sites"], self.sites[3:4])

    def test_no_blind_backfill_or_partial_write(self):
        baseline = self.snapshot()
        for passed in ([], self.sites[:1], self.sites[3:]):
            with self.assertRaises(ValueError):
                self.run_with(passed, publish=True)
            self.assertEqual(self.snapshot(), baseline)
        with self.assertRaises(ValueError):
            gen.compose(self.sites[:2], 5)
        with self.assertRaises(TypeError):
            gen.write_all(self.root, {"tvboxvod.json": {}, "tvboxbackup.json": object()})
        self.assertEqual(self.snapshot(), baseline)

    def test_read_only_preview(self):
        before = self.snapshot()
        self.run_with(self.sites[1:])
        self.assertEqual(self.snapshot(), before)

    def test_cloud_cannot_issue_home_approval(self):
        with patch.dict(os.environ, GITHUB_ACTIONS="true"):
            with self.assertRaises(ValueError):
                self.run_with(self.sites, record_home=True)
        with patch.dict(os.environ, GITHUB_ACTIONS=""):
            self.run_with(self.sites, record_home=True)
        record = gen.read(self.root / gen.HOME)
        self.assertEqual(gen.trusted(self.sites, record), self.sites)
        changed = dict(self.sites[0], api="https://changed.example/api/provide/vod")
        self.assertNotIn(changed, gen.trusted([changed], record))

    def test_cloud_media_failure_freezes_without_publishing_or_changing_home(self):
        before = self.snapshot()
        summary = self.root / "summary.md"
        with patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(summary)), patch.object(
                gen, "audit", return_value=(None, "清单 HTTP 403")), patch.object(gen, "write_all") as write:
            files = gen.run(Network(), root=self.root, cloud=True, publish=True)
            write.assert_not_called()
            self.assertEqual(files["tvboxvod.json"], gen.read(self.root / "tvboxvod.json"))
            self.assertIn("播放未确认", summary.read_text())
            with self.assertRaises(ValueError):
                gen.run(Network(), root=self.root, publish=True)
            with patch.dict(os.environ, GITHUB_ACTIONS=""), self.assertRaises(ValueError):
                gen.run(Network(), root=self.root, record_home=True)
        self.assertEqual(self.snapshot(), before)

    def test_cloud_does_not_mask_actual_api_errors(self):
        with patch.object(gen, "probe", side_effect=lambda s, *_: False if s == self.sites[0] else None):
            with self.assertRaises(ValueError):
                gen.run(Network(), root=self.root, cloud=True, publish=True)

    def test_cloud_refuses_malformed_previous_file(self):
        broken = gen.read(self.root / "tvboxmuti.json")
        broken["urls"][0]["url"] = "https://wrong.example/config.json"
        gen.write_all(self.root, {"tvboxmuti.json": broken})
        with patch.object(gen, "probe", return_value=None), self.assertRaises(ValueError):
            gen.run(Network(), root=self.root, cloud=True, publish=True)

    def test_missing_proof_blocks_publication(self):
        (self.root / gen.HOME).unlink()
        with self.assertRaises(ValueError):
            self.run_with(self.sites, publish=True)

    def test_retry_and_two_different_home_probes(self):
        with patch.object(gen, "audit", side_effect=[(False, "x"), (True, "ok")]) as audit:
            self.assertTrue(gen.probe(self.sites[0], Network(), False))
            self.assertEqual([c.args[2] for c in audit.call_args_list], list(gen.WORDS))
        with patch.object(gen, "audit", side_effect=[(True, "ok"), (False, "x"), (False, "x")]):
            self.assertFalse(gen.probe(self.sites[0], Network(), True))

    def test_candidates_are_not_arbitrary_configs(self):
        row = self.rows[0]
        for changes in ({"jar": "plugin"}, {"api": "http://bad.example/api/provide/vod"},
                        {"api": row["api"] + "?key=example"}, {"categories": ["成人"]},
                        {"categories": []}, {"name": "加群"}):
            with self.assertRaises((ValueError, ProbeError)):
                gen.candidates([dict(row, **changes)])
        with self.assertRaises(ValueError):
            gen.candidates([row, dict(row, key="other")])

    def test_discovery_only_reports_clean_https_endpoints(self):
        row = self.sites[0]
        data = {"sites": [row, dict(row, type=3), dict(row, name="成人"), None,
                          dict(row, playUrl="external"), dict(row, api=row["api"] + "?key=example"),
                          dict(row, api="https://127.0.0.1/api/provide/vod"), dict(row, jar="bad")]}
        self.assertEqual([api for _, api in discover.extract(data)], [row["api"]])
        with self.assertRaises(ProbeError):
            list(discover.extract({"error": 403}))

    def test_live_circuit_breaker(self):
        old = self.root / "tvboxlive.txt"
        old.write_text("last good")
        with patch.object(run_all_cleaners, "build_cleaned_live_channels", return_value=1):
            with self.assertRaises(ValueError):
                run_all_cleaners.refresh_live(self.root)
        self.assertEqual(old.read_text(), "last good")


if __name__ == "__main__":
    unittest.main()
