# -*- coding: utf-8 -*-
"""把缺诊断题的知识点，标记其最容易错的那道题为诊断题。

判据（按优先级）：
  1. 题目里提到该知识点 confusions 里的易错点 → 最像诊断题
  2. difficulty 最高的那道
  3. 第一道
用法：python tests/patch_diagnostic.py [--dry]
"""
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_DIR = os.path.join(ROOT, "data", "kb")


def main():
    dry = "--dry" in sys.argv
    total = 0
    for fn in sorted(os.listdir(KB_DIR)):
        if not fn.endswith(".json"):
            continue
        path = os.path.join(KB_DIR, fn)
        with io.open(path, encoding="utf-8") as f:
            doc = json.load(f)
        kps = {k.get("id"): k for k in (doc.get("knowledge_points") or [])}
        by_kp = {}
        for q in doc.get("questions") or []:
            by_kp.setdefault(q.get("kp_id"), []).append(q)
        changed = 0
        for kid, items in by_kp.items():
            if not items or any(x.get("is_diagnostic") for x in items):
                continue
            kp = kps.get(kid) or {}
            confusions = [str(c) for c in (kp.get("confusions") or [])]
            best, best_score = items[-1], -1
            for q in items:
                blob = (q.get("stem") or "") + "".join(q.get("explanation") or [])
                score = sum(1 for c in confusions if any(ch in blob for ch in c[:6]))
                score += (q.get("difficulty") or 1) * 0.1
                if score > best_score:
                    best, best_score = q, score
            best["is_diagnostic"] = True
            changed += 1
            print("  %s / %s → 标记 %s 为诊断题" % (fn, kid, best.get("id")))
        if changed:
            total += changed
            if not dry:
                with io.open(path, "w", encoding="utf-8", newline="\n") as f:
                    json.dump(doc, f, ensure_ascii=False, indent=2)
                    f.write("\n")
    print()
    print("%s标记了 %d 道诊断题" % ("[dry-run] " if dry else "", total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
