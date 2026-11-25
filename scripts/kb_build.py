# -*- coding: utf-8 -*-
"""把精简源文件展开成标准 KB JSON（批量生成各册用）。

用法：
    python scripts/kb_build.py data/kb/_src/math_1a.json [...]

源文件格式（JSON）：
{
  "book": "1a", "grade": "一年级上册", "stage": "小学", "subject": "数学",
  "kps": [
    {"id": "cnm_p_1a_1_1", "name": "...", "chapter_no": 1,
     "chapter": "第一单元 准备课", "section": "1.1 数一数",
     "prereq": ["cnm_p_1a_1_0", "cnm_p_1a_1_0:soft"],
     "freq": "low", "tag": "可选，缺省按 freq 生成",
     "must_know": [...], "confusions": [...],
     "typical_types": [...], "mastery_signs": [...],
     "qs": [{"type": "single", "stem": "...", "options": [...],
             "answer": [...], "explanation": [...], "difficulty": 2,
             "diagnostic": false, "error_focus": "concept_confusion",
             "tags": [...]}]}
  ]
}
"""
import io
import json
import os
import sys

FREQ_TAG = {
    "high": "小学高频考点，务必练熟",
    "mid": "小学常考内容，需要掌握",
    "low": "基础起步内容，了解即可",
}


def build_kp(meta, kp):
    book = meta["book"]
    prereqs = []
    for item in kp.get("prereq") or []:
        if isinstance(item, dict):
            prereqs.append({"id": item["id"], "type": item.get("type", "hard")})
        else:
            pid, _, ptype = str(item).partition(":")
            prereqs.append({"id": pid, "type": ptype or "hard"})
    freq = kp.get("freq") or "mid"
    out = {
        "id": kp["id"],
        "name": kp["name"],
        "subject": meta["subject"],
        "stage": meta["stage"],
        "grade": meta["grade"],
        "book_id": book,
        "chapter_no": kp["chapter_no"],
        "chapter": kp["chapter"],
        "section": kp["section"],
        "prerequisites": prereqs,
        "xining_exam_frequency": freq,
        "xining_tag": kp.get("tag") or FREQ_TAG[freq],
        "mastery_threshold": kp.get("threshold", 0.8),
        "must_know": kp["must_know"],
        "confusions": kp["confusions"],
        "typical_types": kp["typical_types"],
        "mastery_signs": kp["mastery_signs"],
    }
    return out


def build_questions(meta, kp):
    book = meta["book"]
    out = []
    for i, q in enumerate(kp.get("qs") or [], 1):
        qid = "q_%s_%d_%d_%02d" % (book, kp["chapter_no"], kp.get("seq", 1), i)
        item = {
            "id": qid,
            "kp_id": kp["id"],
            "type": q["type"],
            "stem": q["stem"],
            "options": q.get("options") or (["正确", "错误"] if q["type"] == "judge" else []),
            "answer": q["answer"],
            "explanation": q["explanation"],
            "difficulty": q["difficulty"],
            "is_diagnostic": bool(q.get("diagnostic")),
            "error_focus": q["error_focus"],
            "tags": q.get("tags") or [],
        }
        out.append(item)
    return out


def build(path, out_dir):
    with io.open(path, encoding="utf-8") as f:
        src = json.load(f)
    meta = {
        "subject": src["subject"],
        "book_id": src["book"],
        "book": src["book"],
        "stage": src["stage"],
        "grade": src["grade"],
        "version": "2.0.0",
    }
    kps, qs = [], []
    seen = {}
    for kp in src["kps"]:
        ch = kp["chapter_no"]
        seen[ch] = seen.get(ch, 0) + 1
        kp["seq"] = seen[ch]
        kps.append(build_kp(meta, kp))
        qs.extend(build_questions(meta, kp))
    doc = {"meta": meta, "knowledge_points": kps, "questions": qs}
    # 快速诊断：解析条数/长度，避免反复跑校验器
    for q in qs:
        exp = q["explanation"]
        if len(exp) < 3 or len(exp) > 4:
            print("  ! %s 解析条数 %d" % (q["id"], len(exp)))
        for j, line in enumerate(exp):
            if len(line) > 60:
                print("  ! %s 解析第%d条 %d 字超长: %s" % (q["id"], j + 1, len(line), line))
        if len(q["stem"]) < 10:
            print("  ! %s 题干过短" % q["id"])
    fn = "%s_%s.json" % (src.get("prefix", "math"), src["book"])
    dst = os.path.join(out_dir, fn)
    with io.open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2))
        f.write("\n")
    print("%s -> %s : %d 知识点 %d 题" % (os.path.basename(path), dst, len(kps), len(qs)))
    return dst


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 1
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = os.path.join(root, "data", "kb")
    os.makedirs(out_dir, exist_ok=True)
    for a in args:
        build(a if os.path.isabs(a) else os.path.join(root, a), out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
