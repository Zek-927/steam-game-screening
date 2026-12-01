#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取 Steam 商店页，提取标签/简介/评价/价格/发售日，供扫描初筛使用。

用法：
    python fetch_pages.py --input records.json --output pages.jsonl [--workers 6]

input 支持两种形态：
    JSON 数组，元素含 商店页链接 或 appid 字段
    NDJSON，每行一条记录
输出 pages.jsonl 每行：
    {"appid","name","tags","desc","review_label","review_count","positive_pct",
     "release_date","price","early_access","single","coop"}
可重复执行：已抓过的 appid 自动跳过（断点续跑）。
"""
import argparse
import gzip
import json
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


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


def parse(appid, html):
    d = {"appid": appid}
    m = re.search(r'<div id="appHubAppName"[^>]*>(.*?)</div>', html, re.S)
    d["name"] = re.sub(r"\s+", " ", m.group(1)).strip() if m else None

    tags = []
    m = re.search(r"InitAppTagModal\(\s*\d+,\s*(\[.*?\])\s*,", html, re.S)
    if m:
        try:
            for t in json.loads(m.group(1)):
                tags.append((t.get("name"), t.get("count", 0)))
        except Exception:
            pass
    d["tags"] = [t[0] for t in sorted(tags, key=lambda x: -x[1])][:12]

    m = re.search(r'<div class="game_description_snippet">(.*?)</div>', html, re.S)
    d["desc"] = (re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip()[:400]
                 if m else "")

    m = re.search(r'<span class="game_review_summary[^"]*"[^>]*>(.*?)</span>', html, re.S)
    d["review_label"] = re.sub(r"\s+", " ", m.group(1)).strip() if m else None
    m = re.search(r'<meta itemprop="reviewCount" content="(\d+)"', html)
    d["review_count"] = int(m.group(1)) if m else 0
    m = re.search(r"(\d+)% of the ([\d,]+) user reviews", html)
    d["positive_pct"] = int(m.group(1)) if m else None

    m = re.search(r'<div class="release_date">.*?<div class="date">(.*?)</div>', html, re.S)
    d["release_date"] = re.sub(r"\s+", " ", m.group(1)).strip() if m else None

    price = None
    if "free_to_play" in html or re.search(r"Free To Play", html):
        price = "F2P"
    m = re.search(r'<div class="discount_final_price">(.*?)</div>', html, re.S)
    if m:
        price = re.sub(r"<[^>]+>", "", m.group(1)).strip()
    d["price"] = price
    d["early_access"] = bool(re.search(r"Early Access Game", html))
    d["single"] = bool(re.search(r"Single-player", html))
    d["coop"] = bool(re.search(r"Co-op|Online Co-op|Multiplayer", html))
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--workers", type=int, default=6)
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
    if os.path.exists(args.output):
        for line in open(args.output, encoding="utf-8"):
            if line.strip():
                try:
                    done.add(str(json.loads(line)["appid"]))
                except Exception:
                    pass
    todo = [a for a in ids if a not in done]
    print(f"records={len(rows)} apps={len(ids)} done={len(done)} todo={len(todo)}", flush=True)

    lock = threading.Lock()
    n = 0

    def work(appid):
        nonlocal n
        try:
            d = parse(appid, fetch(
                f"https://store.steampowered.com/app/{appid}/?cc=us&l=english"))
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
