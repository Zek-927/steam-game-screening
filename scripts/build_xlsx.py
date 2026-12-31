#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 classify.py 的结果整理成 Excel（全量 / 通过清单 / 标准说明），
并可选生成回写飞书的批量 payload。

用法：
    python build_xlsx.py --screened screened.json --out 初筛结果.xlsx \
        [--payload-dir ./wb] [--batch 200] [--include-pending] \
        [--grade-field 选品等级 --grade-style auto]

回写安全约定：
1. 默认只回写「通过 / 不通过」，跳过「待定」（避免把目标表不存在的“待定”选项写进去、
   或触发目标表初筛字段的空白选项）；确需回写待定且目标表已有「待定」选项时才加 --include-pending。
2. payload 只会包含「初筛」字段（以及显式传入 --grade-field 时的分级字段），
   绝不触碰人工填写的「复筛」「复筛原因」字段。
3. build_payloads() 为纯函数，不依赖 openpyxl，便于无 Excel 环境下单独测试与复用。
"""
import argparse
import json
import os
import sys

HEAD = ["序号", "日期", "产品名", "初筛", "品类建议", "判定理由", "Steam 标签",
        "评价", "好评率", "评测数", "价格", "发售日", "EA", "商店页", "扫描时市场信号"]
WIDTHS = [5, 11, 34, 8, 12, 48, 44, 16, 8, 8, 10, 12, 5, 40, 34]

STD_ROWS = [
    ("一、找什么", ""),
    ("总原则", "只找能支撑长时间游玩的游戏：玩家能坚持一个月以上、每天投入 20 分钟以上。"),
    ("四条硬性要求", "① 核心玩法有明显创新（吸量 + 留存）\n② 商业化空间大（有付费点）\n"
              "③ 上手门槛低、易理解、受众广，避免小众垂类（吸量）\n④ 核心玩法能支撑用户长期玩下去（留存）"),
    ("目标品类", "角色扮演 / ARPG / 塔防 / 模拟经营 / 休闲竞技 / 肉鸽 / 自走棋 / 战棋（后两项为 2026-12-27 新增）"),
    ("二、规避什么", ""),
    ("类银河恶魔城", "市场验证后用户不买单，仍以买断制用户为主"),
    ("3D 跑酷", "国内研发团队太少，技术门槛太高"),
    ("扑克牌/棋牌", "赌博类需要专业博彩资质（肉鸽构筑等组合豁免）"),
    ("CCG", "除头部产品外普遍不赚钱（肉鸽卡牌/自走棋/塔防卡牌等组合豁免）"),
    ("类吸血鬼幸存者", "市面产品过多，纯品类不通过但标注「可复议」（叠加塔防/经营/构筑等放行）"),
    ("音游", "验证后数据不好，受众群体太少（动作砍杀/肉鸽构筑组合豁免）"),
    ("类躲避球 / 潜行", "验证后数据不佳、用户不买单"),
    ("恶心的游戏 / 重口 / 恐怖", "用户不接受，题材观感差"),
    ("RTS", "操作太复杂（塔防、城建、自走棋、肉鸽等目标核心豁免误标）"),
    ("类堆叠大陆 / 纯格斗", "品类天花板低（格斗遇 ARPG/动作肉鸽/砍杀动作核心豁免）"),
    ("雷霆战机类", "长线留存不好（类幸存者走可复议；塔防/构筑/肉鸽组合豁免）"),
    ("派对-合作类", "长线依赖持续内容供给（≥2 经营核心或明确目标核心/背包管理时不判死；"
                "但 1.5 玩家接受度闸门中的正文 local multiplayer 硬规避不豁免）"),
    ("三、判定顺序", ""),
    ("① 标签归一与补全", "中文标签先经 normalize_tags.norm 归一为英文（含本地合作/清版射击/打字等官方映射），"
                    "再从简介与表内文本补全明确玩法词"),
    ("② 低俗 / 重口 / 恐怖", "恶心题材、Gore/成人擦边、恐怖标签 → 不通过"),
    ("③ 玩家接受度闸门（2026-12-31）", "① 卖相原型化：官方自述 no sprites / code-art / programmer art，或极简几何+一命硬核挑战；"
                                  "② 玩家口碑不达标：已正式发售且 ≥10 评测好评率 <60%；"
                                  "③ 第一人称硬核循环（无射击/塔防/卡牌/自走棋豁免）；"
                                  "④ 文字/打字/gamebook（塔防/自走棋豁免）；"
                                  "⑤ 终端/命令行/ASCII 界面（command-line/terminal interface/ascii art 等，"
                                  "不误伤 rail terminal 火车站与 programming 编程塔防）；"
                                  "⑥ 正文 local multiplayer / local co-op 本地同屏（无塔防/自走棋/卡牌豁免）；"
                                  "⑦ 桌游棋盘 tabletop/board game（无塔防/自走棋/卡牌构筑豁免）；"
                                  "⑧ choices matter 内容向（无战斗/构筑/战棋/经营核心）；"
                                  "⑨ precision platformer（无塔防/卡牌豁免）；"
                                  "⑩ 纯冲高分/arcade+排行榜命数小品"),
    ("④ 规避品类（纯规避判死）", "命中规避品类时先看组合豁免；纯规避判不通过，类幸存者标可复议"),
    ("⑤ 桌面挂件 / 叙事文字 / 短流程", "Desktop Companion、视觉小说/互动小说（强经营或塔防豁免）、short 短流程 → 不通过"),
    ("⑥ 目标品类与品类内否决", "塔防>自走棋>模拟经营>ARPG>角色扮演>肉鸽>战棋>休闲竞技；"
                         "无目标品类时排收纳清洁/纯放置/非目标品类；有目标品类时查射击主体、软非目标、纯放置、小众垂类、长线闸门"),
    ("⑦ 评分与待定", "3×品类证据 + 低门槛信号（已剔除 arcade/minimalist）+ 长线信号 − 2×硬核信号 + 品类/复合加分，"
                 "低于 5 分转「待定」交人工"),
    ("四、口径与复核", ""),
    ("截图看图复核（建议必做）", "标签和短简介看不出 UI 表格主导、灰盒低模、圆球像素块等卖相问题。运行 "
                          "build_review_sheets.py 生成通过+待定候选的实机截图拼图，逐张看图后用 "
                          "overrides.json（键支持 产品名/appid）改判并重跑 classify.py。"),
    ("通过率口径", "本仓库 12-27 规则按《核对游戏》标黄样本扩大覆盖校准（标黄通过率 63.6%），"
               "与特定团队按选品思路收紧的通过率口径不同；换团队/换表使用时应按自己的已复筛标注重新校准。"),
    ("回写安全", "默认只回写「通过 / 不通过」，待定不回写；绝不触碰「复筛」「复筛原因」。"),
    ("置信度", "基于商店页标签+简介+部分正文，用于判断是否值得深评；通过项仍需看实机、留存与商业化设计"),
]


def build_payloads(rows, batch=200, include_pending=False,
                   grade_field="", grade_style="auto"):
    """构造飞书 batch_update 的 payload 列表（纯函数，不依赖 openpyxl）。

    只写「初筛」（通过/不通过；include_pending=True 时才含待定），绝不包含复筛/复筛原因。
    """
    allowed = {"通过", "不通过"} | ({"待定"} if include_pending else set())
    clean = []
    for r in rows:
        rid = r.get("record_id")
        v = r.get("初筛")
        if not rid or v not in allowed:
            continue  # 绝不写空字符串或空数组，避免命中表里残留的空白选项
        item = {"初筛": [v]}
        if grade_field and v == "通过":
            g = r.get("grade") or r.get("选品分级") or r.get(grade_field) or ""
            g = str(g).strip()
            if g:
                style = grade_style
                if style == "auto":
                    style = "letter" if grade_field == "选品等级" else "full"
                if style == "letter":
                    g = g.replace("类", "")
                elif style == "full" and not g.endswith("类"):
                    g = g + "类"
                item[grade_field] = [g]
        clean.append((rid, item))

    out = []
    step = max(1, int(batch or 200))
    for i in range(0, len(clean), step):
        chunk = clean[i:i + step]
        out.append({"update_records": {rid: item for rid, item in chunk}})
    return out


def write_excel(rows, out_path):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError as e:
        raise SystemExit(
            "缺少 openpyxl，无法生成 Excel。请先执行：pip install -r requirements.txt\n"
            "若本机代理导致 pip 超时，可先清掉 HTTP_PROXY/HTTPS_PROXY 后重试，"
            "或给 Python 配置可访问的镜像源。若只需回写 payload，可单独调用 build_payloads()。") from e

    passed = [r for r in rows if r.get("初筛") == "通过"]
    wb = Workbook()
    ws = wb.active
    ws.title = f"初筛结果({len(rows)})"
    _write_sheet(ws, rows, HEAD, WIDTHS, Alignment, Border, Font, PatternFill, Side, get_column_letter)
    ws2 = wb.create_sheet(f"通过清单({len(passed)})")
    _write_sheet(ws2, passed, HEAD, WIDTHS, Alignment, Border, Font, PatternFill, Side, get_column_letter)

    ws3 = wb.create_sheet("扫描标准")
    ws3.column_dimensions["A"].width = 26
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
    wb.save(out_path)
    print("saved", out_path, f"total={len(rows)} pass={len(passed)}")


def _write_sheet(ws, data, HEAD, WIDTHS, Alignment, Border, Font, PatternFill, Side, get_column_letter):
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
        pct = r.get("好评率")
        pct_val = pct / 100.0 if isinstance(pct, (int, float)) else "-"
        ws.append([i, r.get("日期"), r.get("产品名"), r.get("初筛"), r.get("品类"),
                   r.get("理由"), r.get("标签"), r.get("评价") or "-",
                   pct_val, r.get("评测数") or 0, r.get("价格") or "-", r.get("发售") or "-",
                   "是" if r.get("EA") else "",
                   f"https://store.steampowered.com/app/{r.get('appid')}/",
                   r.get("市场信号") or ""])
        row = ws.max_row
        if isinstance(pct_val, float):
            ws.cell(row=row, column=9).number_format = "0%"
        for c in range(1, len(HEAD) + 1):
            ws.cell(row=row, column=c).border = border
            ws.cell(row=row, column=c).alignment = Alignment(
                vertical="top", wrap_text=c in (6, 7, 15))
        v = ws.cell(row=row, column=4)
        if r.get("初筛") == "通过":
            v.fill = PatternFill("solid", fgColor="E2EFDA")
            v.font = Font(bold=True, color="1E7145")
        elif r.get("初筛") == "待定":
            v.fill = PatternFill("solid", fgColor="FFF2CC")
            v.font = Font(bold=True, color="7F6000")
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
    ap.add_argument("--include-pending", action="store_true",
                    help="显式连「待定」也写回初筛（仅当目标表初筛字段已配置「待定」选项时使用）")
    ap.add_argument("--grade-field", default="",
                    help="可选：分级字段名（如 选品等级 或 选品分级）；不传则不写分级。本表绝不含复筛/复筛原因")
    ap.add_argument("--grade-style", choices=["auto", "letter", "full"], default="auto")
    args = ap.parse_args()

    rows = json.load(open(args.screened, encoding="utf-8"))
    write_excel(rows, args.out)

    if args.payload_dir:
        os.makedirs(args.payload_dir, exist_ok=True)
        payloads = build_payloads(rows, batch=args.batch,
                                  include_pending=args.include_pending,
                                  grade_field=args.grade_field,
                                  grade_style=args.grade_style)
        for i, payload in enumerate(payloads, 1):
            json.dump(payload, open(os.path.join(args.payload_dir, f"wb_{i}.json"),
                                    "w", encoding="utf-8"), ensure_ascii=False)
        n_written = sum(len(p["update_records"]) for p in payloads)
        n_skip = len([r for r in rows if r.get("record_id")]) - n_written
        print(f"payload {len(payloads)} 个批次（共写 {n_written} 条）-> {args.payload_dir}")
        if n_skip:
            print(f"已安全跳过 {n_skip} 条记录（无 record_id 或 初筛=待定 默认不回写），未触碰复筛/复筛原因")


if __name__ == "__main__":
    main()
