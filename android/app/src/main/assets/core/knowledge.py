"""知识图谱与题库查询（仅标准库）。

数据源（source of truth，见 docs/DATA_SCHEMA.md）：
    data/knowledge_graph.json   # meta / books / knowledge_points（含 prerequisites）
    data/questions.json         # questions

设计要点：
- 懒加载 + mtime 检测：数据由其他流程并行生成，文件可能暂时缺失或仍在变化；
  任何缺失都优雅降级（空列表 / None），绝不让调用方崩溃；
- 对外返回浅拷贝：避免调用方（diagnosis / tutor / md_export）污染缓存；
- 通过环境变量 STUDY_DATA 或 set_data_dir() 可切换数据目录（自测用）。

对外接口见 task-1 契约：load/reload/kp/all_kps/question/questions_for_kp/
prerequisites/successors/chapter_list/books/book/validate/build_paper。
"""

from __future__ import annotations

import copy
import json
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRAPH_FILE = "knowledge_graph.json"
QUESTIONS_FILE = "questions.json"
KB_DIR = "kb"                # data/kb/*.json：按学科+册次拆分的题库，全量加载

_STATE = {
    "graph_path": None,   # 已加载的图谱文件绝对路径
    "q_path": None,       # 已加载的题库文件绝对路径
    "graph_mtime": None,  # 文件 mtime，用于热更新检测
    "q_mtime": None,
    "meta": {},
    "books": [],          # list[dict]
    "kps": {},            # id -> kp dict
    "kp_order": [],       # 保持文件顺序
    "by_chapter": {},     # chapter_no -> [kp_id]
    "by_book": {},        # book_id -> [kp_id]
    "questions": {},      # id -> question dict
    "q_order": [],
    "q_by_kp": {},        # kp_id -> [question]
    "succ": {},           # kp_id -> [{"id":..., "type":...}]
    "loaded": False,
}


# --------------------------------------------------------------------------
# 路径与加载
# --------------------------------------------------------------------------
def data_dir() -> Path:
    """数据目录：环境变量 STUDY_DATA 优先，否则 <项目根>/data。"""
    env = os.environ.get("STUDY_DATA")
    if env:
        return Path(env)
    return ROOT / "data"


def set_data_dir(path) -> None:
    """切换数据目录并立即重载（自测/多数据集场景）。"""
    os.environ["STUDY_DATA"] = str(path)
    reload()


def _read_json(path: Path):
    """读取 JSON；文件不存在/损坏都返回 None。"""
    try:
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _mtime(path: Path):
    try:
        return path.stat().st_mtime if path.exists() else None
    except OSError:
        return None


def _reset_state() -> None:
    _STATE.update({
        "graph_path": None, "q_path": None, "graph_mtime": None, "q_mtime": None,
        "meta": {}, "books": [], "kps": {}, "kp_order": [], "by_chapter": {},
        "by_book": {}, "questions": {}, "q_order": [], "q_by_kp": {}, "succ": {},
        "kb_files": [], "kb_signature": None, "checked_at": 0.0, "loaded": False,
    })


