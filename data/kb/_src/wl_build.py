# -*- coding: utf-8 -*-
"""物理题库构建器：把紧凑 DSL（*.src）转成 data/kb/wuli_<book>.json。

DSL 行格式（每行以 | 分隔各字段，内容中不得出现 |）：
#M|学科|book_id|stage|grade
#K|kp_id|name|chapter_no|chapter|section|freq|tag|threshold
B|必须知道1|必须知道2|...        （must_know）
C|易混点1|...                    （confusions）
T|典型题型1|...                  （typical_types）
S|掌握标志1|...                  （mastery_signs）
P|id:hard|id:soft               （prerequisites，可省略）
Q|qid|kp_id|type|difficulty|diag(0/1)|error_focus|tag1,tag2
E|题干
O|选项1|选项2|选项3|选项4        （fill 题省略本行；judge 固定 正确|错误）
R|答案1|答案2
X|解析1|解析2|解析3|解析4
"""
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
KB_DIR = os.path.join(ROOT, "data", "kb")


def parse(text):
    meta = None
    kps, qs = [], []
    cur_kp = None
    cur_q = None
    for raw in text.splitlines():
        line = raw.rstrip("\n")
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        tag, _, rest = line.partition("|")
        tag = tag.strip()
        f = rest.split("|") if rest else []
        if tag == "#M":
            meta = {"subject": f[0], "book_id": f[1], "stage": f[2], "grade": f[3],
                    "version": "2.0.0"}
        elif tag == "#K":
            cur_kp = {"id": f[0].strip(), "name": f[1], "chapter_no": int(f[2]),
                      "chapter": f[3], "section": f[4],
                      "xining_exam_frequency": f[5], "xining_tag": f[6],
                      "mastery_threshold": float(f[7]) if len(f) > 7 and f[7] else 0.85,
                      "prerequisites": [], "must_know": [], "confusions": [],
                      "typical_types": [], "mastery_signs": []}
            if meta:
                cur_kp["subject"] = meta["subject"]
                cur_kp["stage"] = meta["stage"]
                cur_kp["grade"] = meta["grade"]
                cur_kp["book_id"] = meta["book_id"]
            kps.append(cur_kp)
            cur_q = None
        elif tag == "B":
            cur_kp["must_know"] = [x for x in f if x]
        elif tag == "C":
            cur_kp["confusions"] = [x for x in f if x]
        elif tag == "T":
            cur_kp["typical_types"] = [x for x in f if x]
        elif tag == "S":
            cur_kp["mastery_signs"] = [x for x in f if x]
        elif tag == "P":
            for item in f:
                if not item:
                    continue
                pid, _, ptype = item.partition(":")
                cur_kp["prerequisites"].append({"id": pid.strip(), "type": (ptype or "hard").strip()})
        elif tag == "Q":
            cur_q = {"id": f[0].strip(), "kp_id": f[1].strip(), "type": f[2].strip(),
                     "stem": "", "options": [], "answer": [],
                     "difficulty": int(f[3]), "is_diagnostic": bool(int(f[4])),
                     "error_focus": f[5].strip(),
                     "tags": [s.strip() for s in f[6].split(",") if s.strip()],
                     "explanation": []}
            qs.append(cur_q)
        elif tag == "E":
            cur_q["stem"] = rest.strip()
        elif tag == "O":
            cur_q["options"] = [x.strip() for x in f]
        elif tag == "R":
            cur_q["answer"] = [x.strip() for x in f if x.strip()]
        elif tag == "X":
            cur_q["explanation"] = [x.strip() for x in f if x.strip()]
        else:
            raise SystemExit("未知行标记 %r: %s" % (tag, line[:40]))
    # 顺序规范化
    order = ["id", "name", "subject", "stage", "grade", "book_id", "chapter_no", "chapter",
             "section", "prerequisites", "xining_exam_frequency", "xining_tag",
             "mastery_threshold", "must_know", "confusions", "typical_types", "mastery_signs"]
    kps = [{k: kp[k] for k in order} for kp in kps]
    qorder = ["id", "kp_id", "type", "stem", "options", "answer", "explanation",
              "difficulty", "is_diagnostic", "error_focus", "tags"]
    qs = [{k: q[k] for k in qorder} for q in qs]
    return {"meta": meta, "knowledge_points": kps, "questions": qs}


def self_check(doc):
    errs = []
    meta = doc["meta"]
    kps, qs = doc["knowledge_points"], doc["questions"]
    kp_ids = {k["id"] for k in kps}
    if len(kp_ids) != len(kps):
        errs.append("知识点 id 重复")
    counts = {}
    for q in qs:
        counts[q["kp_id"]] = counts.get(q["kp_id"], 0) + 1
        if q["kp_id"] not in kp_ids:
            errs.append("%s 指向不存在的知识点" % q["id"])
        if q["type"] == "single":
            if len(q["options"]) != 4:
                errs.append("%s 单选项数 %d" % (q["id"], len(q["options"])))
            elif q["answer"][0] not in q["options"]:
                errs.append("%s 答案不在选项内" % q["id"])
            if len(set(q["options"])) != len(q["options"]):
                errs.append("%s 选项重复" % q["id"])
        if q["type"] == "judge" and q["options"] != ["正确", "错误"]:
            errs.append("%s 判断题选项" % q["id"])
        if q["type"] == "fill" and q["options"]:
            errs.append("%s 填空不应有选项" % q["id"])
        if not (3 <= len(q["explanation"]) <= 4):
            errs.append("%s 解析条数 %d" % (q["id"], len(q["explanation"])))
        for i, ln in enumerate(q["explanation"]):
            if len(ln) > 60:
                errs.append("%s 解析%d 长度 %d：%s" % (q["id"], i + 1, len(ln), ln))
        concrete = sum(1 for ln in q["explanation"] if any(c.isdigit() for c in ln))
        if concrete < 2:
            errs.append("%s 含数字解析仅 %d 条" % (q["id"], concrete))
        if not q["answer"]:
            errs.append("%s 无答案" % q["id"])
        for pid, _ in [(p["id"], p["type"]) for p in next(k for k in kps if k["id"] == q["kp_id"])["prerequisites"]]:
            if pid not in kp_ids:
                errs.append("%s 先修 %s 不存在" % (q["kp_id"], pid))
    for kp in kps:
        n = counts.get(kp["id"], 0)
        if not 3 <= n <= 4:
            errs.append("%s 题量 %d" % (kp["id"], n))
        if not any(q["is_diagnostic"] for q in qs if q["kp_id"] == kp["id"]):
            errs.append("%s 无诊断题" % kp["id"])
        for key in ("must_know", "confusions", "typical_types", "mastery_signs"):
            if not kp[key]:
                errs.append("%s 缺 %s" % (kp["id"], key))
    return errs


def main():
    src = sys.argv[1]
    with io.open(src, encoding="utf-8") as f:
        doc = parse(f.read())
    errs = self_check(doc)
    if errs:
        print("自检失败：")
        for e in errs:
            print("  -", e)
        return 1
    out = os.path.join(KB_DIR, "wuli_%s.json" % doc["meta"]["book_id"])
    # 统一题目顺序：按知识点出现顺序
    order = {k["id"]: i for i, k in enumerate(doc["knowledge_points"])}
    doc["questions"].sort(key=lambda q: order[q["kp_id"]])
    with io.open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2))
        f.write("\n")
    nq = len(doc["questions"])
    print("写入 %s：%d 知识点 / %d 题" % (os.path.basename(out), len(doc["knowledge_points"]), nq))
    return 0


if __name__ == "__main__":
    sys.exit(main())
