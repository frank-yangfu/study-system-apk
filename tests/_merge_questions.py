# -*- coding: utf-8 -*-
"""合并分片题库 → data/questions.json，并做全量质量校验。

用法：python tests/_merge_questions.py [--dry]
校验不通过时退出码 1，且不覆盖原文件（除非 --force）。
"""
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
PARTS = ["_ch1.json", "_ch2.json", "_ch3.json", "_ch4_5.json", "_ch6.json"]

BANNED = re.compile(r"^下列(说法|计算|各式|各组|方程|变形|几何体|各对数|各数中)")
CJK = re.compile(r"[\u4e00-\u9fff]")


def load_parts():
    qs, errors = [], []
    for name in PARTS:
        path = os.path.join(DATA, name)
        if not os.path.isfile(path):
            errors.append("缺少分片文件：%s" % name)
            continue
        try:
            with io.open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except Exception as e:
            errors.append("%s 不是合法 JSON：%s" % (name, e))
            continue
        part = doc.get("questions") or []
        print("  %-16s %3d 题" % (name, len(part)))
        qs.extend(part)
    return qs, errors


def validate(qs):
    errors, warns = [], []
    graph_path = os.path.join(DATA, "knowledge_graph.json")
    with io.open(graph_path, encoding="utf-8") as f:
        graph = json.load(f)
    kps = {k["id"]: k for k in graph["knowledge_points"]}

    seen_ids = set()
    by_kp = {}
    for q in qs:
        qid = q.get("id")
        if not qid:
            errors.append("题目缺 id")
            continue
        if qid in seen_ids:
            errors.append("id 重复：%s" % qid)
        seen_ids.add(qid)
        kp_id = q.get("kp_id")
        if kp_id not in kps:
            errors.append("%s 的 kp_id 不存在：%s" % (qid, kp_id))
            continue
        by_kp.setdefault(kp_id, []).append(q)

        stem = (q.get("stem") or "").strip()
        if not stem:
            errors.append("%s 题干为空" % qid)
            continue
        if BANNED.match(stem):
            errors.append("%s 题干是空壳式（%s）" % (qid, stem[:20]))
        # 数学题里数字与字母也是「有效信息」，不能只数汉字
        meaningful = len(re.findall(r"[\u4e00-\u9fff0-9a-zA-Z%°.+\-*/=<>]", stem))
        han = len(CJK.findall(stem))
        if meaningful < 14 or han < 5:
            errors.append("%s 题干过短（有效字符 %d / 汉字 %d）：%s" % (qid, meaningful, han, stem))
        if not re.search(r"\d|[a-zA-Z]", stem):
            errors.append("%s 题干不含具体数字或字母条件：%s" % (qid, stem))

        qtype = q.get("type")
        opts = q.get("options") or []
        ans = q.get("answer") or []
        if not ans:
            errors.append("%s 没有答案" % qid)
        if qtype == "single":
            if len(opts) != 4:
                errors.append("%s 单选题选项数 != 4" % qid)
            if ans and ans[0] not in opts:
                errors.append("%s 答案不在选项内" % qid)
            if len(set(opts)) != len(opts):
                errors.append("%s 选项有重复" % qid)
        elif qtype == "judge":
            if opts != ["正确", "错误"]:
                errors.append("%s 判断题选项不是 [正确,错误]" % qid)
            if ans and ans[0] not in ("正确", "错误"):
                errors.append("%s 判断题答案非法" % qid)
        elif qtype == "fill":
            if opts:
                errors.append("%s 填空题不该有选项" % qid)
        else:
            errors.append("%s 未知题型：%s" % (qid, qtype))

        exp = q.get("explanation") or []
        if len(exp) < 3:
            errors.append("%s 解析少于 3 条（%d）" % (qid, len(exp)))
        if len(exp) > 4:
            warns.append("%s 解析超过 4 条（%d）" % (qid, len(exp)))
        for i, line in enumerate(exp):
            if len(line) > 60:
                errors.append("%s 解析第 %d 条超过 60 字" % (qid, i + 1))
        with_math = sum(1 for line in exp if re.search(r"[=＝]", line) and re.search(r"\d", line))
        if with_math < 2:
            errors.append("%s 解析里含算式的条目不足 2 条（%d）" % (qid, with_math))

        diff = q.get("difficulty")
        if not isinstance(diff, int) or not 1 <= diff <= 5:
            errors.append("%s difficulty 非法：%s" % (qid, diff))
        if q.get("error_focus") not in (
            "concept_confusion", "calculation_slip", "careless_reading",
            "strategy_error", "knowledge_gap",
        ):
            errors.append("%s error_focus 非法：%s" % (qid, q.get("error_focus")))

    # 知识点覆盖
    missing = [k for k in kps if k not in by_kp]
    if missing:
        errors.append("这些知识点没有题：%s" % ", ".join(missing))
    for kp_id, items in sorted(by_kp.items()):
        if len(items) < 3:
            errors.append("%s 题量不足 3（%d）" % (kp_id, len(items)))
        if not any(x.get("is_diagnostic") for x in items):
            errors.append("%s 没有诊断题" % kp_id)
        if not any(x.get("type") == "fill" for x in items):
            warns.append("%s 没有填空题" % kp_id)
        if not any(x.get("type") == "single" for x in items):
            warns.append("%s 没有选择题" % kp_id)
    return errors, warns, by_kp, kps


def main():
    dry = "--dry" in sys.argv
    force = "--force" in sys.argv
    print("读取分片：")
    qs, errors = load_parts()
    print("\n合并后共 %d 题" % len(qs))

    errors2, warns, by_kp, kps = validate(qs)
    errors.extend(errors2)

    print("\n知识点覆盖：%d / %d" % (len(by_kp), len(kps)))
    dist = {}
    for q in qs:
        dist[q.get("type")] = dist.get(q.get("type"), 0) + 1
    print("题型分布：", dist)
    diag = sum(1 for q in qs if q.get("is_diagnostic"))
    print("诊断题：%d 道" % diag)

    if warns:
        print("\n警告 %d 条（不阻断）：" % len(warns))
        for w in warns[:10]:
            print("  -", w)
    if errors:
        print("\n错误 %d 条：" % len(errors))
        for e in errors[:40]:
            print("  ✗", e)
        print("\n校验未通过，未写入。加 --force 可强制写入。")
        if not force:
            return 1

    if dry:
        print("\n[dry-run] 不写入文件。")
        return 0 if not errors else 1

    out = {"meta": {"version": "2.0.0", "merged_from": PARTS,
                    "question_count": len(qs)},
           "questions": qs}
    path = os.path.join(DATA, "questions.json")
    backup = path + ".bak"
    if os.path.isfile(path):
        with io.open(path, "rb") as f:
            raw = f.read()
        with io.open(backup, "wb") as f:
            f.write(raw)
        print("\n已备份旧题库 → questions.json.bak")
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("已写入 %s（%d 题）" % (path, len(qs)))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
