# -*- coding: utf-8 -*-
"""Markdown 导出（md_export）：6 类文档写入 exports/<yyyymmdd-HHMMSS>/。

    kp_cards      知识点卡/<知识点名>.md   —— 每知识点一份
    mistakes      错题本.md               —— 按知识点聚类
    chapter_tests 章测卷_第N章.md          —— 每章一份
    book_test     书测卷_七上.md           —— 全书覆盖 + 先修回溯
    overview      掌握度总览.md            —— 表格 + 薄弱 TOP 3
    plan          学习计划.md              —— 今日 / 本周

约定（docs/CONTRACT.md 第 7 节）：
- YAML front-matter（title / type / date / tags）；
- wikilink 用 [[知识点名]]，Obsidian 可直接解析；
- 试卷答案统一放文末 <details> 折叠区；
- 全中文，路径不得越出 exports/。

对外接口：
    export(types, chapter_no=None, book_id="7a") -> {dir, files, preview}
    kp_card_markdown(kp_id) -> str          # 单张知识点卡（GET /api/kp/<id> 的 card_md）
    export_file(rel_path) -> str | None     # 读取已导出文件（限制在 exports/ 内）
"""

import os
import re
import time
from datetime import datetime

try:
    from . import knowledge as K
except Exception:  # pragma: no cover - 依赖缺失时降级
    K = None

try:
    from . import diagnosis as D
except Exception:  # pragma: no cover
    D = None

try:
    from . import store as ST
except Exception:  # pragma: no cover
    ST = None


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPORT_DIR = os.path.join(ROOT, "exports")

ALL_TYPES = ["kp_cards", "mistakes", "chapter_tests", "book_test", "overview", "plan"]

STATUS_CN = {"mastered": "已掌握", "consolidating": "待巩固", "weak": "薄弱", "untested": "未测"}
STATUS_ICON = {"mastered": "🟢", "consolidating": "🟡", "weak": "🔴", "untested": "⚪"}
# 考情频率的显示文案按学段区分：小学/初中是中考，高中是高考。
EXAM_CN = {"high": "中考高频", "mid": "中考中频", "low": "中考低频"}
EXAM_CN_HIGH = {"high": "高考高频", "mid": "高考中频", "low": "高考低频"}
EXAM_CN_PRIMARY = {"high": "小学高频", "mid": "小学中频", "low": "小学低频"}


def _exam_cn(freq, subject=None, stage=None):
    """按学段给出考情文案。"""
    st = stage or ""
    if st == "高中":
        return EXAM_CN_HIGH.get(freq, freq)
    if st == "小学":
        return EXAM_CN_PRIMARY.get(freq, freq)
    return EXAM_CN.get(freq, freq)
QUESTION_TYPE_CN = {"single": "选择", "judge": "判断", "fill": "填空"}
PREVIEW_LIMIT = 12          # preview 最多带多少个文件，避免响应过大
PREVIEW_CHARS = 4000        # 每个文件预览字数

_BAD_NAME = re.compile(r'[\\/:*?"<>|\r\n\t]')


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _today():
    return datetime.now().astimezone().strftime("%Y-%m-%d")


def _now_stamp():
    return time.strftime("%Y%m%d-%H%M%S")


def _safe_name(name, fallback="未命名"):
    """文件名安全化：去掉 Windows 非法字符与首尾点/空格。

    另外把名字里连续的点压成一个，避免出现 "either...or" 这类
    含 ".." 的文件名——既不美观，也可能被路径检查误判为穿越。
    """
    text = _BAD_NAME.sub("_", str(name or "")).strip().strip(".")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\.{2,}", ".", text)
    if not text or text in (".", ".."):
        text = fallback
    return text[:80]


def _q(value):
    """YAML 双引号字符串。"""
    text = str(value if value is not None else "")
    text = text.replace("\\", "\\\\").replace('"', '\\"')
    return '"%s"' % text


def _front_matter(title, doc_type, tags=None, extra=None):
    lines = ["---", "title: %s" % _q(title), "type: %s" % _q(doc_type),
             "date: %s" % _today(), "tags: [%s]" % ", ".join(_q(t) for t in (tags or []))]
    for key, value in (extra or {}).items():
        if key == "date":      # 已由上面统一写入，避免 front-matter 出现重复键
            continue
        if isinstance(value, (int, float)):
            lines.append("%s: %s" % (key, value))
        else:
            lines.append("%s: %s" % (key, _q(value)))
    lines.append("---")
    return "\n".join(lines)


