"""诊断层（仅标准库）：掌握度、状态、薄弱点排序、错题归因、总览/图谱/计划。

公式严格按 docs/CONTRACT.md 第 4 节实现：
    attempt_weight    = 0.5 ** (days_since / 14)          # 半衰期 14 天
    difficulty_weight = 0.6 + 0.1 * (difficulty - 1)       # 难度 1→0.6，5→1.0
    mastery = Σ(correct * dw * aw) / Σ(dw * aw)            # 无记录 → 0.35（未测）
    weak_score = (1 - mastery) * exam_weight * prereq_block
    exam_weight: high=1.5, mid=1.2, low=1.0
    prereq_block: 有 hard 后继且后继 mastery<0.55 → 1.3，否则 1.0

数据缺失（data/*.json 尚未生成）时全部优雅降级：返回空列表 / None / 0.35。
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from . import knowledge, store

# --------------------------------------------------------------------------
# 固定枚举
# --------------------------------------------------------------------------
ERROR_TYPES = {
    "concept_confusion": "概念混淆",
    "calculation_slip": "计算失误",
    "careless_reading": "审题遗漏",
    "strategy_error": "策略错误",
    "knowledge_gap": "知识缺口",
}

ATTRIBUTIONS = {
    "main_not_mastered": "主知识点未掌握",
    "prerequisite_broken": "先修知识点断裂",
    "secondary_interference": "副知识点干扰",
}

STATUS_CN = {
    "mastered": "已掌握",
    "consolidating": "待巩固",
    "weak": "薄弱",
    "untested": "未测",
}

STATUS_ICON = {
    "mastered": "🟢",
    "consolidating": "🟡",
    "weak": "🔴",
    "untested": "⚪",
}

UNKNOWN_MASTERY = 0.35
MASTERED_LINE = 0.80
WEAK_LINE = 0.55
EXAM_WEIGHTS = {"high": 1.5, "mid": 1.2, "low": 1.0}
HALF_LIFE_DAYS = 14.0
WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------
def _difficulty(question_id) -> int:
    q = knowledge.question(question_id)
    try:
        d = int((q or {}).get("difficulty") or 2)
    except (TypeError, ValueError):
        d = 2
    return min(5, max(1, d))


def difficulty_weight(difficulty) -> float:
    """难度权重：1→0.6，2→0.7，3→0.8，4→0.9，5→1.0。"""
    try:
        d = int(difficulty)
    except (TypeError, ValueError):
        d = 2
    d = min(5, max(1, d))
    return 0.6 + 0.1 * (d - 1)


def attempt_weight(created_at, now=None) -> float:
    """时效权重：0.5 ** (days_since / 14)。"""
    days = store.days_since(created_at, now=now)
    if days is None:
        days = 0.0
    return 0.5 ** (days / HALF_LIFE_DAYS)


def exam_weight(kp_id) -> float:
    item = knowledge.kp(kp_id) or {}
    return EXAM_WEIGHTS.get(item.get("xining_exam_frequency") or "mid", 1.2)


def attempts_for_kp(kp_id) -> list:
    """该知识点的作答记录（新→旧）。"""
    if not kp_id:
        return []
    return store.list_attempts(kp_id=kp_id, limit=500)


def _group_attempts(limit=None) -> dict:
    """一次性取出全部作答并按知识点分组，避免逐点查询。

    结果按作答数据版本标记缓存：overview -> plan -> weak_ranking 会连着调用，
    130 册下重复查库会明显拖慢接口。
    """
    token = _attempts_token()
    cache = _MASTERY_CACHE
    if (limit is None and cache["groups"] is not None
            and cache["token"] == token
            and (time.monotonic() - cache["at"]) < _MASTERY_TTL):
        return cache["groups"]
    groups = {}
    for row in store.list_attempts(kp_id=None, limit=limit):
        groups.setdefault(row.get("kp_id"), []).append(row)
    if limit is None:
        cache["groups"] = groups
        cache["token"] = token
        cache["at"] = time.monotonic()
    return groups


def _mastery_from_rows(rows, now=None) -> float:
    """按契约公式由作答记录算掌握度；无记录返回 UNKNOWN_MASTERY。"""
    if not rows:
        return UNKNOWN_MASTERY
    now = now or datetime.now(timezone.utc)
    num = 0.0
    den = 0.0
    for row in rows:
        dw = difficulty_weight(_difficulty(row.get("question_id")))
        aw = attempt_weight(row.get("created_at"), now=now)
        weight = dw * aw
        num += (1.0 if row.get("correct") else 0.0) * weight
        den += weight
    if den <= 0:
        return UNKNOWN_MASTERY
    return round(num / den, 4)


def mastery(kp_id) -> float:
    """知识点掌握度 0–1；无作答记录返回 0.35（未测）。"""
    return _mastery_from_rows(attempts_for_kp(kp_id))


def threshold(kp_id) -> float:
    """该知识点的掌握阈值（知识点自带 mastery_threshold，缺省用全局线）。"""
    item = knowledge.kp(kp_id) or {}
    try:
        val = float(item.get("mastery_threshold") or MASTERED_LINE)
    except (TypeError, ValueError):
        val = MASTERED_LINE
    return val if 0.0 < val <= 1.0 else MASTERED_LINE


def status(kp_id) -> str:
    """掌握状态：mastered | consolidating | weak | untested（阈值按知识点自身设定）。"""
    rows = attempts_for_kp(kp_id)
    if not rows:
        return "untested"
    return status_of(_mastery_from_rows(rows), True, threshold(kp_id))


def status_of(m, has_attempts=True, line=None) -> str:
    """由掌握度直接推状态（供内部批量计算/其他模块调用）。"""
    if not has_attempts:
        return "untested"
    line = MASTERED_LINE if line is None else line
    if m >= line:
        return "mastered"
    if m >= WEAK_LINE:
        return "consolidating"
    return "weak"


def _accuracy(rows) -> float:
    if not rows:
        return 0.0
    return round(sum(1 for r in rows if r.get("correct")) / len(rows), 4)


def _recent_accuracy(rows, n=5) -> float:
    """最近 n 次作答正确率（rows 为新→旧）。"""
    if not rows:
        return 0.0
    recent = rows[:n]
    return round(sum(1 for r in recent if r.get("correct")) / len(recent), 4)


def kp_stats(kp_id) -> dict:
    """单个知识点的完整统计。"""
    item = knowledge.kp(kp_id) or {}
    rows = attempts_for_kp(kp_id)
    m = _mastery_from_rows(rows)
    st = status_of(m, bool(rows), threshold(kp_id))
    err = {}
    for r in rows:
        code = r.get("error_type")
        if code:
            err[code] = err.get(code, 0) + 1
    return {
        "kp_id": kp_id,
        "name": item.get("name") or "",
        "chapter_no": item.get("chapter_no"),
        "chapter": item.get("chapter") or "",
        "section": item.get("section") or "",
        "exam": item.get("xining_exam_frequency") or "mid",
        "exam_weight": exam_weight(kp_id),
        "mastery": round(m, 3),
        "status": st,
        "status_cn": STATUS_CN.get(st, ""),
        "attempts": len(rows),
        "correct": sum(1 for r in rows if r.get("correct")),
        "accuracy": _accuracy(rows),
        "recent_accuracy": _recent_accuracy(rows),
        "last_at": rows[0]["created_at"] if rows else None,
        "error_types": err,
        "prereq_health": prereq_health(kp_id),
        "weak_score": round(weak_score(kp_id), 4),
    }


# --------------------------------------------------------------------------
# 先修关系
# --------------------------------------------------------------------------
def prereq_check(kp_id, depth=1) -> list:
    """先修健康检查：返回 hard 先修及其掌握度（weak=True 表示 <0.55）。"""
    out = []
    seen = set()
    frontier = [kp_id]
    for _ in range(max(1, int(depth))):
        nxt = []
        for cur in frontier:
            for edge in knowledge.prerequisites(cur):
                if edge.get("type") != "hard":
                    continue
                pid = edge.get("id")
                if pid in seen or pid == kp_id:
                    continue
                seen.add(pid)
                m = mastery(pid)
                has = bool(attempts_for_kp(pid))
                out.append({
                    "id": pid,
                    "name": edge.get("name") or "",
                    "mastery": round(m, 3),
                    "status": status_of(m, has, threshold(pid)),
                    "weak": m < WEAK_LINE,
                    "type": edge.get("type"),
                })
                nxt.append(pid)
        frontier = nxt
        if not frontier:
            break
    return out


# 全库掌握度缓存：作答数据不变时，批量统计只算一次。
_MASTERY_CACHE = {"token": None, "groups": None, "now": None, "mastery": None, "at": 0.0}
_MASTERY_TTL = 1.0


def _attempts_token():
    """作答数据版本标记：最新一条作答的 id + 时间。"""
    try:
        rows = store.list_attempts(kp_id=None, limit=1)
    except Exception:
        return ("empty",)
    if not rows:
        return ("empty",)
    r = rows[0]
    return (r.get("id"), r.get("created_at"))


def _mastery_map():
    """全库掌握度字典 {kp_id: mastery}（带短 TTL 缓存）。

    批量接口（overview / graph / weak_ranking / prereq_health）都要算 1000+ 个
    知识点的掌握度，逐个查库在 130 册下不可接受，这里一次取全量作答后统一计算。
    """
    now = time.monotonic()
    cache = _MASTERY_CACHE
    token = _attempts_token()
    if (cache["token"] == token and cache["mastery"] is not None
            and (now - cache["at"]) < _MASTERY_TTL):
        return cache["mastery"]
    groups = _group_attempts(limit=None)
    now_dt = datetime.now(timezone.utc)
    mastery_map = {}
    for kid, rows in groups.items():
        mastery_map[kid] = _mastery_from_rows(rows, now=now_dt)
    cache.update({"token": token, "groups": groups, "now": now_dt,
                  "mastery": mastery_map, "at": now})
    return mastery_map


def _invalidate_mastery_cache():
    """作答数据变化后调用。"""
    _MASTERY_CACHE.update({"token": None, "mastery": None, "at": 0.0})

def prereq_health(kp_id) -> float:
    """先修健康度 0–1：hard 先修掌握度均值；无先修视为 1.0。"""
    pres = [e for e in knowledge.prerequisites(kp_id) if e.get("type") == "hard"]
    if not pres:
        return 1.0
    mm = _mastery_map()
    vals = [mm.get(p["id"], UNKNOWN_MASTERY) for p in pres]
    return round(sum(vals) / len(vals), 4)


def suspect_prerequisite_break(kp_id) -> list:
    """疑似先修断裂：当前薄弱且最近 5 次错误率 > 0.5 时，沿 hard 边回溯（深度 ≤ 2）。"""
    rows = attempts_for_kp(kp_id)
    if not rows:
        return []
    m = _mastery_from_rows(rows)
    if m >= WEAK_LINE:
        return []
    recent_err = 1.0 - _recent_accuracy(rows, 5)
    if recent_err <= 0.5:
        return []
    broken = []
    for anc in knowledge.prerequisites_chain(kp_id, depth=2):
        if mastery(anc["id"]) < WEAK_LINE:
            item = dict(anc)
            item["mastery"] = round(mastery(anc["id"]), 3)
            item["depth"] = 1
            broken.append(item)
    return broken


# --------------------------------------------------------------------------
# 薄弱点排序
# --------------------------------------------------------------------------
def prereq_block(kp_id) -> float:
    """先修阻断系数：有 hard 后继且后继 mastery<0.55 → 1.3，否则 1.0。"""
    for succ in knowledge.successors(kp_id):
        if succ.get("type") != "hard":
            continue
        sid = succ.get("id")
        if not sid:
            continue
        if mastery(sid) < WEAK_LINE:
            return 1.3
    return 1.0


def weak_score(kp_id) -> float:
    """薄弱分 = (1 - mastery) * exam_weight * prereq_block。"""
    return (1.0 - mastery(kp_id)) * exam_weight(kp_id) * prereq_block(kp_id)


def weak_ranking(limit=5, include_untested=False) -> list:
    """薄弱点 TOP N（weak_score 降序；fix_prerequisite 优先于 fix_current）。

    include_untested=False 时不把「未测」知识点当作薄弱（按 CONTRACT 只在 UI 标注未测）；
    但若整个库都没有任何作答记录，则退化为按考情权重推荐未测知识点。
    """
    groups = _group_attempts(limit=None)
    now = datetime.now(timezone.utc)
    scored = []
    any_attempt = bool(groups)
    for item in knowledge.all_kps():
        kid = item["id"]
        rows = groups.get(kid, [])
        m = _mastery_from_rows(rows, now=now) if rows else UNKNOWN_MASTERY
        st = status_of(m, bool(rows), threshold(kid))
        if st == "untested" and not include_untested:
            continue
        if st == "mastered":
            continue
        weak_pres = [
            p for p in knowledge.hard_prerequisites(kid)
            if _mastery_from_rows(groups.get(p["id"], []), now=now) < WEAK_LINE
        ]
        recommend = "fix_prerequisite" if weak_pres else "fix_current"
        score = (1.0 - m) * EXAM_WEIGHTS.get(item.get("xining_exam_frequency") or "mid", 1.2) * _prereq_block_cached(groups, kid, now)
        reason = "上游【%s】也薄弱，先补地基" % weak_pres[0].get("name") if weak_pres else "当前知识点掌握不牢，直接攻它"
        scored.append({
            "kp_id": kid,
            "name": item.get("name") or "",
            "chapter_no": item.get("chapter_no"),
            "mastery": round(m, 3),
            "weak_score": round(score, 4),
            "status": st,
            "exam_weight": EXAM_WEIGHTS.get(item.get("xining_exam_frequency") or "mid", 1.2),
            "recommend": recommend,
            "reason": reason,
        })
    # 全库都无作答：退化为「按考情权重推荐未测知识点」
    if not scored and not any_attempt:
        for item in knowledge.all_kps():
            scored.append({
                "kp_id": item["id"],
                "name": item.get("name") or "",
                "chapter_no": item.get("chapter_no"),
                "mastery": UNKNOWN_MASTERY,
                "weak_score": round((1.0 - UNKNOWN_MASTERY) * EXAM_WEIGHTS.get(
                    item.get("xining_exam_frequency") or "mid", 1.2), 4),
                "status": "untested",
                "exam_weight": EXAM_WEIGHTS.get(item.get("xining_exam_frequency") or "mid", 1.2),
                "recommend": "fix_current",
                "reason": "尚未测评，先做一次诊断题摸底",
            })
    scored.sort(key=lambda x: (0 if x["recommend"] == "fix_prerequisite" else 1, -x["weak_score"]))
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        limit = 5
    return scored[:limit] if limit else scored


def _prereq_block_cached(groups, kp_id, now) -> float:
    """与 prereq_block 同公式，但复用已取出的作答分组。"""
    for succ in knowledge.successors(kp_id):
        if succ.get("type") != "hard":
            continue
        sid = succ.get("id")
        if not sid:
            continue
        rows = groups.get(sid, [])
        m = _mastery_from_rows(rows, now=now) if rows else UNKNOWN_MASTERY
        if m < WEAK_LINE:
            return 1.3
    return 1.0


# --------------------------------------------------------------------------
# 错题三维归因
# --------------------------------------------------------------------------
def _prior_summary(prior, kp_id=None) -> dict:
    """把 prior（None / attempts 列表 / dict）归一成统计摘要。"""
    summary = {"attempts": 0, "correct": 0, "accuracy": 0.0, "mastery": UNKNOWN_MASTERY,
               "recent_accuracy": 0.0, "seconds": None}
    if prior is None and kp_id:
        rows = attempts_for_kp(kp_id)
        prior = rows
    if isinstance(prior, dict):
        rows = prior.get("attempts_rows") or prior.get("rows") or []
        summary["attempts"] = int(prior.get("attempts") or len(rows) or 0)
        summary["correct"] = int(prior.get("correct") or sum(1 for r in rows if r.get("correct")))
        summary["accuracy"] = float(prior.get("accuracy") if prior.get("accuracy") is not None
                                    else _accuracy(rows))
        summary["mastery"] = float(prior.get("mastery") if prior.get("mastery") is not None
                                   else (_mastery_from_rows(rows) if rows else UNKNOWN_MASTERY))
        summary["recent_accuracy"] = float(prior.get("recent_accuracy") if prior.get("recent_accuracy") is not None
                                           else _recent_accuracy(rows))
        summary["seconds"] = prior.get("seconds")
        return summary
    if isinstance(prior, (list, tuple)):
        rows = [r for r in prior if isinstance(r, dict)]
        summary["attempts"] = len(rows)
        summary["correct"] = sum(1 for r in rows if r.get("correct"))
        summary["accuracy"] = _accuracy(rows)
        summary["recent_accuracy"] = _recent_accuracy(rows)
        summary["mastery"] = _mastery_from_rows(rows) if rows else UNKNOWN_MASTERY
        return summary
    return summary


def attribution_for(question, correct, prior):
    """错题三维归因。

    参数：
        question: 题目 dict（可含 error_focus / kp_id / difficulty）
        correct:  本次是否答对
        prior:    作答前的背景信息（None / attempts 列表 / 统计 dict）
    返回：
        (error_type, attribution)；答对时返回 (None, None)。
    """
    if correct:
        return None, None
    question = question or {}
    kp_id = question.get("kp_id")
    summary = _prior_summary(prior, kp_id=kp_id)

    # 1) 错因类型：题目自带 error_focus 优先（题库已标注该题易错点）
    error_type = question.get("error_focus")
    if error_type not in ERROR_TYPES:
        if summary["attempts"] == 0:
            error_type = "knowledge_gap"
        elif summary["accuracy"] >= 0.75:
            error_type = "calculation_slip"
        elif summary["accuracy"] < 0.40:
            error_type = "concept_confusion"
        else:
            error_type = "strategy_error"

    # 2) 知识点归因：先修断裂 > 主知识点未掌握 > 副知识点干扰
    weak_pres = [p for p in knowledge.hard_prerequisites(kp_id) if mastery(p["id"]) < WEAK_LINE]
    kp_mastery = summary["mastery"]
    if weak_pres and (summary["attempts"] == 0 or summary["accuracy"] < 0.60):
        attribution = "prerequisite_broken"
    elif summary["attempts"] == 0 or kp_mastery < WEAK_LINE or summary["accuracy"] < 0.50:
        attribution = "main_not_mastered"
    else:
        attribution = "secondary_interference"
    return error_type, attribution


def error_type_cn(code) -> str:
    return ERROR_TYPES.get(code, "") if code else ""


def attribution_cn(code) -> str:
    return ATTRIBUTIONS.get(code, "") if code else ""


# --------------------------------------------------------------------------
# 错题本
# --------------------------------------------------------------------------
def mistakes(kp_id=None) -> dict:
    """错题本：按知识点分组，组内按时间倒序，同题只保留最近一次错答。"""
    rows = [r for r in store.list_attempts(kp_id=kp_id, limit=None) if not r.get("correct")]
    groups = {}
    order = []
    for row in rows:  # 新→旧，首次出现的同题即最近一次错答
        kid = row.get("kp_id")
        if kp_id and kid != kp_id:
            continue
        bucket = groups.setdefault(kid, {})
        qid = row.get("question_id")
        if qid in bucket:
            continue
        q = knowledge.question(qid) or {}
        bucket[qid] = {
            "id": row.get("id"),
            "question_id": qid,
            "kp_id": kid,
            "stem": q.get("stem") or "（题目数据缺失）",
            "your_answer": row.get("answer") or [],
            "expected": list(q.get("answer") or []),
            "explanation": list(q.get("explanation") or []),
            "error_type": row.get("error_type"),
            "error_type_cn": error_type_cn(row.get("error_type")),
            "attribution": row.get("attribution"),
            "attribution_cn": attribution_cn(row.get("attribution")),
            "is_diagnostic": bool(q.get("is_diagnostic")),
            "difficulty": q.get("difficulty") or 2,
            "at": row.get("created_at"),
            "prereq": [
                {
                    "id": p["id"],
                    "name": p.get("name") or "",
                    "mastery": round(mastery(p["id"]), 3),
                    "type": p.get("type"),
                }
                for p in knowledge.prerequisites(kid)
                if p.get("type") == "hard"
            ],
        }
        if kid not in order:
            order.append(kid)

    out_groups = []
    total = 0
    for kid in order:
        items = sorted(groups[kid].values(), key=lambda x: (x.get("at") or ""), reverse=True)
        total += len(items)
        m = mastery(kid)
        out_groups.append({
            "kp_id": kid,
            "kp_name": knowledge.kp_name(kid),
            "chapter_no": (knowledge.kp(kid) or {}).get("chapter_no"),
            "mastery": round(m, 3),
            "status": status_of(m, bool(attempts_for_kp(kid)), threshold(kid)),
            "items": items,
        })
    out_groups.sort(key=lambda g: g.get("mastery") or 0)
    if kp_id:
        out_groups = [g for g in out_groups if g["kp_id"] == kp_id]
    return {"total": total, "groups": out_groups}


# --------------------------------------------------------------------------
# 总览 / 图谱
# --------------------------------------------------------------------------
def _local_today() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d")


def overview() -> dict:
    """GET /api/overview 的完整载荷。"""
    groups = _group_attempts(limit=None)
    now = datetime.now(timezone.utc)
    all_attempts = store.list_attempts(kp_id=None, limit=None)

    stats = {"kp_total": 0, "mastered": 0, "consolidating": 0, "weak": 0, "untested": 0,
             "attempts": len(all_attempts), "accuracy": _accuracy(all_attempts), "perfect": 0}
    by_chapter = {}
    rows_stat = []
    for item in knowledge.all_kps():
        kid = item["id"]
        rows = groups.get(kid, [])
        m = _mastery_from_rows(rows, now=now) if rows else UNKNOWN_MASTERY
        st = status_of(m, bool(rows), threshold(kid))
        stats["kp_total"] += 1
        stats[st] = stats.get(st, 0) + 1
        if rows and all(r.get("correct") for r in rows):
            stats["perfect"] += 1
        no = item.get("chapter_no")
        bucket = by_chapter.setdefault(no, {
            "chapter_no": no,
            "chapter": item.get("chapter") or "",
            "kp_total": 0,
            "_sum": 0.0,
            "weak_count": 0,
        })
        bucket["kp_total"] += 1
        bucket["_sum"] += m
        if st == "weak":
            bucket["weak_count"] += 1
        rows_stat.append((item, m, st, rows))

    chapter_rows = []
    for no in sorted(by_chapter.keys()):
        b = by_chapter[no]
        chapter_rows.append({
            "chapter_no": b["chapter_no"],
            "chapter": b["chapter"],
            "kp_total": b["kp_total"],
            "avg_mastery": round(b["_sum"] / b["kp_total"], 3) if b["kp_total"] else 0.0,
            "weak_count": b["weak_count"],
        })

    books = knowledge.books()
    bk = knowledge.book("7a") or (books[0] if books else {"id": "7a", "name": "七年级上册"})
    weak_top = weak_ranking(limit=5)

    plan_data = plan()
    today_actions = [
        {"kind": a.get("kind"), "kp_id": a.get("kp_id"), "title": a.get("kp_name") or a.get("reason")}
        for a in (plan_data.get("today") or [])[:3]
    ]
    today_minutes = sum(int(a.get("minutes") or 0) for a in (plan_data.get("today") or []))

    recent = []
    for row in all_attempts[:10]:
        if row.get("kp_id") is None:
            continue
        recent.append({
            "at": row.get("created_at"),
            "kp_id": row.get("kp_id"),
            "name": knowledge.kp_name(row.get("kp_id")),
            "question_id": row.get("question_id"),
            "correct": bool(row.get("correct")),
        })

    return {
        "book": {"id": bk.get("id") or "7a", "name": bk.get("name") or "七年级上册"},
        "stats": stats,
        "weak_top": weak_top,
        "by_chapter": chapter_rows,
        "today": {"date": _local_today(), "actions": today_actions, "minutes": today_minutes},
        "recent": recent,
        "generated_at": store.utc_now_iso(),
    }


def graph() -> dict:
    """GET /api/graph 的完整载荷：节点含掌握度与状态，边 from=先修 to=后继。"""
    groups = _group_attempts(limit=None)
    now = datetime.now(timezone.utc)
    nodes = []
    for item in knowledge.all_kps():
        kid = item["id"]
        rows = groups.get(kid, [])
        m = _mastery_from_rows(rows, now=now) if rows else UNKNOWN_MASTERY
        st = status_of(m, bool(rows), threshold(kid))
        nodes.append({
            "id": kid,
            "name": item.get("name") or "",
            "chapter_no": item.get("chapter_no"),
            "chapter": item.get("chapter") or "",
            "section": item.get("section") or "",
            "mastery": round(m, 3),
            "status": st,
            "attempts": len(rows),
            "exam": item.get("xining_exam_frequency") or "mid",
        })
    edges = []
    for item in knowledge.all_kps():
        for pre in item.get("prerequisites") or []:
            if not isinstance(pre, dict) or not pre.get("id"):
                continue
            etype = pre.get("type") if pre.get("type") in ("hard", "soft") else "hard"
            edges.append({"from": pre["id"], "to": item["id"], "type": etype})
    return {"nodes": nodes, "edges": edges}


# --------------------------------------------------------------------------
# 学习计划
# --------------------------------------------------------------------------
def _today_date(date=None) -> datetime:
    if date:
        text = str(date).strip()
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%dT%H:%M:%SZ"):
            try:
                return datetime.strptime(text[:len(fmt) + 2].strip(), fmt)
            except ValueError:
                continue
    return datetime.now().astimezone()


def plan(date=None) -> dict:
    """GET /api/plan 的完整载荷：今日 TOP3 动作 + 本周安排。"""
    base = _today_date(date)
    day_str = base.strftime("%Y-%m-%d")
    ranking = weak_ranking(limit=max(3, 5))
    today = []
    for idx, item in enumerate(ranking[:3], start=1):
        kid = item["kp_id"]
        kp_item = knowledge.kp(kid) or {}
        pres = [p for p in knowledge.prerequisites(kid) if p.get("type") == "hard"]
        kind = item.get("recommend") or "fix_current"
        if item.get("status") == "untested":
            kind = "learn"
        actions = []
        if pres:
            actions.append("回看先修卡：%s" % "、".join("[[%s]]" % (p.get("name") or p.get("id")) for p in pres[:2]))
        actions.append("复看知识点卡：%s" % (kp_item.get("name") or kid))
        actions.append("做诊断题 3 道")
        if item.get("status") != "untested":
            actions.append("再做同类题 2 道并核对解析")
        m = item.get("mastery") or UNKNOWN_MASTERY
        expected = min(0.95, round(m + 0.25 * (1.0 - m), 3))
        if kind == "learn":
            expected = max(expected, 0.55)
        today.append({
            "order": idx,
            "kind": kind,
            "kp_id": kid,
            "kp_name": kp_item.get("name") or "",
            "chapter_no": kp_item.get("chapter_no"),
            "reason": item.get("reason") or "",
            "actions": actions,
            "target_accuracy": 0.75,
            "expected_mastery": expected,
            "minutes": 15 if kind == "learn" else 20,
        })

    # 本周：薄弱点排队 → 连带先修补位 → 未测知识点填充，避免 7 天做同一件事
    week = []
    pool, seen_pool = [], set()

    def _push(kid, kind, reason=""):
        if not kid or kid in seen_pool:
            return
        seen_pool.add(kid)
        pool.append({"kp_id": kid, "name": knowledge.kp_name(kid), "kind": kind, "reason": reason})

    _mm = _mastery_map()
    for item in ranking:
        _push(item["kp_id"], item.get("recommend") or "fix_current", item.get("reason") or "")
        for pre in knowledge.hard_prerequisites(item["kp_id"]):
            if _mm.get(pre["id"], UNKNOWN_MASTERY) < WEAK_LINE:
                _push(pre["id"], "fix_prerequisite", "作为【%s】的先修地基" % item.get("name"))
    # 批量取全库掌握度：逐点调 mastery() 会产生上千次 SQL 查询
    mm = _mastery_map()
    for item in knowledge.all_kps():
        kid = item["id"]
        if kid not in mm:            # 不在分组里 = 没有任何作答记录
            _push(kid, "learn", "还没测过，先做一轮诊断")
    if not pool:
        for item in knowledge.all_kps()[:7]:
            _push(item["id"], "review", "本轮复盘")

    for offset in range(7):
        day = base + timedelta(days=offset)
        is_review_day = offset == 6 and len(pool) <= 3   # 周日留给复盘（内容池足够时不占用）
        if is_review_day:
            week.append({
                "day": WEEKDAY_CN[day.weekday()],
                "date": day.strftime("%Y-%m-%d"),
                "focus": "复盘本周错题",
                "kp_ids": [p["kp_id"] for p in pool[:3]],
                "kp_names": [p["name"] for p in pool[:3]],
                "kind": "review",
            })
            continue
        focus_item = pool[offset % len(pool)] if pool else None
        # 每天 1 个主线知识点 + （必要时）1 个先修补位，容量翻倍但不过载
        day_pool = [focus_item]
        if len(pool) > 1 and offset % 3 == 1:
            day_pool.append(pool[(offset + 1) % len(pool)])
        day_pool = [x for x in day_pool if x]
        week.append({
            "day": WEEKDAY_CN[day.weekday()],
            "date": day.strftime("%Y-%m-%d"),
            "focus": (focus_item["name"] if focus_item else "复盘错题"),
            "kp_ids": [x["kp_id"] for x in day_pool],
            "kp_names": [x["name"] for x in day_pool],
            "kind": (focus_item or {}).get("kind") or "review",
        })
    note = "先补地基，再攻当前。"
    if any(t.get("kind") == "fix_prerequisite" for t in today):
        note = "存在先修断裂：先补地基（先修知识点），再攻当前薄弱点。"
    elif not today:
        note = "暂无薄弱点数据：先完成一次诊断练习，系统会自动生成计划。"
    return {"date": day_str, "today": today, "week": week, "note": note}


def today_plan(date=None) -> dict:
    return plan(date=date)


def summary() -> dict:
    """轻量诊断摘要（供 md_export / 顶部状态栏使用）。"""
    ov = overview()
    return {
        "stats": ov.get("stats"),
        "weak_top": ov.get("weak_top"),
        "by_chapter": ov.get("by_chapter"),
    }
