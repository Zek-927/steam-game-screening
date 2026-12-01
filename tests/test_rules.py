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
]


def main():
    failed = 0
    for desc, tags, want_verdict, want_cat in CASES:
        got = judge(tags)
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
