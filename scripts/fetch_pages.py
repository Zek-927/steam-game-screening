#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取 Steam 商店页，提取标签/简介/完整About/评价/价格/发售状态/截图，供扫描初筛使用。

用法：
    python fetch_pages.py --input records.json --output pages.jsonl [--workers 6] [--refresh]

input 支持两种形态：
    JSON 数组，元素含 商店页链接 或 appid 字段
    NDJSON，每行一条记录
输出 pages.jsonl 每行：
    {"appid","name","tags","tag_counts","desc","about","review_label","review_count",
     "positive_pct","release_date","released","price","early_access","single","coop",
     "screenshots","header"}

可重复执行：已抓过且包含新版字段（about/screenshots）的 appid 自动跳过（断点续跑）；
旧版 pages.jsonl 里缺少新字段的记录会自动重抓并追加到文件末尾，下游按 appid 后写覆盖先写。
"""
import argparse
import gzip
import html as htmlmod
import json
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
COOKIE = "birthtime=628444801; mature_content=1; Steam_Language=english"
# 保持前 12 高票标签：实测扩到 16–20 会引入低票杂标签（额外触发 retro/dark fantasy/board game 等硬规避），
# 在 291 条人工复筛标注回放中反而降低通过项的复筛通过率（45.5% -> 40.7%）
TAGS_LIMIT = 12


def load_records(path):
    if path.endswith(".ndjson"):
        return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    return json.load(open(path, encoding="utf-8"))


def fetch(url, retry=3):
    for i in range(retry):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip",
                "Cookie": COOKIE,
            })
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", "ignore")
        except Exception:
            if i == retry - 1:
                raise
            time.sleep(1.5 * (i + 1))
    return ""


def clean_text(s):
    s = re.sub(r"<br\s*/?>", " ", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", htmlmod.unescape(s)).strip()


def is_released_date(rd):
    rd = (rd or "").strip().lower()
    if not rd or "coming" in rd or "announced" in rd:
        return False
    return bool(re.search(r"\b\d{1,2},\s*\d{4}\b|\d{4}-\d{2}-\d{2}", rd))


def parse(appid, html):
    d = {"appid": appid}
    hu = htmlmod.unescape(html).replace("\\/", "/")

    m = re.search(r'<div id="appHubAppName"[^>]*>(.*?)</div>', html, re.S)
    d["name"] = clean_text(m.group(1)) if m else None

    tags = []
    m = re.search(r"InitAppTagModal\(\s*\d+,\s*(\[.*?\])\s*,", html, re.S)
    if m:
        try:
            for t in json.loads(m.group(1)):
                tags.append((t.get("name"), t.get("count", 0)))
        except Exception:
            pass
    tags_sorted = sorted(tags, key=lambda x: -x[1])[:TAGS_LIMIT]
    d["tags"] = [t[0] for t in tags_sorted]
    d["tag_counts"] = [[t[0], t[1]] for t in tags_sorted]

    m = re.search(r'<div class="game_description_snippet">(.*?)</div>', html, re.S)
    d["desc"] = clean_text(m.group(1))[:600] if m else ""

    # 完整 About 正文：很多关键信息（无精灵图、one life per run、gamebook、meta 结构）只在正文里
    about = ""
    m = re.search(r'id="game_area_description"[^>]*>(.*?)READ MORE', html, re.S)
    if m:
        about = clean_text(m.group(1))
    else:
        m = re.search(r'id="game_area_description"[^>]*>(.*?)</div>\s*</div>', html, re.S)
        if m:
            about = clean_text(m.group(1))
    d["about"] = about[:10000]

    m = re.search(r'class="game_review_summary[^"]*"[^>]*>(.*?)</span>', html, re.S)
    d["review_label"] = clean_text(m.group(1)) if m else None
    m = re.search(r'<meta itemprop="reviewCount" content="(\d+)"', html)
    rc = int(m.group(1)) if m else None
    m_pct = re.search(r"(\d+)% of the ([\d,]+) user reviews", hu)
    if rc is None and m_pct:
        rc = int(m_pct.group(2).replace(",", ""))
    if rc is None:
        if "No user reviews" in hu:
            rc = 0
        else:
            m_rc = re.search(r"All Reviews:[\s\S]{0,400}?([\d,]+)\s+user reviews", hu)
            rc = int(m_rc.group(1).replace(",", "")) if m_rc else 0
    d["review_count"] = rc
    d["positive_pct"] = int(m_pct.group(1)) if m_pct else None

    m = re.search(r'<div class="release_date">.*?<div class="date">(.*?)</div>', html, re.S)
    d["release_date"] = clean_text(m.group(1)) if m else None
    d["released"] = is_released_date(d["release_date"])

    price = None
    if "free_to_play" in html or re.search(r"Free To Play", html):
        price = "F2P"
    for pat in (r'<div class="discount_final_price">(.*?)</div>',
                r'<div class="game_purchase_price[^"]*"[^>]*>(.*?)</div>'):
        m = re.search(pat, html, re.S)
        if m and price is None:
            price = clean_text(m.group(1))
    if price is None:
        mp = re.search(r'"formatted_final_price":"([^"]+)"', hu)
        if mp:
            price = mp.group(1)
    d["price"] = price

    d["early_access"] = bool(re.search(r"Early Access Game", html))
    d["single"] = bool(re.search(r"Single-player", html))
    d["coop"] = bool(re.search(r"Co-op|Online Co-op|Multiplayer", html))

    # 截图：新版 React JSON（standard 600x338）与旧版 highlight_screenshot_link 双兼容
    shots = re.findall(r'"standard":"(https?://[^"]+?\.jpg[^"]*)"', hu)
    if not shots:
        shots = re.findall(
            r'https?://[^\s"\'<>]+/steam/apps/' + re.escape(str(appid)) + r'/ss_[^\s"\'<>]+?\.jpg',
            hu)
    norm_shots = []
    for u in shots:
        u = u.replace(".1920x1080.jpg", ".600x338.jpg")
        if u not in norm_shots:
            norm_shots.append(u)
    d["screenshots"] = norm_shots[:6]

    header = None
    mh = re.search(r'"header_image":"([^"]+)"', hu) or re.search(r'property="og:image"\s+content="([^"]+)"', hu)
    if mh:
        header = mh.group(1)
    d["header"] = header or f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{appid}/header.jpg"
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--html-dir", default=None,
                    help="离线模式：从该目录读取 <appid>.html，不访问网络")
    ap.add_argument("--refresh", action="store_true",
                    help="忽略已有缓存，强制重抓全部 appid")
    args = ap.parse_args()

    rows = load_records(args.input)
    ids = []
    for r in rows:
        aid = r.get("appid")
        if not aid:
            m = re.search(r"/app/(\d+)", r.get("商店页链接") or r.get("link") or "")
            aid = m.group(1) if m else None
            r["appid"] = aid
        if aid:
            ids.append(str(aid))
    ids = list(dict.fromkeys(ids))

    done = set()
    if os.path.exists(args.output) and not args.refresh:
        for line in open(args.output, encoding="utf-8"):
            if line.strip():
                try:
                    obj = json.loads(line)
                    # 旧缓存缺少新版字段时自动重抓；下游 dict 后写覆盖先写
                    if "about" in obj and "screenshots" in obj:
                        done.add(str(obj["appid"]))
                except Exception:
                    pass
    todo = [a for a in ids if a not in done]
    print(f"records={len(rows)} apps={len(ids)} done={len(done)} todo={len(todo)}", flush=True)

    lock = threading.Lock()
    n = 0

    def work(appid):
        nonlocal n
        try:
            if args.html_dir:
                fp = os.path.join(args.html_dir, f"{appid}.html")
                if not os.path.exists(fp):
                    raise FileNotFoundError(fp)
                html = open(fp, encoding="utf-8", errors="ignore").read()
            else:
                html = fetch(f"https://store.steampowered.com/app/{appid}/?cc=us&l=english")
            d = parse(appid, html)
        except Exception as e:
            d = {"appid": appid, "error": str(e)}
        with lock:
            with open(args.output, "a", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
            n += 1
            if n % 25 == 0:
                print(f"{n}/{len(todo)}", flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(work, todo))
    print("fetch done", flush=True)


if __name__ == "__main__":
    main()
