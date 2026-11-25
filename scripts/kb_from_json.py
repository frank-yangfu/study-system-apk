# -*- coding: utf-8 -*-
"""JSON 数据 -> 标准 KB 文件（生成即自检）。

数据格式：
{
  "meta": [slug, book, subject, stage, grade, code, "说明"],
  "kps": [{"ch":1, "sn":1, "name":"...", "chapter":"...", "section":"...",
           "freq":"high", "tag":"...",
           "must":[...], "conf":[...], "types":[...], "signs":[...]}],
  "qs":  [{"ch":1, "sn":1, "type":"single", "diff":2, "diag":true,
           "ef":"concept_confusion", "stem":"...", "options":[...],
           "answer":[...], "expl":[...], "tags":[...]}]
}

用法：
    python scripts/kb_from_json.py _build/_data_wuli_12a.json
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "_build"))


def build(data):
    from kbgen import Book
    slug, book, subject, stage, grade, code = data["meta"][:6]
    b = Book(subject, stage, grade, book, slug, code)
    for k in data["kps"]:
        b.kp(k["ch"], k["sn"], k["name"], k["chapter"], k["section"],
             must=k["must"], conf=k["conf"], types=k["types"],
             signs=k["signs"], freq=k.get("freq", "high"),
             tag=k.get("tag", ""))
    # 兜底：若某知识点没有任何诊断题，把该点第一道题标为诊断题
    seen_diag = set()
    for q in data["qs"]:
        key = (q["ch"], q["sn"])
        diag = q.get("diag", False)
        if not diag and key not in seen_diag:
            seen_diag.add(key)
            diag = True
        elif diag:
            seen_diag.add(key)
        b.q(q["ch"], q["sn"], q["type"], q["stem"], q.get("options", []),
             q["answer"], q["expl"], diff=q.get("diff", 2),
             diag=diag, ef=q.get("ef", "concept_confusion"),
             tags=q.get("tags"))
    return b


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    total_kp = total_q = 0
    for path in sys.argv[1:]:
        full = path if os.path.isabs(path) else os.path.join(ROOT, path)
        with open(full, encoding="utf-8") as f:
            data = json.load(f)
        b = build(data)
        b.dump()
        total_kp += len(b.kps)
        total_q += len(b.questions)
    print("合计 %d 个知识点，%d 道题" % (total_kp, total_q))
    return 0


if __name__ == "__main__":
    sys.exit(main())