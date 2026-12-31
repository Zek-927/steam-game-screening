#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Steam 中文商店页标签归一成英文标签，避免 classify.py 因只认英文关键词而整批误判。

用法：
    python normalize_tags.py --input pages.jsonl --output pages_en.jsonl

映射表在 CN_MAP；遇到新出现的中文标签直接往表里补。
注意：pixel graphics / 像素图形 单独出现不判死，不要映射到 retro。
"""
import argparse
import json
import re

CN_MAP = {
    # 核心目标循环
    "轻度 Rogue": "roguelite", "类 Rogue": "roguelike", "动作类 Rogue": "action roguelike",
    "牌组构建式类 Rogue": "roguelike deckbuilder", "牌组构建": "deckbuilding",
    "卡牌游戏": "card game", "卡牌战斗": "card battler", "自走棋": "auto battler",
    "塔防": "tower defense", "迷宫探索": "dungeon crawler", "永久死亡": "perma death",
    "动作角色扮演": "action rpg", "角色扮演": "rpg", "策略角色扮演": "strategy rpg",
    "战术角色扮演": "tactical rpg", "日系角色扮演": "jrpg", "团队角色扮演": "party-based rpg",
    "砍杀": "hack and slash", "清版动作": "beat 'em up",     "撤离射击": "extraction shooter",
    "刷宝": "loot", "双摇杆射击": "twin stick shooter", "俯视射击": "top-down shooter",
    "第一人称射击": "fps", "第三人称射击": "third-person shooter", "射击": "shooter",
    "竞技场射击": "arena shooter", "弹幕射击": "bullet hell", "逆弹幕射击": "bullet heaven",
    "复古射击": "shoot 'em up", "即时战术": "real time tactics", "回合战略": "turn-based strategy",
    "回合制战术": "turn-based tactics", "回合制战斗": "turn-based combat",
    # 模拟 / 经营 / 放置
    "模拟": "simulation", "生活模拟": "life sim", "工作模拟": "job simulator",
    "商店管理": "shop keeper", "时间管理": "time management", "管理": "management",
    "自动化": "automation", "经济": "economy", "资源管理": "resource management",
    "烹饪": "cooking", "整理": "organizing", "挂机游戏": "idler", "增量": "incremental",
    "农场模拟": "farming sim", "殖民模拟": "colony sim", "城市营造": "city builder",
    "基地建设": "base building", "建造": "building", "制作": "crafting",
    "政治模拟": "political sim", "疫病爆发模拟": "plague sim", "医疗模拟": "medical sim",
    "爱好模拟": "life sim", "沉浸式模拟": "immersive sim", "沙盒": "sandbox",
    # 长线 / 门槛
    "多结局": "multiple endings", "程序生成": "procedural generation", "重玩价值": "replay value",
    "开放世界": "open world", "角色自定义": "character customization", "抢先体验": "early access",
    "生物收集": "creature collector", "收集马拉松": "collectathon", "采矿": "mining",
    "休闲": "casual", "放松": "relaxing", "温馨惬意": "cozy", "可爱": "cute",
    "彩色": "colorful", "阖家": "family friendly", "欢乐": "funny", "风格化": "stylized",
    "卡通风格": "cartoony", "像素图形": "pixel graphics", "街机": "arcade",
    "独立": "indie", "单人": "singleplayer", "多人": "multiplayer", "在线合作": "online co-op",
    "合作": "co-op", "玩家对战": "pvp", "玩家对战环境": "pve", "竞技": "competitive",
    "电竞": "esports", "大逃杀": "battle royale", "战斗竞速": "combat racing",
    "生存": "survival", "物理": "physics", "探索": "exploration", "冒险": "adventure",
    "策略": "strategy", "动作": "action", "战斗": "combat", "动作冒险": "action-adventure",
    "氛围": "atmospheric", "第一人称": "first-person", "第三人称": "third-person", "俯视": "top-down",
    "极简主义": "minimalist", "选择取向": "choices matter", "竞分": "score attack",
    "打字": "typing",
    # 2026-12-31 经 Steam tagid 中英文页对齐核实补全（此前漏映射导致 local co-op / shoot 'em up 硬规避被绕过）
    "本地合作": "local co-op", "4 人本地": "4 player local", "清版射击": "shoot 'em up",
    "编程": "programming", "战术": "tactical",
    # 2026-12-14 新增硬规避相关
    "体育": "sports", "足球": "soccer", "篮球": "basketball", "棒球": "baseball",
    "网球": "tennis", "高尔夫": "golf", "保龄球": "bowling", "排球": "volleyball",
    "冰球": "hockey", "拳击": "boxing", "摔角": "wrestling", "赛马": "horse racing",
    "复古": "retro", "怀旧": "nostalgia", "90 年代": "1990's", "8 位": "8-bit",
    "16 位": "16-bit", "低分辨率": "low resolution", "老式": "old school",
    "恐怖": "horror", "心理恐怖": "psychological horror", "惊悚": "disturbing",
    "血腥": "gore", "鲜血": "blood", "暴力": "violent", "黑暗奇幻": "dark fantasy",
    "阴暗": "grim", "黑暗": "grim", "噩梦": "nightmare", "灵异": "psychological",
    "哥特": "gothic", "指向点击": "point & click", "僵尸": "zombies",
    "科幻": "sci-fi", "奇幻": "fantasy", "恶魔": "demons", "悬疑": "mystery",
    "赌博": "gambling", "推箱子": "sokoban", "密室逃脱": "escape room",
    "基于文字": "text-based", "钓鱼": "fishing", "关卡编辑": "level editor",
    "剧情丰富": "story rich", "二战": "military", "低容错": "difficult",
    # 规避 / 非目标
    "潜行": "stealth", "即时战略": "real time strategy", "动作即时战略": "action rts",
    "战争游戏": "wargame", "教育": "education", "解谜": "puzzle", "隐藏物体": "hidden object",
    "三消": "match 3", "平台游戏": "platformer", "2D 平台": "2d platformer",
    "3D 平台": "3d platformer", "精确平台": "precision platformer", "平台解谜": "puzzle platformer",
    "视觉小说": "visual novel", "互动小说": "interactive fiction", "文字游戏": "word game",
    "恋爱模拟": "dating sim", "步行模拟": "walking simulator", "短篇": "short",
    "线性": "linear", "叙事": "narrative", "竞速": "racing", "驾驶": "driving",
    "飞行": "flight", "棋盘游戏": "board game", "桌上游戏": "tabletop", "纸牌": "card game",
    "社交聚会游戏": "party game", "小游戏": "minigames", "分屏": "split screen",
    "2D 格斗": "2d fighter", "3D 格斗": "3d fighter", "武术": "fighting",
    "车辆作战": "vehicular combat", "机甲": "mechs",
}


def norm(t):
    t = (t or "").strip()
    return CN_MAP.get(t, t)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="pages.jsonl 或 pages.json")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()
    out_format = "jsonl" if args.output.endswith(".jsonl") else "json"
    if args.input.endswith(".jsonl"):
        rows = [json.loads(l) for l in open(args.input, encoding="utf-8") if l.strip()]
    else:
        d = json.load(open(args.input, encoding="utf-8"))
        rows = [{"appid": k, **v} for k, v in d.items()] if isinstance(d, dict) else d
    for r in rows:
        r["tags_raw"] = r.get("tags") or []
        r["tags"] = list(dict.fromkeys(norm(t) for t in r["tags_raw"]))
    with open(args.output, "w", encoding="utf-8") as f:
        if out_format == "jsonl":
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        else:
            json.dump({str(r["appid"]): r for r in rows}, f, ensure_ascii=False, indent=0)
    cn = sorted({t for r in rows for t in r["tags"] if re.search(r"[\u4e00-\u9fff]", t)})
    print(f"normalized {len(rows)} pages -> {args.output}; untranslated CN tags: {cn}")


if __name__ == "__main__":
    main()
