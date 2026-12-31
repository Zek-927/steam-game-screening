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

2026-12-31 追加「玩家接受度闸门」与标签鲁棒性修复（保留 12-27 标黄校准的目标品类与豁免口径）：
1. 内置中文标签归一（normalize_tags.norm），即使直接喂入中文商店页标签也不会漏判；
2. 新增 1.5 玩家接受度闸门：卖相原型化（code-art/no sprites）、已发售好评率 <60%（≥10 评测）、
   终端/命令行/ASCII 界面、正文 local multiplayer 兜底、第一人称硬核循环（无射击/塔防豁免）、
   文字/打字/gamebook、桌游棋盘（无塔防/卡牌/自走棋豁免）、choices matter 内容向、precision platformer、
   街机冲高分/排行榜小品——防止关键规避标签排在第 6–13 位被截断或漏抓时漏放；
3. LOWBARRIER 移除 minimalist / arcade（极简是画风不等于低门槛，街机标签在人工复筛中通过率极低）；
4. overrides 支持 产品名 / appid / record_id 三种键并打印未命中的 missing 键，支持配合截图复核工具使用。

注意：本仓库标准仍将 战棋（turn-based tactics / strategy rpg）与 自走棋 视为目标品类，
且保留 Colony Sim + RTS 的城建豁免，因此未移植其它规则表里的「战棋否决」「环世界殖民否决」。

用法补充（截图复核）：
    python scripts/build_review_sheets.py --screened screened.json --pages pages.jsonl \
        --out-dir review_sheets --mode both
    # 逐张查看 sheet_*.jpg 后写 overrides.json（键可用 产品名 或 appid），重跑 classify.py --overrides