def _load_kps(doc) -> None:
    if not isinstance(doc, dict):
        return
    meta = doc.get("meta") or {}
    # 主图谱文件的 meta 优先；分册文件的 meta 只补充，不覆盖
    if not _STATE["meta"]:
        _STATE["meta"] = dict(meta)
    books = doc.get("books") or []
    # 分册文件可能只给 meta.subject/book_id，这里自动登记成册次
    if not books and meta.get("book_id"):
        books = [{
            "id": meta.get("book_id"),
            "name": meta.get("book_name") or meta.get("grade") or meta.get("book_id"),
            "grade": meta.get("grade") or "",
            "term": meta.get("term") or "",
            "subject": meta.get("subject") or "",
            "stage": meta.get("stage") or "",
        }]
    # 册次身份 = (学科, 册 id)：数学 5a 与语文 5a 必须分别登记
    known = {(b.get("subject") or "数学", b.get("id")) for b in _STATE["books"] if isinstance(b, dict)}
    for b in books:
        if not isinstance(b, dict) or not b.get("id"):
            continue
        subj = b.get("subject") or meta.get("subject") or "数学"
        if "subject" not in b:
            b = dict(b, subject=subj)
        if (subj, b["id"]) not in known:
            _STATE["books"].append(b)
            known.add((subj, b["id"]))
    kps = doc.get("knowledge_points") or []
    if not isinstance(kps, list):
        kps = []
    for raw in kps:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        item = copy.deepcopy(raw)
        item.setdefault("prerequisites", [])
        item.setdefault("book_id", "7a")
        item.setdefault("xining_exam_frequency", "mid")
        item.setdefault("mastery_threshold", 0.8)
        item.setdefault("subject", _STATE["meta"].get("subject") or "数学")
        item.setdefault("stage", _STATE["meta"].get("stage") or "初中")
        # 统一 chapter_no 为 int（容忍字符串数字）
        try:
            item["chapter_no"] = int(item.get("chapter_no") or 0)
        except (TypeError, ValueError):
            item["chapter_no"] = 0
        _STATE["kps"][item["id"]] = item
        _STATE["kp_order"].append(item["id"])
        # 章节索引必须带 subject + book_id：小学语文第 1 章和初中数学第 1 章不能混在一起
        ckey = (item.get("subject") or "", item.get("book_id") or "", item["chapter_no"])
        _STATE["by_chapter"].setdefault(ckey, []).append(item["id"])
        # 册次也是复合键：数学 5a / 语文 5a / 英语 5a 是三本不同的书
        bkey = (item.get("subject") or "", item.get("book_id") or "")
        _STATE["by_book"].setdefault(bkey, []).append(item["id"])
    # 反向边（后继）
    succ = {}
    for kid in _STATE["kp_order"]:
        for pre in _STATE["kps"][kid].get("prerequisites") or []:
            if not isinstance(pre, dict) or not pre.get("id"):
                continue
            etype = pre.get("type") if pre.get("type") in ("hard", "soft") else "hard"
            succ.setdefault(pre["id"], []).append({"id": kid, "type": etype})
    _STATE["succ"] = succ


def _load_questions(doc) -> None:
    if not isinstance(doc, dict):
        return
    questions = doc.get("questions") or []
    if not isinstance(questions, list):
        questions = []
    for raw in questions:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        item = copy.deepcopy(raw)
        item.setdefault("type", "single")
        item.setdefault("options", [])
        item.setdefault("answer", [])
        item.setdefault("explanation", [])
        item.setdefault("difficulty", 2)
        item.setdefault("is_diagnostic", False)
        item.setdefault("tags", [])
        try:
            item["difficulty"] = int(item.get("difficulty") or 2)
        except (TypeError, ValueError):
            item["difficulty"] = 2
        if not isinstance(item.get("answer"), list):
            item["answer"] = [item.get("answer")]
        _STATE["questions"][item["id"]] = item
        _STATE["q_order"].append(item["id"])
        _STATE["q_by_kp"].setdefault(item.get("kp_id"), []).append(item)


def _kb_files():
    """data/kb/*.json 下的所有分册题库文件（按文件名排序，保证加载顺序稳定）。"""
    d = data_dir() / KB_DIR
    if not d.is_dir():
        return []
    try:
        return sorted(p for p in d.glob("*.json") if p.is_file())
    except OSError:
        return []


