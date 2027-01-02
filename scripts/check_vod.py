"""按客户端的使用顺序检测原生点播站。仅抽取分片，不播放或保存视频。"""
import datetime as dt
import json
import re
import time
import urllib.parse as url

from check_dns import HTTPStatusError, ProbeError, fetch


class MediaUnavailable(ProbeError):
    """媒体服务器的 HTTP 状态。不能用来掩盖目录或 API 阶段的错误。"""


def media_request(target, network, piece=False):
    try:
        return fetch(target, network, piece=piece)
    except HTTPStatusError as exc:
        if exc.status not in (403, 404):
            raise
        kind = "分片" if piece else "清单"
        raise MediaUnavailable(f"{kind} HTTP {exc.status}") from exc


def check_video(item, network, last):
    if "$$$" in item["vod_play_url"]:
        raise ProbeError("含额外播放线路，需单独限定 HLS 接口")
    line = item["vod_play_url"]
    episodes = [s for s in line.split("#") if s.strip()]
    target = episodes[-1 if last else 0].split("$")[-1].strip()
    if not url.urlsplit(target).path.endswith(".m3u8"):
        raise ProbeError("默认线路未给出 HLS")
    for _ in range(3):
        data, base = media_request(target, network)
        lines = [s.strip() for s in data.decode("utf-8-sig").splitlines() if s.strip()]
        if not lines or lines[0] != "#EXTM3U":
            raise ProbeError("播放清单格式异常")
        paths = [s for s in lines if not s.startswith("#")]
        if not paths:
            raise ProbeError("播放清单为空")
        if any(s.startswith("#EXTINF:") for s in lines):
            break
        if not any(s.startswith("#EXT-X-STREAM-INF:") for s in lines):
            raise ProbeError("无法识别清单")
        target = url.urljoin(base, paths[0])
    else:
        raise ProbeError("清单嵌套过深")
    if len(paths) < 10:
        raise ProbeError("分片数太少，需人工检查")
    if any(s.startswith("#EXT-X-KEY:") and "METHOD=NONE" not in s for s in lines):
        raise ProbeError("加密分片，需播放器实测")
    if len(set(paths)) < 2:
        raise ProbeError("播放列表分片重复")
    for part in (paths[0], paths[len(paths) // 2]):
        body, _ = media_request(url.urljoin(base, part), network, piece=True)
        if not any(body[i] == body[i+188] == body[i+376] == body[i+564] == 0x47
                   for i in range(min(4096, len(body)-564))):
            raise ProbeError("未确认 MPEG-TS 同步字节")


def audit(site, network, word):
    """返回 True（全程通过）、False（失败）或 None（两类 API 正常，媒体未确认）。"""
    label = site["name"]
    step = "站点设置"
    start = time.monotonic()

    def request(**params):
        raw, _ = fetch(site["api"] + ("?" + url.urlencode(params) if params else ""), network)
        result = json.loads(raw)
        if not isinstance(result.get("list"), list) or not result["list"]:
            raise ProbeError("无有效条目")
        return result

    def enrich(rows):
        ids = [str(x["vod_id"]) for x in rows if x.get("type_name") in site["categories"]]
        if not ids:
            raise ProbeError("当前结果没有匹配配置分类的条目")
        if not rows[0].get("vod_pic"):
            if len(ids) > 100:
                raise ProbeError("返回条目过多")
            details = request(ac="detail", ids=",".join(ids))["list"]
            if not any(str(x["vod_id"]) in ids for x in details):
                raise ProbeError("批量详情与列表不匹配")
            return details
        return rows

    try:
        if site["type"] != 1 or site.get("playUrl") or not site["categories"]:
            raise ProbeError("仅支持本次提供的直连 JSON 配置")
        step = "首页"
        home = request()
        enrich(home["list"])
        step = "分类"
        category = next((c for c in home["class"] if c["type_name"] == site["categories"][0]), None)
        if not category:
            raise ProbeError("首选分类缺失")
        recent = request(ac="detail", t=category["type_id"], pg=1)["list"][0]
        if recent.get("type_name") != category["type_name"]:
            raise ProbeError("分类不匹配")
        updated = dt.datetime.fromisoformat(recent["vod_time"]).date()
        age = (dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date() - updated).days
        if not 0 <= age <= 7:
            raise ProbeError("分类首项时间异常或已超过七天")
        step = "搜索"
        hits = enrich(request(wd=word, quick="false", extend="")["list"])
        choices = [r for r in hits if word in r["vod_name"] and "解说" not in r["vod_name"]
                   and r["type_name"] in site["categories"]]
        if not choices:
            raise ProbeError("关键词未命中所选分类")
        chosen = next((r for r in choices if re.fullmatch(re.escape(word) + r"[1-5]?", r["vod_name"])), choices[0])
        step = "详情"
        detail = request(ac="detail", ids=chosen["vod_id"])["list"][0]
        if str(detail["vod_id"]) != str(chosen["vod_id"]) or word not in detail["vod_name"]:
            raise ProbeError("影片 ID 或片名与搜索结果不符")
        step = "分类详情"
        if not recent.get("vod_play_url"):
            record = request(ac="detail", ids=recent["vod_id"])["list"][0]
            if str(record["vod_id"]) != str(recent["vod_id"]):
                raise ProbeError("分类详情 ID 不匹配")
            recent = record
        uncertain = []
        for kind, item, last in (("搜索", detail, False), ("分类", recent, True)):
            step = kind + "样本的播放清单或分片"
            try:
                check_video(item, network, last)
            except MediaUnavailable as exc:
                uncertain.append(f"{kind}{exc}")
        if uncertain:
            return None, f"{label} 接口可用，播放未确认  " + "、".join(uncertain)
        return True, f"{label} 通过  分类首项 {updated}，2 份清单、4 个分片，合计 {time.monotonic()-start:.1f} 秒"
    except (ProbeError, KeyError, TypeError, ValueError, IndexError, AttributeError, RecursionError) as error:
        reason = str(error) if isinstance(error, ProbeError) else type(error).__name__
        return False, f"{label} 待复查  {step}  {reason}"
