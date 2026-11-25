# API 契约（首版）

Base: `http://127.0.0.1:8765`，全部 JSON，UTF-8。失败响应：`{"ok":false,"error":{"code":"bad_request","message":"..."}}`。

成功响应统一包一层 `{"ok":true, ...payload}`（`GET /api/health` 除外，直接返回 `{"ok":true,...}`）。

---

## 1. `GET /api/health`
```json
{"ok":true,"version":"1.0.0","kp_count":25,"question_count":90,"db":"runtime/study.db"}
```

## 2. `GET /api/overview`
总览：册次、进度、掌握度分布、薄弱 TOP5、今日任务、最近练习。
```json
{"ok":true,
 "book":{"id":"7a","name":"七年级上册"},
 "stats":{"kp_total":25,"mastered":3,"consolidating":5,"weak":6,"untested":11,
          "attempts":42,"accuracy":0.64,"perfect":1},
 "weak_top":[{"kp_id":"cnm_j_7a_2_1","name":"有理数的加法法则","mastery":0.31,
              "weak_score":1.02,"status":"weak","exam_weight":1.5,"recommend":"fix_prerequisite",
              "reason":"上游【…】也薄弱，先补地基"}],
 "by_chapter":[{"chapter_no":1,"chapter":"第一章 有理数","kp_total":5,"avg_mastery":0.52,"weak_count":2}],
 "today":{"date":"2026-11-23","actions":[{"kind":"learn","kp_id":"...","title":"..."}],"minutes":25},
 "recent":[{"at":"2026-11-23T09:00:00Z","kp_id":"...","name":"...","correct":true}]}
```

## 3. `GET /api/graph`
```json
{"ok":true,"nodes":[{"id":"...","name":"...","chapter_no":2,"section":"2.1 …","mastery":0.5,"status":"weak","exam":"high"}],
 "edges":[{"from":"prereq_id","to":"kp_id","type":"hard"}]}
```
`from` 是先修，`to` 是后继。

## 4. `GET /api/kp/<id>`
```json
{"ok":true,"kp":{…知识点全字段…,"mastery":0.5,"status":"weak","attempts":4,"correct":2,
  "prerequisites":[{"id":"...","name":"...","type":"hard","mastery":0.4}],
  "successors":[{"id":"...","name":"...","type":"hard","mastery":0.3}]},
 "questions":[{"id":"q_...","type":"single","difficulty":2,"is_diagnostic":true,"stem":"..."}],
 "mistakes":[{"question_id":"...","wrong_answer":["-10"],"error_type":"concept_confusion","at":"..."}],
 "card_md":"# 知识点卡……"}
```

## 5. `GET /api/practice?kp_id=&count=5&mode=chapter&chapter_no=2&book_id=7a`
- `kp_id`：优先，练该知识点。
- `mode=chapter&chapter_no=2`：章测组卷（覆盖本章全部知识点，每点 ≥1 题）。
- `mode=book&book_id=7a`：书测组卷（全书覆盖 + 先修回溯题）。
- `mode=diagnose`：先修诊断（沿 hard 边回溯组卷）。
返回：
```json
{"ok":true,"paper_id":"p_xxx","title":"第二章 章测","questions":[
  {"id":"q_...","kp_id":"...","kp_name":"...","type":"single","stem":"...","options":["A","B"],
   "difficulty":2,"is_diagnostic":true}]}
```
**不下发 `answer` 与 `explanation`**。

## 6. `POST /api/attempt`
```json
{"question_id":"q_...","answer":["-4"],"seconds":35,"scratch_png":"data:image/png;base64,..."}
```
返回判分与归因：
```json
{"ok":true,"correct":true,"expected":["-4"],
 "explanation":["…","…"],
 "error_type":null,"attribution":null,
 "kp":{"id":"...","mastery_before":0.5,"mastery_after":0.62,"status":"consolidating"},
 "prereq_check":[{"id":"...","name":"...","mastery":0.4,"weak":true}],
 "suggestion":{"type":"next_question","text":"再来一道同类题"}}
```
判分：`single/judge` 完全匹配；`fill` 归一化后匹配（去空格、全角转半角、`=`/`＝`、分数与小数等价、`-` 与 `−`）。

## 7. 引导式讲题

### `POST /api/tutor/start`
`{"question_id":"q_..."}` 或 `{"kp_id":"..."}`
→
```json
{"ok":true,"session_id":"t_xxx","title":"…",
 "step":{"phase":"opening","say":"这道题考的是【有理数的加法法则】。你先看第一步——两个数符号不同，结果该取谁的符号？",
         "show":"(-7)+3 = ？","choices":[{"key":"thought","label":"想到了"},{"key":"stuck","label":"卡住了"},
         {"key":"unknown","label":"不知道"},{"key":"wrong","label":"我答错了"}],
         "can_reveal":false},
 "progress":{"index":1,"total":6}}
```

