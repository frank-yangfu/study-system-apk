# -*- coding: utf-8 -*-
"""AL 语音对话模式（al）：学生可以自主和 AL 自由对话来解题、要解析。

与引导讲题（tutor）的区别
------------------------
- tutor 是**结构化脚本**：固定步骤，学生只能在选项里点。
- al 是**自由对话**：学生想说什么就说什么（说话的、打字的都行），
  AL 判断意图后给对应回应——要提示给提示、说答案就判分、问概念就讲概念。

设计原则（苏格拉底式，但不死板）
------------------------------
1. 学生没主动要答案时，**绝不直接给最终答案**，只给方向性提示；
2. 连续两次明确要答案，才给完整解析（避免孩子被卡死产生挫败）；
3. 学生说出答案就立刻判分，判分复用 grading 模块，保证与练习一致；
4. 学生表达挫败（好难/不想做/我笨），先共情再降难度；
5. 每次回应 1–3 句，适合朗读；全部过数学符号语音化。

实现说明
--------
首版是**本地规则引擎**（零依赖、离线可用、行为可预测可测试）。
若配置了 LLM_API_KEY，_llm_reply() 会在规则骨架之上做润色（可选增强），
规则层始终是兜底，保证断网也能用。

对外接口：
    start(kp_id=None, question_id=None) -> dict
    say(session_id, text=None, choice=None) -> dict
    get(session_id) -> dict | None
    reset(session_id) -> dict
    quick_actions(session) -> list
"""

import re
import time
import uuid

from . import speakable as SP

try:
    from . import knowledge as K
except Exception:  # pragma: no cover
    K = None

try:
    from . import grading as G
except Exception:  # pragma: no cover
    G = None

try:
    from . import diagnosis as D
except Exception:  # pragma: no cover
    D = None

try:
    from . import store as ST
except Exception:  # pragma: no cover
    ST = None

try:
    from . import llm as LLM
except Exception:  # pragma: no cover
    LLM = None

MAX_CONTEXT_MESSAGES = 12     # 送给 LLM 的上下文条数上限
HINT_LEVELS = 3               # 提示层级：0 方向 → 1 步骤 → 2 具体算法

_MEM = {}


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _new_sid():
    return "al_" + uuid.uuid4().hex[:12]


def _kp(kp_id):
    if K is None or not kp_id:
        return None
    try:
        return K.kp(kp_id)
    except Exception:
        return None


def _question(qid):
    if K is None or not qid:
        return None
    try:
        return K.question(qid)
    except Exception:
        return None


def _kp_name(kp_id):
    item = _kp(kp_id) or {}
    return item.get("name") or ""


def _mastery(kp_id):
    if D is None or not kp_id:
        return 0.35
    try:
        return D.mastery(kp_id)
    except Exception:
        return 0.35


def _status_cn(kp_id):
    if D is None:
        return "未测"
    try:
        return D.STATUS_CN.get(D.status(kp_id), "未测")
    except Exception:
        return "未测"


def _say(*chunks):
    """拼接 → 语音化。每条 AL 回应都走这里，保证可直接朗读。

    多段之间用换行分隔，前端 pre-wrap 会分行显示，朗读时按句停顿。
    """
    parts = [str(c or "").strip() for c in chunks if str(c or "").strip()]
    # 用「\n」分段，语音化时按句读（不破坏可读性）
    body = "\n".join(parts)
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return SP.to_speakable(body)


# ---------------------------------------------------------------------------
# 意图识别（本地规则，可解释、可测试）
# ---------------------------------------------------------------------------
_PATTERNS = [
    ("greet", [
        r"^(你好|您好|hi|hello|嗨|在吗|在不在|你是谁|你叫什么|早上好|晚上好)",
    ]),
    ("ask_answer", [
        r"(答案|结果|得多少|等于多少|是多少|直接告诉|告诉答案|说答案|对不对)",
        r"(帮我做|帮我算|替我算|你算一下)",
    ]),
    ("ask_hint", [
        r"(提示|提示一下|给点思路|怎么想|从哪想|往哪想|下一步|接下来)",
        r"(怎么做|怎么写|怎么解|怎么算|如何做|如何解|咋做|咋解)",
        r"(不会做?这?题|教我|带我做|一起做|陪我)",
    ]),
    ("ask_explain", [
        r"(为什么|为啥|怎么回事|不懂|不明白|没看懂|解释|讲讲|说清楚|原理|不太懂|还是不懂|没听懂)",
    ]),
    # 挫败必须排在"不懂"之后：说「我还是不太懂」是想听解释，不是要放弃
    ("express_stuck", [
        r"(不会做|做不出|卡住|卡了|太难|好难|不想做|放弃|我笨|学不会|烦死|太累)",
    ]),
    ("ask_concept", [
        r"(什么是|是什么|啥是|的定义|什么意思|概念)",
    ]),
    ("ask_next", [
        r"(下一题|换一题|再来一题|换一个|别的题|新题)",
    ]),
    ("confirm", [
        r"^(嗯|恩|哦|懂了|明白了|知道了|好的|好|ok|可以|对|是)$",
    ]),
]

