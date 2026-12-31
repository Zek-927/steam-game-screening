---
name: steam-game-screening
description: 按 Steam 组「目标品类 + 纯规避豁免 + 玩家接受度闸门」对 Steam 新游做三态初筛（通过/不通过/待定），支持中英文标签归一、完整 About 抓取、实机截图拼图看图复核、overrides 改判与安全的飞书回写 payload 生成。当用户要求扫描 Steam 新游、初筛游戏表、复筛候选或校准游戏初筛规则时使用。
---

# Steam 新游初筛 Skill（三态工具包版）

本目录是一套可直接运行的三态初筛流水线：**抓商店页 → 规则判定（通过 / 不通过 / 待定）→ 待定文本复核 + 通过/待定截图看图复核 → 出 Excel 与回写 payload**。

## 使用前必读：先确认目标表的字段与标准口径

1. **本仓库标准的定位**：面向「寻找值得深评的长线玩法组合」，目标品类包含 **角色扮演、ARPG、塔防、模拟经营、休闲竞技、肉鸽、自走棋、战棋**（后两项为 2026-12-27 按标黄样本校准新增）。输出是 **通过 / 不通过 / 待定**，**不输出 A/B/C 选品分级**。
   - 如果用户所在团队明确不要战棋（SRPG）、不要复古（retro）或要求 A/B 分级，先向用户确认，不要擅自改动本仓库默认标准；此类差异属于团队选品口径，不是工具故障。
2. **先查目标表真实字段，不要凭记忆建字段**（`lark-cli` 的 `field-list` 返回路径是 **`.data.fields[]`**，字段名键是 `name`、ID 键是 `id`，**不是** `.data.items[].field_name`）：
   ```bash
   lark-cli base +field-list --base-token <BASE> --table-id <TABLE> --as user \
     --jq '.data.fields[] | {id, name, type, options: (.property.options // null)}'
   ```
   - 确认 `初筛` 字段已有的选项（常见为 `通过`/`不通过`；有些表的 `初筛` 字段还带名字为 `""` 的残留空白选项，界面显示空白但 `初筛 empty` 过滤不到它们——**绝不能写入 `""`**）。
   - 表内若已有 `复筛`、`复筛原因`，那是**人工复筛字段，初筛回写绝不触碰**。
   - 本工具的 `classify.py` 本身不输出分级，因此默认 `build_xlsx.py` 也只写 `初筛`；只有调用方自己给 `screened.json` 行补上 `grade`/`选品分级` 并显式传 `--grade-field` 时才写分级。
3. **不要动飞书表除非用户明确授权**：用户只让分析/优化规则或出 Excel 时，所有 `lark-cli` 调用只用只读命令（`field-list`、`record-list`）或 `--dry-run`。

## 标准流水线

### Step 1：拉取待初筛记录（去重）

- 拉取字段至少包括：`record_id`（或 `id`）、`产品名`、`商店页链接`、`appid`、`一句话市场信号`；若表里有 `游戏类型`、`玩法介绍`、`备注`、`推荐理由`、`对标游戏` 也一并带上（`classify.py` 会用它们补全玩法文本信号，`对标游戏` 会进入输出与复核拼图）。
- 已填了 `初筛` 或已有人工 `复筛` 结论的记录默认跳过，避免重复劳动；若用户要求按新规则重跑，先确认范围。
- **按 AppID 查重**：同一游戏常以新 Demo AppID、换皮名或不同批次重复进表。拉一下表里历史记录（含已复筛记录），按 AppID 或高度相似产品名比对，避免把用户刚排除过的游戏又筛一遍（人工复筛理由里常见“验过”）。

### Step 2：抓商店页

```bash
python scripts/fetch_pages.py --input records.json --output pages.jsonl --workers 6
# 强制重抓（如旧缓存缺 about/screenshots 字段）：加 --refresh
# 已有本地 HTML（<appid>.html）离线解析：加 --html-dir ./html
```

