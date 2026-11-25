#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""全库数据自检（validate_data.py）。

数据已经按学科拆到 data/kb/<学科slug>_<册次>.json，本脚本对**全库**做校验：
  1. 册次目录（data/knowledge_graph.json 的 books）与实际文件一致；
  2. 知识点字段完整、id 唯一（含跨文件）、章节/学段/册次自洽；
  3. 题目字段完整、题型合法、答案在选项内、解析条数与长度达标；
  4. 每个知识点题量 >= 3 且含诊断题；
  5. 先修边：类型合法、无悬空引用、无自环、无重复、无环；
  6. 题库总量与题型分布（提示级）。

用法：
    python -X utf8 tests/validate_data.py          # 全库自检
    python -X utf8 tests/validate_data.py --quiet   # 只输出错误

退出码 0 表示全部通过，1 表示存在错误。
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
KB_DIR = os.path.join(DATA_DIR, "kb")
GRAPH_PATH = os.path.join(DATA_DIR, "knowledge_graph.json")
QUESTIONS_PATH = os.path.join(DATA_DIR, "questions.json")

ERROR_TYPES = {
    "concept_confusion", "calculation_slip", "careless_reading",
    "strategy_error", "knowledge_gap",
}
FREQ_VALUES = {"high", "mid", "low"}
EDGE_TYPES = {"hard", "soft"}

SLUG = {"数学": "math", "语文": "yuwen", "英语": "yingyu", "物理": "wuli",
        "化学": "huaxue", "生物": "shengwu", "历史": "lishi",
        "地理": "dili", "道德与法治": "daode"}
STAGE_CODE = {"小学": "p", "初中": "j", "高中": "s"}

REQUIRED_KP_FIELDS = [
    "id", "name", "subject", "stage", "grade", "book_id", "chapter_no",
    "chapter", "section", "prerequisites", "xining_exam_frequency",
    "xining_tag", "mastery_threshold", "must_know", "confusions",
    "typical_types", "mastery_signs",
]

errors = []   # 阻断性错误
warnings = [] # 提示性信息


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def load_json(path):
    if not os.path.exists(path):
        err("%s 不存在" % os.path.basename(path))
        return None
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        err("%s 含有 UTF-8 BOM，必须去掉" % os.path.basename(path))
        raw = raw[3:]
    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        err("%s 不是合法 UTF-8：%s" % (os.path.basename(path), exc))
    except ValueError as exc:
        err("%s 不是合法 JSON：%s" % (os.path.basename(path), exc))
    return None


# --------------------------------------------------------------------------
# 载入全库
# --------------------------------------------------------------------------
def load_all():
    """读入 data/kb/ 下所有分册文件，返回 [(文件名, doc)]。"""
    docs = []
    if not os.path.isdir(KB_DIR):
        err("data/kb/ 目录不存在")
        return docs
    for fn in sorted(os.listdir(KB_DIR)):
        if not fn.endswith(".json"):
            continue
        doc = load_json(os.path.join(KB_DIR, fn))
        if doc is None:
            continue
        docs.append((fn, doc))
    return docs


# --------------------------------------------------------------------------
# 册次目录
# --------------------------------------------------------------------------
def check_index(docs):
    """册次目录与实际分册文件是否一致。"""
    graph = load_json(GRAPH_PATH)
    if graph is None:
        return None
    for key in ("meta", "books"):
        if key not in graph:
            err("knowledge_graph.json 缺少顶层字段 %s" % key)
    if "meta" in graph:
        for key in ("subject", "stage", "curriculum_variant", "textbook",
                    "city", "version"):
            if key not in graph["meta"]:
                err("meta 缺少字段 %s" % key)
    if graph.get("meta", {}).get("curriculum_variant") != "pep2024":
        err("meta.curriculum_variant 应为 pep2024")

    # 实际有的册次
    actual = set()
    for fn, doc in docs:
        meta = doc.get("meta") or {}
        subject, bid = meta.get("subject"), meta.get("book_id")
        if subject and bid:
            actual.add((subject, bid))

    books = graph.get("books") or []
    listed = set()
    for b in books:
        if not isinstance(b, dict):
            err("books 里存在非对象条目")
            continue
        key = (b.get("subject"), b.get("id"))
        listed.add(key)
        for f in ("id", "name", "grade", "term", "stage", "subject"):
            if not b.get(f):
                err("册次目录条目缺字段 %s：%r" % (f, b))
        if b.get("subject") not in SLUG:
            err("册次目录里 subject 非法：%r" % b.get("subject"))

    for key in sorted(actual - listed):
        err("册次目录缺少 %s %s（已有分册文件但未登记）" % key)
    for key in sorted(listed - actual):
        err("册次目录多登记了 %s %s（没有对应分册文件）" % key)
    return graph


