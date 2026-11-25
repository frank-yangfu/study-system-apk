# 首版实现契约（CONTRACT）

> 依据 `studysystem.md`（v2.0）确定的可执行契约。所有并行开发都必须遵守本文件。
> 范围：桌面/平板浏览器可运行的单机 Web 应用。Python 3 标准库后端（零第三方依赖）+ 原生 HTML/CSS/JS 前端（无构建步骤）。

## 0. 首版对设计文档的落地映射

| 文档章节 | 首版实现 |
|---|---|
| §1 教材锁定 | 数据内置「新人教版 2024 七年级上册」6 章 25 个知识点，`curriculum_variant="pep2024"` 字段预留 |
| §2 知识层 | 自建初中数学图谱（schema 与 cn-math-taxonomy 对齐：`prerequisites[{id,type}]`、`chapter`、`section`），每个知识点 ≥3 题且含 1 道诊断题 |
| §2.3 西宁考情 | `xining_exam_frequency: high|mid|low` + `xining_tag`（如「中考高频·二次函数」） |
| §3.1 引导式讲题 | 结构化分步：先提问 → 再提示 → 最后给完整解析；学生每步用「想到了 / 卡住了 / 不知道 / 答错了」回应；答错沿 hard 先修边回溯 |
| §3.2 语音朗读 | 数学符号语音化转写（`speakable.py`）+ Web SpeechSynthesis 分步朗读，可逐步暂停 |
| §5 诊断层 | 掌握度 = 最近加权正确率 × 难度权重 × 时效权重；错题三维归因；薄弱分排序 |
| §6 输出层 | 5 类 MD：知识点卡 / 错题本 / 章测卷 / 书测卷 / 掌握度总览 + 重点学习计划 |
| §4 平板端 | 横屏优先布局（≥1024px 横屏）、手写草稿板（canvas，可留存为 PNG dataURL）、专注模式 |

## 1. 目录结构

```
学习系统/
├── studysystem.md        # 原始设计文档（勿改）
├── app.py                # 唯一入口：python app.py --port 8765
├── core/
│   ├── __init__.py
│   ├── store.py          # sqlite3 持久化 + 数据快照加载
│   ├── knowledge.py      # 图谱查询：章节树、先修/后继、题目、章节测组卷
│   ├── grading.py        # 判分（数值/表达式/单选/多选/填空）
│   ├── diagnosis.py      # 错题三维归因 + 掌握度 + 先修回溯 + 薄弱点排序
│   ├── tutor.py          # 引导式讲题状态机
│   ├── speakable.py      # 数学符号 → 朗读文本
│   └── md_export.py      # 5 类 Markdown 导出
├── data/
│   ├── knowledge_graph.json   # 知识点 + 先修边（source of truth）
│   └── questions.json         # 题库（source of truth）
├── web/
│   ├── index.html
│   ├── app.css
│   └── app.js
├── docs/
│   ├── CONTRACT.md       # 本文件
│   ├── DATA_SCHEMA.md    # 数据 schema 全文
│   └── API.md            # 接口全文
└── tests/
    ├── smoke_api.py      # 后端端到端自测
    ├── selftest_ui.js    # 前端 DOM 级自测（node）
    └── shots.js          # Edge/Chrome headless 截图
```

## 2. 运行时约定

- 启动：`python app.py` → `http://127.0.0.1:8765`；`--port`、`--data-dir` 可选。**只用标准库**。
- 后端 `http.server.ThreadingHTTPServer`，请求/响应均为 `application/json; charset=utf-8`；静态文件从 `web/` 提供。
- 数据库：`runtime/study.db`（首次启动自动建表）。`runtime/` 与 `exports/` 为可再生产物，不入版本控制。
- 所有接口前缀 `/api/`；失败返回 `{"ok":false,"error":{"code":"...","message":"..."}}`，HTTP 状态码语义正确。
- 时间一律 UTC ISO8601 字符串，服务端负责换算「最近时效权重」。

