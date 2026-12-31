#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则回归测试：不联网，直接喂标签验证判定。运行：python tests/test_rules.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

from classify import classify  # noqa: E402
from build_xlsx import build_payloads  # noqa: E402


def judge(tags, name="X", desc="", **extra):
    p = {"name": name, "desc": desc, "tags": tags}
    p.update(extra)
    return classify({"产品名": name}, p)


CASES = [
    # (说明, 标签, 期望结论, 期望品类)
    ("肉鸽卡牌不是 CCG",
     ["Roguelike Deckbuilder", "Card Game", "Roguelike", "Replay Value"],
     "通过", "肉鸽"),
    ("CCG 本体仍判规避",
     ["Card Battler", "Trading Card Game", "PvP", "Strategy"],
     "不通过", "CCG卡牌对战"),
    ("类银河恶魔城",
     ["Metroidvania", "Action", "2D Platformer"],
     "不通过", "类银河恶魔城"),
    ("bullet hell + action roguelike 归为类幸存者",
     ["Bullet Hell", "Action Roguelike", "Roguelite"],
     "不通过", "类吸血鬼幸存者"),
    ("雷霆战机类仍是射击",
     ["Shoot 'Em Up", "Bullet Hell", "Arcade"],
     "不通过", "雷霆战机类"),
    ("塔防被误标 Action RTS 要豁免",
     ["Tower Defense", "Action RTS", "Strategy", "Roguelite"],
     "通过", "塔防"),
    ("城建被误标 RTS 要豁免",
     ["City Builder", "RTS", "Colony Sim", "Management"],
     "通过", "模拟经营"),
    ("桌面挂件直接出局",
     ["Desktop Companion", "Idler", "Incremental", "Cute"],
     "不通过", "桌面挂件"),
    ("收纳清洁不是经营",
     ["Organizing", "Cleaning", "Simulation", "Casual", "Cozy"],
     "不通过", "收纳清洁"),
    ("纯放置无经营循环出局",
     ["Incremental", "Idler", "Clicker", "Casual"],
     "不通过", "纯放置"),
    ("射击为主体不按 ARPG 放行",
     ["Action RPG", "Third-Person Shooter", "Extraction Shooter", "Shooter"],
     "不通过", "ARPG"),
    ("恐怖题材出局",
     ["Horror", "Survival Horror", "Roguelite"],
     "不通过", "恐怖类"),
    # ===== 2026-12-27 标黄样本校准新增规则 =====
    ("自走棋是新增目标品类",
     ["Auto Battler", "Auto Chess", "Strategy", "Casual"],
     "通过", "自走棋"),
    ("战棋是新增目标品类",
     ["Turn-Based Tactics", "Tactics", "Strategy", "Fantasy", "Multiplayer"],
     "通过", "战棋"),
    ("描述里的中文玩法词可补 Steam 标签",
     ["Strategy", "Casual"],
     "通过", "自走棋",
     "这是一款自走棋 + 模拟经营游戏，支持背包管理"),
    ("类幸存者叠加塔防组合时放行",
     ["Bullet Heaven", "Tower Defense", "Roguelite", "Strategy"],
     "通过", "塔防"),
    ("纯动作音游按组合玩法放行，纯音游仍规避",
     ["Rhythm", "Hack and Slash", "Action", "Spectacle Fighter"],
     "通过", "ARPG"),
    ("纯音游仍判规避",
     ["Rhythm", "Music", "Casual"],
     "不通过", "音游"),
    ("肉鸽 + 解谜组合不按纯解谜否决",
     ["Puzzle", "Roguelike Deckbuilder", "Roguelite", "Deckbuilding"],
     "通过", "肉鸽"),
    ("纯解谜仍是炮灰",
     ["Puzzle", "Adventure", "Point & Click"],
     "不通过", "非目标品类"),
    ("强经营玩法可豁免恋爱/叙事标签",
     ["Management", "City Builder", "Colony Sim", "Dating Sim"],
     "通过", "模拟经营"),
    ("搜打撤 + 肉鸽组合不按纯射击否决",
     ["Extraction Shooter", "Roguelite", "Action Roguelike", "Singleplayer"],
     "通过", "肉鸽"),
    ("医疗模拟带双经营核心不按小众垂类误杀",
     ["Medical Sim", "Management", "Tycoon", "Simulation"],
     "通过", "模拟经营"),
    # ===== 2026-12-31 玩家接受度闸门 + 标签归一回归（不破坏上面 23 条 12-27 口径） =====
    ("卖相原型化：官方自述 code-art / no sprites 一票否决",
     ["Roguelike", "Minimalist", "Action"], "不通过", "卖相原型化",
     "", {"about": "A roguelike with code-art visuals. No sprites, no hand-painted tiles; only geometry and light."}),
    ("抽象极简 + 一命挑战否决",
     ["Minimalist", "Arcade", "Action"], "不通过", "抽象极简+硬核挑战",
     "Abstract geometric shapes with one life per run, pure test of skill."),
    ("minimalist 标签本身不一刀切（非抽象几何一命时按原规则评分）",
     ["Casual", "Relaxing", "Minimalist", "Management", "City Builder"], "通过", "模拟经营"),
    ("已发售且好评率 <60%（≥10 评测）判口碑不达标",
     ["Tower Defense", "Roguelike", "Strategy"], "不通过", "玩家口碑不达标",
     "", {"release_date": "Dec 20, 2026", "released": True, "review_count": 42, "positive_pct": 46}),
    ("未发售 / Coming soon 不触发好评率红线",
     ["Tower Defense", "Strategy", "Resource Management"], "通过", "塔防",
     "", {"release_date": "Coming soon", "released": False, "review_count": 12, "positive_pct": 40}),
    ("评测数不足 10 条不触发好评率红线",
     ["Tower Defense", "Strategy", "Resource Management"], "通过", "塔防",
     "", {"release_date": "Dec 20, 2026", "released": True, "review_count": 5, "positive_pct": 40}),
    ("第一人称硬核循环（无射击/塔防豁免）否决",
     ["First-Person", "Roguelike", "Survival"], "不通过", "第一人称硬核循环"),
    ("第一人称 + 塔防豁免不被误杀",
     ["Tower Defense", "First-Person", "Strategy"], "通过", "塔防"),
    ("打字标签即使带肉鸽组合也按文字类规避（非塔防豁免）",
     ["Typing", "Roguelike", "Casual"], "不通过", "文字/打字/游戏书"),
    ("终端命令行塔防：前 5 标签全是热门词也拦得住",
     ["Tower Defense", "Strategy", "Roguelike", "Resource Management", "Real Time Tactics"],
     "不通过", "终端/命令行界面",
     "A command-line terminal tower defense game. Type 'place gun E04' in the terminal interface."),
    ("rail terminal 火车站表述不误判为终端界面",
     ["Management", "City Builder", "Tycoon", "Simulation"], "通过", "模拟经营",
     "Build and manage a busy rail terminal for passengers and cargo trains."),
    ("programming 标签本身不一刀切（编程塔防仍可通过）",
     ["Tower Defense", "Programming", "Strategy", "Roguelike"], "通过", "塔防",
     "Program your tower logic to defend against waves."),
    ("正文 local multiplayer 兜底（local co-op 标签漏抓也拦）",
     ["Action Roguelike", "Roguelite", "Action"], "不通过", "本地同屏多人玩法",
     "", {"about": "POPAPOM features frantic Local multiplayer battles for 2-4 friends on one screen, with Online leaderboards."}),
    ("本地合作中文标签直接喂入也能归一为 local co-op 并配合正文兜底",
     ["动作类 Rogue", "轻度 Rogue", "本地合作", "街机"], "不通过", "本地同屏多人玩法",
     "支持本地同屏游玩。 Local co-op for up to 4 players."),
    ("街机冲高分 + 排行榜小品否决",
     ["Arcade", "Action Roguelike", "Score Attack"], "不通过", "玩法体量过小/纯冲分",
     "Chase high scores and climb the Online leaderboards in this arcade arena style game."),
    ("桌游棋盘带 RPG 标签也不再漏进目标品类",
     ["Board Game", "Tabletop", "RPG", "Dice"], "不通过", "桌游棋盘"),
    ("内容向 choices matter 无战斗构筑否决",
     ["Choices Matter", "Story Rich", "RPG"], "不通过", "内容向/分支叙事"),
    ("choices matter 带明确战斗核心不按纯内容向误杀",
     ["Choices Matter", "Combat", "Action RPG", "Casual"], "通过", "ARPG"),
    ("硬核 precision platformer 带肉鸽标签也否决",
     ["Precision Platformer", "Action Roguelike", "Roguelite"], "不通过", "硬核平台跳跃"),
    ("中文标签错漏修复：清版射击归一为 shoot 'em up 触发雷霆战机规避",
     ["清版射击", "街机", "弹幕射击"], "不通过", "雷霆战机类"),
    ("中文标签错漏修复：文字游戏归一为 word game",
     ["文字游戏", "休闲", "独立"], "不通过", "文字/打字/游戏书"),
]