def _do_load() -> None:
    _reset_state()
    d = data_dir()
    gpath, qpath = d / GRAPH_FILE, d / QUESTIONS_FILE

    # 1) 主图谱 + 主题库（向后兼容，单文件结构仍然有效）
    gm, qm = _mtime(gpath), _mtime(qpath)
    if gm is not None:
        _load_kps(_read_json(gpath))
        _STATE["graph_path"] = str(gpath)
        _STATE["graph_mtime"] = gm
    if qm is not None:
        _load_questions(_read_json(qpath))
        _STATE["q_path"] = str(qpath)
        _STATE["q_mtime"] = qm

    # 2) 分册题库：每个文件可同时含 knowledge_points 与 questions
    for path in _kb_files():
        doc = _read_json(path)
        if not isinstance(doc, dict):
            continue
        if doc.get("knowledge_points"):
            _load_kps(doc)
        if doc.get("questions"):
            _load_questions(doc)
        _STATE["kb_files"].append(str(path))

    _STATE["kb_signature"] = _kb_dir_signature(force=True)
    _STATE["checked_at"] = time.monotonic()
    _STATE["loaded"] = True


# 签名检查的最小间隔（秒）：批量导出上百张卡片时避免重复扫描目录。
# 显式调用 reload() 仍会立即生效，不受此间隔影响。
_KB_SIG_INTERVAL = 1.0

# 全局热重载检查的时间窗（秒）
_CHECK_INTERVAL = 1.0
_KB_SIG_CACHE = {"at": 0.0, "sig": None}


def _kb_dir_signature(force=False):
    """data/kb/ 目录的轻量签名：目录 mtime + 各分册文件的 mtime 聚合。

    用 scandir 一次遍历拿到全部文件名与 mtime，比 glob + is_file 快得多；
    目录 mtime 覆盖增删文件，文件 mtime 覆盖内容修改，两者合起来能可靠触发热重载。
    两次检查之间至少间隔 _KB_SIG_INTERVAL 秒，避免批量操作时反复扫描。
    """
    now = time.monotonic()
    if not force:
        cached = _KB_SIG_CACHE
        if cached["sig"] is not None and (now - cached["at"]) < _KB_SIG_INTERVAL:
            return cached["sig"]
    d = data_dir() / KB_DIR
    try:
        st = os.stat(d)
    except OSError:
        sig = (None, ())
        _KB_SIG_CACHE.update({"at": now, "sig": sig})
        return sig
    parts = []
    try:
        with os.scandir(d) as it:
            for entry in it:
                if not entry.name.endswith(".json"):
                    continue
                try:
                    parts.append((entry.name, entry.stat().st_mtime_ns))
                except OSError:
                    continue
    except OSError:
        parts = []
    parts.sort()
    sig = (st.st_mtime_ns, tuple(parts))
    _KB_SIG_CACHE.update({"at": now, "sig": sig})
    return sig


def _ensure() -> None:
    """确保已加载；数据文件变化时自动热重载。

    性能：全库 130 册时，每次查询都做文件系统检查会变成 O(查询次数 × 文件数)，
    导致 /api/overview 等接口耗时 2 秒以上。这里加统一的时间窗门控：
    窗口内直接返回（不做任何 stat），窗口外才检查目录签名与主文件 mtime。
    显式调用 reload() 仍然立即生效。
    """
    if not _STATE["loaded"]:
        _do_load()
        return
    now = time.monotonic()
    if now - _STATE.get("checked_at", 0.0) < _CHECK_INTERVAL:
        return
    _STATE["checked_at"] = now
    d = data_dir()
    gpath, qpath = d / GRAPH_FILE, d / QUESTIONS_FILE
    sig = _kb_dir_signature(force=True)
    kb_changed = sig != _STATE.get("kb_signature")
    if kb_changed or (_STATE["graph_path"] != str(gpath) or _STATE["q_path"] != str(qpath)
            or _STATE["graph_mtime"] != _mtime(gpath) or _STATE["q_mtime"] != _mtime(qpath)):
        _do_load()


def load() -> None:
    """加载数据（若已加载且文件未变则直接返回）。"""
    _ensure()


def reload() -> None:
    """强制重新读取数据文件。"""
    _do_load()


# --------------------------------------------------------------------------
# 知识点查询
# --------------------------------------------------------------------------
def kp(kp_id):
    """按 id 取知识点（浅拷贝）；不存在返回 None。"""
    _ensure()
    item = _STATE["kps"].get(kp_id)
    return dict(item) if item else None