def _pct(value):
    try:
        return int(round(float(value) * 100))
    except (TypeError, ValueError):
        return 0


def _status_cn(status):
    return STATUS_CN.get(status or "", status or "")


def _status_icon(status):
    return STATUS_ICON.get(status or "", "")


def _kp(kp_id):
    if K is None:
        return {}
    try:
        return K.kp(kp_id) or {}
    except Exception:
        return {}


def _books_meta():
    """所有册次 (subject, book_id) 列表——用于判断某个册次是否跨多学科。"""
    out = []
    if K is None:
        return out
    try:
        for b in (K.books() or []):
            if b.get("id"):
                out.append((b.get("subject") or "", b.get("id")))
    except Exception:
        pass
    return out

def _kps(book_id=None, subject=None):
    """知识点列表；给了 book_id / subject 就只返回该册（该学科）的。"""
    if K is None:
        return []
    try:
        if book_id:
            try:
                return list(K.book_kps(book_id, subject=subject) or [])
            except TypeError:
                pass
            try:
                return list(K.book_kps(book_id) or [])
            except Exception:
                pass
        return list(K.all_kps() or [])
    except Exception:
        return []


def _questions(kp_id):
    if K is None:
        return []
    try:
        return list(K.questions_for_kp(kp_id) or [])
    except Exception:
        return []


def _question(qid):
    if K is None:
        return {}
    try:
        return K.question(qid) or {}
    except Exception:
        return {}


def _prereqs(kp_id):
    if K is None:
        return []
    try:
        return list(K.prerequisites(kp_id) or [])
    except Exception:
        return []


def _successors(kp_id):
    if K is None:
        return []
    try:
        return list(K.successors(kp_id) or [])
    except Exception:
        return []


# --------------------------------------------------------------------------
# 作答数据缓存（导出上百张卡片时避免逐点查库）
# --------------------------------------------------------------------------
_CACHE_TOKEN = None
_KP_STATS_CACHE = {}


def _cache_token():
    """当前作答数据的版本标记：取数据库里最新一条作答的 id+时间。"""
    global _CACHE_TOKEN
    if _CACHE_TOKEN is not None:
        return _CACHE_TOKEN
    tok = None
    try:
        if D is not None:
            rows = D.store.list_attempts(kp_id=None, limit=1)
            if rows:
                tok = (rows[0].get("id"), rows[0].get("created_at"))
    except Exception:
        tok = None
    _CACHE_TOKEN = tok or ("empty",)
    return _CACHE_TOKEN


def _invalidate_cache():
    """作答数据变化后调用，下一次读取会重新拉取。"""
    global _CACHE_TOKEN
    _CACHE_TOKEN = None
    _KP_STATS_CACHE.clear()


def _cached_stats(kp_id):
    """批量取该知识点的统计（mastery/status），带缓存。"""
    token = _cache_token()
    key = (kp_id, token)
    hit = _KP_STATS_CACHE.get(key)
    if hit is not None:
        return hit
    stats = {"mastery": _mastery_raw(kp_id), "status": _status_raw(kp_id)}
    _KP_STATS_CACHE[key] = stats
    return stats


def _mastery_raw(kp_id):
    if D is not None:
        try:
            return float(D.mastery(kp_id))
        except Exception:
            pass
    return 0.35


def _status_raw(kp_id):
    if D is not None:
        try:
            return str(D.status(kp_id))
        except Exception:
            pass
    return "untested"


def _mastery(kp_id):
    if D is not None:
        try:
            return float(D.mastery(kp_id))
        except Exception:
            pass
    item = _kp(kp_id)
    for key in ("mastery", "mastery_before"):
        if key in item:
            try:
                return float(item[key])
            except (TypeError, ValueError):
                pass
    return 0.35


def _status(kp_id):
    if D is not None:
        try:
            return str(D.status(kp_id))
        except Exception:
            pass
    return "untested"


def _stats(kp_id):
    if D is not None:
        try:
            return D.kp_stats(kp_id) or {}
        except Exception:
            pass
    _st = _cached_stats(kp_id)
    return {"mastery": _st["mastery"], "status": _st["status"], "attempts": 0}


def _mistakes(kp_id=None):
    """错题本数据；诊断层缺失时返回空结构。"""
    if D is not None:
        try:
            return D.mistakes(kp_id=kp_id) or {"total": 0, "groups": []}
        except Exception:
            pass
    return {"total": 0, "groups": []}


def _overview():
    if D is not None:
        try:
            return D.overview() or {}
        except Exception:
            pass
    return {}


