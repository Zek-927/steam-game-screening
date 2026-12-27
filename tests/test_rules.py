#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则回归测试：不联网，直接喂标签验证判定。运行：python tests/test_rules.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

from classify import classify  # noqa: E402


def judge(tags, name="X", desc=""):
    return classify({"产品名": name}, {"name": name, "desc": desc, "tags": tags})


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
]


def main():
    failed = 0
    for case in CASES:
        if len(case) == 5:
            desc, tags, want_verdict, want_cat, game_desc = case
        else:
            desc, tags, want_verdict, want_cat = case
            game_desc = ""
        got = judge(tags, desc=game_desc)
        ok = got["verdict"] == want_verdict and (
            want_cat in ("-", got.get("category")) or want_cat.startswith(got.get("category") or ""))
        if not ok:
            failed += 1
            print(f"FAIL {desc}\n  want {want_verdict}/{want_cat}  got "
                  f"{got['verdict']}/{got.get('category')} · {got['reason']}")
        else:
            print(f"ok   {desc}")
    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