_CHOICE_INTENTS = {
    "hint": "ask_hint",
    "explain": "ask_explain",
    "answer": "ask_answer",
    "next": "ask_next",
    "stuck": "express_stuck",
    "concept": "ask_concept",
}

# 判断学生是不是在说答案：出现数字/算式，且不太长
_ANSWERISH = re.compile(r"[0-9０-９]|[一二三四五六七八九十]|对|错|正确|错误")


def _looks_like_answer(text, question):
    """学生这句话是不是在作答。"""
    t = (text or "").strip()
    if not t or len(t) > 40:
        return False
    qtype = (question or {}).get("type") or "single"
    # 判断题：出现「对/错/正确/错误」
    if qtype == "judge":
        return bool(re.search(r"对|错|正确|错误", t))
    # 选择题：出现了选项原文
    for opt in ((question or {}).get("options") or []):
        if opt and opt in t:
            return True
    # 填空：出现数字或代数式
    if re.search(r"[0-9０-９]", t):
        return True
    if re.fullmatch(r"[a-zA-Z0-9+\-*/^=().\s]+", t) and re.search(r"[a-zA-Z0-9]", t):
        return True
    return False


def detect_intent(text, question=None, session=None):
    """识别学生这句话的意图。返回 (intent, payload)。"""
    t = (text or "").strip()
    if not t:
        return "empty", {}
    # 先判断是不是在作答（作答优先级最高，避免"是 3"被当成 confirm）
    if _looks_like_answer(t, question):
        return "give_answer", {"answer": t}
    # 「不懂/不明白」优先解释，即使句子里还有"难"字
    if re.search(r"(不懂|不明白|没看懂|没听懂|不太懂|还是不会说|什么意思)", t):
        return "ask_explain", {}
    for intent, pats in _PATTERNS:
        for pat in pats:
            if re.search(pat, t, re.IGNORECASE):
                return intent, {}
    return "chat", {}


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------
def _build_session(sid, kp_id=None, question_id=None):
    q = _question(question_id)
    if q and not kp_id:
        kp_id = q.get("kp_id")
    kp = _kp(kp_id) or {}
    # 载入该知识点的全部题目（覆盖所有题型），按诊断题优先排序
    all_qs = []
    if kp_id and K is not None:
        try:
            all_qs = list(K.questions_for_kp(kp_id) or [])
        except Exception:
            all_qs = []
    # 排序：诊断题优先 → 难度升序 → 题型多样化
    try:
        all_qs.sort(key=lambda x: (
            0 if x.get("is_diagnostic") else 1,
            int(x.get("difficulty") or 2),
        ))
    except Exception:
        pass
    qids = [x.get("id") for x in all_qs if x.get("id")]
    # 指定了 question_id 则从它开始；否则从第一道
    start_idx = 0
    if q and q.get("id") in qids:
        start_idx = qids.index(q.get("id"))
    elif qids:
        q = all_qs[start_idx]
    return {
        "session_id": sid,
        "kp_id": kp_id,
        "kp_name": kp.get("name") or "",
        "question_ids": qids,            # 该知识点全部题目（覆盖所有题型）
        "q_index": start_idx,            # 当前题在列表中的位置
        "question_id": (q or {}).get("id"),
        "title": "AL 对话 · %s" % (kp.get("name") or "自由提问"),
        "hint_level": 0,
        "answer_requests": 0,      # 学生明确要答案的次数
        "wrong_count": 0,
        "turn_count": 0,
        "messages": [],            # [{role, text, intent, at}]
        "last_question_asked": None,
        "created_at": _now(),
        "updated_at": _now(),
    }


def _push_message(session, role, text, intent=None):
    session["messages"].append({
        "role": role, "text": text, "intent": intent, "at": _now(),
    })
    # 只保留最近 60 条，避免无限增长
    if len(session["messages"]) > 60:
        session["messages"] = session["messages"][-60:]
    session["turn_count"] = int(session.get("turn_count") or 0) + 1
    session["updated_at"] = _now()


# ---------------------------------------------------------------------------
# 回复生成
# ---------------------------------------------------------------------------
def _fmt_answer(answer):
    return "、".join(str(x) for x in (answer or []))


def _reply_greet(session):
    name = session.get("kp_name") or ""
    if name:
        return _say("我在呢。", "我们现在在练【%s】。" % name,
                    "有哪里不明白，直接问我就行。")
    return _say("我在呢，我是 AL。", "你可以问我题目怎么想，也可以把答案说给我听，我来帮你看看。")