def _plan():
    if D is not None:
        try:
            return D.plan() or {}
        except Exception:
            pass
    return {"date": _today(), "today": [], "week": [], "note": ""}


def _weak_top3():
    if D is not None:
        try:
            return list(D.weak_ranking(limit=3) or [])
        except Exception:
            pass
    return []


def _book(book_id):
    if K is not None:
        try:
            return K.book(book_id) or {}
        except Exception:
            pass
    return {"id": book_id, "name": "七年级上册"}


def _book_short(book_id):
    """「七年级上册」→「七上」，用于书测文件名。"""
    info = _book(book_id)
    name = info.get("name") or ""
    grade = info.get("grade") or ""
    term = info.get("term") or ""
    if "七" in grade and "上" in term:
        return "七上"
    if "七" in name:
        return "七上"
    return _safe_name(name or book_id)


def _wikilink(kp_id):
    name = _kp(kp_id).get("name") or kp_id
    return "[[%s]]" % name


def _list_block(items):
    return "\n".join("- %s" % item for item in items)


def _explanation_block(explanation, indent="   "):
    rows = []
    for idx, line in enumerate(explanation or [], start=1):
        rows.append("%s%d. %s" % (indent, idx, str(line)))
    return "\n".join(rows)


def _answer_text(answer):
    if not answer:
        return "（无）"
    return "、".join(str(x) for x in answer)


# ---------------------------------------------------------------------------
# 知识点卡
# ---------------------------------------------------------------------------
def kp_card_markdown(kp_id):
    """单个知识点的卡片 Markdown（含 YAML front-matter、先修/后继 wikilink、掌握度）。"""
    item = _kp(kp_id)
    if not item:
        return ""
    name = item.get("name") or kp_id
    _st = _cached_stats(kp_id)
    mastery = _st["mastery"]
    status = _st["status"]
    chapter = item.get("chapter") or ""
    section = item.get("section") or ""
    exam = item.get("xining_exam_frequency") or "mid"

    fm = _front_matter(
        name, "知识点卡",
        tags=[item.get("subject") or "数学", item.get("grade") or "七年级上册", chapter],
        extra={
            "kp_id": kp_id,
            "chapter_no": item.get("chapter_no") or 0,
            "mastery": round(mastery, 3),
            "status": _status_cn(status),
            "exam_frequency": _exam_cn(exam, item.get("subject"), item.get("stage")),
        },
    )

    parts = [fm, "", "# %s" % name, ""]
    where = " · ".join(x for x in (chapter, section) if x)
    if where:
        parts.append("> %s" % where)
        parts.append("")
    parts.append("**当前掌握度**：%d%% %s %s ｜ 西宁考情：%s" % (
        _pct(mastery), _status_icon(status), _status_cn(status),
        item.get("xining_tag") or _exam_cn(exam, item.get("subject"), item.get("stage"))))
    threshold = item.get("mastery_threshold") or 0.8
    parts.append("")
    parts.append("**掌握阈值**：%d%%（达到后记为已掌握）" % _pct(threshold))
    parts.append("")

    blocks = [
        ("必须掌握（核心）", item.get("must_know") or []),
        ("易混点", item.get("confusions") or []),
        ("典型题型", item.get("typical_types") or []),
    ]
    for title, items in blocks:
        parts.append("## %s" % title)
        parts.append("")
        parts.append(_list_block(items) if items else "- （暂无，建议补充）")
        parts.append("")

    signs = item.get("mastery_signs") or []
    parts.append("## 掌握标志（可验证）")
    parts.append("")
    parts.append("\n".join("- [ ] %s" % s for s in signs) if signs else "- [ ] （暂无，建议补充）")
    parts.append("")

    pres = _prereqs(kp_id)
    succs = _successors(kp_id)
    parts.append("## 先修与后继")
    parts.append("")
    if pres:
        parts.append("**先修（先看懂这些）**：")
        parts.append("")
        for p in pres:
            kind = "必备" if p.get("type") == "hard" else "相关"
            parts.append("- %s（%s，掌握度 %d%%）" % (
                _wikilink(p.get("id")), kind, _pct(_mastery(p.get("id")))))
        parts.append("")
    else:
        parts.append("- 先修：无（本册起点）")
        parts.append("")
    if succs:
        parts.append("**后继（学完这里会用到）**：")
        parts.append("")
        for s in succs:
            kind = "必备" if s.get("type") == "hard" else "相关"
            parts.append("- %s（%s，掌握度 %d%%）" % (
                _wikilink(s.get("id")), kind, _pct(_mastery(s.get("id")))))
        parts.append("")
    else:
        parts.append("- 后继：无（本册终点）")
        parts.append("")

    qs = _questions(kp_id)
    parts.append("## 相关题目")
    parts.append("")
    if qs:
        for q in qs:
            tag = "（诊断题）" if q.get("is_diagnostic") else ""
            parts.append("- %s｜%s%s · 难度 %s" % (
                q.get("id"), q.get("stem") or "", tag, q.get("difficulty") or 2))
    else:
        parts.append("- （题库暂无该知识点题目）")
    parts.append("")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 错题本