def all_kps() -> list:
    """全部知识点，按数据文件顺序。"""
    _ensure()
    return [dict(_STATE["kps"][kid]) for kid in _STATE["kp_order"]]


def kp_ids() -> list:
    _ensure()
    return list(_STATE["kp_order"])


def kp_name(kp_id) -> str:
    item = kp(kp_id)
    return (item or {}).get("name") or str(kp_id)


def _edge_list(kp_id, edges) -> list:
    """把 [{id,type}] 变成 [{**kp, type}]；跳过悬空引用。"""
    out = []
    for edge in edges or []:
        if not isinstance(edge, dict):
            continue
        pre = kp(edge.get("id"))
        if not pre:
            continue
        etype = edge.get("type") if edge.get("type") in ("hard", "soft") else "hard"
        merged = dict(pre)
        merged["type"] = etype
        merged["prereq_id"] = edge.get("id")
        out.append(merged)
    return out


def prerequisites(kp_id) -> list:
    """直接先修（含 hard/soft 标记）；知识点不存在返回 []。"""
    item = kp(kp_id)
    if not item:
        return []
    return _edge_list(kp_id, item.get("prerequisites"))


def successors(kp_id) -> list:
    """直接后继（反向边），含 hard/soft 标记。"""
    _ensure()
    return _edge_list(kp_id, _STATE["succ"].get(kp_id) or [])


def hard_prerequisites(kp_id) -> list:
    return [e for e in prerequisites(kp_id) if e.get("type") == "hard"]


def hard_successors(kp_id) -> list:
    return [e for e in successors(kp_id) if e.get("type") == "hard"]


def prerequisites_chain(kp_id, depth=2) -> list:
    """沿 hard 先修边向上回溯到 depth 层，返回去重后的祖先知识点（不含自身）。"""
    seen, out, frontier = set(), [], [kp_id]
    for _ in range(max(0, int(depth))):
        nxt = []
        for cur in frontier:
            for edge in hard_prerequisites(cur):
                pid = edge["id"]
                if pid in seen or pid == kp_id:
                    continue
                seen.add(pid)
                item = dict(edge)
                out.append(item)
                nxt.append(pid)
        frontier = nxt
        if not frontier:
            break
    return out


def chapters(book_id=None, subject=None) -> list:
    """章节信息（按 chapter_no 升序），含 kp_count。

    book_id / subject 给了就只返回该册 / 该学科的章节。
    """
    _ensure()
    rows = []
    for ckey in sorted(_STATE["by_chapter"].keys(), key=lambda k: (k[1], k[2])):
        subj, bid, no = ckey
        if book_id and bid != book_id:
            continue
        if subject and subj != subject:
            continue
        ids = _STATE["by_chapter"][ckey]
        name = ""
        for kid in ids:
            name = _STATE["kps"][kid].get("chapter") or name
            if name:
                break
        rows.append({
            "chapter_no": no,
            "chapter": name,
            "kp_count": len(ids),
            "book_id": bid,
            "subject": subj,
        })
    return rows


def chapter_list() -> list:
    return chapters()


def chapter_kps(chapter_no, book_id=None, subject=None) -> list:
    """某章的题目列表。book_id 必给才不会跨册混淆（旧调用不传时按 chapter_no 全匹配）。"""
    _ensure()
    try:
        no = int(chapter_no)
    except (TypeError, ValueError):
        return []
    out = []
    for ckey, ids in _STATE["by_chapter"].items():
        subj, bid, cno = ckey
        if cno != no:
            continue
        if book_id and bid != book_id:
            continue
        if subject and subj != subject:
            continue
        out.extend(dict(_STATE["kps"][kid]) for kid in ids)
    return out


def books() -> list:
    _ensure()
    return [dict(b) for b in _STATE["books"]]


