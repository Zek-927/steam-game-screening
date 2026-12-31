#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把初筛“通过”和“待定”候选的实机截图拼成复核大图，供 Step 4 看图复核（人工/多模态 agent 必做）。

为什么必须有这一步：
    很多“复筛直接排除”的游戏在标签和短简介里完全正常（UI 内容向、桌游走格子、灰盒 3D、
    程序员美术圆点方块），只有看到截图才一眼能判。历史标注显示“复筛原因”高频出现
    「UI内容向的游戏不需要」「走格子卡牌战斗」「玩法体量太小」「表现不好」。

用法（下载截图建议在 PowerShell 里运行，避免 Bash 沙箱代理拦截 Steam CDN）：
    python build_review_sheets.py --screened ./steam/screened.json \
        --pages ./steam/pages_en.jsonl --out-dir ./steam/review_sheets \
        [--mode both|passed|pending] [--per-sheet 6] [--shots 2]

产物：
    <out-dir>/sheet_01.jpg ...   每张 2 列 x N 行，每款游戏展示 2 张实机截图 + 名称/分级/标签/理由
    <out-dir>/manifest.json      每张图包含哪些 产品名/appid/初筛/分级（overrides 的 key 用 产品名）
    <out-dir>/shots/             已下载截图缓存，重复运行秒出图