def _reply_hint(session, question):
    """分级提示：0 给方向，1 给步骤，2 给具体算法。始终不给最终答案。"""
    kp = _kp(session.get("kp_id")) or {}
    level = int(session.get("hint_level") or 0)
    must = kp.get("must_know") or []
    confusions = kp.get("confusions") or []

    if level <= 0:
        session["hint_level"] = 1
        tail = ""
        if confusions:
            tail = "特别提醒别踩这个坑：%s。" % _short(_clean_item(confusions[0]), 40)
        core_line = ""
        if must:
            core_line = "核心就一条：%s。" % _short(_clean_item(must[0]), 46)
        else:
            core_line = "考的是【%s】。" % (session.get("kp_name") or "这个知识点")
        return _say("先别急着算，我们看它考什么。", core_line, tail,
                    "你先说说，你第一步会做什么？")
    if level == 1:
        session["hint_level"] = 2
        exp = (question or {}).get("explanation") or []
        cue = ""
        if exp:
            cue = "解题的第一步是：%s。" % _clean_item(exp[0])
        return _say(cue or "把它拆成两步：先判断，再计算。",
                    "你先按这一句往下推，卡住了再叫我。")
    # level >= 2：给出具体算法（仍不给最终结果）
    exp = (question or {}).get("explanation") or []
    body = "".join(_clean_item(x) + "。" for x in exp[:-1]) if len(exp) > 1 else ""
    tail = "最后一步你先自己算，算完告诉我结果。"
    if body:
        return _say("我给你把过程走一遍，最后一步留给你。", body, tail)
    return _say("这一步的关键就一句话：%s。" % (_clean_item(must[0]) if must else "按定义一步步来"),
                tail)


def _reply_answer(session, question):
    """学生要答案：第一次引导，第二次才给。"""
    session["answer_requests"] = int(session.get("answer_requests") or 0) + 1
    n = session["answer_requests"]
    if not question:
        return _reply_hint(session, question)
    if n <= 1:
        return _say("我先不直接给答案，那样你记得不牢。",
                    "你自己先算一步，卡在哪一步告诉我，我从那里帮你。",
                    "如果实在想不出来，再跟我说一次「给我答案」。")
    answer = _fmt_answer(question.get("answer"))
    exp = question.get("explanation") or []
    steps = "".join(_clean_item(x) + "。" for x in exp)
    return _say("那我把答案给你，但你听完要自己再写一遍。",
                ("答案是：%s。" % answer) if answer else "",
                steps)


def _reply_explain(session, question):
    """学生要「讲讲这题」→ 给完整解题过程 + 重点知识点。"""
    if not question:
        return _say("先在讲题区选一道题，我再给你细讲。")
    session["hint_level"] = HINT_LEVELS
    return _say(*_build_solution(session, question, True))

def _reply_stuck(session, question):
    """挫败共情 + 降难度。"""
    kp_id = session.get("kp_id")
    m = int(round(_mastery(kp_id) * 100))
    prereqs = []
    if K is not None and kp_id:
        try:
            prereqs = [p for p in K.hard_prerequisites(kp_id)]
        except Exception:
            prereqs = []
    weak_pre = [p for p in prereqs if _mastery(p["id"]) < 0.55]

    head = "别急，卡住说明这里正是你的提升点。"
    if weak_pre:
        p = weak_pre[0]
        return _say(head,
                    "我看了下，你的【%s】掌握度只有百分之%d，这题卡住多半是因为它。" % (p.get("name") or "先修知识", int(_mastery(p["id"]) * 100)),
                    "建议先回去补那一个，再回来做这题会轻松很多。",
                    "要我带你回去看看吗？")
    return _say(head,
                "我们退一步，先把题读懂：这道题给了什么条件，要你求什么？",
                "你能用自己的话说一遍题目吗？")


