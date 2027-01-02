#!/usr/bin/env python3
"""从独立候选池生成点播主仓、备用仓和多仓。默认只读，需显式选择写入方式。"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from check_dns import Network, public_url
from check_vod import audit

ROOT = Path(__file__).resolve().parents[1]
POOL = "config/candidates.json"
HOME = "config/home_verified.json"
CN = dt.timezone(dt.timedelta(hours=8))
CATALOG = json.loads((ROOT / "config/depots.json").read_text(encoding="utf-8"))
PUBLIC = "https://tv-bilibili.minifog.org.cn/depot/"
LIVE = [{"name": "无水精选高可用电视与网络直播", "type": 0,
         "url": "https://tvbox.wushui.fun/tvboxlive.txt"}, *CATALOG["lives"]]
LOCAL_DEPOTS = [
    {"name": "无水 · 家庭直连", "url": "./tvboxvod.json"},
    {"name": "无水 · 备用直连", "url": "./tvboxbackup.json"},
]
DEPOTS = LOCAL_DEPOTS + [
    {"name": author["name"], "url": PUBLIC + author["id"] + ".json"}
    for author in CATALOG["authors"]
]
WORDS = ("爱情公寓", "西游记")
MIN_SITES = 2
PRIMARY_SIZE = 3
BLOCKED = re.compile(r"微信|防失联|加群|免费订阅|18\+|成人|情色|伦理|擦边|🔞")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_api(api):
    p = public_url(api)
    if (p.query or api != f"https://{p.hostname}{p.path}" or
            not re.fullmatch(r"/api(?:\.php)?/provide/vod(?:/from/[a-zA-Z0-9_-]+/at/json)?/?", p.path)):
        raise ValueError("仅支持无参数的 CMS JSON API")
    return p.hostname


def candidates(rows):
    """拒绝重复主机、凭据及任意额外字段，不透传外部配置。"""
    if not isinstance(rows, list) or not rows:
        raise ValueError("候选池为空")
    sites, keys, hosts = [], set(), set()
    for row in rows:
        if set(row) != {"key", "name", "api", "categories"}:
            raise ValueError("候选字段异常")
        key, name, cats = row["key"], row["name"], row["categories"]
        host = validate_api(row["api"])
        if not re.fullmatch(r"[a-z0-9_]{2,40}", key) or key in keys or host in hosts:
            raise ValueError("候选 key 或域名无效或重复")
        if not isinstance(cats, list) or not cats or len(set(cats)) != len(cats):
            raise ValueError("必须配置不重复的分类")
        for text in [name, *cats]:
            if not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9 ·_-]{1,30}", text) or not text.strip() or BLOCKED.search(text):
                raise ValueError("名称或分类不适合发布")
        keys.add(key)
        hosts.add(host)
        sites.append({"key": key, "name": name, "type": 1, "api": row["api"],
                      "searchable": 1, "quickSearch": 1, "changeable": 1, "categories": cats})
    return sites


def fingerprint(site):
    # 将家宽实测绑定到完整配置。改接口、分类或同名换站都须重新复测。
    return hashlib.sha256(json.dumps(site, sort_keys=True).encode()).hexdigest()


def home_record(passed):
    return {"date": dt.datetime.now(CN).date().isoformat(),
            "verified": {s["key"]: fingerprint(s) for s in passed}}


def trusted(sites, record):
    return [s for s in sites if record["verified"].get(s["key"]) == fingerprint(s)]


def compose(passed, baseline):
    # 至少两站分属不同主机。大面积失败时，不用失败站补数，也不动上一版。
    if len(passed) < MIN_SITES or len(passed) * 2 < baseline:
        raise ValueError(f"仅 {len(passed)} 站合格，未达到双仓或半数要求，保留上一版")
    split = min(PRIMARY_SIZE, len(passed) - 1)
    return {
        "tvboxvod.json": {"sites": passed[:split], "lives": LIVE},
        "tvboxbackup.json": {"sites": passed[split:], "lives": LIVE},
        "tvboxmuti.json": {"urls": DEPOTS, "lives": LIVE},
    }


def write_all(root, files):
    # 先在同一文件系统暂存整组文件，校验/生成失败不碰原件。线上以单次 Git 提交发布。
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        for name, data in files.items():
            staged = Path(tmp) / name
            staged.parent.mkdir(exist_ok=True)
            staged.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for name in files:
            os.replace(Path(tmp) / name, root / name)


def probe(site, network, strict):
    """家宽准入要求两个关键词都通过。日常复测仅失败时换词再试。"""
    messages, outcomes = [], []
    for word in WORDS:
        ok, msg = audit(site, network, word)
        messages.append(f"{word} / {msg}")
        if strict and not ok:
            ok, msg = audit(site, network, word)
            messages.append(f"{word} 复查 / {msg}")
        outcomes.append(ok)
        if (strict and not ok) or (not strict and ok):
            break
    print("\n".join(messages), flush=True)
    if not strict and all(result is None for result in outcomes):
        return None
    return bool(ok)


def cloud_hold(root, known, outcomes, baseline):
    """多站仅在播放阶段同时被拒时冻结已验证文件。任何 API 失败均不适用。"""
    files = {name: read(root / name) for name in ("tvboxvod.json", "tvboxbackup.json", "tvboxmuti.json")}
    current = files["tvboxvod.json"]["sites"] + files["tvboxbackup.json"]["sites"]
    if any(site not in known or outcomes[site["key"]] is False for site in current):
        return None
    uncertain = [s["name"] for s in current if outcomes[s["key"]] is None]
    if len(uncertain) < 2 or len(uncertain) * 2 < len(current):
        return None
    if files != compose([s for s in known if s in current], baseline):
        raise ValueError("旧版文件与家宽记录不符，不能保留为合格结果")
    message = "云端只确认了接口，播放未确认：" + "、".join(uncertain) + "。不写入任何点播文件，请以家宽复测为准。"
    print("::warning::" + message)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print("### 点播保留上一版\n" + message, file=summary)
    return files


def run(network, *, record_home=False, publish=False, cross_checks=(), cloud=False, root=ROOT):
    if record_home and (cloud or publish or os.environ.get("GITHUB_ACTIONS")):
        raise ValueError("云端不能写入家庭宽带实测记录")
    sites = candidates(read(root / POOL))
    previous = read(root / HOME) if (root / HOME).exists() else None
    known = trusted(sites, previous) if previous else []
    if publish and not known:
        raise ValueError("缺少匹配的家宽记录，拒绝自动发布")
    if previous:
        age = (dt.datetime.now(CN).date() - dt.date.fromisoformat(previous["date"])).days
        print(f"上次家庭验证 {previous['date']}，仍匹配 {len(known)} 个候选")
        if age > 14:
            print("::warning::家宽记录超过 14 天，请安排本地复测，云端结果不能代表家宽。")
    with ThreadPoolExecutor(max_workers=4) as executor:
        checks = executor.map(lambda site: probe(site, network, record_home), sites)
        outcomes = {s["key"]: ok for s, ok in zip(sites, checks)}
        passed = [s for s in sites if outcomes[s["key"]] is True]
        for i, other in enumerate(cross_checks, 2):
            print(f"交叉测试第 {i} 组，仅复核前面已通过的站点")
            checks = executor.map(lambda site: audit(site, other, WORDS[0]), passed)
            verified = []
            for site, (ok, message) in zip(passed, checks):
                print(message, flush=True)
                if ok:
                    verified.append(site)
            passed = verified
    selected = passed if record_home else [s for s in passed if s in known]
    print(f"本轮通过 {len(passed)}/{len(sites)}，符合家宽准入 {len(selected)}")
    if not record_home:
        for site in passed:
            if site not in known:
                print(f"{site['name']} 尚未通过家宽准入，仅保留在候选池")
    baseline = len(previous["verified"]) if previous else 0
    if cloud and not cross_checks and any(result is None for result in outcomes.values()):
        retained = cloud_hold(root, known, outcomes, baseline)
        if retained is not None:
            return retained
    files = compose(selected, baseline)
    for name in ("tvboxvod.json", "tvboxbackup.json"):
        print(name, "、".join(s["name"] for s in files[name]["sites"]))
    if record_home:
        files[HOME] = home_record(selected)
    if publish or record_home:
        write_all(root, files)
    else:
        print("只读预览，未修改文件")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record-home", action="store_true", help="双样本实测并更新家宽记录和点播文件")
    mode.add_argument("--publish", action="store_true", help="仅对已有家宽记录的站点执行复测后写入")
    parser.add_argument("--cloud", action="store_true", help="云端多站媒体受限时仅告警，冻结已验证点播文件")
    parser.add_argument("--dns", action="append", help="本轮专用 IPv4 DNS，可重复指定作交叉测试；需 dnspython")
    parser.add_argument("--interface", help="macOS 直连网卡，例如 en0")
    args = parser.parse_args()
    try:
        networks = [Network(dns, args.interface) for dns in dict.fromkeys(args.dns or [None])]
        run(networks[0], record_home=args.record_home, publish=args.publish, cross_checks=networks[1:], cloud=args.cloud)
    except ValueError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