# ---------------------------------------------------------------------------
def _mistakes_markdown():
    data = _mistakes()
    groups = data.get("groups") or []
    total = int(data.get("total") or 0)
    fm = _front_matter("错题本", "错题本", tags=["数学", "七年级上册", "错题复习"])
    parts = [fm, "", "# 错题本", ""]
    if not groups:
        parts.append("> 还没有错题记录。做完练习后，答错的题会自动按知识点聚类到这里。")
        parts.append("")
        return "\n".join(parts)
    parts.append("> 共 %d 道错题，分布在 %d 个知识点。按掌握度从低到高排列，先补薄弱。" % (total, len(groups)))
    parts.append(">")
    parts.append("> 复习方法：先遮住答案自己重做一遍，再对照解析找错因。")
    parts.append("")
    for group in groups:
        kid = group.get("kp_id")
        name = group.get("kp_name") or _kp(kid).get("name") or kid
        m = group.get("mastery", _mastery(kid))
        st = group.get("status") or _status(kid)
        items = group.get("items") or []
        parts.append("## %s（掌握度 %d%% %s，错 %d 题）" % (
            name, _pct(m), _status_icon(st) + _status_cn(st), len(items)))
        parts.append("")
        pres = _prereqs(kid)
        hard = [p for p in pres if p.get("type") == "hard"]
        if hard:
            parts.append("关联先修：%s" % "、".join(
                "%s（掌握度 %d%%）" % (_wikilink(p.get("id")), _pct(_mastery(p.get("id"))))
                for p in hard))
            parts.append("")
        for idx, it in enumerate(items, start=1):
            parts.append("### %d. %s" % (idx, it.get("stem") or "（题干缺失）"))
            parts.append("")
            parts.append("- 你的答案：%s" % _answer_text(it.get("your_answer")))
            parts.append("- 正确答案：%s" % _answer_text(it.get("expected")))
            err = it.get("error_type_cn") or "未归因"
            attr = it.get("attribution_cn") or ""
            parts.append("- 错因标签：%s%s" % (err, ("（" + attr + "）") if attr else ""))
            if it.get("is_diagnostic"):
                parts.append("- 诊断题：是（说明不是靠背步骤过的）")
            at = str(it.get("at") or "").replace("T", " ").replace("Z", " UTC")
            parts.append("- 原题编号：%s%s" % (it.get("question_id") or "-", (" ｜ 时间：" + at) if at else ""))
            exp = it.get("explanation") or []
            if exp:
                parts.append("- 解析：")
                parts.append(_explanation_block(exp))
            parts.append("")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 试卷（章测 / 书测）
# ---------------------------------------------------------------------------
def _section_pick(questions, used):
    """优先挑诊断题，其次难度低的，且不与已选重复。"""
    pool = [q for q in questions if q.get("id") not in used]
    if not pool:
        return None
    pool.sort(key=lambda q: (0 if q.get("is_diagnostic") else 1, q.get("difficulty") or 2, str(q.get("id"))))
    return pool[0]


def _paper_questions(kp_ids, used=None):
    """按知识点取题：每个知识点 1 道，返回题目 dict 列表。"""
    used = set(used or ())
    picked = []
    for kid in kp_ids:
        q = _section_pick(_questions(kid), used)
        if q is None:
            continue
        used.add(q["id"])
        picked.append(q)
    return picked


def _group_by_type(questions):
    order = ["single", "judge", "fill"]
    groups = {key: [] for key in order}
    for q in questions:
        qtype = q.get("type") if q.get("type") in groups else "single"
        groups[qtype].append(q)
    return [(key, groups[key]) for key in order if groups[key]]