# --------------------------------------------------------------------------
# 知识点
# --------------------------------------------------------------------------
def check_kps(docs):
    by_id = {}
    owner = {}
    edges = []
    seen_edges = set()

    for fn, doc in docs:
        meta = doc.get("meta") or {}
        subject = meta.get("subject")
        bid = meta.get("book_id")
        slug = SLUG.get(subject)
        if slug is None:
            err("%s meta.subject 非法：%r" % (fn, subject))
            continue
        if not bid:
            err("%s meta.book_id 缺失" % fn)
            continue
        stage = meta.get("stage")
        code = STAGE_CODE.get(stage)
        if code is None:
            err("%s meta.stage 非法：%r" % (fn, stage))
            continue

        kps = doc.get("knowledge_points")
        if not isinstance(kps, list) or not kps:
            err("%s 没有知识点" % fn)
            continue

        # 文件名与 meta 必须一致
        expect_fn = "%s_%s.json" % (slug, bid)
        if fn != expect_fn:
            err("%s 文件名与 meta 不符，应为 %s" % (fn, expect_fn))

        pat = re.compile(r"^cnm_%s_%s_%s_(\d+)_(\d+)$" % (code, slug, re.escape(bid)))
        for kp in kps:
            kid = kp.get("id", "<无 id>")
            if kid in by_id:
                err("知识点 id 重复：%s（%s 与 %s）" % (kid, owner[kid], fn))
                continue
            by_id[kid] = kp
            owner[kid] = fn

            for field in REQUIRED_KP_FIELDS:
                if field not in kp:
                    err("%s 缺少字段 %s" % (kid, field))
            for field in ("name", "chapter", "section", "xining_tag",
                          "subject", "stage", "grade"):
                if not isinstance(kp.get(field), str) or not kp.get(field, "").strip():
                    err("%s 的 %s 不能为空" % (kid, field))
            if kp.get("subject") != subject:
                err("%s 的 subject 与 meta 不一致" % kid)
            if kp.get("stage") != stage:
                err("%s 的 stage 与 meta 不一致" % kid)
            if kp.get("book_id") != bid:
                err("%s 的 book_id 与 meta 不一致" % kid)

            m = pat.match(kid)
            if not m:
                err("知识点 id 不符合规范 cnm_<学段>_<学科>_<册次>_<章>_<序>：%s" % kid)
            else:
                if int(m.group(1)) != kp.get("chapter_no"):
                    err("%s 的 id 章节号与 chapter_no=%s 不一致"
                        % (kid, kp.get("chapter_no")))

            cno = kp.get("chapter_no")
            if not isinstance(cno, int) or isinstance(cno, bool) or cno < 1:
                err("%s 的 chapter_no 非法：%r" % (kid, cno))
            if kp.get("xining_exam_frequency") not in FREQ_VALUES:
                err("%s 的 xining_exam_frequency 取值非法：%r"
                    % (kid, kp.get("xining_exam_frequency")))
            thr = kp.get("mastery_threshold")
            if not isinstance(thr, (int, float)) or isinstance(thr, bool) or not 0 < thr <= 1:
                err("%s 的 mastery_threshold 必须是 (0,1] 内的数" % kid)

            # 下限是硬约束（内容不能太薄）；上限宽松——
            # 知识点粒度变细后 must_know 常有 6-9 条独立要点，截断会丢教学内容。
            for field, lo, hi in (("must_know", 3, 12), ("confusions", 2, 6),
                                  ("typical_types", 2, 6), ("mastery_signs", 2, 5)):
                vals = kp.get(field, [])
                if not isinstance(vals, list) or not (lo <= len(vals) <= hi):
                    err("%s 的 %s 条数应为 %d-%d，实际 %s"
                        % (kid, field, lo, hi,
                           len(vals) if isinstance(vals, list) else "非数组"))
                for item in vals if isinstance(vals, list) else []:
                    if not isinstance(item, str) or not item.strip():
                        err("%s 的 %s 存在空条目" % (kid, field))

            prereqs = kp.get("prerequisites")
            if not isinstance(prereqs, list):
                err("%s 的 prerequisites 必须是数组" % kid)
                continue
            for pre in prereqs:
                if not isinstance(pre, dict):
                    err("%s 的先修项必须是对象" % kid)
                    continue
                pid, ptype = pre.get("id"), pre.get("type")
                if pid is None or ptype is None:
                    err("%s 的先修项缺少 id 或 type" % kid)
                    continue
                if ptype not in EDGE_TYPES:
                    err("%s 的先修边类型非法：%r" % (kid, ptype))
                if pid == kid:
                    err("%s 存在自环先修边" % kid)
                key = (pid, kid, ptype)
                if key in seen_edges:
                    err("先修边重复：%s -> %s (%s)" % (pid, kid, ptype))
                seen_edges.add(key)
                edges.append((pid, kid, ptype))

    # 悬空先修引用（跨册引用在这里统一检查）
    for pid, cid, _t in edges:
        if pid not in by_id:
            err("先修引用悬空：%s -> %s" % (cid, pid))

    # 无环（DFS 染色，覆盖全部边，含 soft）
    color = {}

    # 先修边按来源聚合，避免每条边都全量扫描（O(n^2) -> O(n)）
    out_edges = defaultdict(list)
    for pid, cid, _ptype in edges:
        out_edges[pid].append(cid)

    def dfs(node, stack):
        color[node] = 1
        stack.append(node)
        for cid in out_edges.get(node, ()):
            if cid not in by_id:
                continue
            if color.get(cid) == 1:
                cycle = stack[stack.index(cid):] + [cid]
                err("先修边存在环：%s" % " -> ".join(cycle))
                return True
            if color.get(cid, 0) == 0:
                if dfs(cid, stack):
                    return True
        stack.pop()
        color[node] = 2
        return False

    for kid in by_id:
        if color.get(kid, 0) == 0:
            if dfs(kid, [kid]):
                break

    hard = sum(1 for e in edges if e[2] == "hard")
    return {"by_id": by_id, "owner": owner, "edges": edges,
            "hard": hard, "total": len(edges)}