def book(book_id, subject=None):
    """册次信息；找不到但存在该册知识点时，给一个兜底 dict。"""
    _ensure()
    for item in _STATE["books"]:
        if item.get("id") != book_id:
            continue
        if subject and (item.get("subject") or "数学") != subject:
            continue
        return dict(item)
    if (subject or "", book_id) in _STATE["by_book"] or any(k[1] == book_id for k in _STATE["by_book"]):
        return {"id": book_id, "name": "", "grade": "", "term": "", "subject": subject or ""}
    return None


def book_kps(book_id, subject=None) -> list:
    """某册的知识点。给了 subject 就只取该学科那一本。"""
    _ensure()
    out = []
    for (subj, bid), ids in _STATE["by_book"].items():
        if bid != book_id:
            continue
        if subject and subj != subject:
            continue
        out.extend(dict(_STATE["kps"][kid]) for kid in ids)
    return out


def meta() -> dict:
    _ensure()
    return dict(_STATE["meta"] or {})


# --------------------------------------------------------------------------
# 题目查询
# --------------------------------------------------------------------------
def question(qid):
    """按 id 取题目（浅拷贝）；不存在返回 None。"""
    _ensure()
    item = _STATE["questions"].get(qid)
    return dict(item) if item else None


def all_questions() -> list:
    _ensure()
    return [dict(_STATE["questions"][qid]) for qid in _STATE["q_order"]]


def questions_for_kp(kp_id) -> list:
    """该知识点的全部题目，按难度升序、id 稳定排序。"""
    _ensure()
    items = [dict(q) for q in _STATE["q_by_kp"].get(kp_id, [])]
    items.sort(key=lambda q: (q.get("difficulty") or 2, str(q.get("id"))))
    return items