- 输出字段：`appid`、`name`、`tags`（前 12 高票标签）、`tag_counts`、`desc`（短简介，上限 600 字）、`about`（完整 About 纯文本）、`review_label`、`review_count`、`positive_pct`（好评率整数）、`release_date`、`released`（是否已正式发售）、`price`（支持非折扣原价与 F2P）、`early_access`、`screenshots`（最多 6 张 600x338 实机截图）、`header`。
- 请求自带 `Cookie: birthtime=...; mature_content=1; Steam_Language=english` 防年龄门拦截。
- **标签数量保持前 12**：不要为“看得更多”随手扩到前 20——低票杂标签会大量触发 retro/board game 等硬规避，反而误杀（有实测数据支撑）。
- **Windows 网络提示**：若本机代理（`HTTP_PROXY`/`HTTPS_PROXY` 指向 `127.0.0.1`）导致 Python `urllib` 报 `Tunnel connection failed` 或超时，可改用 PowerShell `Invoke-WebRequest`（带 `Cookie: birthtime=628444801; mature_content=1; Steam_Language=english`）下载 HTML 到目录，再用 `--html-dir` 离线解析，完全绕过 Python 代理问题。

### Step 3：规则初筛（内置中文归一 + 玩家接受度闸门）

```bash
python scripts/classify.py --records records.json --pages pages.jsonl \
    --out screened.json --pending pending.txt
```

- `classify.py` 入口会对 `tags` 自动调用 `normalize_tags.norm()`，**即使混入中文标签也会先归一为英文**（已按 Steam 官方 `tagid` 对齐校准 `本地合作`→`local co-op`、`清版射击`→`shoot 'em up`、`文字游戏`→`word game`、`回合制战斗`→`turn-based combat`、`刷宝`→`loot` 等）。也可单独跑 `python scripts/normalize_tags.py --input pages.jsonl --output pages_en.jsonl` 做标签清洗与未翻译中文标签审计。
- 判定顺序：① 低俗/重口/恐怖 → **1.5 玩家接受度闸门**（见 `docs/standard.md` 第七节）→ ② 纯规避品类（带组合豁免）→ ③ 桌面挂件 → ④ 叙事文字 → ⑤ 短流程 → ⑥ 目标品类命中 → ⑦~⑩ 品类内否决/小众垂类/长线闸门 → ⑪ 证据评分（<5 分转 `待定`）。
- 注意 1.5 闸门的豁免判定用 `base_tags`（原始 Steam 标签），防止正文补标签“自我豁免”；`about` 只参与特定短语匹配，不并入全局 `blob`，避免正文里的泛 `combat` 词冲掉纯模拟判定。

### Step 4：人工/模型复核（4A 待定文本复核 + 4B 截图看图复核）

**4A. 待定文本复核**：读 `pending.txt`（或筛 `screened.json` 中 `初筛=待定` 的项），按 `docs/standard.md` 第六节“四问清单”逐条判断给结论。

**4B. 截图看图复核（强烈建议全量做，尤其是要通过回写“通过”的批次）**：
大量产品标签与短简介完全正常，但截图一眼就能看出是 UI 文字表格、灰盒迷宫、圆点/字符原型或低模积木——纯文本规则无法 100% 拦截，看图才能补齐。

```bash
# Windows 下如需联网下载 Steam CDN 截图，建议在 PowerShell 终端运行以避免沙箱代理拦截
python scripts/build_review_sheets.py --screened screened.json --pages pages.jsonl \
    --out-dir review_sheets --mode both --per-sheet 6
```

