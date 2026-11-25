# -*- coding: utf-8 -*-
"""引导式讲题状态机（tutor）。

状态流转：
    opening → probe → hint → step（多步，每步「先问后给」）→ [prereq_recall] → summary → done

规则（docs/CONTRACT.md §5）：
- 学生选 stuck / unknown → 降级提示（hint），同一会话最多降级 2 次，之后直接进入 step；
- 学生选 wrong → 记录错因，若该知识点存在 hard 先修，插入 prereq_recall 追问前置概念；
- 每步 say 都经过 speakable 归一化，1–3 句，可直接朗读；
- step 阶段带 choices 与 can_reveal，action='reveal' 返回完整解析；
- 会话状态持久化到 store（sqlite），刷新 / 重启不丢；store 不可用时退化为进程内缓存。

对外接口：
    start(question_id=None, kp_id=None) -> dict
    reply(session_id, choice=None, text=None, action=None) -> dict
    get(session_id) -> dict | None
    finish(session_id) -> dict
"""

import json
import re
import time
import uuid

from . import speakable as SP

try:  # 依赖由并行任务提供，缺省时降级，不阻塞本模块自测
    from . import store as ST
except Exception:  # pragma: no cover - 仅在没有 store.py 时触发
    ST = None

try:
    from . import knowledge as K
except Exception:  # pragma: no cover
    K = None

try:
    from . import diagnosis as D
except Exception:  # pragma: no cover
    D = None

try:
    from . import grading as G
except Exception:  # pragma: no cover
    G = None


# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
MAX_DOWNGRADE = 2          # 同一会话最多降级 2 次
MAX_SENTENCES = 3          # 每步 say 最多 3 句

CHOICES_BASE = [
    {"key": "thought", "label": "想到了"},
    {"key": "stuck", "label": "卡住了"},
    {"key": "unknown", "label": "不知道"},
    {"key": "wrong", "label": "我答错了"},
]
CHOICES_FINISH = [{"key": "finish", "label": "结束讲题"}]
CHOICES_EMPTY = []
# answer 阶段：题目本身就是交互区，不提供「想到了/卡住了」这类选项
CHOICES_ANSWER = [
    {"key": "submit", "label": "提交答案"},
    {"key": "reveal", "label": "先看解析，不听讲"},
]

CHOICE_KEYS = {c["key"] for c in CHOICES_BASE}
PHASES = ("answer", "opening", "probe", "hint", "step", "prereq_recall", "summary", "done")

# 进程内缓存：store 未就绪 / 写入失败时的兜底，同时避免重复读库
_MEM = {}

# 错因中文名
ERROR_CN = {
    "concept_confusion": "概念混淆",
    "calculation_slip": "计算失误",
    "careless_reading": "审题遗漏",
    "strategy_error": "策略错误",
    "knowledge_gap": "知识缺口",
}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sentences(text):
    """按中文句末标点切句（保留标点）。"""
    text = (text or "").strip()
    if not text:
        return []
    out = []
    buf = ""
    for ch in text:
        buf += ch
        if ch in "\u3002\uff01\uff1f!?;；":
            out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def _clamp_sentences(text, limit=MAX_SENTENCES):
    """把一段话限制在 limit 句以内，保证适合朗读。"""
    parts = _sentences(text)
    if len(parts) <= limit:
        return "".join(parts) if parts else ""
    return "".join(parts[:limit])


def _say(*chunks, limit=MAX_SENTENCES):
    """拼接若干中文片段 → 限句 → 语音化。返回可直接朗读的文本。"""
    body = "".join(str(c or "").strip() for c in chunks if c)
    body = _clamp_sentences(body, limit)
    return SP.to_speakable(body)


def _fmt_mastery(v):
    try:
        return int(round(float(v) * 100))
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# store 适配（接口由 task-1 提供，这里做宽松适配 + 兜底）
# ---------------------------------------------------------------------------
def _parse_state(raw):
    if isinstance(raw, dict):
        return dict(raw)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return dict(data) if isinstance(data, dict) else None
    except (TypeError, ValueError):
        return None


def _extract_sid(result):
    if result is None:
        return None
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        for key in ("id", "session_id", "sid"):
            if result.get(key):
                return str(result[key])
        return None
    return str(result)


def _call_variants(fn, kwarg_variants, positional=()):
    """依次尝试不同的调用签名，取第一个不报错的返回值。"""
    if fn is None:
        return None
    for kwargs in kwarg_variants:
        try:
            return fn(**kwargs)
        except TypeError:
            continue
        except Exception:
            continue
    if positional:
        try:
            return fn(*positional)
        except Exception:
            return None
    return None


def _new_sid():
    return "t_" + uuid.uuid4().hex[:12]


def _store_create(state):
    """建会话：把 session_id 一起传下去，保证 store 里与内存里的 id 一致。"""
    if ST is None:
        return None
    fn = getattr(ST, "create_tutor_session", None)
    if fn is None:
        return None
    kwargs = dict(
        question_id=state.get("question_id"),
        kp_id=state.get("kp_id"),
        phase=state.get("phase") or "opening",
        step_index=0,
        downgrade_count=0,
        state=dict(state),
        session_id=state.get("session_id"),
    )
    return _call_variants(fn, [kwargs])


