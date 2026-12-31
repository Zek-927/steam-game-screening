# Steam Game Screening Toolkit

[![CI](https://github.com/Zek-927/steam-game-screening/actions/workflows/ci.yml/badge.svg)](https://github.com/Zek-927/steam-game-screening/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

把「人肉翻 Steam 新游榜、逐个看商店页做初筛」做成一条可复跑的流水线：**抓商店页 → 规则判定 → 人工只复核边界项 → 结果回写表格**。

面向的场景很具体：游戏发行/投资/自研团队每周要扫几百款 Steam 新游，判断「这款值不值得做深度评估」。纯人工看一款约 2 分钟，500 款就是一整天；全交给模型又会把判断标准漂移掉。这个工具把「标准」显式写成规则，把模型留在边界判断上。

## 效果

2026-12-27 抓取 Steam 最新发售列表前 200 款游戏（按发售时间倒序，2 批 × 100 款）在 Windows 本机实测（6 并发，数据与命令见 [`benchmarks/`](benchmarks/README.md)）：

| 指标 | 实测结果 |
|---|---|
| 100 款抓取 + 规则判定 | 抓取 6.55–6.77 秒 + 规则判定 0.09 秒；生成 Excel 约 0.70 秒 |
| 抓取成功率 | 200 / 200（无报错、无缺标签） |
| 判定分布（200 款） | 通过 33（16.5%）· 不通过 149（74.5%）· 待定 18（9%） |
| 待定人工复核 | 每 100 款 8–10 条，按单款 2 分钟估算约 16–20 分钟 |
| 端到端（100 款） | 约 17–20 分钟，其中机器耗时不到 10 秒 |

> **耗时口径**：端到端时间已经算上「待定」项的人工复核，而不是只报机器耗时；只报机器耗时会漏掉待定复核这一主要成本。按本次 9% 待定率估算，500 款机器约 35 秒 + 约 45 条待定复核约 90 分钟，端到端约 1.5 小时；对比纯人工 500 款（按 2 分钟/款）约 16.7 小时。

在 501 条历史扫描批次上：通过率 17%（86 / 501），规则直出 + 人工复核一致率约 92%（差异集中在 44 条「待定」项）。

2026-12-27 用飞书《核对游戏》表 **679 条标黄 Steam 样本**（去重匹配到 503 个商店页）完成一轮规则校准：

| 指标 | 旧规则（v1） | 新规则（2026-12-27） |
|---|---|---|
| 标黄 503 条样本通过 | 176（35.0%） | **320（63.6%）** |
| 标黄样本不通过 / 待定 | 290 / 37 | 151 / 32 |
| 主核对表 47 条非标黄负面样本通过 | 30 | 33（新增 3 条误放） |
| 「通过」精确率（503 标黄 + 47 负面） | 85.4% | **90.7%** |
| 「通过」召回率 / F1 | 35.0% / 49.6% | **63.6% / 74.8%** |
| 规则回归测试 | 12 / 12 | **23 / 23** |

> 取舍说明：新规则提升的是标黄正样本的覆盖率（35.0% → 63.6%），代价是 47 条人工负面样本多放过 3 条（`Tether and Talon`、`After Troy`、`Shards of Order`，人工备注为「表现差 / 无创新 / 原型不成功 / 不好重度化」，属于标签无法判断的商业判断）。因此「通过」仍表示值得进入深评，而不是商务结论。完整校准记录见 [`docs/standard.md`](docs/standard.md) 第五节（历史存档）。

### 2026-12-31 更新：玩家接受度闸门 + 标签归一 + 截图复核流水线

针对初筛通过后被人工复筛快速排除的三类典型产品——**原型代码几何卖相**（Cyclomachy：圆球+光线、`code-art`/`no sprites`、皮肤只换色）、**ASCII 终端命令行塔防**（Command Line TD：敲 `place gun E04` 建塔）、**街机本地同屏冲榜小品**（POPAPOM：`Local multiplayer` + `Online leaderboards`）——做了根因复盘与规则加固：

- **根因不只是规则没写，而是“依赖尾部标签救命”**：旧规则下这三款只要拿到前 5 个标签（`Tower Defense`、`Action Roguelike` 等）就会判 `通过`，全靠第 6～13 位的 `Retro`、`Typing`、`Local Co-Op` 拦下。一旦标签票数浮动被前 12 截断、或中文标签未映射（如 `本地合作`、`清版射击` 漏映射，`文字游戏` 错映射成 `text-based`），规避就会失效。
- **本次改动**：
  1. 内置 `normalize_tags.py` 中英标签归一（按 Steam 官方 `tagid` 校准错漏映射，`classify.py` 入口自动执行）；
  2. 新增 **1.5 玩家接受度闸门**（卖相原型化、已发售好评率 <60%、第一人称硬核循环、文字/打字/gamebook、终端/命令行/ASCII 界面、正文 `local multiplayer` 兜底、桌游棋盘、`choices matter` 内容向、precision platformer、街机冲高分/排行榜小品），全部直接校验不依赖尾部标签；
  3. `LOWBARRIER` 移除 `arcade`、`minimalist`；`fetch_pages.py` 补齐 `about` 完整正文、`screenshots` 实机截图、非折扣原价、`birthtime` Cookie（防年龄门）；
  4. 新增 `scripts/build_review_sheets.py` 实机截图拼图工具，把「通过 + 待定」拼成大图供人工/多模态看图复核，用 `overrides.json`（支持 `产品名` / `appid` / `record_id` 键）改判；
  5. 修复 `build_xlsx.py` 回写隐患：**默认只回写 `通过`/`不通过`，自动跳过 `待定`、绝不写空值，绝不触碰 `复筛`/`复筛原因`**；仓库根目录新增可直接安装的 [`SKILL.md`](SKILL.md)。

**在 291 条真实人工复筛标注上的同输入回放**（飞书表 `初筛=通过` 且已填人工 `复筛` 的样本，其中人工复筛通过 73 条、不通过 218 条）：

| 指标 | GitHub 原版（`84d6f6a`） | 本次更新后（2026-12-31） |
|---|---:|---:|
| 初筛判「通过」 | 197 | **175** |
| 通过中：人工复筛通过 (TP) / 不通过 (FP) | 62 / **135** | **62（零损失）** / **113（少 22 个误放）** |
| 通过项的人工复筛通过率 | 31.5% | **35.4%** |
| 待定（人工 TP / FP） | 12（2 / 10） | **8（2 / 6）** |
| 不通过（人工 TP / FP） | 82（9 / 73） | 108（9 / 99） |
| 离线回归测试 | 23 / 23 | **45 / 45** |

> 口径说明：291 条是「本组已初筛通过后再人工复筛」的标注集，考察的是**通过项精度**；它与上方 12-27《核对游戏》标黄集（考察标黄正样本覆盖率）是两批不同数据、不同目标。本次改动**刻意保留本仓库 12-27 的高召回定位**（62 个真通过 TP 一个没丢、战棋/自走棋仍是目标品类、保留 `Colony Sim + RTS` 城建豁免），只把被验证为纯误放的 FP 压掉。三款目标案例在只给前 5 个标签的压力测试下也全部判 `不通过`（分别为 `卖相原型化`、`终端/命令行界面`、`本地同屏多人玩法`）。

## 它是怎么工作的

```mermaid
flowchart LR
    A[表格里的待筛批次] --> B[抓 Steam 商店页<br/>标签 / 简介 / 评价 / 价格]
    B --> C{规则判定}
    C -->|命中目标品类| D[通过]
    C -->|命中规避品类| E[不通过]
    C -->|证据不足| F[待定]
    F --> G[人工/模型复核<br/>四问清单]
    C -->|通过+待定| S[实机截图拼图复核<br/>build_review_sheets.py]
    S --> O[overrides.json 改判重跑]
    O --> D
    O --> E
    G --> D
    G --> E
    D --> H[Excel 报告]
    E --> H
    H --> I[批量回写表格<br/>默认只写通过/不通过]
```

流水线各段独立，中间产物全部落盘（`pages.jsonl` / `screened.json` / `review_sheets/`），断点可续跑、可复算：

```bash
# 1. 抓商店页（可断点续跑；--refresh 强制重抓；--html-dir 可离线解析本地 <appid>.html）
python scripts/fetch_pages.py --input records.json --output pages.jsonl --workers 6

# 2. 规则判定，输出 通过 / 不通过 / 待定（入口自动做中文标签归一）
python scripts/classify.py --records records.json --pages pages.jsonl \
    --out screened.json --pending pending.txt

# 3. 可选但强烈建议：把 通过+待定 的实机截图拼成大图，看图后写 overrides.json 重跑
python scripts/build_review_sheets.py --screened screened.json --pages pages.jsonl \
    --out-dir review_sheets --mode both
# 看完图写 overrides.json（键支持 产品名 / appid / record_id）后：
python scripts/classify.py --records records.json --pages pages.jsonl \
    --out screened.json --overrides overrides.json

# 4. 出报告（Excel 三页）+ 生成回写批次（默认只写通过/不通过，跳过待定）
python scripts/build_xlsx.py --screened screened.json \
    --out result.xlsx --payload-dir ./wb
```

若作为 AI Agent 的 Skill 使用，仓库根目录已附带 [`SKILL.md`](SKILL.md)，可直接被 WorkBuddy / Claude 等支持 Agent Skills 的环境加载。

## 判定规则从哪来

规则不是拍脑袋写的，是把一份人工扫描 SOP 拆成了可执行判定。核心是两组品类清单：

**目标品类**：角色扮演、ARPG、塔防、模拟经营、休闲竞技、肉鸽，以及 2026-12-27 新增的 **自走棋**、**战棋** —— 且必须满足「能支撑一个月以上、日均 20 分钟」的长线要求。标黄样本里高频出现「成熟品类外壳 + 清晰玩法钩子」的复合玩法（塔防 + RTS/自走棋/背包、肉鸽卡牌 + 骰子/牌堆、经营 + 搜打撤等），规则会优先识别组合。

**规避品类**：类银河恶魔城、3D 跑酷、扑克牌、CCG、类吸血鬼幸存者、音游、类躲避球、潜行、RTS、纯格斗、雷霆战机类、类堆叠大陆、派对合作 —— 每一类都带着具体的商业理由（买断制为主、需博彩证、只有头部赚钱、内容供给跟不上留存…）。2026-12-27 起规避表只对「纯规避品类」判死，规避标签只是目标玩法组合的一部分时（例如肉鸽卡牌、塔防 + RTS、搜打撤 + 肉鸽/经营、动作音游、解谜 + 肉鸽）放行。

完整清单与判定顺序见 [`docs/standard.md`](docs/standard.md)。

判定顺序是「**先规避、后品类、再过闸门**」，命中即停（`tags` 进入规则前先做中文标签 `norm` 归一）：

1. 低俗 / 重口 / 恐怖题材 → 否决
1.5. **玩家接受度闸门（2026-12-31）** → 卖相原型化、口碑 <60%、终端命令行界面、正文本地同屏、文字打字、桌游、纯内容向、硬核平台跳跃、第一人称无豁免、街机冲榜小品 → 否决（明细见 [`docs/standard.md`](docs/standard.md) 第七节）
2. 命中规避品类 → 纯规避否决；带目标玩法组合时放行
3. 桌面挂件、叙事文字类 → 否决（强经营或塔防组合例外）
4. 目标品类命中（含中英文描述文本补标签）→ 进入评分
5. 短流程、纯放置无经营、收纳清洁、小众垂类 → 否决
6. 评分不足 → 待定，交人工

## 三个设计决策

**1. 三态而不是二态**

规则直接输出「通过 / 不通过」会让边界样本被硬判，误差被藏起来。加入「待定」后，规则只对高置信区间负责，剩下的 10%–20% 明确交给人。实测待定项里约有四分之一最终被人工改判为通过 —— 这些正是纯规则会误杀的长尾。

**2. 品类豁免表**

Steam 的官方标签噪声很大：塔防常被标 `Action RTS`、城建被标 `RTS`、肉鸽被标 `Real Time Tactics`。如果按字面匹配规避清单，会稳定误杀一整类目标游戏。所以豁免规则必须写死在代码里，而不是靠提示词祈祷：

```python
if cat == "RTS" and (tags & {"tower defense", "auto battler", "roguelike", "rpg"}):
    continue   # 塔防/自走棋/肉鸽常被误标 RTS，不判死
if cat == "类吸血鬼幸存者" and (tags & {"tower defense", "auto battler", "deckbuilding"}):
    continue   # 幸存者只是组合玩法的一部分时不判死
```

**3. 可复议项**

「类吸血鬼幸存者」是规避品类，但标准里留了口子：玩法创新足够强可放行。代码里这类判定会额外打上「可复议」标记，进人工队列，而不是直接丢掉。

## 跑一遍示例

仓库带了 8 款知名作品作为语义回归样本（`examples/sample_records.json`），跑完能直接看出规则在做什么：

```bash
python scripts/fetch_pages.py --input examples/sample_records.json --output examples/pages.jsonl
python scripts/classify.py --records examples/sample_records.json --pages examples/pages.jsonl \
    --out examples/screened.json
```

| 游戏 | 判定 | 规则依据 |
|---|---|---|
| Stardew Valley | 通过 | 模拟经营：`farming sim` + `life sim` |
| RimWorld | 通过 | 模拟经营：`colony sim` + `management` |
| Factorio | 通过 | 模拟经营：`management` + `resource management` |
| Slay the Spire | 通过 | 肉鸽：`roguelike deckbuilder` —— 肉鸽卡牌不算 CCG |
| Hades | 通过 | ARPG：`hack and slash` |
| Dead Cells | 不通过 | 类银河恶魔城（`metroidvania`） |
| Vampire Survivors | 不通过 | 类吸血鬼幸存者（`bullet hell` + `action roguelike`），标注可复议 |
| Rain World | 不通过 | 非目标品类：平台跳跃 |

```
$ python tests/test_rules.py
45/45 passed
```

规则回归测试不联网，直接把标签喂进判定函数，覆盖上面这些容易误判的组合以及 2026-12-31 新增的玩家接受度闸门正反例、中文标签归一和回写 payload 安全校验。CI 只跑编译与这组测试。

## 数据从哪来

抓的是 Steam 商店页里 `InitAppTagModal()` 内嵌的**真实用户标签**（带票数），而不是只看官方 `genres`。原因是官方分类只有 Action / Strategy 这种粒度，不足以区分「塔防」和「战棋」；用户标签能给出 `Tower Defense`、`Roguelike Deckbuilder`、`Bullet Heaven` 这种可直接映射到判断的粒度。

同一页顺带取短简介、完整 About 正文、评价数、好评率（`positive_pct`）、价格（含非折扣原价与 F2P）、发售日与是否已正式发售（`released`）、最多 6 张实机截图（`screenshots`）以及是否 EA —— 这些用于长线潜力、玩家接受度闸门、口碑红线与截图复核判断。请求默认带 `birthtime` Cookie 跳过年龄门；标签仍取前 12 高票（实测扩到前 20 会引入低票杂标签导致误杀上升）。

## 目录

```
SKILL.md                     # 可作为 Agent Skill 直接加载的完整操作手册（含截图看图复核 SOP）
scripts/
  fetch_pages.py             # 并发抓商店页（标签/短简介/About/好评率/截图/价格），可断点续跑、支持离线 HTML
  normalize_tags.py          # 官方 tagid 对齐的中文→英文标签映射（classify.py 已内置调用，也可独立运行）
  classify.py                # 规则引擎（标签归一 / 玩家接受度闸门 / 规避表与豁免 / 品类内闸门 / 评分 / overrides）
  build_review_sheets.py     # 把通过+待定候选的实机截图拼成复核大图 + manifest.json
  build_xlsx.py              # Excel 报告 + 安全回写 payload 分片（默认跳过待定、不碰复筛字段）
docs/standard.md             # 判定标准、判定顺序、误判案例、玩家接受度闸门与复盘数据
tests/test_rules.py          # 离线规则与 payload 安全回归测试（45 条）
benchmarks/                  # 2026-12-27 版脚本的 200 款实测记录（历史基准）
examples/                    # 示例输入
```

## 已知局限

- 只覆盖 Steam；手游（App Store / Google Play）需要另做抓取层
- 中文标签虽已内置 `norm` 归一，但映射表之外的生僻中文标签仍需在 `normalize_tags.py` 里按官方 `tagid` 补全（脚本会打印 `untranslated CN tags` 提醒）
- 未接入实机视频与留存数据；「通过」只代表值得进入深评，不代表品质结论——卖相与商业化载体的最终判断依赖 Step 3 的实机截图看图复核
- 评分阈值与目标品类（含战棋/自走棋）是按 12-27 标黄覆盖口径校准的；换团队或换选品标准（例如不要战棋、要求 A/B 分级）时需按自己的已复筛标注重新校准

## Roadmap

- [ ] 手游商店（App Store / Google Play）抓取与品类映射
- [ ] 判定规则外置为 YAML，支持不改代码换标准
- [ ] 接入评价趋势与愿望单增速，作为长线潜力信号
- [ ] 待定项的 LLM 复核通道（带四问清单的结构化输出）

## License

MIT