def question_count(kp_id=None) -> int:
    _ensure()
    if kp_id is None:
        return len(_STATE["q_order"])
    return len(_STATE["q_by_kp"].get(kp_id, []))


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------
def validate() -> list:
    """数据自检，返回问题描述列表（空列表表示通过）。"""
    _ensure()
    problems = []
    if not _STATE["kps"]:
        problems.append("知识图谱为空或 data/knowledge_graph.json 缺失")
    if not _STATE["questions"]:
        problems.append("题库为空或 data/questions.json 缺失")

    # 先修引用与边类型
    for kid in _STATE["kp_order"]:
        item = _STATE["kps"][kid]
        pres = item.get("prerequisites") or []
        if not isinstance(pres, list):
            problems.append("%s：prerequisites 不是列表" % kid)
            continue
        seen_pre = set()
        for pre in pres:
            if not isinstance(pre, dict) or not pre.get("id"):
                problems.append("%s：先修条目缺少 id" % kid)
                continue
            pid = pre["id"]
            if pid not in _STATE["kps"]:
                problems.append("%s：悬空先修引用 %s" % (kid, pid))
            if pid == kid:
                problems.append("%s：先修引用自身" % kid)
            if pre.get("type") not in ("hard", "soft"):
                problems.append("%s：先修 %s 的 type 非法（应为 hard/soft）" % (kid, pid))
            if pid in seen_pre:
                problems.append("%s：重复先修引用 %s" % (kid, pid))
            seen_pre.add(pid)
        for field in ("name", "chapter", "section"):
            if not item.get(field):
                problems.append("%s：缺少字段 %s" % (kid, field))
        # 多学科多学段后，各册章数不同（小学数学常 8-10 个单元），只校验范围合理
        cno = item.get("chapter_no")
        if not isinstance(cno, int) or cno < 1 or cno > 20:
            problems.append("%s：chapter_no 非法（%s，应为 1-20）" % (kid, cno))
        if item.get("xining_exam_frequency") not in ("high", "mid", "low"):
            problems.append("%s：xining_exam_frequency 非法" % kid)

    # 成环检测（hard+soft 全边）
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {kid: WHITE for kid in _STATE["kp_order"]}

    def dfs(node, stack):
        color[node] = GRAY
        for pre in _STATE["kps"][node].get("prerequisites") or []:
            pid = pre.get("id") if isinstance(pre, dict) else None
            if pid not in color:
                continue
            if color[pid] == GRAY:
                problems.append("先修边成环：%s -> %s" % (node, pid))
            elif color[pid] == WHITE:
                dfs(pid, stack + [pid])
        color[node] = BLACK

    for kid in _STATE["kp_order"]:
        if color[kid] == WHITE:
            dfs(kid, [kid])

    # 题库自检
    per_kp = {kid: 0 for kid in _STATE["kp_order"]}
    diag = {kid: 0 for kid in _STATE["kp_order"]}
    for qid in _STATE["q_order"]:
        q = _STATE["questions"][qid]
        kid = q.get("kp_id")
        if kid not in _STATE["kps"]:
            problems.append("%s：kp_id 悬空（%s）" % (qid, kid))
            continue
        per_kp[kid] += 1
        if q.get("is_diagnostic"):
            diag[kid] += 1
        qtype = q.get("type")
        if qtype not in ("single", "fill", "judge"):
            problems.append("%s：type 非法（%s）" % (qid, qtype))
        answers = q.get("answer")
        if not isinstance(answers, list) or not answers:
            problems.append("%s：缺少 answer" % qid)
        options = q.get("options") or []
        if qtype == "single":
            if len(options) != 4:
                problems.append("%s：single 题应为 4 个选项" % qid)
            if isinstance(answers, list) and len(answers) != 1:
                problems.append("%s：single 题 answer 应为 1 项" % qid)
            if isinstance(answers, list) and answers and answers[0] not in options:
                problems.append("%s：answer 不在 options 中" % qid)
        elif qtype == "judge":
            if list(options) != ["正确", "错误"]:
                problems.append("%s：judge 题 options 应为 [\"正确\",\"错误\"]" % qid)
            if isinstance(answers, list) and answers and answers[0] not in ("正确", "错误"):
                problems.append("%s：judge 答案应为 正确/错误" % qid)
        elif qtype == "fill":
            if options:
                problems.append("%s：fill 题不应有 options" % qid)
        if not isinstance(q.get("explanation"), list) or not q.get("explanation"):
            problems.append("%s：缺少 explanation" % qid)
        diff = q.get("difficulty")
        if not isinstance(diff, int) or not 1 <= diff <= 5:
            problems.append("%s：difficulty 应为 1-5 整数" % qid)

    for kid in _STATE["kp_order"]:
        if per_kp[kid] < 3:
            problems.append("%s：题量不足（%d 题，至少 3 题）" % (kid, per_kp[kid]))
        if diag[kid] < 1:
            problems.append("%s：缺少诊断题（is_diagnostic）" % kid)
    return problems


# --------------------------------------------------------------------------
# 组卷
# --------------------------------------------------------------------------
def _new_paper_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return "p_%s_%04d" % (stamp, random.randint(0, 9999))


def public_question(q) -> dict:
    """组卷下发用题目：不含 answer / explanation。"""
    item = q or {}
    return {
        "id": item.get("id"),
        "kp_id": item.get("kp_id"),
        "kp_name": kp_name(item.get("kp_id")),
        "type": item.get("type") or "single",
        "stem": item.get("stem") or "",
        "options": list(item.get("options") or []),
        "difficulty": item.get("difficulty") or 2,
        "is_diagnostic": bool(item.get("is_diagnostic")),
        "error_focus": item.get("error_focus"),
    }