def _store_update(sid, state):
    if ST is None:
        return
    fn = getattr(ST, "update_tutor_session", None)
    if fn is None:
        return
    payload = {
        "phase": state.get("phase"),
        "step_index": int(state.get("step_index") or 0),
        "downgrade_count": int(state.get("downgrade_count") or 0),
        "state": dict(state),
    }
    variants = [
        dict(session_id=sid, **payload),
        dict(sid=sid, **payload),
        payload,
    ]
    _call_variants(fn, variants)


def _store_load(sid):
    if ST is None:
        return None
    fn = getattr(ST, "get_tutor_session", None)
    if fn is None:
        return None
    for call in (lambda: fn(sid), lambda: fn(session_id=sid)):
        try:
            row = call()
        except TypeError:
            continue
        except Exception:
            return None
        if row:
            return row
        return None
    return None


def _store_turn(sid, role, choice=None, text=None):
    if ST is None:
        return
    fn = getattr(ST, "add_tutor_turn", None)
    if fn is None:
        return
    variants = [
        dict(session_id=sid, role=role, choice=choice, text=text),
        dict(session_id=sid, role=role, text=text),
        dict(sid=sid, role=role, choice=choice, text=text),
    ]
    _call_variants(fn, variants)


def _store_attempt(state):
    """讲题中答错 → 记一条作答记录（供错题本与掌握度使用）。"""
    if ST is None:
        return None
    fn = getattr(ST, "record_attempt", None)
    if fn is None:
        return None
    kwargs = dict(
        question_id=state.get("question_id"),
        kp_id=state.get("kp_id"),
        answer=[],
        correct=False,
        seconds=0,
        error_type=state.get("error_type") or "concept_confusion",
        attribution=state.get("attribution") or "main_not_mastered",
        paper_id=None,
    )
    return _call_variants(fn, [kwargs])


# ---------------------------------------------------------------------------
# 知识层适配
# ---------------------------------------------------------------------------
def _kp(kp_id):
    if K is None or not kp_id:
        return None
    try:
        return K.kp(kp_id) or None
    except Exception:
        return None


def _all_kps():
    if K is None:
        return []
    try:
        return list(K.all_kps() or [])
    except Exception:
        return []


def _question(qid):
    if K is None or not qid:
        return None
    try:
        return K.question(qid) or None
    except Exception:
        return None


def _questions_for_kp(kp_id):
    if K is None or not kp_id:
        return []
    try:
        return list(K.questions_for_kp(kp_id) or [])
    except Exception:
        return []


def _prereqs(kp_id):
    """取该知识点先修列表（带 type）。knowledge 缺失时退回 kp.prerequisites。"""
    items = []
    if K is not None:
        try:
            items = list(K.prerequisites(kp_id) or [])
        except Exception:
            items = []
    if not items:
        kp = _kp(kp_id) or {}
        ids = []
        for pre in kp.get("prerequisites") or []:
            if isinstance(pre, dict):
                ids.append((pre.get("id"), pre.get("type", "soft")))
            else:
                ids.append((pre, "soft"))
        for pid, ptype in ids:
            found = _kp(pid)
            if found:
                items.append(dict(found, type=ptype))
    return items


def _mastery(kp_id):
    if D is not None:
        try:
            return float(D.mastery(kp_id))
        except Exception:
            pass
    try:
        return 0.35
    except Exception:
        return 0.35


def _status(kp_id):
    if D is not None:
        try:
            return D.status(kp_id)
        except Exception:
            pass
    return "untested"


# ---------------------------------------------------------------------------
# 会话计划与进度
# ---------------------------------------------------------------------------
def _explanation(state):
    return list(state.get("explanation") or [])


def _plan(state):
    """按当前会话生成阶段序列，用于计算进度。"""
    plan = [("answer", 0, ""), ("opening", 0, ""), ("probe", 0, ""), ("hint", 0, "")]
    if state.get("prereq_inserted"):
        plan.append(("prereq_recall", 0, ""))
    for idx in range(len(_explanation(state))):
        plan.append(("step", idx, "ask"))
        plan.append(("step", idx, "tell"))
    plan.append(("summary", 0, ""))
    plan.append(("done", 0, ""))
    return plan


def _progress(state):
    plan = _plan(state)
    cur = _token(state)
    index = len(plan)
    for pos, token in enumerate(plan):
        if token == cur:
            index = pos + 1
            break
    total = len(plan)
    pct = 100 if state.get("phase") == "done" else int(round(index * 100.0 / max(total, 1)))
    return {"index": index, "total": total, "percent": pct, "phase": state.get("phase")}


def _token(state):
    phase = state.get("phase") or "opening"
    if phase == "step":
        return ("step", int(state.get("step_index") or 0), state.get("step_stage") or "ask")
    return (phase, 0, "")