### `POST /api/tutor/reply`
`{"session_id":"t_xxx","choice":"stuck","text":"可选自由回答"}`
→ 同结构 `{"ok":true,"step":{...},"progress":{...},"finished":false}`
`phase` 枚举：`opening|probe|hint|step|prereq_recall|summary|done`。
`step.reveal`：当 `can_reveal=true` 时前端可显示「看完整解析」按钮，调 `{"action":"reveal"}`。
`step.say` 必须已过数学符号语音化（可直接朗读）。

### `GET /api/tutor/<session_id>`
恢复会话（刷新不丢）。

### `POST /api/tutor/finish`
`{"session_id":"t_xxx"}` → `{"ok":true,"summary":"...","mistake_logged":true}`

## 7.5 AL 语音对话

### `POST /api/al/start`
`{"kp_id":"...", "question_id":"..."}`（都可选）→
```json
{"ok":true,"session_id":"al_xxx","title":"AL 对话 · 正数和负数",
 "kp_id":"...","kp_name":"...","mastery":0.29,"status_cn":"薄弱",
 "question":{"id":"q_...","type":"single","stem":"...","options":[...],"difficulty":2},
 "messages":[{"role":"al","text":"我在呢。...","intent":"greet","at":"..."}],
 "greeting":"我在呢。...",
 "quick_actions":[{"key":"hint","label":"给我提示","intent":"ask_hint"}]}
```

### `POST /api/al/say`
`{"session_id":"al_xxx", "text":"这题怎么做"}` 或 `{"session_id":"al_xxx","choice":"hint"}`
→
```json
{"ok":true,"reply":"先别急着算，我们看它考什么。...",
 "intent":"ask_hint","question":{...},"messages":[...],
 "hint_level":1,"graded":null}
```
`intent` 枚举：`greet | ask_hint | ask_answer | ask_explain | express_stuck | ask_concept | ask_next | confirm | give_answer | chat`
`choice` 可选值：`hint | explain | stuck | answer | next`（对应快捷按钮）

### `GET /api/al/<session_id>`
恢复对话历史（刷新页面不丢）。

### `POST /api/al/reset`
`{"session_id":"al_xxx"}` → 清空对话历史，保留当前题目。

---

## 8. `GET /api/mistakes?kp_id=`
```json
{"ok":true,"total":7,"groups":[
  {"kp_id":"...","kp_name":"...","mastery":0.4,"items":[
    {"id":1,"question_id":"q_...","stem":"...","your_answer":["-10"],"expected":["-4"],
     "explanation":["…"],"error_type":"concept_confusion","error_type_cn":"概念混淆",
     "attribution":"main_not_mastered","attribution_cn":"主知识点未掌握",
     "is_diagnostic":true,"at":"2026-11-23T09:00:00Z",
     "prereq":[{"id":"...","name":"...","mastery":0.45}]}]}]}
```

## 9. `GET /api/plan`
```json
{"ok":true,"date":"2026-11-23",
 "today":[{"order":1,"kind":"fix_prerequisite","kp_id":"...","kp_name":"...","reason":"...",
           "actions":["复看知识点卡：…","回看先修卡：…","做诊断题 3 道"],
           "target_accuracy":0.75,"expected_mastery":0.6,"minutes":20}],
 "week":[{"day":"周一","focus":"…","kp_ids":["..."]}],
 "note":"先补地基，再攻当前。"}
```

## 10. 导出
### `POST /api/export`
`{"types":["kp_cards","mistakes","chapter_tests","book_test","overview","plan"],"chapter_no":2}`
→ `{"ok":true,"dir":"exports/20261123-171500","files":[{"path":"知识点卡/xxx.md","title":"…","size":1234}],"preview":[{"path":"…","content":"…前 4000 字"}]}`

### `GET /api/exports`
列出 `exports/` 下历史导出（最新在前）。

### `GET /api/export/file?path=知识点卡/xxx.md`
返回 `{"ok":true,"content":"…"}`（路径必须限制在 exports/ 内，防目录穿越）。

## 11. `GET /api/speakable?text=...`
数学符号语音化：`{"ok":true,"text":"根号下 x 减 2 不等于 0"}`

## 12. 安全与健壮性
- 静态文件只允许 `web/` 下已存在文件，禁止 `..`。
- 请求体上限 8 MB（`scratch_png` 允许较大）。
- 所有 sqlite 写操作用单连接 + 锁；服务端不因单个请求异常退出。
- `--selftest` 参数：跑内置自检并退出码 0/1。
