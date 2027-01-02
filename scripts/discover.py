#!/usr/bin/env python3
"""从仓库已有上游找新的原生 API，只报告，不运行代码、不自动信任外部配置。"""
import argparse
import json
from urllib.parse import urlsplit

from check_dns import Network, ProbeError, fetch
from generate import BLOCKED, POOL, ROOT, read, validate_api

FEEDS = (
    "https://raw.githubusercontent.com/qist/tvbox/master/jsm.json",
    "https://raw.githubusercontent.com/qist/tvbox/master/0827.json",
    "https://raw.githubusercontent.com/qist/tvbox/master/dianshi.json",
)


def extract(data):
    if not isinstance(data, dict) or not isinstance(data.get("sites"), list):
        raise ProbeError("未取得站点清单")
    for item in data["sites"]:
        if not isinstance(item, dict) or item.get("type") != 1:
            continue
        if (not item.get("searchable", 1) or BLOCKED.search(str(item.get("name", ""))) or
                any(item.get(k) for k in ("ext", "header", "jar", "playUrl", "click"))):
            continue
        api = item.get("api")
        if not isinstance(api, str):
            continue
        try:
            host = validate_api(api)
        except (ValueError, ProbeError):
            continue
        yield host, api


def discover(network):
    known = {urlsplit(row["api"]).hostname for row in read(ROOT / POOL)}
    suggestions = {}
    for feed in FEEDS:
        try:
            data, _ = fetch(feed, network)
            for host, api in extract(json.loads(data)):
                if host not in known:
                    suggestions.setdefault(host, (api, feed.rsplit("/", 1)[-1]))
        except (ValueError, OSError, ProbeError, RecursionError) as exc:
            print(f"::warning::跳过 {feed.rsplit('/', 1)[-1]}，{type(exc).__name__}")
    print(f"发现 {len(suggestions)} 个待审核域名，未修改候选池或发布文件")
    for api, source in suggestions.values():
        print(source, api)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dns")
    parser.add_argument("--interface")
    args = parser.parse_args()
    discover(Network(args.dns, args.interface))