# ---------------------------------------------------------------------------
# 步骤内容
# ---------------------------------------------------------------------------
# 题干里的空答案占位符：朗读时要换成「多少」，否则会念成「括号 括号」或直接吞掉
_BLANK_PATTERNS = [
    (re.compile(r"\uff08\s*\uff09"), "\u591a\u5c11"),   # （ ）
    (re.compile(r"\(\s*\)"), "\u591a\u5c11"),           # ( )
    (re.compile(r"_{2,}"), "\u591a\u5c11"),             # ____
    (re.compile(r"\u2014{2,}"), "\u591a\u5c11"),        # －－
]


def _stem_raw(state):
    """原始题干（不含补的句号、不换占位符），前端展示用。"""
    return (state.get("stem") or "").strip()


def _stem(state):
    """朗读用题干：空位换成「多少」，句末补句号，去掉重复句号。"""
    stem = _stem_raw(state)
    for pat, rep in _BLANK_PATTERNS:
        stem = pat.sub(rep, stem)
    stem = re.sub(r"\u591a\u5c11\s+", "\u591a\u5c11", stem).strip()
    if stem and stem[-1] not in "\u3002\uff01\uff1f\uff1b\uff1a":
        stem += "\u3002"
    return stem


def _tag(state):
    tags = state.get("tags") or []
    return tags[0] if tags else ""


def _say_answer(state):
    """答题引导：先请学生自己作答，不做任何提示，避免剥夺思考。"""
    kp = _kp(state.get("kp_id")) or {}
    name = kp.get("name") or state.get("kp_name") or "这个知识点"
    q_type = state.get("q_type") or "single"
    how = {
        "single": "点一个你认为正确的选项",
        "judge": "选择「正确」或「错误」",
        "fill": "把答案填进去（分数可以直接写，比如 -7/4）",
    }.get(q_type, "写出你的答案")
    return _say(
        "先自己动手做一遍。",
        "这道题考的是【%s】，请你先%s。" % (name, how),
        "做完再讲，这样我才能看出你卡在哪一步。",
    )


def _say_opening(state):
    """开场：答对了先肯定并给解析入口；答错了点明考点再引导。"""
    kp = _kp(state.get("kp_id")) or {}
    name = kp.get("name") or state.get("kp_name") or "这个知识点"
    tags = state.get("tags") or []
    was = state.get("was_correct")

    if was is True:
        return _say(
            "答对了。",
            "这道题考的是【%s】，你抓得很准。" % name,
            "想看完整解法就点「看完整解析」；想再走一遍思路，就点「想到了」。",
        )
    if was is False:
        expected = "、".join(str(x) for x in (state.get("expected_snapshot") or state.get("answer") or []))
        return _say(
            "这次没答对，别急，我陪你走一遍。",
            ("正确答案是 %s。" % expected) if expected else "",
            "这道题考的是【%s】。" % name,
        )
    return _say("这道题考的是【%s】。" % name,
                ("这一题属于「%s」。" % tags[0]) if tags else "",
                "先别急着算，我们先看清它考什么。")


def _say_probe(state):
    kp = _kp(state.get("kp_id")) or {}
    confusions = kp.get("confusions") or []
    focus = state.get("error_focus")
    focus_cn = ERROR_CN.get(focus)
    hook = ""
    if confusions:
        hook = "这道题常见的坑：%s。" % str(confusions[0]).split("\u3002")[0]
    elif focus_cn:
        hook = "这道题容易出现%s。" % focus_cn
    return _say(hook or "", "你觉得最容易出错的地方在哪里？")


def _say_hint(state):
    kp = _kp(state.get("kp_id")) or {}
    must = kp.get("must_know") or []
    hint_text = must[0] if must else "\u5148\u5b9a\u7b26\u53f7\uff0c\u518d\u7b97\u7edd\u5bf9\u503c"
    extra = ""
    if state.get("downgrade_count", 0) >= 2:
        extra = "\u518d\u7ed9\u4f60\u4e00\u4e2a\u66f4\u5177\u4f53\u7684\u63d0\u793a\uff1a\u5148\u628a\u7b26\u53f7\u5199\u5728\u7b49\u53f7\u53f3\u8fb9\u3002"
    return _say(
        "\u7ed9\u4f60\u4e00\u4e2a\u63d0\u793a\uff1a%s\u3002" % hint_text,
        extra,
        "\u6309\u8fd9\u4e2a\u601d\u8def\u518d\u770b\u4e00\u904d\u9898\uff0c\u4f60\u89c9\u5f97\u53ef\u4ee5\u63a8\u4e0b\u53bb\u4e86\u5417\uff1f",
    )


