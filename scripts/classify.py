#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 Steam 组扫描标准给待初筛游戏打「通过 / 不通过 / 待定」。

用法：
    python classify.py --records p2_records.json --pages pages.jsonl \
        --out screened.json [--overrides overrides.json] [--pending pending.txt]

records: 从飞书表导出的记录数组，至少含 record_id、产品名、appid、商店页链接
pages:   fetch_pages.py 的输出
overrides: 人工复核结论 {"产品名": {"verdict":"通过","category":"肉鸽","reason":"..."} }
判定顺序见 references/standard.md；命中即停，先规避后品类。
"""
import argparse
import collections
import html as htmlmod
import json
import os
import re

# ============ 目标品类（图1：找什么） ============
CORE = {
    "模拟经营": {"management", "tycoon", "shop keeper", "city builder", "colony sim",
             "economy", "capitalism", "resource management", "farming sim",
             "life sim", "god game", "time management"},
    "角色扮演": {"rpg", "jrpg", "crpg", "party-based rpg", "strategy rpg",
             "tactical rpg", "turn-based rpg"},
    "ARPG": {"action rpg", "hack and slash", "souls-like"},
    "塔防": {"tower defense"},
    "肉鸽": {"roguelike", "roguelite", "action roguelike", "roguelike deckbuilder",
           "traditional roguelike"},
    "休闲竞技": {"pvp", "competitive", "esports", "combat racing"},
}
# 模拟经营/塔防优先级高于肉鸽（同一游戏多标签时按更具体的品类归）
PRIORITY = ["塔防", "模拟经营", "ARPG", "角色扮演", "肉鸽", "休闲竞技"]

# ============ 规避品类（图2：不找什么） ============
AVOID = {
    "类银河恶魔城": {"metroidvania"},
    "3D跑酷": {"parkour", "runner"},
    "扑克牌/棋牌": {"poker", "solitaire", "gambling", "casino", "blackjack", "mahjong"},
    "CCG卡牌对战": {"card battler", "ccg", "trading card game"},
    "类吸血鬼幸存者": {"bullet heaven", "horde survival", "vampire survivors"},
    "音游": {"rhythm", "music"},
    "类躲避球": {"dodgeball"},
    "潜行类": {"stealth"},
    "RTS": {"rts", "real time strategy", "action rts"},
    "纯格斗游戏": {"fighting", "2d fighter", "3d fighter", "spectacle fighter",
             "beat 'em up"},
    "雷霆战机类": {"shoot 'em up", "bullet hell", "vertical shooter",
              "horizontal shooter"},
    "派对-合作类": {"party game", "4 player local", "co-op campaign", "local co-op",
              "split screen", "minigames", "social deduction"},
}
# 图2 里"可复议"的品类：判不通过，但要求人工看一眼是否有超过《武林求生》的创新
REVIEWABLE_AVOID = {"类吸血鬼幸存者", "类堆叠大陆"}

# ============ 非目标品类 ============
OFFTARGET = {
    "视觉小说/互动叙事": {"visual novel", "interactive fiction", "text-based",
                  "choose your own adventure", "dating sim"},
    "解谜类": {"puzzle", "sokoban", "match 3", "hidden object", "escape room"},
    "平台跳跃": {"platformer", "2d platformer", "3d platformer",
             "precision platformer", "puzzle platformer"},
    "恐怖类": {"horror", "psychological horror", "survival horror"},
    "点选式冒险": {"point & click", "walking simulator"},
    "射击类": {"fps", "top-down shooter", "third-person shooter", "arena shooter",
            "extraction shooter", "looter shooter", "twin stick shooter",
            "hero shooter", "battle royale"},
    "竞速/体育": {"racing", "driving", "flight"},
    "桌面/棋盘": {"card game", "deckbuilding", "board game", "tabletop", "hex grid"},
}
HARD_OFF = {"visual novel", "text-based", "interactive fiction", "dating sim",
            "walking simulator", "choose your own adventure"}
SOFT_OFF = {"platformer", "2d platformer", "3d platformer", "puzzle", "match 3",
            "racing", "driving", "hex grid", "trains", "board game", "tabletop",
            "card game", "deckbuilding", "hidden object", "point & click"}

# ============ 品类内的其它闸门 ============
HORROR = {"horror", "psychological horror", "survival horror"}
GORE = {"gore", "sexual content", "nudity", "adult only"}
NICHE = {"vr", "utilities", "design & illustration", "education",
         "software training", "photo editing", "animation & modeling",
         "audio production", "typing", "wargame", "grand strategy", "4x",
         "military", "historical", "pinball", "trains", "medical sim",
         "software", "chess", "god game"}
HARDCORE = {"difficult", "hardcore", "souls-like", "perma death", "grand strategy",
            "4x", "wargame", "real time tactics", "turn-based tactics"}
LOWBARRIER = {"casual", "relaxing", "cozy", "cute", "colorful", "family friendly",
              "funny", "wholesome", "cartoony", "stylized", "arcade", "minimalist"}
LONGTERM = {"incremental", "idler", "replay value", "procedural generation", "loot",
            "crafting", "character customization", "multiple endings", "sandbox",
            "open world", "level editor", "pvp", "competitive", "roguelite",
            "base building", "economy", "resource management", "automation",
            "management", "building", "moddable"}
SHORTFORM = {"linear", "short", "cinematic", "narrative", "interactive fiction",
             "visual novel", "point & click", "walking simulator"}
GROSS = ["fart", "poop", "vomit", "booger", "toilet humor", "diarrhea", "puke",
         "urine", "turd", "dookie"]
MGMT_CORE = {"management", "tycoon", "city builder", "colony sim", "economy",
             "shop keeper", "resource management", "capitalism"}
IDLE_OK = {"management", "tycoon", "city builder", "colony sim", "shop keeper"}
# 这些垂类没有豁免，命中即出局
HARD_NICHE = {"vr", "education", "software training", "utilities", "typing",
              "design & illustration", "pinball", "medical sim",
              "animation & modeling", "audio production", "photo editing"}


def appid_of(r):
    """优先取 appid 字段，没有就从商店页链接里抽。"""
    if r.get("appid"):
        return str(r["appid"])
    m = re.search(r"/app/(\d+)", r.get("商店页链接") or r.get("link") or "")
    return m.group(1) if m else ""


def classify(r, p):
    tags = {t.lower() for t in (p.get("tags") or [])}
    blob = htmlmod.unescape(" ".join([
        p.get("name") or "", p.get("desc") or "", r.get("一句话市场信号") or ""])).lower()

    low, lt, short = tags & LOWBARRIER, tags & LONGTERM, tags & SHORTFORM
    hard = tags & HARDCORE

    def no(cat, reason, **kw):
        return dict(verdict="不通过", category=cat, reason=reason, **kw)

    def maybe(reason):
        return dict(verdict="待定", category="-", reason=reason)

    # 1) 低俗题材
    gross = [g for g in GROSS if g in blob]
    if gross:
        return no("恶心题材", f"题材低俗/恶心（{','.join(gross)}），图2 规避")
    if tags & GORE:
        return no("重口题材", f"题材重口/擦边（{','.join(sorted(tags & GORE))}）")
    if tags & HORROR:
        return no("恐怖类", f"恐怖品类（{','.join(sorted(tags & HORROR))}），非目标受众")

    # 2) 图2 硬规避（塔防/经营可豁免 RTS 标签，经营可豁免派对标签）
    # bullet hell 既可能是雷霆战机类，也可能是类吸血鬼幸存者：按是否 action roguelike 区分
    survivor_like = ("bullet heaven" in tags) or (
        "bullet hell" in tags and bool(tags & {"action roguelike", "horde survival"})
        and "shoot 'em up" not in tags)

    for cat, kws in AVOID.items():
        hit = tags & kws
        if cat == "类吸血鬼幸存者" and survivor_like:
            hit = {"bullet heaven"} if "bullet heaven" in tags else {"bullet hell"}
        if not hit:
            continue
        if cat == "雷霆战机类" and survivor_like:
            continue
        if cat == "CCG卡牌对战" and (tags & {"roguelike", "roguelite",
                                            "roguelike deckbuilder"}):
            hit = hit - {"card battler"}   # 肉鸽卡牌不是 CCG
            if not hit:
                continue
        if cat == "RTS" and (tags & {"tower defense", "city builder", "colony sim",
                                     "management", "tycoon"}):
            continue
        if cat == "派对-合作类" and len(tags & MGMT_CORE) >= 2:
            continue
        note = "，可复议（玩法创新足够强时人工放行）" if cat in REVIEWABLE_AVOID else ""
        return no(cat, f"命中图2 规避品类：{cat}（{','.join(sorted(hit))}）{note}")

    # 3) 桌面挂件 / 工具类
    if "desktop companion" in tags:
        return no("桌面挂件", "桌面挂机/摆件类，非可运营手游品类")

    # 4) 叙事/文字为主
    if tags & HARD_OFF:
        return no("非目标品类", f"叙事/文字为主（{','.join(sorted(tags & HARD_OFF))}）")

    # 4.5) 短流程（与品类无关，先否决）
    if "short" in (tags & SHORTFORM) or re.search(
            r"\ba short |short incremental|short game|twenty seconds", blob):
        return no("短流程", "官方定位短流程/单局极短，支撑不了长期游玩")

    # 5) 目标品类命中
    hit = {c: sorted(tags & k) for c, k in CORE.items() if tags & k}

    # 模拟经营需要"经营核心"证据：≥2 个经营标签，或 1 个经营标签 + simulation + 配套机制
    SIM_SUPPORT = {"building", "base building", "automation", "inventory management",
                   "crafting", "cooking", "trade", "trading"}
    sim_hits = tags & CORE["模拟经营"]
    sim_ok = len(sim_hits) >= 2 or (len(sim_hits) >= 1 and "simulation" in tags
                                    and bool(tags & (SIM_SUPPORT | LOWBARRIER)))
    if "模拟经营" in hit and not sim_ok:
        hit.pop("模拟经营")

    # 6) 无目标品类 -> 先排掉"看起来像但实际不是"的，再看是否明确属于其它品类
    if not hit:
        if tags & {"organizing", "cleaning"}:
            return no("收纳清洁", "收纳/清洁向休闲模拟，无经营成长线")
        if (tags & {"incremental", "idler"}) and not (tags & IDLE_OK):
            return no("纯放置", "纯放置/点击，缺少经营或建造循环，体量偏小")
        for cat, kws in OFFTARGET.items():
            h = tags & kws
            if h:
                return no("非目标品类", f"非目标品类：{cat}（{','.join(sorted(h))}）")
        return maybe("品类信号不足（无目标品类标签，也非明确规避品类）")

    # 7) 主品类
    cat = sorted(hit, key=lambda c: (PRIORITY.index(c) if c in PRIORITY else 9,
                                     -len(hit[c])))[0]
    evidence = hit[cat]

    # 8) 品类内否决项
    SHOOTER = {"fps", "top-down shooter", "third-person shooter", "arena shooter",
               "extraction shooter", "looter shooter", "twin stick shooter",
               "hero shooter", "bullet hell"}
    if cat != "塔防" and (tags & SHOOTER) and len(evidence) <= 2:
        return no(cat, f"射击为主体（{','.join(sorted(tags & SHOOTER))}），非目标品类")
    if (tags & SOFT_OFF) and len(evidence) <= 2:
        soft = tags & SOFT_OFF
        if cat == "肉鸽":
            soft = soft - {"card game", "deckbuilding"}   # 肉鸽卡牌是正常组合
        # 城市建造/殖民地模拟遇上棋盘类标签仍保留（如 Hex 城建）
        if soft and not (cat == "模拟经营" and len(tags & MGMT_CORE) >= 2):
            return no(cat, f"{cat}但玩法主体是 {','.join(sorted(soft))}")
    if "short" in short or re.search(r"\ba short |short incremental|short game", blob):
        return no(cat, f"{cat}但官方定位短流程，支撑不了长期游玩")
    if tags & {"organizing", "cleaning"} and len(tags & MGMT_CORE) < 2:
        return no(cat, "收纳/清洁向休闲模拟，无经营成长线")
    if (tags & {"incremental", "idler"}) and not (tags & IDLE_OK):
        return no(cat, "纯放置/点击，缺少经营或建造循环，体量偏小")
    if cat == "休闲竞技" and not (tags & {"casual", "arcade", "party", "funny"}):
        return maybe("有对战属性但无休闲属性，需判断上手门槛")

    # 9) 小众垂类 / 硬核门槛
    if tags & HARD_NICHE:
        return no(cat, f"小众垂类，无受众规模（{','.join(sorted(tags & HARD_NICHE))}）")
    if (tags & NICHE) and len(tags & MGMT_CORE) < 2:
        return no(cat, f"小众垂类（{','.join(sorted(tags & NICHE))}），受众面窄")

    # 10) 长线闸门
    if len(short) >= 2 and len(lt) <= 1:
        return no(cat, f"{cat}但内容偏短线性（{','.join(sorted(short))}）")

    # 11) 评分
    score = 3 * min(len(evidence), 3) + min(len(low), 2) + min(len(lt), 3) \
        - 2 * len(hard)
    if cat in {"塔防", "肉鸽", "ARPG"}:
        score += 2  # 这三类语义明确，单标签即足以定位品类
    if score < 5:
        return maybe(f"{cat}但长线/受众信号不足（证据 {len(evidence)}、门槛低 {len(low)}、"
                     f"长线 {len(lt)}）")
    return dict(verdict="通过", category=cat, score=score,
                reason=f"{cat}：命中 {','.join(evidence[:3])}；"
                       f"长线信号 {len(lt)} 项、低门槛信号 {len(low)} 项")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", required=True)
    ap.add_argument("--pages", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--overrides", default=None)
    ap.add_argument("--pending", default=None, help="把待定清单写到该文本文件便于人工复核")
    args = ap.parse_args()

    records = (json.load(open(args.records, encoding="utf-8"))
               if args.records.endswith(".json")
               else [json.loads(l) for l in open(args.records, encoding="utf-8") if l.strip()])
    pages = {}
    for line in open(args.pages, encoding="utf-8"):
        if line.strip():
            p = json.loads(line)
            pages[str(p["appid"])] = p

    overrides = json.load(open(args.overrides, encoding="utf-8")) if args.overrides else {}

    rows = []
    for r in records:
        aid = appid_of(r)
        p = pages.get(aid, {})
        d = classify(r, p)
        ov = overrides.get(r.get("产品名"))
        if ov:
            d = {"verdict": ov.get("verdict", d["verdict"]),
                 "category": ov.get("category", d.get("category", "-")),
                 "reason": ov.get("reason", d["reason"]), "manual": True}
        rows.append({
            "record_id": r.get("record_id"), "产品名": r.get("产品名"),
            "appid": aid, "日期": (r.get("日期") or "")[:10],
            "steam名": p.get("name"), "标签": ", ".join(p.get("tags") or []),
            "简介": (p.get("desc") or "")[:200],
            "评价": f"{p.get('review_label') or '-'} {p.get('review_count') or 0}",
            "评测数": p.get("review_count") or 0,
            "发售": p.get("release_date"), "价格": p.get("price"),
            "EA": p.get("early_access"),
            "初筛": d["verdict"], "品类": d.get("category") or "-",
            "理由": d["reason"], "分": d.get("score"),
            "人工校准": bool(d.get("manual")),
            "市场信号": r.get("一句话市场信号") or "",
        })

    json.dump(rows, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    c = collections.Counter(r["初筛"] for r in rows)
    print(dict(c), f"通过率 {c['通过'] / max(len(rows), 1):.1%}")
    print("通过品类：", dict(collections.Counter(
        r["品类"] for r in rows if r["初筛"] == "通过")))

    pend = [r for r in rows if r["初筛"] == "待定"]
    if args.pending and pend:
        with open(args.pending, "w", encoding="utf-8") as f:
            for i, r in enumerate(pend):
                f.write(f"#{i}\t{r['产品名']}\t{r['理由']}\t{r['标签'][:110]}\t"
                        f"{r['简介'][:100]}\n")
        print(f"待定 {len(pend)} 条，已写入 {args.pending}，需人工复核")


if __name__ == "__main__":
    main()