看图后用 overrides.json 回写复核结论（可以把误放的“通过”改成“不通过”），再重跑 classify.py。
注意：每轮只写当轮要改判的条目，不要原样复用旧 overrides，以免旧 override 挡住新规则。
"""
import argparse
import io
import json
import math
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError as e:  # pragma: no cover
    raise SystemExit("缺少 Pillow，请先运行：pip install -r requirements.txt（或 pip install pillow）") from e

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def load_pages(path):
    pages = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                p = json.loads(line)
                if "appid" in p:
                    pages[str(p["appid"])] = p  # 后写覆盖先写
    return pages


def load_font(size, bold=False):
    candidates = []
    if bold:
        candidates += ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/simhei.ttf"]
    candidates += ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    for fp in candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def download_one(url, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 1000:
        return dest
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            im.save(dest, "JPEG", quality=90)
            return dest
        except Exception:
            time.sleep(1.0 + i)
    return None


def clip(draw, text, font, max_w):
    text = str(text or "")
    if draw.textlength(text, font=font) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--screened", required=True)
    ap.add_argument("--pages", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--mode", choices=["both", "passed", "pending"], default="both")
    ap.add_argument("--per-sheet", type=int, default=6)
    ap.add_argument("--shots", type=int, default=2)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    os.makedirs(os.path.join(args.out_dir, "shots"), exist_ok=True)
    rows = json.load(open(args.screened, encoding="utf-8"))
    pages = load_pages(args.pages)

    def want(r):
        if args.mode == "both":
            return r.get("初筛") in ("通过", "待定")
        if args.mode == "passed":
            return r.get("初筛") == "通过"
        return r.get("初筛") == "待定"

    cands = [r for r in rows if want(r)]

    # 排序：初筛通过优先（无对标在前、A 类优先），待定排后
    def rank(r):
        is_p = 0 if r.get("初筛") == "通过" else 1
        no_bm = 0 if not (r.get("对标游戏") or "").strip() else 1
        g = 0 if r.get("选品分级") == "A类" else (1 if r.get("选品分级") == "B类" else 2)
        return (is_p, no_bm, g, -(r.get("分") or 0))

    cands.sort(key=rank)

    # 预下载截图（每款前 shots 张，不够时用 header 补齐 1 张）
    tasks = {}
    for r in cands:
        p = pages.get(str(r["appid"]), {})
        urls = [u for u in (p.get("screenshots") or []) if u][:args.shots]
        if not urls and p.get("header"):
            urls = [p["header"]]
        tasks[str(r["appid"])] = urls

    dl_jobs = []
    for aid, urls in tasks.items():
        for i, u in enumerate(urls):
            dest = os.path.join(args.out_dir, "shots", f"{aid}_{i}.jpg")
            dl_jobs.append((u, dest))

    if dl_jobs:
        print(f"需准备 {len(dl_jobs)} 张截图（已缓存自动跳过）...", flush=True)
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            res = list(ex.map(lambda j: download_one(*j), dl_jobs))
        print(f"截图就绪 {sum(1 for x in res if x)}/{len(dl_jobs)}", flush=True)

    f_title = load_font(16, bold=True)
    f_sub = load_font(13)
    f_reason = load_font(13)

    cols = 2
    rows_per_sheet = max(1, math.ceil(args.per_sheet / cols))
    cell_w = 920
    cell_h = 356
    per = cols * rows_per_sheet
    manifest = {"sheets": []}

    for page_idx in range(math.ceil(len(cands) / per)):
        chunk = cands[page_idx * per:(page_idx + 1) * per]
        actual_rows = math.ceil(len(chunk) / cols)
        W, H = cols * cell_w, actual_rows * cell_h
        canvas = Image.new("RGB", (W, H), (22, 24, 30))
        draw = ImageDraw.Draw(canvas)
        items = []
        for i, r in enumerate(chunk):
            aid = str(r.get("appid") or "")
            cx, cy = (i % cols) * cell_w, (i // cols) * cell_h
            verdict = r.get("初筛") or ""
            color = (70, 200, 110) if verdict == "通过" else (230, 190, 60)
            draw.rectangle([cx + 3, cy + 3, cx + cell_w - 4, cy + cell_h - 4], outline=color, width=3)

            disp_name = r.get("steam名") or r.get("产品名") or ""
            grade_txt = r.get("选品分级") or r.get("grade") or ""
            status_txt = f"{verdict} {grade_txt}".strip()
            head = f"#{page_idx * per + i + 1} [{status_txt}] AppID {aid} | {disp_name}"
            draw.text((cx + 12, cy + 8), clip(draw, head, f_title, cell_w - 24), fill=(245, 245, 245), font=f_title)
            pct_txt = f"{r.get('好评率')}%" if r.get('好评率') is not None else "-"
            meta = (f"产品名(override键): {r.get('产品名')} | 对标: {r.get('对标游戏') or '无'} | "
                    f"好评: {pct_txt} 评数:{r.get('评测数', 0)}")
            draw.text((cx + 12, cy + 31), clip(draw, meta, f_sub, cell_w - 24), fill=(170, 200, 235), font=f_sub)

            urls = tasks.get(aid, [])[:args.shots]
            shot_w = (cell_w - 32) // max(1, len(urls) or 1)
            box_h = int(shot_w * 9 / 16)
            for k in range(max(1, len(urls))):
                x0 = cx + 10 + k * (shot_w + 6)
                y0 = cy + 54
                fp = os.path.join(args.out_dir, "shots", f"{aid}_{k}.jpg")
                if k < len(urls) and os.path.exists(fp):
                    try:
                        im = Image.open(fp).convert("RGB")
                        w, h = im.size
                        target_ratio = 16 / 9
                        # 宽屏图裁到 16:9；竖屏/方图完整等比缩放置中留边，不裁掉上下 UI
                        if w / h >= 1.45:
                            nw = int(h * target_ratio)
                            im = im.crop(((w - nw) // 2, 0, (w + nw) // 2, h))
                            im = im.resize((shot_w, box_h))
                        else:
                            im.thumbnail((shot_w, box_h))
                        slot = Image.new("RGB", (shot_w, box_h), (14, 15, 18))
                        slot.paste(im, ((shot_w - im.size[0]) // 2, (box_h - im.size[1]) // 2))
                        canvas.paste(slot, (x0, y0))
                        continue
                    except Exception:
                        pass
                draw.rectangle([x0, y0, x0 + shot_w, y0 + box_h], fill=(45, 45, 52))
                draw.text((x0 + 12, y0 + 20), "无可用截图，请人工开商店页确认", fill=(200, 200, 200), font=f_sub)

            raw_tags = r.get("标签") or r.get("tags") or ""
            tags_str = ", ".join(raw_tags) if isinstance(raw_tags, (list, tuple)) else str(raw_tags)
            tags_line = "标签: " + tags_str[:78]
            draw.text((cx + 12, cy + 306), clip(draw, tags_line, f_sub, cell_w - 24), fill=(205, 210, 220), font=f_sub)
            reason_line = "理由: " + (r.get("理由") or "")
            draw.text((cx + 12, cy + 328), clip(draw, reason_line, f_reason, cell_w - 24), fill=(240, 210, 130), font=f_reason)
            items.append({
                "产品名": r.get("产品名"), "appid": aid, "初筛": verdict,
                "选品分级": r.get("选品分级") or "", "品类": r.get("品类"),
                "对标游戏": r.get("对标游戏") or "", "理由": r.get("理由"),
            })

        out_fp = os.path.join(args.out_dir, f"sheet_{page_idx + 1:02d}.jpg")
        canvas.save(out_fp, quality=88)
        manifest["sheets"].append({"file": os.path.abspath(out_fp), "items": items})
        print(f"saved {out_fp} ({len(chunk)} 款)", flush=True)

    with open(os.path.join(args.out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"共 {len(cands)} 款候选、{len(manifest['sheets'])} 张复核图。请逐张 ViewImage 看图后写 overrides.json（可把误放的通过改成不通过）。",
          flush=True)


if __name__ == "__main__":
    main()