def _say_step_ask(state):
    idx = int(state.get("step_index") or 0)
    exp = _explanation(state)
    total = len(exp) or 1
    tag = _tag(state)
    focus = ("\u56f4\u7ed5\u3010%s\u3011" % tag) if tag else "\u5f00\u5934\u8fd9\u4e00\u6b65"
    return _say(
        "\u7b2c %d \u6b65\uff0c\u5171 %d \u6b65\u3002" % (idx + 1, total),
        "%s\uff0c\u4f60\u4f1a\u5148\u505a\u4ec0\u4e48\uff1f" % focus,
        "\u60f3\u597d\u4e86\u5c31\u70b9\u300c\u60f3\u5230\u4e86\u300d\uff0c\u6ca1\u60f3\u5230\u5c31\u70b9\u300c\u5361\u4f4f\u4e86\u300d\u3002",
    )


def _say_step_tell(state):
    idx = int(state.get("step_index") or 0)
    exp = _explanation(state)
    text = str(exp[idx]) if idx < len(exp) else ""
    if not text:
        text = "\u8fd9\u4e00\u6b65\u6309\u521a\u624d\u7684\u601d\u8def\u5199\u4e0b\u53bb\u5c31\u884c\u3002"
    tail = ""
    if idx + 1 < len(exp):
        tail = "\u8fd9\u4e00\u6b65\u5bf9\u4e86\u5c31\u7ee7\u7eed\u4e0b\u4e00\u6b65\u3002"
    else:
        tail = "\u8fd9\u662f\u6700\u540e\u4e00\u6b65\u3002"
    return _say(text, tail)


def _say_step_stuck(state):
    """分步讲解中再次卡住：只给方向性的半句提示，不把这一步的答案说全。"""
    idx = int(state.get("step_index") or 0)
    exp = _explanation(state)
    text = str(exp[idx]) if idx < len(exp) else ""
    cue = ""
    for sep in ("\uff0c", "\u3002", "\uff1a", "\uff1b"):
        if sep in text:
            cue = text.split(sep)[0]
            break
    if not cue:
        cue = text[:10]
    head = "\u522b\u6025\uff0c\u6211\u4eec\u62c6\u5f00\u770b\u3002"
    tail = ("\u63d0\u793a\uff1a\u4ece\u3010%s\u3011\u8fd9\u4e2a\u65b9\u5411\u60f3\u3002" % cue) if cue else ""
    return _say(head, tail, "\u60f3\u5230\u4e86\u5c31\u70b9\u300c\u60f3\u5230\u4e86\u300d\u3002")


def _say_prereq(state):
    pre = state.get("prereq") or {}
    name = pre.get("name") or "\u5148\u4fee\u77e5\u8bc6\u70b9"
    pre_kp = _kp(pre.get("id")) or {}
    must = (pre_kp.get("must_know") or [""])[0]
    mastery = _fmt_mastery(pre.get("mastery", _mastery(pre.get("id"))))
    question = "\u4f60\u8fd8\u8bb0\u5f97\u3010%s\u3011\u5417\uff1f%s" % (name, must)
    return _say(
        "\u4f60\u5361\u4f4f\u7684\u5730\u65b9\uff0c\u5f88\u53ef\u80fd\u662f\u5148\u4fee\u77e5\u8bc6\u3010%s\u3011\u4e0d\u591f\u7262\uff08\u76ee\u524d\u638c\u63e1\u5ea6 %d%%\uff09\u3002" % (name, mastery),
        question,
    )


def _say_summary(state):
    kp = _kp(state.get("kp_id")) or {}
    name = kp.get("name") or state.get("kp_name") or "\u8fd9\u4e2a\u77e5\u8bc6\u70b9"
    must = kp.get("must_know") or []
    key = must[0] if must else "\u5148\u5224\u65ad\u65b9\u5411\uff0c\u518d\u52a8\u7b14\u8ba1\u7b97"
    typical = (kp.get("typical_types") or [""])[0]
    advice = ("\u540c\u7c7b\u9898\u5efa\u8bae\uff1a\u5148\u505a\u3010%s\u3011\u3002" % typical) if typical else ""
    return _say(
        "\u8fd9\u9053\u9898\u7684\u5173\u952e\u662f\u3010%s\u3011\uff1a%s\u3002" % (name, key),
        advice,
        "\u8bb0\u5f97\u56de\u5230\u9519\u9898\u672c\u770b\u4e00\u904d\u540c\u7c7b\u9898\u3002",
    )


def _say_done(state):
    return _say("\u8fd9\u6b21\u8bb2\u9898\u5c31\u5230\u8fd9\u91cc\u3002", "\u60f3\u518d\u6765\u4e00\u9053\u540c\u7c7b\u9898\u7684\u8bdd\uff0c\u53bb\u7ec3\u4e60\u91cc\u9009\u4e00\u9053\u5c31\u884c\u3002")


def _say_reveal(state):
    exp = _explanation(state)
    spoken = SP.to_speakable_steps(exp)
    head = "\u5b8c\u6574\u89e3\u6790\u5982\u4e0b\uff1a"
    tail = "\u770b\u5b8c\u540e\u5efa\u8bae\u81ea\u5df1\u91cd\u5199\u4e00\u904d\u8fd9\u4e2a\u8fc7\u7a0b\u3002"
    return _say(head, "".join(spoken), tail, limit=99)