# --------------------------------------------------------------------------
# 题目
# --------------------------------------------------------------------------
def check_questions(docs, by_id):
    qids = {}
    per_kp = defaultdict(list)
    all_q = []
    seen_q = set()

    for fn, doc in docs:
        qs = doc.get("questions")
        if not isinstance(qs, list) or not qs:
            err("%s 没有题目" % fn)
            continue
        for q in qs:
            qid = q.get("id", "<无 id>")
            if qid in seen_q:
                err("题目 id 重复：%s" % qid)
                continue
            seen_q.add(qid)
            qids[qid] = fn
            all_q.append(q)

            kp_id = q.get("kp_id")
            if kp_id not in by_id:
                err("题目 %s 的 kp_id 不存在：%r" % (qid, kp_id))
            else:
                per_kp[kp_id].append(q)

            qtype = q.get("type")
            options = q.get("options")
            answer = q.get("answer")
            if qtype not in ("single", "fill", "judge"):
                err("题目 %s 的 type 非法：%r" % (qid, qtype))
                continue
            if not isinstance(options, list) or not isinstance(answer, list):
                err("题目 %s 的 options/answer 必须是数组" % qid)
                continue
            if not answer:
                err("题目 %s 的 answer 不能为空" % qid)
            for a in answer:
                if not isinstance(a, str) or not a.strip():
                    err("题目 %s 的 answer 存在空值" % qid)

            if qtype == "single":
                if len(options) != 4:
                    err("单选 %s 必须有 4 个选项，实际 %d" % (qid, len(options)))
                if len(answer) != 1:
                    err("单选 %s 的 answer 必须恰好 1 项" % qid)
                if len(set(options)) != len(options):
                    err("单选 %s 的选项有重复" % qid)
                for a in answer:
                    if a not in options:
                        err("单选 %s 的 answer %r 不在 options 中" % (qid, a))
            elif qtype == "judge":
                if options != ["正确", "错误"]:
                    err("判断题 %s 的 options 必须是 [\"正确\",\"错误\"]" % qid)
                for a in answer:
                    if a not in ("正确", "错误"):
                        err("判断题 %s 的 answer 必须是「正确」或「错误」" % qid)
            else:  # fill
                if options:
                    err("填空 %s 的 options 必须为空数组" % qid)
                if len(answer) < 1:
                    err("填空 %s 的 answer 至少 1 项" % qid)

            diff = q.get("difficulty")
            if not isinstance(diff, int) or isinstance(diff, bool) or not 1 <= diff <= 5:
                err("题目 %s 的 difficulty 必须是 1-5 的整数：%r" % (qid, diff))
            if not isinstance(q.get("is_diagnostic"), bool):
                err("题目 %s 的 is_diagnostic 必须是布尔值" % qid)
            if q.get("error_focus") not in ERROR_TYPES:
                err("题目 %s 的 error_focus 非法：%r" % (qid, q.get("error_focus")))

            exp = q.get("explanation")
            if not isinstance(exp, list) or not 2 <= len(exp) <= 4:
                err("题目 %s 的 explanation 条数应为 2-4，实际 %s"
                    % (qid, len(exp) if isinstance(exp, list) else "非数组"))
            else:
                for idx, item in enumerate(exp):
                    if not isinstance(item, str) or not item.strip():
                        err("题目 %s 的 explanation 第 %d 条为空" % (qid, idx + 1))
                    elif len(item) > 60:
                        err("题目 %s 的 explanation 第 %d 条超过 60 字（%d 字）"
                            % (qid, idx + 1, len(item)))

            stem = q.get("stem")
            if not isinstance(stem, str) or not stem.strip():
                err("题目 %s 的 stem 不能为空" % qid)
            tags = q.get("tags")
            if not isinstance(tags, list):
                err("题目 %s 的 tags 必须是数组" % qid)

    # 每知识点题量与诊断题
    for kp_id in by_id:
        qs = per_kp.get(kp_id, [])
        if len(qs) < 3:
            err("知识点 %s 的题目不足 3 道（实际 %d）" % (kp_id, len(qs)))
        if not [q for q in qs if q.get("is_diagnostic") is True]:
            err("知识点 %s 缺少诊断题（is_diagnostic=true）" % kp_id)

    # 总量与分布
    n = len(all_q)
    if n < 90:
        err("题库总量应 >= 90，实际 %d" % n)
    if n:
        types = Counter(q.get("type") for q in all_q)
        dist = {t: types.get(t, 0) / n for t in ("single", "fill", "judge")}
        if not 0.48 <= dist["single"] <= 0.68:
            warn("single 占比 %.1f%%，偏离约 55%% 目标" % (dist["single"] * 100))
        if not 0.24 <= dist["fill"] <= 0.42:
            warn("fill 占比 %.1f%%，偏离约 35%% 目标" % (dist["fill"] * 100))
        if not 0.04 <= dist["judge"] <= 0.16:
            warn("judge 占比 %.1f%%，偏离约 10%% 目标" % (dist["judge"] * 100))

    diffs = Counter(q.get("difficulty") for q in all_q)
    return {"n": n, "types": Counter(q.get("type") for q in all_q),
            "diffs": diffs, "per_kp": per_kp, "questions": all_q}


