import datetime as dt
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_dns as net
import check_vod as vod
import generate as gen

MANIFEST = "#EXTM3U\n" + "".join(f"#EXTINF:4,\n{i}.ts\n" for i in range(12))
TS = (b"\x47" + bytes(187)) * 8
ITEM = {"vod_play_url": "第1集$https://media.example/watch.m3u8"}


class CheckPlayback(unittest.TestCase):
    def setUp(self):
        self.site = gen.candidates([{"key": "test", "name": "测试", "categories": ["国产剧"],
                                    "api": "https://site.example/api/provide/vod/"}])[0]
        self.category = self.site["categories"][0]
        self.recent = dict(ITEM, vod_id=1, vod_name="新剧", vod_pic="pic",
                           type_name=self.category, vod_time=str(dt.datetime.now(gen.CN).date()))
        self.match = dict(self.recent, vod_id=2, vod_name="爱情公寓")
        self.detail = dict(self.match)
        self.body = TS

    def serve(self, target, network, piece=False):
        if piece:
            return self.body, target
        if target.endswith(".m3u8"):
            return MANIFEST.encode(), target
        query = parse_qs(urlsplit(target).query)
        item = self.match if "wd" in query else self.detail if "ids" in query else self.recent
        return json.dumps({"class": [{"type_name": self.category, "type_id": 2}],
                           "list": [item]}).encode(), target

    def run_probe(self):
        with patch.object(vod, "fetch", side_effect=self.serve) as fetch:
            ok, msg = vod.audit(self.site, net.Network(), "爱情公寓")
            pieces = [c.args[0] for c in fetch.call_args_list if c.kwargs.get("piece")]
        return ok, msg, pieces

    def test_read_first_and_middle_of_search_and_recent(self):
        ok, msg, pieces = self.run_probe()
        self.assertTrue(ok, msg)
        self.assertEqual(pieces, ["https://media.example/0.ts", "https://media.example/6.ts"] * 2)

    def test_detect_old_results_and_fake_matches(self):
        self.recent["vod_time"] = "2019-01-01"
        self.assertIn("七天", self.run_probe()[1])
        self.recent["vod_time"] = str(dt.datetime.now(gen.CN).date())
        self.detail["vod_id"] = 999
        self.assertIn("不符", self.run_probe()[1])
        self.match["vod_name"] = "爱情公寓 解说"
        self.assertIn("未命中", self.run_probe()[1])

    def test_only_media_403_404_can_be_inconclusive(self):
        for status in (403, 404, 500):
            def block(target, network, piece=False):
                if target.endswith(".m3u8"):
                    raise net.HTTPStatusError(status)
                return self.serve(target, network, piece)
            with patch.object(vod, "fetch", side_effect=block):
                ok, msg = vod.audit(self.site, net.Network(), "爱情公寓")
                self.assertIs(ok, None if status in (403, 404) else False)
                if ok is None:
                    self.assertIn("分类清单", msg)
                    self.assertIn("搜索清单", msg)
            with patch.object(vod, "fetch", side_effect=net.HTTPStatusError(status)):
                ok, msg = vod.audit(self.site, net.Network(), "爱情公寓")
                self.assertIs(ok, False)
                self.assertIn("首页", msg)

    def test_downloaded_html_is_not_a_segment(self):
        self.body = b"<html>" * 500
        self.assertIn("MPEG-TS", self.run_probe()[1])

    def test_status_and_substrings_do_not_pass(self):
        for body in (b"{}", b"<html>sites { .m3u8</html>", b'{"code":403}', b'{"list":[]}'):
            with patch.object(vod, "fetch", return_value=(body, "https://config.example/")):
                ok, msg = vod.audit(self.site, net.Network(), "爱情公寓")
                self.assertFalse(ok)
                self.assertIn("首页", msg)

    def test_follow_nested_manifest_relative_to_redirect(self):
        master = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nsub/video.m3u8"
        with patch.object(vod, "fetch", side_effect=[
                (master, "https://cdn.example/path/master.m3u8"),
                (MANIFEST.encode(), "https://cdn.example/path/sub/video.m3u8"),
                (TS, ""), (TS, "")]) as fetch:
            vod.check_video(ITEM, net.Network(), False)
            self.assertEqual(fetch.call_args_list[1].args[0], "https://cdn.example/path/sub/video.m3u8")
            self.assertEqual(fetch.call_args_list[-1].args[0], "https://cdn.example/path/sub/6.ts")

    def test_reject_unverified_playlists(self):
        for text in ("<html>.m3u8</html>", "#EXTM3U\n", "#EXTM3U\n#EXTINF:3\n1.ts",
                     MANIFEST + "#EXT-X-KEY:METHOD=AES-128\n", MANIFEST.replace("#EXTM3U", "")):
            with patch.object(vod, "fetch", return_value=(text.encode(), "https://example.org/")):
                with self.assertRaises(net.ProbeError):
                    vod.check_video(ITEM, net.Network(), False)


class CheckNetwork(unittest.TestCase):
    def test_private_dns_and_virtual_proxy_ranges(self):
        for ip in ("192.168.1.1", "127.0.0.1", "169.254.169.254", "198.18.0.10", "224.0.0.1"):
            with patch("socket.getaddrinfo", return_value=[(None, None, None, None, (ip, 443))]):
                with self.assertRaises(net.ProbeError):
                    net.resolve("example.org", net.Network())
        for target in ("file:///tmp/test", "http://example.org", "https://u@example.org/",
                       "https://example.org:999/", "https://127.0.0.1/", "https://localhost/"):
            with self.assertRaises(net.ProbeError):
                net.fetch(target, net.Network())

    @patch("check_dns.resolve", return_value="1.1.1.1")
    @patch("check_dns.socket.socket")
    @patch("check_dns.TLS.wrap_socket")
    @patch("check_dns.http.client.HTTPSConnection")
    def test_encode_unicode_and_check_redirect(self, connection, wrap, stream, resolve):
        client = connection.return_value
        resp = client.getresponse.return_value.__enter__.return_value
        resp.status = 302
        resp.getheader.return_value = "https://127.0.0.1/secret"
        with self.assertRaises(net.ProbeError):
            net.fetch("https://cdn.example/剧.ts?a=%2F", net.Network(), piece=True)
        self.assertEqual(resolve.call_count, 1)
        self.assertEqual(client.request.call_args.args[1], "/%E5%89%A7.ts?a=%2F")
        self.assertEqual(client.request.call_args.kwargs["headers"]["Range"], "bytes=0-16383")
        self.assertEqual(wrap.call_args.kwargs["server_hostname"], "cdn.example")


if __name__ == "__main__":
    unittest.main()