# ---------------------------------------------------------------------------
# 步骤渲染
# ---------------------------------------------------------------------------
def _choices_for(phase):
    if phase == "answer":
        return CHOICES_ANSWER
    if phase in ("summary",):
        return CHOICES_FINISH
    if phase == "done":
        return CHOICES_EMPTY
    return CHOICES_BASE


def _can_reveal(state):
    """什么时候允许看完整解析。

    - 已作答（无论对错）：随时可看，答对的学生不该被强制走完全程；
    - answer 阶段（还没作答）：允许「先看解析，不听讲」；
    - 讲解中（hint/step/summary）：允许。
    """
    if state.get("revealed"):
        return False
    if state.get("answered"):
        return True
    return state.get("phase") in ("answer", "hint", "step", "summary")


def _render_step(state):
    """把当前状态渲染成前端 / TTS 可用的 step 结构。"""
    phase = state.get("phase") or "opening"
    if phase == "answer":
        say = _say_answer(state)
    elif phase == "opening":
        say = _say_opening(state)
    elif phase == "probe":
        say = _say_probe(state)
    elif phase == "hint":
        say = _say_hint(state)
    elif phase == "step":
        if state.get("step_stage") == "tell":
            say = _say_step_tell(state)
        elif state.get("step_hint"):
            say = _say_step_stuck(state)
        else:
            say = _say_step_ask(state)
    elif phase == "prereq_recall":
        say = _say_prereq(state)
    elif phase == "summary":
        say = _say_summary(state)
    else:
        say = _say_done(state)

    step = {
        "phase": phase,
        "say": say,
        "show": _stem_raw(state),
        "choices": _choices_for(phase),
        "can_reveal": _can_reveal(state),
        "kp_id": state.get("kp_id"),
        "kp_name": state.get("kp_name"),
        # 作答所需的题目信息（answer 阶段前端据此渲染选项/输入框）
        "question": {
            "id": state.get("question_id"),
            "type": state.get("q_type") or "single",
            "stem": _stem_raw(state),
            "options": list(state.get("options") or []),
            "difficulty": state.get("difficulty") or 2,
        },
        "answered": bool(state.get("answered")),
        "was_correct": state.get("was_correct"),
    }
    if state.get("answered"):
        step["your_answer"] = list(state.get("user_answer") or [])
        step["expected"] = list(state.get("answer") or [])
    if phase == "step":
        step["step_index"] = int(state.get("step_index") or 0)
        step["step_total"] = len(_explanation(state))
        step["stage"] = state.get("step_stage") or "ask"
    if phase == "prereq_recall":
        pre = state.get("prereq") or {}
        pre_name = pre.get("name")
        if not pre_name and pre.get("id"):
            pre_name = (_kp(pre.get("id")) or {}).get("name")
        step["prereq"] = {
            "id": pre.get("id"),
            "name": pre_name or "先修知识点",
            "mastery": round(_mastery(pre.get("id")), 3),
        }
    if state.get("revealed"):
        step["revealed"] = True
        step["reveal"] = {
            "explanation": [str(x) for x in _explanation(state)],
            "spoken": SP.to_speakable_steps(_explanation(state)),
            "expected": list(state.get("answer") or []),
        }
    return step


# ---------------------------------------------------------------------------
# 状态变迁
# ---------------------------------------------------------------------------
def _set_phase(state, phase, step_index=None, stage=None):
    state["phase"] = phase
    if step_index is not None:
        state["step_index"] = int(step_index)
    if stage is not None:
        state["step_stage"] = stage
    state["step_hint"] = False
    state["updated_at"] = _now()


def _advance(state):
    """按状态机推进到下一个阶段。"""
    phase = state.get("phase") or "opening"
    exp = _explanation(state)
    if phase == "opening":
        _set_phase(state, "probe")  # 开场 → 易错点提问
    elif phase == "probe":
        _set_phase(state, "hint")
    elif phase == "hint":
        # 先修追问只在「答错」时插入（CONTRACT §5），正常路径直接进入分步讲解
        _set_phase(state, "step", 0, "ask")
    elif phase == "step":
        idx = int(state.get("step_index") or 0)
        if (state.get("step_stage") or "ask") == "ask":
            state["step_stage"] = "tell"
            state["updated_at"] = _now()
        elif idx + 1 < len(exp):
            _set_phase(state, "step", idx + 1, "ask")
        else:
            _set_phase(state, "summary")
    elif phase == "prereq_recall":
        resumed = state.pop("resume", None) or {}
        _set_phase(
            state,
            resumed.get("phase") or "hint",
            resumed.get("step_index"),
            resumed.get("step_stage"),
        )
        _advance(state)
    elif phase == "summary":
        _set_phase(state, "done")
    else:
        _set_phase(state, "done")
    return state


