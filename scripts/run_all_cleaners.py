#!/usr/bin/env python3
"""直播与点播分别构建。单项故障时另一项仍可运行。"""
import argparse
import sys
import tempfile
from pathlib import Path

from check_dns import Network
from cleaner_live import build_cleaned_live_channels
from generate import ROOT, run


def refresh_live(root=ROOT):
    with tempfile.TemporaryDirectory(dir=root) as temp:
        staged = Path(temp) / "tvboxlive.txt"
        count = build_cleaned_live_channels(str(staged))
        if count < 60:
            raise ValueError(f"频道数不足 60（{count}），保留原直播")
        staged.replace(root / staged.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=["live", "vod"])
    args = parser.parse_args()
    failures = []
    for name, task in (("live", refresh_live), ("vod", lambda: run(Network(), publish=True))):
        if args.only and args.only != name:
            continue
        try:
            task()
        except Exception as exc:
            failures.append(name)
            print(f"{name} 构建失败", str(exc) if type(exc) is ValueError else type(exc).__name__)
    if failures:
        sys.exit("构建失败 " + ", ".join(failures))


if __name__ == "__main__":
    main()