def _paper_body(questions, answer_title="参考答案（折叠区）"):
    """试卷主体：题目 + 文末 <details> 折叠答案。"""
    parts = []
    no = 0
    for qtype, items in _group_by_type(questions):
        parts.append("## %s题" % QUESTION_TYPE_CN.get(qtype, "选择"))
        parts.append("")
        for q in items:
            no += 1
            parts.append("%d. %s" % (no, q.get("stem") or ""))
            options = q.get("options") or []
            if options and qtype != "fill":
                labels = "ABCD"
                opts = []
                for i, opt in enumerate(options):
                    label = labels[i] if i < len(labels) else str(i + 1)
                    opts.append("%s. %s" % (label, opt))
                parts.append("   " + "　".join(opts))
            parts.append("")
    parts.append("---")
    parts.append("")
    parts.append("## %s" % answer_title)
    parts.append("")
    parts.append("<details>")
    parts.append("<summary>点击展开答案与解析（先自己做一遍再看）</summary>")
    parts.append("")
    for idx, q in enumerate(questions, start=1):
        parts.append("**%d.** 答案：%s" % (idx, _answer_text(q.get("answer"))))
        parts.append("")
        exp = q.get("explanation") or []
        if exp:
            parts.append(_explanation_block(exp))
            parts.append("")
    parts.append("</details>")
    parts.append("")
    return "\n".join(parts)


def _paper_header(title, subtitle, meta_lines):
    fm = _front_matter(title, "试卷", tags=["数学", "七年级上册", "测试"])
    parts = [fm, "", "# %s" % title, ""]
    if subtitle:
        parts.append("> %s" % subtitle)
        parts.append("")
    for line in meta_lines:
        parts.append("- %s" % line)
    parts.append("")
    parts.append("> 建议：限时 40 分钟，先独立完成，再对照文末折叠答案。")
    parts.append("")
    parts.append("---")
    parts.append("")
    parts.append("")
    return "\n".join(parts)


CN_NUM = "零一二三四五六七八九十"


