#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 classify.py 的结果整理成 Excel（全量 / 通过清单 / 标准说明），
并可选生成回写飞书的批量 payload。

用法：
    python build_xlsx.py --screened screened.json --out 初筛结果.xlsx \
        [--payload-dir ./wb] [--batch 200]
"""
import argparse
import json
import os

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEAD = ["序号", "日期", "产品名", "初筛", "品类建议", "判定理由", "Steam 标签",
        "评价", "评测数", "价格", "发售日", "EA", "商店页", "扫描时市场信号"]
WIDTHS = [5, 11, 34, 8, 11, 48, 44, 16, 8, 9, 12, 5, 40, 34]

STD_ROWS = [
    ("一、找什么", ""),
    ("总原则", "只找能支撑长时间游玩的游戏：玩家能坚持一个月以上、每天投入 20 分钟以上。"),
    ("四条硬性要求", "① 核心玩法有明显创新（吸量 + 留存）\n② 商业化空间大（有付费点）\n"
              "③ 上手门槛低、易理解、受众广，避免小众垂类（吸量）\n④ 核心玩法能支撑用户长期玩下去（留存）"),
    ("目标品类", "角色扮演 / ARPG / 塔防 / 模拟经营 / 休闲竞技 / 肉鸽"),
    ("二、规避什么", ""),
    ("类银河恶魔城", "市场验证后用户不买单（如《归龙潮》），仍以买断制用户为主"),
    ("3D 跑酷", "国内研发团队太少，技术门槛太高"),
    ("扑克牌", "赌博类需要专业博彩证"),
    ("CCG", "除《炉石传说》等少数产品，其余均不赚钱"),
    ("类吸血鬼幸存者", "市面产品过多（玩法创新超过《武林求生》可复议）"),
    ("音游", "验证后数据不好，受众群体太少"),
    ("类躲避球", "验证后数据不好"),
    ("潜行类", "市场验证后用户不买单（如《逆光潜入》，项目已被叠纸砍掉）"),
    ("恶心的游戏", "用户不接受，题材不好看"),
    ("RTS", "操作太复杂，用户不能接受"),
    ("类堆叠大陆", "沿用组内规避"),
    ("纯格斗游戏", "沿用组内规避"),
    ("雷霆战机类", "长线留存不好"),
    ("派对-合作类", "长线依赖持续关卡与内容供给，产出速度难匹配消耗，留存风险大"),
    ("三、判定顺序", ""),
    ("① 规避优先", "命中图2 品类 / 低俗重口题材 → 不通过（塔防、城市建造可豁免 RTS 标签；经营类可豁免派对标签）"),
    ("② 桌面挂件", "Desktop Companion → 不通过（非可运营品类）"),
    ("③ 目标品类", "命中 角色扮演/ARPG/塔防/模拟经营/休闲竞技/肉鸽 → 进入评分"),
    ("④ 非目标品类", "视觉小说/解谜/平台跳跃/恐怖/射击/竞速/桌面棋牌 → 不通过"),
    ("⑤ 长线与受众闸门", "短流程、纯放置无经营、收纳清洁、小众垂类、剧情线性 → 不通过"),
    ("⑥ 证据不足", "品类可归属但长线/受众信号不足 → 待定，交人工复核"),
    ("四、口径说明", ""),
    ("通过率基准", "P2 历史通过率约 14%；批量初筛落在 15%–25% 属正常，明显偏高说明闸门过松"),
    ("置信度", "基于商店页标签+简介，用于判断是否值得复筛；通过项仍需看实机、留存与商业化设计"),
]


def write_sheet(ws, data):
    ws.append(HEAD)
    for c in range(1, len(HEAD) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = PatternFill("solid", fgColor="1F4E79")
        cell.font = Font(color="FFFFFF", bold=True, size=10)
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"
    thin = Side(style="thin", color="D9D9D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for i, r in enumerate(data, 1):
        ws.append([i, r.get("日期"), r.get("产品名"), r.get("初筛"), r.get("品类"),
                   r.get("理由"), r.get("标签"), r.get("评价") or "-",
                   r.get("评测数") or 0, r.get("价格") or "-", r.get("发售") or "-",
                   "是" if r.get("EA") else "",
                   f"https://store.steampowered.com/app/{r.get('appid')}/",
                   r.get("市场信号") or ""])
        row = ws.max_row
        for c in range(1, len(HEAD) + 1):
            ws.cell(row=row, column=c).border = border
            ws.cell(row=row, column=c).alignment = Alignment(
                vertical="top", wrap_text=c in (6, 7, 14))
        v = ws.cell(row=row, column=4)
        if r.get("初筛") == "通过":
            v.fill = PatternFill("solid", fgColor="E2EFDA")
            v.font = Font(bold=True, color="1E7145")
        else:
            v.fill = PatternFill("solid", fgColor="FCE4E4")
            v.font = Font(color="9C0006")
    for i, w in enumerate(WIDTHS, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEAD))}{ws.max_row}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--screened", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--payload-dir", default=None)
    ap.add_argument("--batch", type=int, default=200)
    args = ap.parse_args()

    rows = json.load(open(args.screened, encoding="utf-8"))
    passed = [r for r in rows if r.get("初筛") == "通过"]

    wb = Workbook()
    ws = wb.active
    ws.title = f"初筛结果({len(rows)})"
    write_sheet(ws, rows)
    ws2 = wb.create_sheet(f"通过清单({len(passed)})")
    write_sheet(ws2, passed)

    ws3 = wb.create_sheet("扫描标准")
    ws3.column_dimensions["A"].width = 20
    ws3.column_dimensions["B"].width = 96
    for k, v in STD_ROWS:
        ws3.append([k, v])
        r = ws3.max_row
        ws3.cell(row=r, column=1).font = Font(bold=True)
        ws3.cell(row=r, column=1).alignment = Alignment(vertical="top", wrap_text=True)
        ws3.cell(row=r, column=2).alignment = Alignment(vertical="top", wrap_text=True)
        if v == "":
            for c in (1, 2):
                ws3.cell(row=r, column=c).fill = PatternFill("solid", fgColor="DDEBF7")
    wb.save(args.out)
    print("saved", args.out, f"total={len(rows)} pass={len(passed)}")

    if args.payload_dir:
        os.makedirs(args.payload_dir, exist_ok=True)
        ids = [r["record_id"] for r in rows if r.get("record_id")]
        n = 0
        for i in range(0, len(ids), args.batch):
            chunk = ids[i:i + args.batch]
            payload = {"update_records": {
                r["record_id"]: {"初筛": [r["初筛"]]}
                for r in rows if r["record_id"] in chunk}}
            n += 1
            json.dump(payload, open(os.path.join(args.payload_dir, f"wb_{n}.json"),
                                    "w", encoding="utf-8"), ensure_ascii=False)
        print(f"payload {n} 个批次 -> {args.payload_dir}")


if __name__ == "__main__":
    main()
