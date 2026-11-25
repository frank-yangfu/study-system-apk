# 数据 schema（DATA_SCHEMA）

## data/knowledge_graph.json

```json
{
  "meta": {"subject":"数学","stage":"初中","curriculum_variant":"pep2024","textbook":"新人教版 2024","city":"西宁","version":"1.0.0"},
  "books": [{"id":"7a","name":"七年级上册","grade":"七年级","term":"上册"}],
  "knowledge_points": [
    {
      "id": "cnm_j_7a_2_1",
      "name": "有理数的加法法则",
      "subject": "数学", "stage": "初中", "grade": "七年级上册", "book_id": "7a",
      "chapter_no": 2, "chapter": "第二章 有理数的运算",
      "section": "2.1 有理数的加法与减法",
      "prerequisites": [{"id": "cnm_j_7a_1_2", "type": "hard"}],
      "xining_exam_frequency": "high",
      "xining_tag": "中考高频·有理数运算",
      "mastery_threshold": 0.8,
      "must_know": ["…"], "confusions": ["…"], "typical_types": ["…"],
      "mastery_signs": ["…"]
    }
  ]
}
```

约束：`id` 唯一；`prerequisites` 只能引用本文件内已存在的 id（允许跨册，首版仅七上）；`type` ∈ {hard, soft}；`xining_exam_frequency` ∈ {high, mid, low}；`chapter_no` 1–6。

## data/questions.json

```json
{
  "meta": {"version": "1.0.0"},
  "questions": [
    {
      "id": "q_7a_2_1_01",
      "kp_id": "cnm_j_7a_2_1",
      "type": "single",
      "stem": "计算：(-7)+3 = （ ）",
      "options": ["-10", "-4", "4", "10"],
      "answer": ["-4"],
      "explanation": ["…（1–3 句，适合朗读）", "…"],
      "difficulty": 2,
      "is_diagnostic": true,
      "error_focus": "concept_confusion",
      "tags": ["异号相加"]
    }
  ]
}
```

约束：
- 每个 `kp_id` 至少 3 题，其中恰好/至少 1 题 `is_diagnostic=true`。
- `type=single`：`options` 4 项，`answer` 1 项且必须出现在 `options` 中。
- `type=judge`：`options=["正确","错误"]`，`answer` ∈ {"正确","错误"}。
- `type=fill`：`options=[]`，`answer` ≥1 项（可接受答案列表）。
- `difficulty` 1–5 整数；`explanation` 2–4 条，每条 ≤ 60 字，且**必须按解题步骤顺序**。
- 题库总题量目标：25 个知识点 × 3.5 ≈ 85–100 题。

## 运行时库（runtime/study.db，由代码自动建表）

| 表 | 关键列 |
|---|---|
| `attempts` | id, question_id, kp_id, answer(json), correct(0/1), seconds, error_type, attribution, prune_id, created_at(UTC ISO) |
| `tutor_sessions` | id, question_id, kp_id, phase, step_index, downgrade_count, state(json), created_at, updated_at |
| `tutor_turns` | id, session_id, role, choice, text, created_at |
| `exports` | id, dir, files(json), created_at |