def _pick_from_pool(pool, count, prefer_diagnostic=False, exclude_dup=True) -> list:
    """从题目池按难度升序尽量均匀取 count 道；优先诊断题。"""
    if count <= 0 or not pool:
        return []
    items = sorted(pool, key=lambda q: (q.get("difficulty") or 2, str(q.get("id"))))
    picked, used = [], set()

    if prefer_diagnostic:
        for q in items:
            if len(picked) >= count:
                break
            if q.get("is_diagnostic") and q["id"] not in used:
                picked.append(q)
                used.add(q["id"])

    # 轮流取不同难度段，避免全是难题或全是简单题
    buckets = {}
    for q in items:
        if exclude_dup and q["id"] in used:
            continue
        buckets.setdefault(q.get("difficulty") or 2, []).append(q)
    keys = sorted(buckets.keys())
    idx = 0
    while len(picked) < count:
        progressed = False
        for key in keys:
            bucket = buckets[key]
            if len(picked) >= count:
                break
            if bucket:
                picked.append(bucket.pop(0))
                progressed = True
        if not progressed:
            break
    return picked[:count]


def _chapter_cover_paper(kps, count, title) -> dict:
    """章测：覆盖本章全部知识点，每点至少 1 题，再用剩余额度补题。"""
    picked, extras = [], []
    for item in kps:
        qs = questions_for_kp(item["id"])
        if qs:
            picked.append(qs[0])
            extras.extend(qs[1:])
    remain = max(0, int(count) - len(picked))
    picked.extend(_pick_from_pool(extras, remain, prefer_diagnostic=True))
    return {"title": title, "questions": picked}