## 3. 数据 schema（详见 DATA_SCHEMA.md）

知识点：
```json
{
  "id": "cnm_j_7a_2_1",
  "name": "有理数的加法法则",
  "subject": "数学", "stage": "初中", "grade": "七年级上册",
  "chapter_no": 2, "chapter": "第二章 有理数的运算", "section": "2.1 有理数的加法与减法",
  "book_id": "7a",
  "prerequisites": [{"id": "cnm_j_7a_1_2", "type": "hard"}],
  "xining_exam_frequency": "high",
  "xining_tag": "中考高频·有理数运算",
  "mastery_threshold": 0.8,
  "must_know": ["同号相加取相同符号，绝对值相加"],
  "confusions": ["异号相加时符号取绝对值较大数的符号，不是取第一个数的符号"],
  "typical_types": ["异号两数相加", "多个有理数相加"],
  "mastery_signs": ["能口答 -7+3 并说明符号来源"]
}
```
先修边 `type`：`hard`（必备前置）/ `soft`（相关但非必需）。

题目：
```json
{
  "id": "q_7a_2_1_01",
  "kp_id": "cnm_j_7a_2_1",
  "type": "single|fill|judge",
  "stem": "计算：(-7)+3 = ？",
  "options": ["-10", "-4", "4", "10"],
  "answer": ["-4"],
  "explanation": ["先判断符号：异号相加，取绝对值较大数的符号，|-7|>|3| 所以结果为负。", "再算绝对值：7-3=4，所以 (-7)+3=-4。"],
  "difficulty": 2,
  "is_diagnostic": true,
  "error_focus": "concept_confusion",
  "tags": ["异号相加"]
}
```
- `type`：`single`（单选，answer 长度 1）、`judge`（判断，options 固定 `["正确","错误"]`）、`fill`（填空，answer 为可接受答案数组，判分做归一化）。
- `difficulty` 1–5；`is_diagnostic` 每题组至少 1 道，用于区分「真懂」和「记住步骤」。
- `error_focus` ∈ `concept_confusion|calculation_slip|careless_reading|strategy_error|knowledge_gap`（与错因类型一致）。

## 4. 诊断层规则（必须按此实现）

错因类型标签（固定枚举，中文显示）：

| code | 中文 |
|---|---|
| concept_confusion | 概念混淆 |
| calculation_slip | 计算失误 |
| careless_reading | 审题遗漏 |
| strategy_error | 策略错误 |
| knowledge_gap | 知识缺口 |

知识点归因（`attribution`）：`main_not_mastered`（主知识点未掌握）/ `prerequisite_broken`（先修知识点断裂）/ `secondary_interference`（副知识点干扰）。

掌握度（0–1，首版规则加权）：
```
attempt_weight = 0.5 ** (days_since / 14)      # 半衰期 14 天
difficulty_weight = 0.6 + 0.1 * (difficulty-1)  # 难度 1→0.6，5→1.0
mastery = sum(correct * difficulty_weight * attempt_weight) / sum(difficulty_weight * attempt_weight)
```
- 无作答记录 → mastery 视为 0.35（未知），并在 UI 标注「未测」而不是薄弱。
- mastery ≥ 0.80 → `mastered` 🟢；0.55–0.80 → `consolidating` 🟡；< 0.55 → `weak` 🔴；无记录 → `untested` ⚪。

先修回溯：若某知识点 mastery < 0.55 且最近 5 次作答错误率 > 0.5，沿 `hard` 先修边回溯（深度 ≤ 2），前置 mastery < 0.55 标记 `suspected_prerequisite_break`。

薄弱分：
```
weak_score = (1 - mastery) * exam_weight * prereq_block
exam_weight: high=1.5, mid=1.2, low=1.0
prereq_block: 有 hard 后继且后继 mastery<0.55 → 1.3；否则 1.0
```
排序：weak_score 降序；推荐语 `fix_prerequisite`（上游自身也薄弱）优先于 `fix_current`。