def submit_answer(session_id, answer):
    """学生在讲题中提交答案（先答题、再讲题）。

    流程：
      - 判分（复用 grading.grade，与练习模块同一套规则）；
      - 记一条作答记录，掌握度与错题本同步更新；
      - 答对 → 直接开放「看完整解析」，并进入 opening（可继续听讲解）；
      - 答错 → 记录错因，进入 opening，稍后在 probe 后按规则插入先修追问。
    """
    state = _load(session_id)
    if not state:
        raise ValueError("讲题会话不存在：%s" % session_id)
    if state.get("answered"):
        # 已答过就不再重复判分，直接返回当前状态
        return _result(state)

    if isinstance(answer, str):
        answer = [answer]
    answer = [str(a) for a in (answer or []) if str(a).strip()]
    if not answer:
        raise ValueError("答案不能为空")

    q = {
        "type": state.get("q_type") or "single",
        "options": state.get("options") or [],
        "answer": state.get("answer") or [],
    }
    correct = False
    expected = list(state.get("answer") or [])
    if G is not None:
        try:
            graded = G.grade(q, answer)
            correct = bool(graded.get("correct"))
            expected = list(graded.get("expected") or expected)
        except Exception:
            correct = False
    else:
        correct = any(a.strip() in expected for a in answer)

    state["answered"] = True
    state["user_answer"] = answer
    state["was_correct"] = correct
    state["expected_snapshot"] = expected

    if correct:
        state["error_type"] = None
        state["attribution"] = None
    else:
        err, attr = "concept_confusion", "main_not_mastered"
        if D is not None:
            try:
                err2, attr2 = D.attribution_for(
                    {"error_focus": state.get("error_focus")}, False, []
                )
                err, attr = err2 or err, attr2 or attr
            except Exception:
                pass
        state["error_type"] = state.get("error_focus") or err
        state["attribution"] = attr
        state["wrong_count"] = int(state.get("wrong_count") or 0) + 1

    # 写作答记录（答题即入库，掌握度随之更新）
    if ST is not None:
        try:
            ST.record_attempt(
                question_id=state.get("question_id"),
                kp_id=state.get("kp_id"),
                answer=answer,
                correct=correct,
                seconds=0,
                error_type=None if correct else state.get("error_type"),
                attribution=None if correct else state.get("attribution"),
                paper_id=None,
            )
            state["attempt_logged"] = True
        except Exception:
            state["attempt_logged"] = False

    _set_phase(state, "opening")
    _save(state)
    out = _result(state)
    # 把判分结果一并返回，前端直接展示对错与正确答案
    out["graded"] = {
        "correct": correct,
        "your_answer": answer,
        "expected": expected,
        "explanation": list(state.get("explanation") or []),
        "error_type": state.get("error_type"),
        "error_type_cn": ERROR_CN.get(state.get("error_type") or "", ""),
    }
    _store_turn(session_id, "student", "answer", "作答：" + "、".join(answer))
    _store_turn(session_id, "tutor", None, out["step"]["say"])
    return out


def _insert_prereq_if_needed(state):
    """答错时：若存在 hard 先修且尚未追问过，插入 prereq_recall。"""
    if state.get("prereq_inserted"):
        return False
    prereqs = state.get("hard_prereqs") or []
    if not prereqs:
        return False
    if state.get("phase") in ("done",):
        return False
    cur = {
        "phase": state.get("phase"),
        "step_index": state.get("step_index"),
        "step_stage": state.get("step_stage"),
    }
    state["resume"] = cur
    state["prereq_inserted"] = True
    _set_phase(state, "prereq_recall")
    return True


def _downgrade(state):
    """stuck / unknown 的降级处理。返回 True 表示已消费降级额度。"""
    count = int(state.get("downgrade_count") or 0)
    if count < MAX_DOWNGRADE:
        state["downgrade_count"] = count + 1
        phase = state.get("phase")
        if phase in ("opening", "probe"):
            _set_phase(state, "hint")
        elif phase == "step":
            if (state.get("step_stage") or "ask") == "ask":
                # 先问后给：这一步还没讲，停在当前小步给半句方向提示（不给答案）
                state["step_hint"] = True
                state["updated_at"] = _now()
            else:
                # 已经讲过这一步还卡住，直接往下走，避免原地打转
                _advance(state)
        else:
            state["updated_at"] = _now()
        return True
    # 额度用尽 → 直接进入 step
    if state.get("phase") in ("opening", "probe", "hint", "prereq_recall"):
        _set_phase(state, "step", 0, "ask")
    elif state.get("phase") == "step":
        if (state.get("step_stage") or "ask") == "ask":
            state["step_stage"] = "tell"
            state["updated_at"] = _now()
        else:
            _advance(state)
    return False


def _record_wrong(state, choice, text):
    """答错：记录错因，必要时插入先修追问。"""
    state["wrong_count"] = int(state.get("wrong_count") or 0) + 1
    state["answered_wrong"] = True
    q = _question(state.get("question_id")) or {}
    focus = q.get("error_focus") or "concept_confusion"
    error_type, attribution = focus, "main_not_mastered"
    if D is not None:
        try:
            prior = D.attempts_for_kp(state.get("kp_id")) or []
            got = D.attribution_for(q, False, prior)
            if got:
                error_type, attribution = got[0] or error_type, got[1] or attribution
        except Exception:
            pass
    state["error_type"] = error_type
    state["attribution"] = attribution
    state["error_type_cn"] = ERROR_CN.get(error_type, error_type)
    state["answer_text"] = text or ""
    inserted = _insert_prereq_if_needed(state)
    if not inserted:
        _advance(state)