def build_paper(mode="kp", kp_id=None, chapter_no=None, book_id=None, count=5,
                question_id=None, subject=None) -> dict:
    """组卷。

    mode:
        single    单题练习（question_id 必填）：从知识点卡「做这题」直接进来
        kp        单知识点练习（kp_id 必填）
        chapter   章测：覆盖本章全部知识点，每点至少 1 题
        book      书测：全书覆盖 + 先修回溯题
        diagnose  先修诊断：沿 hard 先修边回溯组卷
    返回：{"paper_id","title","questions"}，questions 不含 answer/explanation。
    """
    _ensure()
    mode = (mode or "kp").strip().lower()
    if mode == "single":
        q = question(question_id)
        if not q:
            return {"paper_id": _new_paper_id(), "title": "单题练习", "questions": []}
        item = kp(q.get("kp_id")) or {}
        return {
            "paper_id": _new_paper_id(),
            "title": "单题练习 · %s" % (item.get("name") or ""),
            "questions": [public_question(q)],
        }
    # count 语义：>0 为题数上限；0 / None 表示「全部」（前端章测与书测传 0）
    try:
        count = int(count) if count is not None else 0
    except (TypeError, ValueError):
        count = 0
    if count <= 0:
        # 「全部」模式给一个足够大的上限，由各模式的覆盖逻辑决定实际题量
        count = 10 ** 6
    else:
        count = max(1, count)

    picked, title = [], "练习"

    if mode == "kp":
        item = kp(kp_id)
        # 从知识点反推册次与学科，避免兜底补题时混进其它学科
        if item:
            book_id = book_id or item.get("book_id")
            subject = subject or item.get("subject")
        pool = questions_for_kp(kp_id) if item else []
        picked = _pick_from_pool(pool, count, prefer_diagnostic=False)
        title = (item or {}).get("name") or "知识点练习"
    elif mode == "chapter":
        # 必须带上册次与学科，否则同名章节会跨学科串题
        kps = chapter_kps(chapter_no, book_id=book_id, subject=subject)
        if not kps and kp_id:
            item = kp(kp_id)
            if item:
                kps = chapter_kps(item.get("chapter_no"),
                                 book_id=item.get("book_id") or book_id,
                                 subject=item.get("subject") or subject)
        if kps:
            no = kps[0].get("chapter_no")
            chap_name = kps[0].get("chapter") or ""
            # 优先沿用数据里的章名（如「第二章 有理数的运算」→「第二章 章测」）
            short = chap_name.split(" ")[0] if chap_name else ""
            if short.startswith("第") and short.endswith("章"):
                title = short + " 章测"
            else:
                title = "第%s章 章测" % no
            picked = _chapter_cover_paper(kps, count, title)["questions"]
    elif mode == "book":
        kps = book_kps(book_id, subject=subject) or all_kps()
        info = book(book_id) or {}
        title = (info.get("name") or "全书") + " 书测"
        # 按章轮转，保证跨章覆盖；先修回溯题追加在末尾
        by_ch = {}
        for item in kps:
            by_ch.setdefault(item.get("chapter_no"), []).append(item)
        chosen, used = [], set()
        queues = {no: list(items) for no, items in sorted(by_ch.items())}
        while len(chosen) < count and any(queues.values()):
            for no in list(queues.keys()):
                if len(chosen) >= count:
                    break
                bucket = queues[no]
                while bucket:
                    item = bucket.pop(0)
                    qs = questions_for_kp(item["id"])
                    q = None
                    for cand in qs:
                        if cand["id"] not in used:
                            q = cand
                            break
                    if q:
                        chosen.append(q)
                        used.add(q["id"])
                        break
        # 先修回溯题：取 hard 先修链上的题
        if chosen:
            root_ids = [q["kp_id"] for q in chosen]
            chain_ids = []
            for rid in root_ids:
                for anc in prerequisites_chain(rid, depth=2):
                    if anc["id"] not in chain_ids and anc["id"] not in root_ids:
                        chain_ids.append(anc["id"])
            recall_pool = []
            for cid in chain_ids:
                recall_pool.extend([q for q in questions_for_kp(cid) if q["id"] not in used])
            chosen.extend(_pick_from_pool(recall_pool, min(2, max(1, count // 4))))
        picked = chosen
    elif mode == "diagnose":
        base = kp(kp_id) if kp_id else None
        ids = []
        if base:
            book_id = book_id or base.get("book_id")
            subject = subject or base.get("subject")
            ids.append(base["id"])
            for anc in prerequisites_chain(base["id"], depth=2):
                if anc["id"] not in ids:
                    ids.append(anc["id"])
        else:
            # 无指定知识点：取全书前若干知识点的先修链
            for item in all_kps()[:5]:
                if item["id"] not in ids:
                    ids.append(item["id"])
        pool = []
        for kid in ids:
            pool.extend(questions_for_kp(kid))
        # 先修诊断是「回溯排查」，题量固定在 8 题以内，不随 count=0 变成全书
        diag_count = min(count, 8) if count > 0 else 8
        picked = _pick_from_pool(pool, diag_count, prefer_diagnostic=True)
        title = "先修诊断" + ("：%s" % base["name"] if base else "")
    else:
        raise ValueError("未知的组卷模式：%s" % mode)

    # 兜底：题量不足时用同册同学科的题目补齐，保证有题可做。
    # 注意不能从全书补——否则「章测/书测」会混入其它学科的题目。
    if len(picked) < count:
        used = {q["id"] for q in picked}
        if book_id or subject:
            scope_kps = book_kps(book_id, subject=subject) if book_id else [
                k for k in all_kps() if not subject or k.get("subject") == subject
            ]
            spare = []
            for item in scope_kps:
                spare.extend(questions_for_kp(item["id"]))
            spare = [q for q in spare if q["id"] not in used]
        else:
            spare = [q for q in all_questions() if q["id"] not in used]
        picked.extend(_pick_from_pool(spare, count - len(picked)))

    return {
        "paper_id": _new_paper_id(),
        "title": title,
        "questions": [public_question(q) for q in picked],
    }


def stats() -> dict:
    """数据规模统计（供 /api/health 使用）。"""
    _ensure()
    return {
        "kp_count": len(_STATE["kp_order"]),
        "question_count": len(_STATE["q_order"]),
        "chapter_count": len(_STATE["by_chapter"]),
        "book_count": len(_STATE["books"]),
    }


def loaded_state() -> dict:
    """调试用：当前加载状态快照。"""
    return {
        "loaded": _STATE["loaded"],
        "graph_path": _STATE["graph_path"],
        "question_path": _STATE["q_path"],
        "data_dir": str(data_dir()),
        "kps": len(_STATE["kp_order"]),
        "questions": len(_STATE["q_order"]),
    }