def _extract_answer(text, question):
    """从学生的口语里抽出真正的答案。

    学生不会只说「2 个」，会说「我算出来是 2 个」「答案应该是 B」「我觉得对」。
    这里按优先级抽出候选，交给 grading 逐个试判，任一命中即算对。
    """
    t = str(text or "").strip()
    if not t:
        return []
    qtype = (question or {}).get("type") or "single"
    options = (question or {}).get("options") or []
    candidates = []

    def add(x):
        x = str(x).strip()
        if x and x not in candidates:
            candidates.append(x)

    # 判断题
    if qtype == "judge":
        if re.search(r"(不对|不正确|错误|错)", t):
            add("错误")
        if re.search(r"(对|正确|没错)", t):
            add("正确")
        return candidates

    # 选择题：优先匹配选项原文（最可靠）
    for opt in options:
        if opt and opt in t:
            add(opt)
    # 选择题：说了字母编号 A/B/C/D
    m = re.search(r"([A-Da-d])\b|选\s*([A-Da-d])", t)
    if m:
        letter = (m.group(1) or m.group(2) or "").upper()
        idx = "ABCD".find(letter)
        if 0 <= idx < len(options):
            add(options[idx])
            add(letter)

    # 通用：整句原样（兼容标准写法直接提交）
    add(t)

    # 抽出其中的数字/算式片段（去掉"我算出来是""答案是"等口水话）
    cleaned = re.sub(
        r"(我算|算出|算得|得出|应该是|应该|答案|结果|等于|大概是|我觉得|我想|好像)",
        " ", t)
    cleaned = re.sub(r"^(是|为|有)\s*", "", cleaned.strip())
    # 带单位的答案：标准答案本身带单位时，把单位补回去再试
    units = set()
    for ans in (question or {}).get("answer") or []:
        m = re.search(r"\d\s*([^\d\s]+)$", str(ans))
        if m:
            units.add(m.group(1))
    bare = cleaned
    for u in ("个", "元", "度", "℃", "米", "厘米", "小时", "分钟", "千米", "克", "千克"):
        bare = bare.replace(u, " ")
    numbers = re.findall(r"[-+]?\d+(?:\.\d+)?(?:/\d+)?", bare)
    for piece in numbers:
        add(piece)
        for u in units:                      # 数字 + 标准答案里的单位
            add(piece + u)
            add(piece + " " + u)
    # 字母/代数式片段
    for piece in re.findall(r"[a-zA-Z][a-zA-Z0-9+\-*/^]*", bare):
        add(piece)
    # 去掉首尾标点后再试一次
    add(bare.strip(" ，。！？、,.!?"))
    return [c for c in candidates if c]


def _build_solution(session, question, correct):
    """生成「分步详解 + 重点知识点」的结构化讲解。

    输出 3 段，适合朗读：
      1) 结论（对/错 + 正确答案 + 为什么）
      2) 分步过程（把 explanation 拆成步骤，带序号）
      3) 重点要掌握（知识点名 + 易错点/标签）
    """
    q = question or {}
    exp = [str(x).strip() for x in (q.get("explanation") or []) if str(x).strip()]
    expected = _fmt_answer(q.get("answer") or [])
    kp_name = _kp_name(session.get("kp_id")) or ""
    qtype = {"single": "单选题", "fill": "填空题", "judge": "判断题", "short": "简答题"}.get(q.get("type"), "这道题")

    # ---- 第 1 段：结论 ----
    if correct:
        seg1 = "答对了！答案是 %s。" % expected
    else:
        seg1 = "这题答案是 %s，我们来看为什么。" % expected

    # ---- 第 2 段：分步过程 ----
    if exp:
        # 单条解析：拆成分句当步骤；多条：每条一步
        if len(exp) == 1:
            parts = [p.strip() for p in re.split(r"[。；;]", exp[0]) if p.strip()]
            steps = parts if len(parts) > 1 else [exp[0]]
        else:
            steps = exp
        numbered = "；".join("第%d步，%s" % (i + 1, _clean_item(s)) for i, s in enumerate(steps[:5]))
        seg2 = "解题过程：%s。" % numbered
    else:
        seg2 = "这道题没有现成的解析，我们可以从题干条件一步步推。"

    # ---- 第 3 段：重点要掌握 ----
    focus = []
    if kp_name:
        focus.append("核心知识点是「%s」" % kp_name)
    tags = q.get("tags") or []
    if isinstance(tags, str):
        tags = [t for t in re.split(r"[|,，、]", tags) if t.strip()]
    if isinstance(tags, list) and tags:
        clean_tags = [str(t).replace("|", " ").strip() for t in tags[:3] if str(t).strip()]
        if clean_tags:
            focus.append("涉及 %s" % "、".join(clean_tags))
    ef = q.get("error_focus")
    err_cn = {
        "concept_confusion": "容易弄混概念，注意区分相近的定义",
        "calculation_slip": "计算容易出错，注意每一步的运算",
        "careless_reading": "审题容易漏条件，读题时划出关键词",
        "strategy_error": "方法选择上容易走弯路，先判断题型再动手",
        "knowledge_gap": "这个点还没学过，需要先补基础",
    }.get(ef, "")
    if err_cn:
        focus.append(err_cn)
    # 选项对比（单选题特有）
    if q.get("type") == "single" and q.get("options"):
        focus.append("四个选项要逐个排除，别只看像对的")
    seg3 = ("重点掌握：" + "，".join(focus) + "。") if focus else "把这道题的思路记下来，下次遇到类似的就会了。"

    return [seg1, seg2, seg3]


def _explain_current(session):
    """学生要「详细讲讲」时，输出完整解题过程（不受提示层级限制）。"""
    q = _question(session.get("question_id"))
    if not q:
        return _say("我这边还没确定你在做哪道题，先在讲题区选一道，我再给你细讲。")
    session["hint_level"] = HINT_LEVELS
    parts = _build_solution(session, q, True)
    return _say(*parts)