## 5. 引导式讲题状态机（tutor.py）

步骤结构（每步 1–3 句，适合朗读）：
1. `opening`：点明考点 + 一个现象问题，**不给答案**。
2. `probe`：针对该题易错点的一个提问（选项：想到了 / 卡住了 / 不知道）。
3. `hint`：更具体提示（仍不含最终答案）。
4. `step`（可多步，来自 explanation 每条）：逐条推进，每步先问后给。
5. `summary`：关键点 + 同类题建议。

规则：
- 学生选择 `stuck`/`unknown` → 降级提示（`hint`），但同一会话最多降级 2 次，之后直接进入 `step`。
- 学生选择 `wrong`（答错了）→ 记录错因，若该知识点存在 hard 先修，插入 `prereq_recall` 步骤追问前置概念。
- 会话可暂停/继续，状态存 sqlite，刷新不丢。

## 6. API 契约（详见 API.md）

`GET  /api/health`、`GET /api/overview`、`GET /api/graph`、`GET /api/kp/<id>`、
`GET  /api/practice?kp_id=&count=&mode=chapter|book`、`POST /api/attempt`、
`POST /api/tutor/start`、`POST /api/tutor/reply`、`GET /api/tutor/<sid>`、`POST /api/tutor/finish`、
`GET  /api/mistakes`、`GET /api/plan`、`POST /api/export`、`GET /api/exports`。

## 7. 导出规范（md_export.py）

输出到 `exports/<时间戳>/`，同时可被前端以文本预览：

| 文件 | 内容 |
|---|---|
| `知识点卡/<知识点名>.md` | 必须掌握 / 易混点 / 典型题型 / 掌握标志 + `[[wikilink]]` 先修与后继 + 当前掌握度 |
| `错题本.md` | 按知识点聚类，每题：题干、你的答案、正确答案、解析、错因标签、关联先修及其掌握度 |
| `章测卷_第N章.md` | 覆盖本章全部知识点，每知识点 ≥1 题，含 1–2 道跨小节综合题；不含答案（答案在文末折叠区） |
| `书测卷_七上.md` | 全书覆盖 + 先修回溯题 |
| `掌握度总览.md` | 表格：知识点/掌握度/状态🔴🟡🟢⚪/错题数/先修健康度 + 薄弱点 TOP3 学习顺序 |
| `学习计划.md` | 当日/当周动作（补先修 / 攻当前）+ 目标正确率与预期掌握度 |

Markdown 约定：YAML front-matter（`title/type/date/tags`），wikilink 用 `[[知识点名]]`（Obsidian 可直接解析）。

## 8. 前端约定

- 单页：顶栏（学科/册次/专注模式/语音开关）+ 左侧导航 + 主区域视图切换。
- 视图：总览 / 图谱 / 知识点卡 / 练习 / 引导讲题 / 错题本 / 学习计划 / 导出。
- 语音：`window.speechSynthesis`，语速 0.95，文本先经 `/api/speakable` 或前端同规则归一化；讲题每步单独朗读，可暂停。
- 手写草稿板：`<canvas>` + Pointer Events，横屏时右侧常驻，可一键清空/留存。
- 后端不可用时，前端必须显示明确错误而不是白屏。
- 不使用 CDN（离线可用），不引入构建工具。

## 9. 验收标准

1. `python app.py` 零第三方依赖启动，`/api/health` 返回 `ok`。
2. 七上 6 章 25 个知识点，全部满足：≥3 题、≥1 诊断题、先修边无悬空引用。
3. 一次实际练习（含错题）后：`/api/mistakes` 有归因、`/api/overview` 掌握度变化、`/api/plan` 输出 TOP3。
4. 引导式讲题可完整走完一次（opening→probe→hint→step→summary），答错触发先修回溯。
5. 5 类 MD 全部导出且内容非空、wikilink 可解析。
6. 前端 8 个视图全部可渲染，无控制台错误；横屏 1280×800 截图可读。