# --------------------------------------------------------------------------
def main():
    quiet = "--quiet" in sys.argv
    docs = load_all()
    if not docs:
        print("data/kb/ 下没有分册题库文件")
        return 1

    check_index(docs)
    kp_info = check_kps(docs)
    q_info = check_questions(docs, kp_info["by_id"])

    if not quiet:
        print("=" * 56)
        print("全库数据自检报告")
        print("=" * 56)
        by_subject = Counter()
        for fn, doc in docs:
            by_subject[(doc.get("meta") or {}).get("subject")] += 1
        print("分册文件：%d 个" % len(docs))
        for subj, n in sorted(by_subject.items(), key=lambda x: -x[1]):
            print("  %-8s %2d 册" % (subj, n))
        print("知识点总数：%d" % len(kp_info["by_id"]))
        print("先修边总数：%d（hard %d 条，占 %.1f%%；soft %d 条）"
              % (kp_info["total"], kp_info["hard"],
                 kp_info["hard"] * 100.0 / max(kp_info["total"], 1),
                 kp_info["total"] - kp_info["hard"]))
        n = q_info["n"]
        print("题目总数：%d" % n)
        if n:
            t = q_info["types"]
            print("题型分布：single %d（%.1f%%）、fill %d（%.1f%%）、judge %d（%.1f%%）"
                  % (t.get("single", 0), t.get("single", 0) * 100.0 / n,
                     t.get("fill", 0), t.get("fill", 0) * 100.0 / n,
                     t.get("judge", 0), t.get("judge", 0) * 100.0 / n))
            d = q_info["diffs"]
            print("难度分布：1:%d 2:%d 3:%d 4:%d 5:%d"
                  % tuple(d.get(i, 0) for i in range(1, 6)))
            print("诊断题数量：%d"
                  % sum(1 for q in q_info["questions"] if q.get("is_diagnostic")))
            counts = [len(q_info["per_kp"].get(k, [])) for k in kp_info["by_id"]]
            if counts:
                print("单点题量：最少 %d、最多 %d" % (min(counts), max(counts)))
        print("-" * 56)

    if warnings:
        print("提示（%d 条）：" % len(warnings))
        for w in warnings:
            print("  [WARN] %s" % w)
    if errors:
        print("错误（%d 条）：" % len(errors))
        for e in errors:
            print("  [ERROR] %s" % e)
        print("自检未通过")
        return 1
    if not quiet:
        print("自检通过：所有规则校验无误")
    return 0


if __name__ == "__main__":
    sys.exit(main())