def _reply_give_answer(session, question, answer_text):
    """学生说答案 → 判分。"""
    if not question:
        return _say("我这边还没确定你在做哪道题，你先在讲题区选一道题，我再帮你判。")
    q = {"type": question.get("type"), "options": question.get("options") or [],
         "answer": question.get("answer") or []}
    correct = False
    expected = list(question.get("answer") or [])
    if G is not None:
        # 口语里抽答案：逐个候选试判
        for cand in _extract_answer(answer_text, question):
            try:
                res = G.grade(q, [cand])
            except Exception:
                continue
            if res.get("correct"):
                correct = True
                expected = list(res.get("expected") or expected)
                break
    else:
        correct = any(str(answer_text).strip() in [str(a) for a in expected])

    # 入库：作答即更新掌握度与错题本
    if ST is not None:
        try:
            err = None if correct else (question.get("error_focus") or "concept_confusion")
            attr = None if correct else "main_not_mastered"
            ST.record_attempt(
                question_id=question.get("id"), kp_id=session.get("kp_id"),
                answer=[answer_text], correct=correct, seconds=0,
                error_type=err, attribution=attr, paper_id=None,
            )
            session["graded"] = True
        except Exception:
            session["graded"] = False

    if correct:
        session["hint_level"] = HINT_LEVELS
        # 答对也给出完整解题过程 + 重点，便于复习巩固
        parts = _build_solution(session, question, True)
        return _say(*parts)
    session["wrong_count"] = int(session.get("wrong_count") or 0) + 1
    # 答错：完整详解 + 针对性追问（定位卡点）
    parts = _build_solution(session, question, False)
    parts.append(_probe_wrong(session, question, answer_text))
    return _say(*parts)


def _reply_concept(session, text):
    """问概念：在知识点库里找。"""
    kp_id = session.get("kp_id")
    kp = _kp(kp_id) or {}
    # 先看当前知识点里有没有相关条目
    candidates = []
    if kp:
        for field in ("must_know", "confusions", "typical_types"):
            for item in kp.get(field) or []:
                candidates.append(str(item))
    keyword = _extract_keyword(text)
    best, best_score = None, 0
    for item in candidates:
        score = sum(1 for ch in keyword if ch in item) if keyword else 0
        if score > best_score:
            best, best_score = item, score
    if best and best_score >= 1:
        return _say("在【%s】里，这一条能回答你：" % (kp.get("name") or "这个知识点"),
                    _clean_item(best) + "。",
                    "还有不清楚的可以继续问。")
    must = kp.get("must_know") or []
    if must:
        return _say("这个点我们属于【%s】。" % (kp.get("name") or ""),
                    "核心是这条：%s。" % _clean_item(must[0]),
                    "你想问的是这条里的哪一部分？")
    return _say("这个问题很好，不过我们先把当前这道题弄明白。",
                "你先说说卡在哪一步？")


def _reply_next(session):
    """换一题。"""
    kp_id = session.get("kp_id")
    current = session.get("question_id")
    nq = None
    if K is not None and kp_id:
        try:
            qs = [x for x in (K.questions_for_kp(kp_id) or []) if x.get("id") != current]
            if qs:
                nq = qs[0]
        except Exception:
            nq = None
    if not nq:
        return _say("这个知识点的题我们都过了一遍了。",
                    "要不换一个知识点，或者回去看看知识点卡？")
    session["question_id"] = nq.get("id")
    session["hint_level"] = 0
    session["answer_requests"] = 0
    return _say("行，换一道。",
                "看这道：%s" % _stem_spoken(nq),
                "你先想想从哪儿下手，想好了说给我听。")


def _reply_confirm(session, question):
    kp = _kp(session.get("kp_id")) or {}
    must = kp.get("must_know") or []
    if session.get("hint_level", 0) < HINT_LEVELS and question:
        return _say("好，那就接着往下。",
                    "你把下一步算出来，我帮你看看对不对。")
    if must:
        return _say("那就好。", "这个知识点一句话总结：%s。" % _clean_item(must[0]),
                    "有兴趣的话，去做两道同类题巩固一下。")
    return _say("那我们继续。", "有新的问题随时问我。")


def _reply_chat(session, text, question):
    """兜底：学生说了别的话。"""
    t = (text or "").strip()
    if len(t) >= 6:
        # 学生说得比较具体，当作在描述自己的思路
        return _say("我听到了，你在说「%s」。" % t[:30],
                    "我们把它对到题目上来：这道题要你求的是什么？",
                    "你觉得你刚才那一步，离答案还差哪一步？")
    return _say("嗯，我在听。",
                "你可以问我「这题怎么想」「给我提示」，或者直接把算出来的答案说给我听。")


def _short(text, limit=46):
    """把长句截到自然停顿处，避免朗读时一口气念太长。"""
    s = str(text or "").strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    for sep in ("，", "；", "、", "。"):
        idx = cut.rfind(sep)
        if idx >= limit // 3:
            return cut[:idx]
    return cut