"""
import argparse
import collections
import html as htmlmod
import json
import re

try:
    from normalize_tags import norm as _norm_tag
except ImportError:  # 允许通过 importlib 直接加载本文件时也能找到同目录的 normalize_tags.py
    import importlib.util as _ilu
    import os as _os
    _spec = _ilu.spec_from_file_location(
        "normalize_tags",
        _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "normalize_tags.py"))
    _nt = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_nt)
    _norm_tag = _nt.norm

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
# minimalist / arcade 移出低门槛加分（2026-12-31）：极简只是画风常对应硬核抽象玩法，街机标签人工复筛通过率低
LOWBARRIER = {"casual", "relaxing", "cozy", "cute", "colorful", "family friendly",
              "funny", "wholesome", "cartoony", "stylized",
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
    # 先归一中文标签再小写，保证中文页抓取或离线 HTML 直接解析时规则不漂移
    base_tags = {_norm_tag(str(t)).lower().strip() for t in (p.get("tags") or []) if t and str(t).strip()}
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

    # 1.5) 玩家接受度闸门（2026-12-31 新增：基于 291 条人工复筛标注校准，保留 62/62 真通过 TP）
    # 用 base_tags（原始 Steam 标签归一后）做豁免判定，避免 enrich_tags 从正文补的标签造成“自我豁免”；
    # about 正文只用于这里的特定短语匹配，不并入 blob，避免冲掉原有 sim/shooter 等组合判断。
    desc = htmlmod.unescape(p.get("desc") or "")
    name = p.get("name") or r.get("产品名") or ""
    about = htmlmod.unescape(p.get("about") or "")
    text = (desc + "\n" + about).lower()
    term_text = name.lower() + "\n" + text
    try:
        rc = int(p.get("review_count") or 0)
    except (TypeError, ValueError):
        rc = 0
    pct = p.get("positive_pct")
    rd = (p.get("release_date") or "").lower()
    released = bool(p.get("released")) if "released" in p else (
        bool(re.search(r"\b\d{1,2},\s*\d{4}\b|\d{4}-\d{2}-\d{2}", rd))
        and "coming" not in rd and "即将" not in rd)

    # ① 原型/程序员美术自述（Cyclomachy 复盘：无精灵图、纯代码几何画面）
    if re.search(r"\bno sprites\b|\bno sprite sheets\b|\bcode-art\b|no hand[- ]painted|"
                 r"only geometry|rendered in code|\bprogrammer art\b|\bplaceholder art\b", text):
        return no("卖相原型化",
                  "官方明示无精灵/手绘美术资产、纯代码几何画面（no sprites/code-art 等），"
                  "玩家第一眼易判为半成品原型，吸量与角色付费载体双弱")
    if ("minimalist" in base_tags and re.search(r"geometr|abstract|circles|shapes", text)
            and re.search(r"one life per run|one life\b|pure test of skill", text)):
        return no("抽象极简+硬核挑战",
                  "抽象几何画面叠加纯技术一命挑战（one life per run/test of skill），大众吸量天花板极低")

    # ② 口碑红线：仅对已正式发售且 Steam 已显示好评率（≥10 评测）生效；0 评测/未发售不判死
    if released and rc >= 10 and pct is not None and pct < 60:
        return no("玩家口碑不达标",
                  f"已正式发售，{rc} 条评测好评率仅 {pct}%（低于 60%，多半差评），玩家口碑已验证不接受")

    # ③ 第一人称硬核循环（无 FPS/射击、塔防、卡牌构筑、自走棋豁免）
    if "first-person" in base_tags and not (base_tags & {
            "fps", "shooter", "tower defense", "card battler", "deckbuilder",
            "deckbuilding", "roguelike deckbuilder", "auto battler",
            "looter shooter", "extraction shooter"}):
        return no("第一人称硬核循环",
                  "第一人称视角叠加非射击/非塔防循环，操作门槛高、受众窄，移动端转化难")

    # ④ 文字/打字/gamebook（对应复筛原话“打字游戏”；塔防/自走棋组合豁免）
    if ((base_tags & {"word game", "typing", "gamebook"}) and not (base_tags & {"tower defense", "auto battler"})) \
            or (re.search(r"\bgamebook\b|\btyping game\b", text) and "tower defense" not in base_tags):
        return no("文字/打字/游戏书",
                  "文字游戏、打字交互或 gamebook 阅读选择为主，非目标大众循环")

    # ⑤ 终端/命令行/ASCII 字符界面（Command Line Tower Defense 复盘，防 retro/typing 尾部标签漏抓）
    # 不单独用 terminal 单词（rail terminal 火车站 / damaged Terminal 机器会误伤），也不一刀切 programming 标签
    if re.search(r"\bcommand[- ]line\b|\bterminal[- ]based\b|"
                 r"\bterminal (?:interface|screen|ui|aesthetic|tower defense|game|roguelike)\b|"
                 r"\bascii (?:art|graphics|style|game|tower|roguelike|interface)\b", term_text):
        return no("终端/命令行界面",
                  "核心画面或交互为终端命令行/ASCII 字符界面（command-line/terminal/ascii），"
                  "极客梗玩法且角色与单位只剩字符符号，视觉付费载体缺失、移动端操作不成立")

    # ⑥ 正文自述本地同屏多人兜底（POPAPOM 复盘：About 写 Local multiplayer 但 local co-op 标签漏抓/未映射）
    if re.search(r"\blocal multiplayer\b|\blocal[- ]co[- ]?op\b", text) and not (base_tags & {
            "tower defense", "auto battler", "card battler", "deckbuilder",
            "deckbuilding", "roguelike deckbuilder"}):
        return no("本地同屏多人玩法",
                  "官方正文自述 local multiplayer / local co-op 本地同屏玩法为主（即使标签漏抓也拦截），"
                  "核心乐趣绑定线下同屏场景，非单人线上长线循环")

    # ⑦ 桌游棋盘（tabletop/board game 无塔防/自走棋/卡牌构筑豁免）——对应复筛原话“桌游”
    if (base_tags & {"tabletop", "board game"}) and not (base_tags & {
            "tower defense", "auto battler", "card battler", "deckbuilder",
            "deckbuilding", "roguelike deckbuilder"}):
        return no("桌游棋盘",
                  f"桌游/实体棋盘规则移植（{','.join(sorted(base_tags & {'tabletop', 'board game'}))}），"
                  "无塔防/卡牌构筑/自走棋商业循环支撑")

    # ⑧ 内容向选择分支（choices matter 且无战斗/构筑/战棋/经营核心）——对应复筛原话“内容向”
    if "choices matter" in base_tags and not (base_tags & {
            "combat", "turn-based combat", "tower defense", "card battler", "deckbuilder",
            "deckbuilding", "roguelike deckbuilder", "action rpg", "hack and slash",
            "auto battler", "shooter", "looter shooter", "turn-based tactics",
            "strategy rpg", "tactical rpg", "management", "city builder", "colony sim", "tycoon"}):
        return no("内容向/分支叙事",
                  "以 choices matter 剧情分支选择为主、无战斗或构筑主循环，内容向产品非目标")

    # ⑨ 精确平台跳跃（precision platformer，无塔防/卡牌构筑豁免）
    if "precision platformer" in base_tags and not (base_tags & {
            "tower defense", "card battler", "deckbuilder", "deckbuilding", "roguelike deckbuilder"}):
        return no("硬核平台跳跃",
                  "precision platformer 精确平台跳跃，高操作硬核小众，不适合大众长线")

    # ⑩ 纯冲分/街机冲榜小品（POPAPOM 的 Online leaderboards + Arcade 组合；291 标注 0 人工通过误伤）
    if (re.search(r"reach (extremely |insane )*high scores?|score insane amounts of points|"
                  r"depth is the score|chase (the )?high scores?", desc.lower()) and not (base_tags & {
                      "creature collector", "loot", "rpg", "action rpg", "character customization",
                      "city builder", "base building"})) or (
            "arcade" in base_tags and re.search(
                r"\bleaderboards?\b|\bhigh scores?\b|\bthree lives\b|\bextra lives\b|\blose a life\b", text)):
        return no("玩法体量过小/纯冲分",
                  "核心循环主打街机冲高分/排行榜/命数挑战（arcade + leaderboards/high score/lives），"
                  "缺乏角色收集与长线养成承载，只适合做小品独游")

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
    used_ov = set()
    for r in records:
        aid = appid_of(r)
        p = pages.get(aid, {})
        d = classify(r, p)
        # overrides 支持 产品名 / appid / record_id 三种键；找到后记录 used_ov 以便提示未命中键
        ov, ov_key = None, None
        for k in (r.get("产品名"), aid, r.get("record_id")):
            if k and k in overrides:
                ov, ov_key = overrides[k], k
                used_ov.add(k)
                break
        if ov:
            verdict = ov.get("verdict", d["verdict"])
            d = {"verdict": verdict,
                 "category": ov.get("category", d.get("category", "-") if verdict == "通过" else "-"),
                 "reason": ov.get("reason", d["reason"]), "manual": True,
                 "score": ov.get("score", d.get("score"))}
        rows.append({
            "record_id": r.get("record_id"), "产品名": r.get("产品名"),
            "appid": aid, "日期": (r.get("日期") or "")[:10],
            "steam名": p.get("name"), "标签": ", ".join(p.get("tags") or []),
            "简介": (p.get("desc") or "")[:200],
            "评价": f"{p.get('review_label') or '-'} {p.get('review_count') or 0}",
            "评测数": p.get("review_count") or 0,
            "好评率": p.get("positive_pct"),
            "发售": p.get("release_date"), "价格": p.get("price"),
            "EA": p.get("early_access"),
            "初筛": d["verdict"], "品类": d.get("category") or "-",
            "理由": d["reason"], "分": d.get("score"),
            "人工校准": bool(d.get("manual")),
            "对标游戏": r.get("对标游戏") or "",
            "市场信号": r.get("一句话市场信号") or "",
        })

    missing_ov = [k for k in overrides if k not in used_ov]
    if missing_ov:
        print(f"提示：{len(missing_ov)} 个 override 键未匹配到记录（missing）: {missing_ov[:20]}", flush=True)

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