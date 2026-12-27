#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 Steam 组扫描标准给待初筛游戏打「通过 / 不通过 / 待定」。

用法：
    python classify.py --records p2_records.json --pages pages.jsonl \
        --out screened.json [--overrides overrides.json] [--pending pending.txt]

records: 从飞书表导出的记录数组，至少含 record_id、产品名、appid、商店页链接
pages:   fetch_pages.py 的输出
overrides: 人工复核结论 {"产品名": {"verdict":"通过","category":"肉鸽","reason":"..."} }
判定顺序见 docs/standard.md；命中即停，先规避后品类。

规则在 2026-12-27 用飞书《核对游戏》表 679 条标黄 Steam 样本重新校准：
1. 新增 自走棋 / 战棋 目标品类；中文/英文描述文本可补足 Steam 标签的缺口；
2. 规避品类改为「纯品类才规避」，当规避标签只是目标品类的组合玩法时放行
   （如 肉鸽卡牌、塔防 + RTS、搜打撤 + 肉鸽/经营、动作音游、解谜 + 肉鸽）；
3. 模拟经营不再强制要求 simulation 标签，保留经营核心证据校验；
4. 评分加入「复合玩法」加分（塔防/经营/背包 + 另一条玩法轴），自走棋/RPG/战棋补 1 分；
5. 描述/表内文字可识别中文「肉鸽、自走棋、背包构筑、搜打撤」等信号。
"""
import argparse
import collections
import html as htmlmod
import json
import re

# ============ 目标品类（找什么） ============
CORE = {
    "塔防": {"tower defense"},
    "自走棋": {"auto battler", "auto chess", "autobattler", "auto-battler"},
    "模拟经营": {"management", "tycoon", "shop keeper", "city builder", "colony sim",
             "economy", "capitalism", "resource management", "farming sim",
             "life sim", "god game", "time management"},
    "ARPG": {"action rpg", "hack and slash", "souls-like"},
    "角色扮演": {"rpg", "jrpg", "crpg", "party-based rpg", "strategy rpg",
             "tactical rpg", "turn-based rpg"},
    "肉鸽": {"roguelike", "roguelite", "action roguelike", "roguelike deckbuilder",
           "traditional roguelike"},
    "战棋": {"turn-based tactics", "tactics"},
    "休闲竞技": {"pvp", "competitive", "esports", "combat racing"},
}
# 同一游戏多标签时的主品类归属
PRIORITY = ["塔防", "自走棋", "模拟经营", "ARPG", "角色扮演", "肉鸽", "战棋", "休闲竞技"]
CAT_BONUS = {"塔防", "ARPG", "肉鸽"}

# ============ 文本信号（补 Steam 标签的缺口） ============
# 值：正则（英文 + 中文），命中后把 key 当作标签补充。只匹配明确的玩法词，避免泛词。
TEXT_SIGNALS = {
    "tower defense": r"\btower[ -]?defen[cs]e\b|塔防",
    "auto battler": r"\bauto[ -]?battlers?\b|\bauto[ -]?chess\b|自走棋",
    "deckbuilding": r"\bdeck[ -]?build(?:ing|er)?\b|\bdeckbuilder\b|牌组构筑|卡组构筑|卡牌构筑",
    "inventory management": (r"\b(?:backpack|inventory)[ -](?:management|builder|battles?|build)\b"
                             r"|背包(?:管理|构筑|乱斗|战斗)"),
    "roguelike": r"\broguelike\b|肉鸽|类\s*rogue",
    "roguelite": r"\broguelite\b|轻\s*rogue",
    "turn-based tactics": r"\bturn[ -]based tactics\b|战棋",
    "creature collector": (r"\bcreature collector\b|\bmonster[ -]?(?:taming|collecting)\b"
                           r"|捉宠|宠物收集|怪物收集|生物收集"),
    "management": r"模拟经营",
    "city builder": r"城市营造|城市建造",
    "base building": r"基地建设|基地建造",
    "extraction shooter": r"\bextraction shooter\b|\bextraction[ -]based\b|搜打撤|撤离",
    "bullet heaven": r"\bbullet heaven\b|\bhorde survival\b|\bsurvivors?[ -]?like\b|类幸存者|割草",
}

# ============ 规避品类（不找什么） ============
AVOID = {
    "类银河恶魔城": {"metroidvania"},
    "3D跑酷": {"parkour", "runner"},
    "扑克牌/棋牌": {"poker", "solitaire", "gambling", "casino", "blackjack", "mahjong"},
    "CCG卡牌对战": {"card battler", "ccg", "trading card game"},
    "类吸血鬼幸存者": {"bullet heaven", "horde survival", "vampire survivors"},
    "音游": {"rhythm"},  # 修正：music 只是题材标签，不等于音游
    "类躲避球": {"dodgeball"},
    "潜行类": {"stealth"},
    "RTS": {"rts", "real time strategy", "action rts"},
    "纯格斗游戏": {"fighting", "2d fighter", "3d fighter", "spectacle fighter",
             "beat 'em up"},
    "雷霆战机类": {"shoot 'em up", "bullet hell", "vertical shooter",
              "horizontal shooter"},
    "派对-合作类": {"party game", "minigames", "social deduction", "4 player local"},
}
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
    "硬核策略": {"wargame", "4x", "grand strategy"},
}
HARD_OFF = {"visual novel", "text-based", "interactive fiction", "dating sim",
            "walking simulator", "choose your own adventure"}
# 注意：card game/deckbuilding/board game/tabletop/hex grid/puzzle/match 3
# 在下面按「复合玩法」单独处理，不再一刀切否决目标品类。
SOFT_OFF = {"platformer", "2d platformer", "3d platformer", "puzzle", "match 3",
            "racing", "driving", "flight", "hidden object", "point & click"}

# ============ 品类内的其它闸门 ============
HORROR = {"horror", "psychological horror", "survival horror"}
GORE = {"gore", "sexual content", "nudity", "adult only"}
NICHE = {"vr", "utilities", "design & illustration", "education",
         "software training", "photo editing", "animation & modeling",
         "audio production", "typing", "medical sim", "trains", "software",
         "chess"}
HARDCORE = {"difficult", "hardcore", "souls-like", "perma death", "grand strategy",
            "4x", "wargame", "real time tactics", "military"}
LOWBARRIER = {"casual", "relaxing", "cozy", "cute", "colorful", "family friendly",
              "funny", "wholesome", "cartoony", "stylized", "arcade", "minimalist",
              "auto battler", "auto chess"}
LONGTERM = {"incremental", "idler", "replay value", "procedural generation", "loot",
            "crafting", "character customization", "multiple endings", "sandbox",
            "open world", "level editor", "pvp", "competitive", "roguelite",
            "base building", "economy", "resource management", "automation",
            "management", "building", "moddable", "inventory management"}
SHORTFORM = {"linear", "short", "cinematic", "narrative", "interactive fiction",
             "visual novel", "point & click", "walking simulator"}
GROSS = ["fart", "poop", "vomit", "booger", "toilet humor", "diarrhea", "puke",
         "urine", "turd", "dookie"]
MGMT_CORE = {"management", "tycoon", "city builder", "colony sim", "economy",
             "shop keeper", "resource management", "capitalism", "farming sim",
             "life sim", "time management"}
IDLE_OK = {"management", "tycoon", "city builder", "colony sim", "shop keeper"}
HARD_NICHE = {"vr", "education", "software training", "utilities", "typing",
              "design & illustration",
              "animation & modeling", "audio production", "photo editing"}

# 复合玩法轴：命中 ≥2 个轴视为「组合创新」，评分加分，并豁免部分单标签规避
AXES = {
    "塔防": {"tower defense"},
    "自走棋": {"auto battler", "auto chess", "autobattler", "auto-battler"},
    "模拟经营": CORE["模拟经营"],
    "ARPG": {"action rpg", "hack and slash", "souls-like"},
    "角色扮演": {"rpg", "jrpg", "crpg", "party-based rpg", "strategy rpg",
             "tactical rpg", "turn-based rpg"},
    "肉鸽": {"roguelike", "roguelite", "action roguelike", "roguelike deckbuilder",
           "traditional roguelike"},
    "战棋": {"turn-based tactics", "tactics"},
    "牌组构筑": {"deckbuilding", "roguelike deckbuilder"},
    "背包构筑": {"inventory management"},
    "宠物收集": {"creature collector"},
    "动作": {"action", "action roguelike", "hack and slash", "action-adventure"},
    "策略": {"strategy", "strategy rpg", "turn-based strategy", "real time tactics"},
    "搜打撤": {"extraction shooter"},
}


def appid_of(r):
    """优先取 appid 字段，没有就从商店页链接里抽。"""
    if r.get("appid"):
        return str(r["appid"])
    m = re.search(r"/app/(\d+)", r.get("商店页链接") or r.get("link") or "")
    return m.group(1) if m else ""


def enrich_tags(tags, blob):
    """用简介/表内文字补足 Steam 标签缺口（只补明确玩法词）。"""
    out = set(tags)
    for tag, pattern in TEXT_SIGNALS.items():
        if tag in out:
            continue
        if re.search(pattern, blob, re.I):
            out.add(tag)
    return out


def classify(r, p):
    base_tags = {t.lower() for t in (p.get("tags") or [])}
    blob = htmlmod.unescape(" ".join([
        p.get("name") or "",
        p.get("desc") or "",
        r.get("一句话市场信号") or "",
        r.get("游戏类型") or "",
        r.get("玩法介绍") or "",
        r.get("备注") or "",
        r.get("推荐理由") or "",
    ])).lower()
    tags = enrich_tags(base_tags, blob)

    low, lt, short = tags & LOWBARRIER, tags & LONGTERM, tags & SHORTFORM
    hard = tags & HARDCORE

    def no(cat, reason, **kw):
        return dict(verdict="不通过", category=cat, reason=reason, **kw)

    def maybe(reason):
        return dict(verdict="待定", category="-", reason=reason)

    # 复合玩法轴（用于规避豁免和评分加分）
    sim_core_all = tags & CORE["模拟经营"]
    sim_ok_early = len(sim_core_all) >= 2
    if not sim_ok_early and len(sim_core_all) >= 1:
        sim_ok_early = bool(tags & ({"base building", "building", "automation",
                                     "resource management", "inventory management",
                                     "crafting", "cooking", "trade", "trading",
                                     "farming sim", "life sim", "time management",
                                     "management", "tycoon", "city builder",
                                     "colony sim"}))
    axes = set()
    for ax, kws in AXES.items():
        if ax == "模拟经营":
            if sim_ok_early:
                axes.add(ax)
        elif tags & kws:
            axes.add(ax)
    # 「策略」太泛，只有和另一个玩法轴组合时才算轴；单独策略不构成复合
    if axes == {"策略"}:
        axes.discard("策略")
    hybrid = len(axes) >= 2
    # 高价值复合玩法（黄标样本里反复出现，而负样本里较少）：
    # 塔防/模拟经营/背包管理 + 另一条玩法轴（肉鸽、自走棋、牌组、经营、宠物等）
    has_td = "tower defense" in tags
    has_inv = "inventory management" in tags
    hook_combo = False
    if has_td and (tags & {"roguelike", "roguelite", "roguelike deckbuilder",
                           "auto battler", "deckbuilding", "management", "tycoon",
                           "city builder", "colony sim", "base building", "building",
                           "card game", "inventory management"}):
        hook_combo = True
    if sim_ok_early and (tags & {"roguelike", "roguelite", "roguelike deckbuilder",
                                 "auto battler", "deckbuilding", "tower defense",
                                 "card game", "inventory management"}):
        hook_combo = True
    if has_inv and (tags & {"roguelike", "roguelite", "roguelike deckbuilder",
                            "auto battler", "deckbuilding", "tower defense"}):
        hook_combo = True

    # 1) 低俗 / 重口 / 恐怖
    gross = [g for g in GROSS if g in blob]
    if gross:
        return no("恶心题材", f"题材低俗/恶心（{','.join(gross)}），图2 规避")
    if tags & GORE:
        return no("重口题材", f"题材重口/擦边（{','.join(sorted(tags & GORE))}）")
    if tags & HORROR:
        return no("恐怖类", f"恐怖品类（{','.join(sorted(tags & HORROR))}），非目标受众")

    # 2) 规避品类（只有「纯规避」才判死；带目标玩法的组合玩法放行）
    survivor_like = ("bullet heaven" in tags) or (
        "bullet hell" in tags and bool(tags & {"action roguelike", "horde survival"})
        and "shoot 'em up" not in tags)

    # 目标玩法信号（用于判断规避标签是不是组合的一部分）
    target_non_comp = tags & (CORE["塔防"] | CORE["自走棋"] | CORE["ARPG"]
                              | CORE["角色扮演"] | CORE["肉鸽"] | CORE["战棋"]
                              | CORE["模拟经营"])
    # 卡牌/构筑类的豁免：不是纯 CCG，而是肉鸽卡牌/自走棋/塔防卡牌/经营卡牌等组合
    card_combo = bool(tags & {"roguelike", "roguelite", "roguelike deckbuilder",
                              "deckbuilding", "auto battler", "inventory management",
                              "tower defense", "management", "tycoon",
                              "city builder", "colony sim", "strategy rpg",
                              "tactical rpg", "rpg"})
    # 动作类规避标签的豁免：动作肉鸽/ARPG/刷宝的常见战斗标签
    action_core = bool(tags & {"action roguelike", "action rpg", "hack and slash",
                               "roguelike", "roguelite", "souls-like", "rpg",
                               "strategy rpg", "tactical rpg"})
    # 弹珠/物理类：和肉鸽/牌组/塔防/背包组合时是玩法钩子，不是纯弹珠台
    pinball_combo = bool(tags & {"roguelike", "roguelite", "roguelike deckbuilder",
                                 "deckbuilding", "inventory management", "tower defense",
                                 "auto battler", "strategy rpg"})
    # 弹幕/飞行射击：和塔防/构筑/肉鸽组合时是战斗表现，不是纯街机
    shmup_combo = bool(tags & {"tower defense", "auto battler", "roguelike deckbuilder",
                               "deckbuilding", "inventory management", "action roguelike",
                               "roguelite"})

    for cat, kws in AVOID.items():
        hit = tags & kws
        if cat == "类吸血鬼幸存者" and survivor_like:
            hit = {"bullet heaven"} if "bullet heaven" in tags else {"bullet hell"}
        if not hit:
            continue
        if cat == "雷霆战机类" and survivor_like:
            # 类幸存者（bullet hell + action roguelike）走上面的可复议分支
            continue
        if cat == "CCG卡牌对战":
            # 肉鸽卡牌 / 自走棋 / 塔防卡牌 / 经营卡牌等组合不是纯 CCG
            if tags & {"roguelike", "roguelite", "roguelike deckbuilder",
                       "auto battler", "tower defense", "management", "tycoon",
                       "city builder", "colony sim"} or card_combo:
                hit = hit - {"card battler"}
                if not hit:
                    continue
            # 即使带 trading card game 标签，只要有肉鸽构筑/自走棋也放行
            if tags & {"roguelike deckbuilder", "roguelike", "roguelite", "auto battler"} \
                    and tags & {"deckbuilding", "card game", "roguelike deckbuilder"}:
                continue
        if cat == "扑克牌/棋牌":
            # 扑克/麻将/赌博只是卡牌机制外壳，有肉鸽构筑/自走棋/背包等就放行
            if card_combo or (tags & {"deckbuilding", "card game"} and tags & {"roguelike", "roguelite"}):
                continue
        if cat == "纯格斗游戏":
            # 动作肉鸽/ARPG 常用 beat 'em up / spectacle fighter 作为战斗标签
            if action_core:
                continue
        if cat == "音游":
            # 音游 + 塔防/肉鸽构筑/动作砍杀是玩法组合，可放行；纯音游仍规避
            if tags & {"tower defense", "roguelike deckbuilder", "auto battler",
                       "action roguelike"} and tags & {"deckbuilding", "tower defense",
                                                        "roguelike", "roguelite"}:
                continue
            if tags & {"action", "hack and slash", "beat 'em up", "spectacle fighter"}:
                continue
        if cat == "RTS":
            # RTS 标签常被误标在塔防、城建、自走棋、动作肉鸽上
            if target_non_comp:
                continue
        if cat == "派对-合作类":
            # 有明确目标核心玩法（经营≥2、塔防、自走棋、肉鸽、RPG、背包等）时不判死
            if len(tags & MGMT_CORE) >= 2 or target_non_comp or (tags & {"inventory management"}):
                continue
        if cat == "类吸血鬼幸存者":
            # 纯幸存者仍规避；但叠加塔防/经营/自走棋/背包/牌组等复合玩法时放行
            if tags & {"tower defense", "auto battler", "inventory management",
                       "management", "tycoon", "city builder", "colony sim",
                       "base building", "roguelike deckbuilder", "deckbuilding"}:
                continue
        if cat == "雷霆战机类":
            if shmup_combo:
                continue
        if cat == "类银河恶魔城":
            # 仅保留硬规避；如未来有强复合玩法再单独放开
            pass
        note = "，可复议（玩法创新足够强时人工放行）" if cat in REVIEWABLE_AVOID else ""
        return no(cat, f"命中图2 规避品类：{cat}（{','.join(sorted(hit))}）{note}")

    # 3) 桌面挂件 / 工具类
    if "desktop companion" in tags:
        return no("桌面挂件", "桌面挂机/摆件类，非可运营手游品类")

    # 4) 叙事/文字为主
    # 若同时具备明确的强目标玩法（塔防 / 2个以上经营核心），按「玩法优先」放行；
    # 避免把带恋爱/走路模拟标签的经营、塔防游戏误杀。
    if tags & HARD_OFF:
        strong_sim = len(tags & MGMT_CORE) >= 2 and bool(tags & {"management", "tycoon",
                                           "city builder", "colony sim", "shop keeper",
                                           "time management", "life sim"})
        if not (strong_sim or ("tower defense" in tags)):
            return no("非目标品类", f"叙事/文字为主（{','.join(sorted(tags & HARD_OFF))}）")

    # 4.5) 短流程
    if "short" in (tags & SHORTFORM) or re.search(
            r"\ba short |short incremental|short game|twenty seconds", blob):
        return no("短流程", "官方定位短流程/单局极短，支撑不了长期游玩")

    # 5) 目标品类命中
    hit = {c: sorted(tags & k) for c, k in CORE.items() if tags & k}

    # 模拟经营需要「经营核心」证据：≥2 个经营标签，或 1 个经营标签 + 配套机制
    SIM_SUPPORT = {"building", "base building", "automation", "inventory management",
                   "crafting", "cooking", "trade", "trading", "farming sim",
                   "life sim", "time management", "management", "tycoon",
                   "city builder", "colony sim"}
    sim_hits = tags & CORE["模拟经营"]
    sim_ok = (len(sim_hits) >= 2
              or (len(sim_hits) >= 1 and "simulation" in tags
                  and bool(tags & (SIM_SUPPORT | LOWBARRIER))))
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
        # 搜打撤/刷宝射击 + 肉鸽/经营/建造/构筑等组合不按纯射击否决
        combo_shooter = bool(tags & {"extraction shooter", "looter shooter"}) and bool(
            tags & {"roguelike", "roguelite", "action roguelike", "management",
                    "tycoon", "city builder", "colony sim", "base building",
                    "inventory management", "roguelike deckbuilder", "tower defense",
                    "auto battler", "hack and slash"})
        if not (combo_shooter or tags & {"management", "tycoon", "city builder",
                                         "colony sim", "base building",
                                         "inventory management", "roguelike deckbuilder"}):
            return no(cat, f"射击为主体（{','.join(sorted(tags & SHOOTER))}），非目标品类")
    # 平台跳跃/解谜/竞速等软非目标：有强目标品类 + 至少 2 个品类证据时视为组合玩法放行
    if (tags & SOFT_OFF) and len(evidence) <= 2:
        soft = tags & SOFT_OFF
        if cat == "肉鸽":
            soft = soft - {"card game", "deckbuilding"}
        # 解谜/三消作为目标玩法的外围机制（肉鸽解谜、塔防三消）不算非目标主体
        if cat != "休闲竞技" and (tags & {"roguelike", "roguelite", "roguelike deckbuilder",
                                          "deckbuilding", "tower defense", "auto battler",
                                          "management", "city builder", "colony sim"}):
            soft = soft - {"puzzle", "match 3"}
        if soft and not (cat == "模拟经营" and len(tags & MGMT_CORE) >= 2):
            return no(cat, f"{cat}但玩法主体是 {','.join(sorted(soft))}")
    # 卡牌/桌面/棋盘标签：只有休闲竞技等弱品类且无其它轴时才否决
    if cat == "休闲竞技" and (tags & {"card game", "deckbuilding", "board game", "tabletop", "hex grid", "puzzle"}) \
            and len(axes) < 2:
        return no(cat, f"休闲竞技但玩法主体是 {','.join(sorted(tags & {'card game','deckbuilding','board game','tabletop','hex grid','puzzle'}))}")
    if "short" in short or re.search(r"\ba short |short incremental|short game", blob):
        return no(cat, f"{cat}但官方定位短流程，支撑不了长期游玩")
    if tags & {"organizing", "cleaning"} and len(tags & MGMT_CORE) < 2:
        return no(cat, "收纳/清洁向休闲模拟，无经营成长线")
    # 纯放置：只否决没有其它核心玩法的纯点击器；带经营/塔防/自走棋/构筑的 incremental 放行
    IDLE_EXEMPT = {"tower defense", "deckbuilding", "roguelike deckbuilder",
                   "turn-based tactics", "rpg", "party-based rpg", "strategy rpg",
                   "tactical rpg", "inventory management"}
    if (tags & {"incremental", "idler"}) and not (tags & (IDLE_OK | IDLE_EXEMPT)):
        return no(cat, "纯放置/点击，缺少经营或建造循环，体量偏小")
    if cat == "休闲竞技" and not (tags & {"casual", "arcade", "party", "funny"}):
        return maybe("有对战属性但无休闲属性，需判断上手门槛")

    # 9) 小众垂类 / 硬核门槛
    # 弹珠：只在和肉鸽/牌组/塔防/背包组合时放行，纯弹珠台仍出局
    if "pinball" in tags and not pinball_combo:
        return no(cat, "小众垂类，无受众规模（pinball）")
    if tags & HARD_NICHE:
        return no(cat, f"小众垂类，无受众规模（{','.join(sorted(tags & HARD_NICHE))}）")
    if (tags & NICHE) and len(tags & MGMT_CORE) < 2:
        # 医疗模拟等有经营/模拟玩法时不再一刀切
        if not (tags & {"medical sim"} and len(tags & MGMT_CORE) >= 1):
            return no(cat, f"小众垂类（{','.join(sorted(tags & NICHE))}），受众面窄")

    # 10) 长线闸门
    if len(short) >= 2 and len(lt) <= 1:
        return no(cat, f"{cat}但内容偏短线性（{','.join(sorted(short))}）")

    # 11) 评分
    score = 3 * min(len(evidence), 3) + min(len(low), 2) + min(len(lt), 3) \
        - 2 * len(hard)
    if cat in CAT_BONUS:
        score += 2  # 语义明确的品类，单标签即可定位
    elif cat in {"角色扮演", "自走棋", "战棋"}:
        score += 1  # 黄标高频品类，单标签证据时补 1 分避免误杀
    if hook_combo:
        score += 2  # 高价值复合玩法：塔防/经营/背包 + 另一条玩法轴
    if score < 5:
        return maybe(f"{cat}但长线/受众信号不足（证据 {len(evidence)}、门槛低 {len(low)}、"
                     f"长线 {len(lt)}）")
    return dict(verdict="通过", category=cat, score=score,
                reason=f"{cat}：命中 {','.join(evidence[:3])}；"
                       f"长线信号 {len(lt)} 项、低门槛信号 {len(low)} 项"
                       + ("；复合玩法" if hook_combo else ""))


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