def _clean_item(text):
    """清理条目文本，去掉视觉括号与多余标点。"""
    s = str(text or "").strip()
    for ch in ("「", "」", "『", "』", "【", "】"):
        s = s.replace(ch, "")
    s = s.rstrip("。；，、： ")
    return s


def _stem_spoken(question):
    stem = (question or {}).get("stem") or ""
    stem = re.sub(r"（\s*）|\(\s*\)|_{2,}", "多少", stem)
    return stem.strip()


def _extract_keyword(text):
    t = (text or "")
    t = re.sub(r"(什么是|是什么|啥是|请问|我想知道|的|吗|呢|啊|？|\?|。)", "", t)
    return t.strip()


def _llm_enhance(session, intent, rule_reply, question):
    """用大模型润色规则引擎的回复（可选增强）。

    原则：
    - 规则引擎的骨架永远先生成（保证苏格拉底引导、不泄题等硬约束）；
    - 大模型只做措辞润色与补充，不得改变结论、不得直接给答案；
    - 大模型不可用 / 超时 / 异常 → 静默回落规则回复。
    """
    try:
        if not LLM or not LLM.available():
            return rule_reply
    except Exception:
        return rule_reply
    try:
        q_stem = ""
        if question:
            q_stem = str(question.get("stem") or "")[:300]
        kp_name = ""
        try:
            kp_name = _kp_name(session.get("kp_id"))
        except Exception:
            pass
        ctx_parts = []
        if kp_name:
            ctx_parts.append("当前知识点：%s" % kp_name)
        if q_stem:
            ctx_parts.append("当前题目：%s" % q_stem)
        if session.get("answer_requests"):
            ctx_parts.append("学生已 %d 次索要答案" % session.get("answer_requests", 0))
        context = "\n".join(ctx_parts)

        system = (
            "你是一位耐心的中学学习辅导助手，正在和一位学生对话。\n"
            "硬性规则：\n"
            "1) 学生没明确要答案时，绝对不能给出最终答案，只能给方向性提示；\n"
            "2) 用苏格拉底式提问引导 student 自己想出下一步；\n"
            "3) 回复控制在 1~3 句，适合朗读，句子短、不用 Markdown、不用列表；\n"
            "4) 语气亲切，像老师但不说教；\n"
            "5) 不要重复老师的原话，要更自然具体。\n"
            "下面给出的是老师骨架回复，请在此基础上润色成更自然的回复，"
            "保持结论一致，不要添加新结论。"
        )
        out = LLM.reply(system, rule_reply, context)
        if not out:
            return rule_reply
        out = _short(out, 120)
        if len(out) < 4:
            return rule_reply
        return out
    except Exception:
        return rule_reply


def _generate(session, intent, payload, question):
    """按意图分发到具体回复函数（可选经大模型润色）。"""
    reply = _generate_rule(session, intent, payload, question)
    # 只有"自由聊天/提问"类才润色：讲题对答案类必须保持规则原文（判分依赖）
    if intent in ("chat", "ask_concept", "express_stuck"):
        reply = _llm_enhance(session, intent, reply, question)
    return reply


def _generate_rule(session, intent, payload, question):
    """按意图分发到具体回复函数。"""
    if intent == "greet":
        return _reply_greet(session)
    if intent == "ask_hint":
        return _reply_hint(session, question)
    if intent == "ask_answer":
        return _reply_answer(session, question)
    if intent == "ask_explain":
        return _reply_explain(session, question)
    if intent == "express_stuck":
        return _reply_stuck(session, question)
    if intent == "ask_concept":
        return _reply_concept(session, payload.get("text") or "")
    if intent == "ask_next":
        return _reply_next(session)
    if intent == "confirm":
        return _reply_confirm(session, question)
    if intent == "give_answer":
        return _reply_give_answer(session, question, payload.get("answer") or "")
    return _reply_chat(session, payload.get("text") or "", question)


# ---------------------------------------------------------------------------
# 持久化
# ---------------------------------------------------------------------------
def _save(session):
    sid = session.get("session_id")
    if not sid:
        return
    _MEM[sid] = session
    if ST is None:
        return
    fn = getattr(ST, "save_al_session", None)
    if fn is None:
        return
    try:
        fn(sid, session)
    except Exception:
        pass


def _load(session_id):
    if not session_id:
        return None
    if session_id in _MEM:
        return _MEM[session_id]
    if ST is None:
        return None
    fn = getattr(ST, "get_al_session", None)
    if fn is None:
        return None
    try:
        row = fn(session_id)
    except Exception:
        return None
    if not row:
        return None
    data = row.get("state") if isinstance(row, dict) else None
    if isinstance(data, dict):
        _MEM[session_id] = data
        return data
    return None


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------
QUICK_ACTIONS = [
    {"key": "hint", "label": "给我提示", "intent": "ask_hint"},
    {"key": "explain", "label": "讲讲这题", "intent": "ask_explain"},
    {"key": "stuck", "label": "我卡住了", "intent": "express_stuck"},
    {"key": "answer", "label": "要答案", "intent": "ask_answer"},
    {"key": "next", "label": "换一题", "intent": "ask_next"},
]