def _check_payload_safety():
    """校验 build_payloads：默认不写待定、绝不写空值、绝不碰复筛/复筛原因。"""
    rows = [
        {"record_id": "r1", "初筛": "通过", "选品分级": "A类"},
        {"record_id": "r2", "初筛": "不通过", "选品分级": ""},
        {"record_id": "r3", "初筛": "待定"},
        {"record_id": "r4", "初筛": ""},  # 模拟脏空值
    ]
    ok = True
    msgs = []
    payloads = build_payloads(rows, batch=10)
    merged = {k: v for p in payloads for k, v in p["update_records"].items()}
    if set(merged.keys()) != {"r1", "r2"}:
        ok = False
        msgs.append(f"默认回写集合错误: {list(merged.keys())}")
    for rec in merged.values():
        if set(rec.keys()) != {"初筛"} or rec["初筛"] not in (["通过"], ["不通过"]):
            ok = False
            msgs.append(f"payload 字段或值不合法: {rec}")
    # 显式分级字段时，选品等级写 A/B，仍不碰复筛字段
    pg = build_payloads(rows, grade_field="选品等级")
    m2 = {k: v for p in pg for k, v in p["update_records"].items()}
    if m2.get("r1") != {"初筛": ["通过"], "选品等级": ["A"]} or "选品等级" in m2.get("r2", {}):
        ok = False
        msgs.append(f"分级字段转换错误: {m2}")
    # 显式 include_pending 时才带待定
    pp = build_payloads(rows, include_pending=True)
    m3 = {k: v for p in pp for k, v in p["update_records"].items()}
    if set(m3.keys()) != {"r1", "r2", "r3"}:
        ok = False
        msgs.append(f"include_pending 行为错误: {list(m3.keys())}")
    return ok, msgs


def main():
    failed = 0
    for case in CASES:
        label, tags, want_verdict, want_cat = case[:4]
        game_desc = case[4] if len(case) >= 5 else ""
        extra = case[5] if len(case) >= 6 else {}
        got = judge(tags, desc=game_desc, **extra)
        ok = got["verdict"] == want_verdict and (
            want_cat in ("-", got.get("category")) or want_cat.startswith(got.get("category") or ""))
        if not ok:
            failed += 1
            print(f"FAIL {label}\n  want {want_verdict}/{want_cat}  got "
                  f"{got['verdict']}/{got.get('category')} · {got['reason']}")
        else:
            print(f"ok   {label}")
    total = len(CASES) + 1
    ok_p, msgs = _check_payload_safety()
    if not ok_p:
        failed += 1
        for m in msgs:
            print("FAIL payload 安全校验:", m)
    else:
        print("ok   payload 回写安全校验（跳过待定/空值、不碰复筛、选品等级 A/B）")
    print(f"\n{total - failed}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