- 产物：`review_sheets/sheet_01.jpg` 等大图（每款 2 张实机截图 + AppID + 名称 + override 键 + 好评率 + 标签 + 初筛理由）、`manifest.json`（每张图包含哪些游戏）、`shots/`（截图缓存，重跑秒出）。缺 `pillow` 时先 `pip install pillow`。
- 用 `ViewImage` 逐张查看 `sheet_*.jpg`，按「六看」判断该不该改判：
  1. **看卖相是不是原型/半成品**：黑底圆球/方块、纯代码几何、满屏 ASCII 字符、开发者自画草图感、UI 文字重叠；
  2. **看是不是 UI/文字表格主导**：主画面就是面板、按钮、列表、说明书，战斗表现只是数字跳动；
  3. **看角色与付费载体**：有没有具象角色/英雄/怪物/武器实体，还是小到看不清的像素点或换色球？外观、抽卡、通行证能不能挂上去？
  4. **看棋盘/走格子与操作设备**：是不是实体桌游走格子、棋盘整活，或依赖实体键盘敲命令、线下 4 人同屏手柄？
  5. **看玩法体量与 30 天循环**：是持续成长/构筑/刷宝/经营，还是单屏冲排行榜、一命背板受虐、两小时通关的梗小品？
  6. **看商业化与长线对标**：画风受众是否有硬伤（极度阴暗、猎奇、低幼拼贴），有没有可参考的同玩法长线产品。

- 把需要改判的条目写进当轮的 `overrides.json`（**键支持 `产品名`、`appid` 或 `record_id`**）：
  ```json
  {
    "5643400": {"verdict": "不通过", "category": "卖相原型化", "reason": "截图黑底圆球+光线，皮肤仅换色，原型感强"},
    "某产品名": {"verdict": "通过", "category": "肉鸽", "reason": "实机战斗循环清晰、角色具象有养成线"}
  }
  ```
- **每轮只写当轮复核新增的 overrides，不要原样复用历史旧 `overrides.json`**——否则旧 override 会压过新规则，把新规则已经拦掉的烂游戏又强行改回通过。代码会自动打印未匹配到记录的 `missing` 键名，看到 `missing` 提示必须检查是不是名字写错或键已过期。

  带 override 重跑：
  ```bash
  python scripts/classify.py --records records.json --pages pages.jsonl \
      --out screened.json --overrides overrides.json
  ```

### Step 5：出 Excel 与生成回写 payload

```bash
python scripts/build_xlsx.py --screened screened.json --out 初筛结果.xlsx \
    --payload-dir ./wb --batch 200
```

- Excel 三页：`初筛结果(全量)`（含好评率列，通过绿、待定黄、不通过红）、`通过清单`、`扫描标准`（与当前代码规则同步）。
- payload 在 `wb/wb_*.json`，格式为 `{"update_records": {"<record_id>": {"初筛": ["通过"]}}}`，可直接用于：
  ```bash
  lark-cli base +record-batch-update --base-token <BASE> --table-id <TABLE> \
      --json @wb/wb_1.json --dry-run --as user   # 先用 --dry-run 确认请求体无误
  ```
- **默认安全边界**：只写 `初筛` 的 `通过`/`不通过`；`待定` 自动跳过并打印跳过条数（绝不写 `""` 或写入目标表不存在的选项）；**绝不包含 `复筛`、`复筛原因`**。只有确认目标表 `初筛` 字段本身配置了 `待定` 选项且用户要求回写时才加 `--include-pending`。
- 缺 `openpyxl` 时先 `pip install -r requirements.txt`；若代理导致 pip 失败，可临时借用本机其它已装 `openpyxl` 的 Python 环境的 `site-packages`（加到 `PYTHONPATH`）或换干净网络安装。

## 回归测试

改完任何规则后必须跑离线回归测试（不联网，CI 同款）：

```bash
python tests/test_rules.py
```

当前基线为 **45/45 通过**（含 12-27 标黄校准的 23 条原始用例 + 12-31 玩家接受度闸门/标签归一/payload 安全的 22 条新增用例）。新增规则请同步补“正例拦截 + 反例不误杀”测试，不要只靠单个游戏印象调参。