def _session_view(session):
    q = _question(session.get("question_id"))
    kp = _kp(session.get("kp_id")) or {}
    return {
        "session_id": session.get("session_id"),
        "title": session.get("title"),
        "kp_id": session.get("kp_id"),
        "kp_name": kp.get("name") or session.get("kp_name") or "",
        "mastery": round(_mastery(session.get("kp_id")), 3),
        "status_cn": _status_cn(session.get("kp_id")),
        "question": {
            "id": (q or {}).get("id"),
            "type": (q or {}).get("type"),
            "stem": (q or {}).get("stem"),
            "options": (q or {}).get("options") or [],
            "difficulty": (q or {}).get("difficulty"),
        } if q else None,
        "messages": list(session.get("messages") or []),
        "hint_level": session.get("hint_level"),
        "turn_count": session.get("turn_count"),
        "question_ids": list(session.get("question_ids") or []),
        "q_index": int(session.get("q_index") or 0),
        "similar": list(session.get("similar") or []),
        "geo_svg": session.get("geo_svg"),
        "quick_actions": QUICK_ACTIONS,
    }


def start(kp_id=None, question_id=None):
    """开一段 AL 对话。返回 {session_id, greeting, ...}。"""
    if K is not None:
        try:
            if not kp_id and not question_id:
                kps = [k for k in K.all_kps() if K.questions_for_kp(k["id"])]
                kp_id = kps[0]["id"] if kps else None
        except Exception:
            pass
    session = _build_session(_new_sid(), kp_id=kp_id, question_id=question_id)
    greeting = _reply_greet(session)
    _push_message(session, "al", greeting, "greet")
    _save(session)
    out = _session_view(session)
    out["greeting"] = greeting
    return out


def say(session_id, text=None, choice=None):
    """学生说一句话。返回 {session_id, reply, intent, ...}。"""
    session = _load(session_id)
    if not session:
        raise ValueError("AL 会话不存在：%s" % session_id)

    question = _question(session.get("question_id"))

    if choice:
        intent = _CHOICE_INTENTS.get(choice, "chat")
        payload = {"text": text or ""}
        student_text = text or ""
    else:
        student_text = (text or "").strip()
        payload = {"text": student_text}
        intent, extra = detect_intent(student_text, question, session)
        payload.update(extra or {})

    if not student_text and not choice:
        raise ValueError("说点什么吧")

    _push_message(session, "student", student_text or ("[%s]" % choice), intent)

    try:
        reply_text = _generate(session, intent, payload, question)
    except Exception as e:  # 任何异常都退化为兜底回复，不能让学生卡死
        reply_text = _say("我这边刚刚卡了一下，你再说一遍好吗？", str(e)[:40])

    _push_message(session, "al", reply_text, intent)
    _save(session)

    # 答完后：附上同类题推荐 + 几何示意图
    try:
        session["similar"] = suggest_similar(session, question, limit=2)
    except Exception:
        session["similar"] = []
    try:
        if question:
            from . import geometry as GEO
            session["geo_svg"] = GEO.build_svg(question.get("stem") or "")
    except Exception:
        session["geo_svg"] = None
    _save(session)

    out = _session_view(session)
    out.update({
        "reply": reply_text,
        "intent": intent,
        "graded": session.get("graded"),
    })
    return out


def get(session_id):
    session = _load(session_id)
    if not session:
        return None
    return _session_view(session)


def reset(session_id):
    """清空对话历史，保留当前题目。"""
    session = _load(session_id)
    if not session:
        raise ValueError("AL 会话不存在：%s" % session_id)
    session["messages"] = []
    session["hint_level"] = 0
    session["answer_requests"] = 0
    session["wrong_count"] = 0
    greeting = _reply_greet(session)
    _push_message(session, "al", greeting, "greet")
    _save(session)
    out = _session_view(session)
    out["greeting"] = greeting
    return out


if __name__ == "__main__":  # 手工检查
    import json
    s = start()
    print(json.dumps(s, ensure_ascii=False, indent=2)[:800])
    for line in ("你好", "这题怎么做", "给我提示", "还是不会", "我算出来是 -4", "讲讲为什么"):
        r = say(s["session_id"], text=line)
        print("\n学生：%s\nAL（%s）：%s" % (line, r["intent"], r["reply"]))