def _cn_num(n):
    """整数转中文数字（1-99），用于「第N章」这类标题。"""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    if n < 10:
        return CN_NUM[n]
    if n < 20:
        return "十" + (CN_NUM[n - 10] if n > 10 else "")
    if n < 100:
        return CN_NUM[n // 10] + "十" + (CN_NUM[n % 10] if n % 10 else "")
    return str(n)

def _chapter_paper_markdown(chapter_no, book_id=None, subject=None):
    chapter_kps = []
    if K is not None:
        try:
            # 必须带上 book_id / subject，否则会混入其它学科与册次的同号章节
            chapter_kps = list(K.chapter_kps(chapter_no, book_id=book_id,
                                              subject=subject) or [])
        except Exception:
            chapter_kps = []
    if not chapter_kps:
        return None
    chapter_name = chapter_kps[0].get("chapter") or ""
    # 章节短名统一用「第N章」：各册教材体例有「章」「单元」两种，
    # 统一后文件名与卷面标题一致，跨册导出时也不会重名。
    short = "第%s章" % _cn_num(chapter_no)
    ids = [k["id"] for k in chapter_kps]
    used = set()
    picked = _paper_questions(ids, used)
    # 跨小节综合题：再取 1–2 道不同小节的高难度题
    sections = {k.get("section") for k in chapter_kps if k.get("section")}
    if len(sections) >= 2:
        seen_stems = {(q.get("stem") or "").strip() for q in picked}
        extras = []
        for kid in ids:
            for q in _questions(kid):
                if q.get("id") in used or (q.get("difficulty") or 2) < 3:
                    continue
                stem_key = (q.get("stem") or "").strip()
                if stem_key in seen_stems:
                    continue
                seen_stems.add(stem_key)
                extras.append(q)
        extras.sort(key=lambda q: (-(q.get("difficulty") or 2), str(q.get("id"))))
        for q in extras[:2]:
            used.add(q["id"])
            picked.append(q)
    title = "章测卷_%s" % short
    subtitle = "覆盖本章 %d 个知识点，每个知识点至少 1 题，另含跨小节综合题。" % len(ids)
    body = _paper_body(picked)
    head = _paper_header(title, subtitle, [
        "章：%s" % chapter_name,
        "知识点数：%d" % len(ids),
        "题量：%d 题" % len(picked),
    ])
    return title, head + body


def _book_paper_markdown(book_id):
    kps = []
    if K is not None:
        try:
            kps = list(K.book_kps(book_id) or [])
        except Exception:
            kps = []
    if not kps:
        kps = _kps()
    if not kps:
        return None
    used = set()
    picked = _paper_questions([k["id"] for k in kps], used)
    # 先修回溯题：从已选题的 hard 先修链上再取 2 道
    chain_ids = []
    for q in list(picked):
        kid = q.get("kp_id")
        if K is not None:
            try:
                for anc in K.prerequisites_chain(kid, depth=2):
                    aid = anc.get("id")
                    if aid and aid not in chain_ids:
                        chain_ids.append(aid)
            except Exception:
                pass
    recall = []
    for aid in chain_ids:
        for q in _questions(aid):
            if q.get("id") not in used:
                used.add(q["id"])
                recall.append(q)
                break
        if len(recall) >= 2:
            break
    questions = picked + recall
    short = _book_short(book_id)
    title = "书测卷 · %s" % short
    subtitle = "覆盖全书 %d 个知识点，每点至少 1 题，末尾附先修回溯题。" % len(kps)
    head = _paper_header(title, subtitle, [
        "册次：%s（%s）" % (_book(book_id).get("name") or "七年级上册", book_id),
        "知识点数：%d" % len(kps),
        "题量：%d 题（含先修回溯题 %d 道）" % (len(questions), len(recall)),
    ])
    body = _paper_body(questions)
    return title, head + body


# ---------------------------------------------------------------------------
# 掌握度总览
# ---------------------------------------------------------------------------
def _overview_markdown(book_id="7a"):
    ov = _overview()
    stats = ov.get("stats") or {}
    chapters = ov.get("by_chapter") or []
    top3 = _weak_top3()
    fm = _front_matter("掌握度总览", "总览", tags=["数学", "七年级上册", "掌握度"],
                       extra={"book_id": book_id})
    parts = [fm, "", "# 掌握度总览", ""]
    book_name = (ov.get("book") or {}).get("name") or _book(book_id).get("name") or "七年级上册"
    parts.append("> 册次：%s ｜ 生成日期：%s" % (book_name, _today()))
    parts.append("")

    parts.append("## 一、总体情况")
    parts.append("")
    parts.append("| 指标 | 数值 |")
    parts.append("|---|---|")
    parts.append("| 知识点总数 | %s |" % stats.get("kp_total", len(_kps())))
    parts.append("| 🟢 已掌握 | %s |" % stats.get("mastered", 0))
    parts.append("| 🟡 待巩固 | %s |" % stats.get("consolidating", 0))
    parts.append("| 🔴 薄弱 | %s |" % stats.get("weak", 0))
    parts.append("| ⚪ 未测 | %s |" % stats.get("untested", 0))
    parts.append("| 累计作答 | %s 次 |" % stats.get("attempts", 0))
    parts.append("| 总正确率 | %d%% |" % _pct(stats.get("accuracy", 0)))
    parts.append("")

    parts.append("## 二、各章掌握度")
    parts.append("")
    parts.append("| 章 | 知识点数 | 平均掌握度 | 薄弱数 |")
    parts.append("|---|---|---|---|")
    for ch in chapters:
        parts.append("| %s | %s | %d%% | %s |" % (
            ch.get("chapter") or ("第%s章" % ch.get("chapter_no")),
            ch.get("kp_total", 0), _pct(ch.get("avg_mastery", 0)), ch.get("weak_count", 0)))
    parts.append("")

    parts.append("## 三、知识点明细")
    parts.append("")
    parts.append("| 知识点 | 章 | 掌握度 | 状态 | 错题数 | 先修健康度 |")
    parts.append("|---|---|---|---|---|---|")
    mistake_counts = {}
    for group in (_mistakes().get("groups") or []):
        mistake_counts[group.get("kp_id")] = len(group.get("items") or [])
    for item in _kps():
        kid = item["id"]
        st = _stats(kid)
        status = st.get("status") or _status(kid)
        health = st.get("prereq_health")
        health_txt = ("%d%%" % _pct(health)) if health is not None else "—"
        chapter_short = (item.get("chapter") or "").split(" ")[0] or "—"
        parts.append("| %s | %s | %d%% | %s %s | %s | %s |" % (
            _wikilink(kid), chapter_short,
            _pct(st.get("mastery", _mastery(kid))),
            _status_icon(status), _status_cn(status),
            mistake_counts.get(kid, 0), health_txt))
    parts.append("")

    parts.append("## 四、薄弱点 TOP 3 学习顺序")
    parts.append("")
    if top3:
        parts.append("> 优先顺序：先补地基（先修），再攻当前。")
        parts.append("")
        for idx, item in enumerate(top3, start=1):
            kid = item.get("kp_id")
            kind = "先补先修" if item.get("recommend") == "fix_prerequisite" else "主攻当前"
            parts.append("%d. %s（掌握度 %d%%，薄弱分 %.2f，%s）" % (
                idx, item.get("name") or _kp(kid).get("name") or kid,
                _pct(item.get("mastery", 0)), float(item.get("weak_score") or 0), kind))
            parts.append("   - 原因：%s" % (item.get("reason") or "当前掌握不牢"))
            pres = [p for p in _prereqs(kid) if p.get("type") == "hard"]
            if pres:
                parts.append("   - 先修：%s" % "、".join(
                    "%s（掌握度 %d%%）" % (_wikilink(p.get("id")), _pct(_mastery(p.get("id"))))
                    for p in pres[:2]))
            parts.append("   - 建议：回看知识点卡 + 做诊断题，目标正确率 75% 以上。")
        parts.append("")
    else:
        parts.append("> 暂无薄弱点数据：先完成一次诊断练习，系统会自动排出 TOP 3。")
        parts.append("")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 学习计划
# ---------------------------------------------------------------------------
def _plan_markdown():
    data = _plan()
    today = data.get("today") or []
    week = data.get("week") or []
    fm = _front_matter("学习计划", "学习计划", tags=["数学", "七年级上册", "计划"],
                       extra={"date": data.get("date") or _today()})
    parts = [fm, "", "# 学习计划 · %s" % (data.get("date") or _today()), ""]
    parts.append("> %s" % (data.get("note") or "先补地基，再攻当前。"))
    parts.append("")

    parts.append("## 一、今日行动")
    parts.append("")
    if today:
        for item in today:
            kind = item.get("kind") or "fix_current"
            kind_cn = {"fix_prerequisite": "补先修", "fix_current": "攻当前", "learn": "新学"}.get(kind, kind)
            parts.append("### %s. 【%s】%s" % (
                item.get("order") or 1, kind_cn, item.get("kp_name") or item.get("kp_id")))
            parts.append("")
            if item.get("reason"):
                parts.append("- 为什么先做这个：%s" % item.get("reason"))
            for action in (item.get("actions") or []):
                parts.append("- %s" % action)
            parts.append("- 目标正确率：%d%%" % _pct(item.get("target_accuracy", 0.75)))
            parts.append("- 预期掌握度：%d%%" % _pct(item.get("expected_mastery", 0)))
            parts.append("- 预计用时：%s 分钟" % (item.get("minutes") or 20))
            parts.append("")
    else:
        parts.append("> 暂无今日任务：先做一次诊断练习（练习页 → 先修诊断），系统会自动生成今日计划。")
        parts.append("")

    parts.append("## 二、本周安排")
    parts.append("")
    if week:
        parts.append("| 日期 | 星期 | 重点 | 知识点 |")
        parts.append("|---|---|---|---|")
        for day in week:
            ids = day.get("kp_ids") or []
            names = "、".join(_kp(kid).get("name") or kid for kid in ids) or "复盘错题"
            parts.append("| %s | %s | %s | %s |" % (
                day.get("date") or "—", day.get("day") or "—", day.get("focus") or "复盘", names))
        parts.append("")
    else:
        parts.append("> 暂无本周安排。")
        parts.append("")

    parts.append("## 三、执行建议")
    parts.append("")
    parts.append("- 每次学习 20–25 分钟，中间休息 5 分钟，避免疲劳刷题。")
    parts.append("- 先看知识点卡的「易混点」，再做诊断题，最后做同类题巩固。")
    parts.append("- 错题当天归档，隔 1 天、3 天各回看一次，掌握度提升最明显。")
    parts.append("")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 写盘
# ---------------------------------------------------------------------------
def _new_export_dir():
    os.makedirs(EXPORT_DIR, exist_ok=True)
    stamp = _now_stamp()
    target = os.path.join(EXPORT_DIR, stamp)
    seq = 1
    while os.path.exists(target):
        target = os.path.join(EXPORT_DIR, "%s-%d" % (stamp, seq))
        seq += 1
    os.makedirs(target, exist_ok=True)
    return target, os.path.basename(target)


def _write(target, rel_path, text):
    """写文件并返回 {path,title,size}。路径限制在导出目录内。"""
    rel_norm = rel_path.replace("\\", "/").lstrip("/")
    full = os.path.abspath(os.path.join(target, rel_norm))
    base = os.path.abspath(target)
    if not (full == base or full.startswith(base + os.sep)):
        raise ValueError("非法导出路径：%s" % rel_path)
    parent = os.path.dirname(full)
    if parent:
        os.makedirs(parent, exist_ok=True)
    data = text.encode("utf-8")
    with open(full, "wb") as f:
        f.write(data)
    title = os.path.splitext(os.path.basename(full))[0]
    return {"path": rel_norm, "title": title, "size": len(data)}


def export(types=None, chapter_no=None, book_id="7a", subject=None):
    """导出 Markdown 文档。

    参数：
        types: 文档类型列表，见 ALL_TYPES；空 / None 表示全部。
        chapter_no: 章测卷的章号；不传则导出全部章（每章一份）。
        book_id: 册次，默认 "7a"（七年级上册）。
    返回：
        {"dir": "exports/20261123-171500", "files": [{"path","title","size"}],
         "preview": [{"path","content"}]}
    """
    wanted = [str(t).strip() for t in (types or []) if str(t).strip()]
    if not wanted:
        wanted = list(ALL_TYPES)
    wanted = [t for t in wanted if t in ALL_TYPES]

    target, dir_name = _new_export_dir()
    files, preview = [], []

    def add(rel_path, text):
        if not text:
            return
        info = _write(target, rel_path, text)
        files.append(info)
        if len(preview) < PREVIEW_LIMIT:
            preview.append({"path": info["path"], "content": text[:PREVIEW_CHARS]})

    if "kp_cards" in wanted:
        # 只导出当前「学科 + 册次」的知识点卡，否则一次导出会带出全库 1300+ 张
        # 未指定学科时，同名册次（如 7a）会横跨 8 个学科，文件名需带学科前缀避免互相覆盖。
        multi = not subject and len({s for (s, b) in _books_meta() if b == book_id}) > 1
        for item in _kps(book_id=book_id, subject=subject):
            kid = item.get("id")
            name = _safe_name(item.get("name") or kid)
            if multi:
                name = "%s·%s" % (_safe_name(item.get("subject") or ""), name)
            add("知识点卡/%s.md" % name, kp_card_markdown(kid))

    if "mistakes" in wanted:
        add("错题本.md", _mistakes_markdown())

    if "chapter_tests" in wanted:
        chapter_nos = []
        if chapter_no is not None:
            try:
                chapter_nos = [int(chapter_no)]
            except (TypeError, ValueError):
                chapter_nos = []
        if not chapter_nos:
            if K is not None:
                try:
                    kps = K.book_kps(book_id, subject=subject) if subject else K.book_kps(book_id)
                    chapter_nos = sorted({k.get("chapter_no") for k in kps if k.get("chapter_no")})
                except Exception:
                    chapter_nos = []
            if not chapter_nos:
                chapter_nos = sorted({k.get("chapter_no") for k in _kps() if k.get("chapter_no")})
        for no in chapter_nos:
            got = _chapter_paper_markdown(no, book_id=book_id, subject=subject)
            if got:
                title, text = got
                add("%s.md" % _safe_name(title), text)

    if "book_test" in wanted:
        got = _book_paper_markdown(book_id)
        if got:
            title, text = got
            add("书测卷_%s.md" % _book_short(book_id), text)

    if "overview" in wanted:
        add("掌握度总览.md", _overview_markdown(book_id))

    if "plan" in wanted:
        add("学习计划.md", _plan_markdown())

    return {
        "dir": "exports/" + dir_name,
        "files": files,
        "preview": preview,
        "count": len(files),
        "types": wanted,
        "book_id": book_id,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def export_file(rel_path):
    """读取已导出的单个文件（限制在 exports/ 内，防目录穿越）。"""
    base = os.path.abspath(EXPORT_DIR)
    target = os.path.abspath(os.path.join(base, str(rel_path or "").replace("\\", "/")))
    if not (target == base or target.startswith(base + os.sep)) or not os.path.isfile(target):
        return None
    with open(target, "r", encoding="utf-8") as f:
        return f.read()


def list_export_dirs():
    """列出 exports/ 下的历史导出目录（新→旧）。"""
    if not os.path.isdir(EXPORT_DIR):
        return []
    names = []
    for name in os.listdir(EXPORT_DIR):
        full = os.path.join(EXPORT_DIR, name)
        if os.path.isdir(full):
            names.append(name)
    names.sort(reverse=True)
    return names


if __name__ == "__main__":  # 手工导出：python -m core.md_export
    result = export(ALL_TYPES)
    print("导出目录：%s（%d 个文件）" % (result["dir"], len(result["files"])))
    for f in result["files"][:10]:
        print("  -", f["path"], f["size"], "字节")