# ---------------------------------------------------------------------------
# 会话构造
# ---------------------------------------------------------------------------
def _pick_question(question_id, kp_id):
    """确定讲题载体：优先指定题目，其次该知识点诊断题，最后该知识点任意题。"""
    q = None
    if question_id:
        q = _question(question_id)
        if not q:
            raise ValueError("题目不存在：%s" % question_id)
        kp_id = q.get("kp_id") or kp_id
    elif not kp_id:
        for cand in _all_kps():
            if _questions_for_kp(cand.get("id")):
                kp_id = cand.get("id")
                break
        if not kp_id:
            raise ValueError("没有可用的知识点与题目")
    if q is None:
        qs = _questions_for_kp(kp_id)
        if not qs:
            raise ValueError("该知识点暂无题目：%s" % kp_id)
        diag = [x for x in qs if x.get("is_diagnostic")]
        q = (diag or qs)[0]
    return q, kp_id


def _build_state(sid, q, kp_id):
    kp = _kp(kp_id) or {}
    hard = [p for p in _prereqs(kp_id) if (p.get("type") or "soft") == "hard"]
    prereq = None
    if hard:
        weak = [p for p in hard if _mastery(p.get("id")) < 0.55]
        target = (weak or hard)[0]
        prereq = {
            "id": target.get("id"),
            "name": target.get("name") or (_kp(target.get("id")) or {}).get("name") or target.get("id"),
            "mastery": round(_mastery(target.get("id")), 3),
        }
    state = {
        "session_id": sid,
        "question_id": q.get("id"),
        "kp_id": kp_id,
        "kp_name": kp.get("name") or "",
        "title": "引导讲题 · %s" % (kp.get("name") or q.get("id")),
        "stem": q.get("stem") or "",
        "tags": list(q.get("tags") or []),
        "error_focus": q.get("error_focus"),
        "explanation": [str(x) for x in (q.get("explanation") or [])],
        "answer": list(q.get("answer") or []),
        "q_type": q.get("type") or "single",
        "options": list(q.get("options") or []),
        "difficulty": q.get("difficulty") or 2,
        "answered": False,      # 学生是否已作答（讲题前必须先答题）
        "user_answer": [],
        "was_correct": None,
        "attempt_result": None,  # 判分结果快照
        "phase": "answer",
        "step_index": 0,
        "step_stage": "ask",
        "downgrade_count": 0,
        "wrong_count": 0,
        "revealed": False,
        "prereq": prereq,
        "prereq_inserted": False,
        "hard_prereqs": [{"id": p.get("id"), "name": p.get("name")} for p in hard],
        "mastery_before": round(_mastery(kp_id), 3),
        "status": _status(kp_id),
        "created_at": _now(),
        "updated_at": _now(),
    }
    return state


# ---------------------------------------------------------------------------
# 持久化
# ---------------------------------------------------------------------------
def _save(state):
    sid = state.get("session_id")
    if not sid:
        return
    _MEM[sid] = state
    _store_update(sid, state)


def _load(session_id):
    if not session_id:
        return None
    if session_id in _MEM:
        return _MEM[session_id]
    row = _store_load(session_id)
    if not row:
        return None
    raw = row.get("state") if isinstance(row, dict) else None
    state = _parse_state(raw)
    if not state:
        return None
    # 兼容：state 缺 session_id 时用行里的 id 补上
    if not state.get("session_id"):
        state["session_id"] = row.get("id") or session_id
    _MEM[session_id] = state
    return state


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------
def start(question_id=None, kp_id=None):
    """开始一次引导讲题。

    返回 {session_id, title, step, progress}；题目不存在 / 无可用题目时抛 ValueError。
    """
    q, kp_id = _pick_question(question_id, kp_id)
    if _kp(kp_id) is None:
        raise ValueError("知识点不存在：%s" % kp_id)
    state = _build_state(_new_sid(), q, kp_id)
    created = _store_create(state)
    sid = _extract_sid(created) or state["session_id"]
    if sid != state["session_id"]:
        # store 生成了自己的 id：以 store 为准，重建内存状态
        state = _build_state(sid, q, kp_id)
    _save(state)
    _store_turn(sid, "tutor", None, _render_step(state)["say"])
    return {
        "session_id": sid,
        "title": state["title"],
        "question_id": state["question_id"],
        "kp_id": kp_id,
        "step": _render_step(state),
        "progress": _progress(state),
        "finished": False,
    }