def next_question(session_id):
    """切到该知识点的下一道题（按题型轮换，覆盖全部题目）。"""
    session = _load(session_id)
    if not session:
        raise ValueError("AL 会话不存在：%s" % session_id)
    qids = session.get("question_ids") or []
    if not qids:
        return {"ok": False, "message": "当前知识点没有题目"}
    idx = int(session.get("q_index") or 0) + 1
    if idx >= len(qids):
        idx = 0   # 循环回到第一题
    session["q_index"] = idx
    session["question_id"] = qids[idx]
    session["hint_level"] = 0
    session["answer_requests"] = 0
    session["wrong_count"] = 0
    q = _question(qids[idx])
    # 重置为「已答」状态，允许重新作答
    session["graded"] = None
    session.pop("answer_state", None)
    _push_message(session, "al", "换一题：%s" % (_stem_spoken(q)[:60] if q else ""), "next_question")
    _save(session)
    out = _session_view(session)
    out.update({"reply": _reply_next_question(session, q), "intent": "next_question"})
    return out


def _reply_next_question(session, question):
    """切题后的引导语。"""
    qids = session.get("question_ids") or []
    idx = int(session.get("q_index") or 0)
    total = len(qids)
    q = question or {}
    typ = {"single": "单选题", "fill": "填空题", "judge": "判断题", "short": "简答题"}.get(q.get("type"), "题目")
    stem = _stem_spoken(q)
    return _say(
        "第 %d 题，共 %d 题，%s。" % (idx + 1, total, typ),
        stem[:80],
        "先自己想一想，卡住了就告诉我「给点提示」。"
    )


# ---------------------------------------------------------------------------
# 答错追问：定位具体卡在哪一步
# ---------------------------------------------------------------------------
# 按 error_focus 给出「猜测性追问」，让学生只需确认/否认
_WRONG_PROBES = {
    "concept_confusion": [
        "你是不是把两个相近的概念弄混了？（比如把定义记成另一个的）",
        "你觉得是概念记不清，还是题目说的情形判断错了？",
    ],
    "calculation_slip": [
        "是不是中间某一步算错了？我们从第一步重新算一遍好吗？",
        "你算的时候有没有跳步？跳步最容易出错。",
    ],
    "careless_reading": [
        "题干里有没有你漏看的关键词？（比如「不正确」「至少」「除了」）",
        "你把题干再读一遍，找找有没有条件没用到？",
    ],
    "strategy_error": [
        "你选的方法是什么？会不会有更直接的入手点？",
        "这题是先分类再判断，还是一步步推？你觉得该用哪种？",
    ],
    "knowledge_gap": [
        "这个知识点你之前学过吗？如果没学过，我们可以先补一下基础。",
        "是不是这一步用到的公式/规则你还不熟？",
    ],
}


def _probe_wrong(session, question, answer_text):
    """答错后追问：给学生 2-3 个具体可能，让他确认卡点。"""
    q = question or {}
    ef = q.get("error_focus") or "concept_confusion"
    probes = _WRONG_PROBES.get(ef, _WRONG_PROBES["concept_confusion"])
    # 记录本次错题，供后续复盘
    session["last_wrong"] = {
        "question_id": q.get("id"),
        "error_focus": ef,
        "answer": str(answer_text or "")[:60],
    }
    return "你刚才是哪一步算岔了？我猜有两种可能：" + "；或者，" .join(probes[:2]) + "。告诉我哪种更像，我针对性再讲。"


# ---------------------------------------------------------------------------
# 同类题推荐：知识点内 + 跨知识点同标签
# ---------------------------------------------------------------------------
def suggest_similar(session, question, limit=2):
    """推荐同类题：同知识点优先（跳过已做的），不足时找同 tags 的题。"""
    if K is None:
        return []
    q = question or {}
    qid = q.get("id")
    kp_id = session.get("kp_id") or q.get("kp_id")
    picked = []
    seen = set([qid])

    # 1. 同知识点其他题
    try:
        for x in (K.questions_for_kp(kp_id) or []):
            if x.get("id") in seen:
                continue
            seen.add(x.get("id"))
            picked.append(x)
            if len(picked) >= limit:
                break
    except Exception:
        pass

    # 2. 不足则按 tags 跨知识点找
    if len(picked) < limit and q.get("tags"):
        want = set()
        tags = q.get("tags")
        if isinstance(tags, str):
            tags = re.split(r"[|,，、]", tags)
        for t in (tags or []):
            t = str(t).strip()
            if t:
                want.add(t)
        if want:
            try:
                for kp in K.all_kps():
                    if len(picked) >= limit:
                        break
                    if kp.get("id") == kp_id:
                        continue
                    for x in K.questions_for_kp(kp.get("id")):
                        if x.get("id") in seen:
                            continue
                        xt = x.get("tags")
                        if isinstance(xt, str):
                            xt = re.split(r"[|,，、]", xt)
                        if want & set(str(t).strip() for t in (xt or [])):
                            seen.add(x.get("id"))
                            picked.append(x)
                            if len(picked) >= limit:
                                break
            except Exception:
                pass

    out = []
    for x in picked:
        out.append({
            "id": x.get("id"),
            "kp_id": x.get("kp_id"),
            "type": x.get("type"),
            "stem": str(x.get("stem") or "")[:80],
            "difficulty": x.get("difficulty"),
        })
    return out