def reply(session_id, choice=None, text=None, action=None):
    """推进一次讲题。返回 {session_id, step, progress, finished}。

    - choice ∈ {thought, stuck, unknown, wrong, finish}；未识别的 choice 按 thought 处理；
    - action='reveal' 返回完整解析（仅在 can_reveal=true 时生效）；
    - 会话不存在时抛 ValueError。
    """
    state = _load(session_id)
    if not state:
        raise ValueError("讲题会话不存在：%s" % session_id)

    if text:
        _store_turn(session_id, "student", choice, text)

    if action == "reveal":
        if state.get("phase") in ("done",):
            return _result(state, reveal=False)
        # 已作答（对或错）随时可看解析；未作答时开场/试探阶段不给答案，避免剥夺思考
        if not state.get("answered") and state.get("phase") in ("opening", "probe"):
            return _result(state, reveal=False)
        state["revealed"] = True
        _save(state)
        out = _result(state, reveal=True)
        out["step"]["say"] = _say_reveal(state)
        _store_turn(session_id, "tutor", None, out["step"]["say"])
        return out

    phase = state.get("phase") or "opening"
    if phase == "done":
        return _result(state)

    # answer 阶段：必须由前端调用 submit_answer 提交答案；
    # 这里的 submit/reveal 只是兼容「用按钮驱动」的调用方式
    if phase == "answer":
        if choice == "submit":
            raise ValueError("请提交具体答案")
        if choice == "reveal":
            state["revealed"] = True
            _set_phase(state, "opening")
            _save(state)
            out = _result(state, reveal=True)
            out["step"]["say"] = _say_reveal(state)
            return out
        return _result(state)

    if phase == "summary":
        # 总结阶段任何回应都直接收尾
        _set_phase(state, "done")
        state["updated_at"] = _now()
        _save(state)
        out = _result(state)
        _store_turn(session_id, "tutor", None, out["step"]["say"])
        return out

    choice = (choice or "").strip() or "thought"
    if choice not in CHOICE_KEYS and choice != "finish":
        choice = "thought"

    if choice in ("stuck", "unknown"):
        consumed = _downgrade(state)
        state["last_choice"] = choice
        state["updated_at"] = _now()
        _save(state)
        out = _result(state)
        _store_turn(session_id, "tutor", None, out["step"]["say"])
        _ = consumed
        return out

    if choice == "wrong":
        _record_wrong(state, choice, text)
        state["last_choice"] = choice
        _save(state)
        out = _result(state)
        _store_turn(session_id, "tutor", None, out["step"]["say"])
        return out

    # thought / finish → 正常推进
    if choice == "finish":
        _set_phase(state, "done")
    else:
        _advance(state)
    state["last_choice"] = choice
    state["updated_at"] = _now()
    _save(state)
    out = _result(state)
    _store_turn(session_id, "tutor", None, out["step"]["say"])
    return out


def _result(state, reveal=False):
    step = _render_step(state)
    payload = {
        "session_id": state.get("session_id"),
        "title": state.get("title"),
        "step": step,
        "progress": _progress(state),
        "finished": state.get("phase") == "done",
    }
    if reveal:
        spoken = SP.to_speakable_steps(_explanation(state))
        step["revealed"] = True
        step["can_reveal"] = False
        step["reveal"] = {
            "explanation": [str(x) for x in _explanation(state)],
            "spoken": spoken,
            "expected": list(state.get("answer") or []),
        }
        # 前端按顶层 revealed 列表逐条展示「完整解析」
        payload["revealed"] = spoken
    return payload


def get(session_id):
    """恢复会话；不存在返回 None。"""
    state = _load(session_id)
    if not state:
        return None
    out = _result(state)
    out["question"] = {
        "id": state.get("question_id"),
        "stem": state.get("stem"),
        "answer": list(state.get("answer") or []),
        "explanation": [str(x) for x in _explanation(state)],
        "kp_id": state.get("kp_id"),
        "kp_name": state.get("kp_name"),
    }
    out["downgrade_count"] = int(state.get("downgrade_count") or 0)
    out["wrong_count"] = int(state.get("wrong_count") or 0)
    out["revealed"] = bool(state.get("revealed"))
    return out


def finish(session_id):
    """结束会话并收尾：写总结、必要时补记错题。"""
    state = _load(session_id)
    if not state:
        raise ValueError("讲题会话不存在：%s" % session_id)
    already = state.get("mistake_logged")
    mistake_logged = False
    if state.get("answered_wrong") and not already:
        try:
            _store_attempt(state)
            mistake_logged = True
        except Exception:
            mistake_logged = False
        state["mistake_logged"] = mistake_logged
    state["finished_at"] = _now()
    _set_phase(state, "done")
    _save(state)
    summary = _say_summary(state)
    out = {
        "session_id": session_id,
        "summary": summary,
        "mistake_logged": mistake_logged,
        "error_type": state.get("error_type"),
        "error_type_cn": state.get("error_type_cn"),
        "attribution": state.get("attribution"),
        "wrong_count": int(state.get("wrong_count") or 0),
        "progress": _progress(state),
        "step": _render_step(state),
        "finished": True,
    }
    _store_turn(session_id, "tutor", None, summary)
    return out
