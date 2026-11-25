# -*- coding: utf-8 -*-
"""给分册题库补先修边（prerequisites）。

规则
----
1. 册内递进：同一册内，第 N 个知识点以第 N-1 个为 hard 先修，形成学习链条。
2. 跨册衔接：本册第一个知识点以同科上一册末知识点为 soft 先修。
3. 已有先修边的知识点保持原样，不覆盖。

用法：
    python scripts/kb_prereq.py --dry           # 预览
    python scripts/kb_prereq.py                 # 执行
    python scripts/kb_prereq.py --only yuwen_10a.json
"""
import io
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, "data", "kb")
BACKUP = os.path.join(ROOT, "runtime", "kb_backup_ids")

SUBJ_BOOKS = {
    "数学": ["1a","1b","2a","2b","3a","3b","4a","4b","5a","5b","6a","6b",
             "7a","7b","8a","8b","9a","9b","10a","10b","11a","11b","12a","12b"],
    "语文": ["1a","1b","2a","2b","3a","3b","4a","4b","5a","5b","6a","6b",
             "7a","7b","8a","8b","9a","9b","10a","10b","11a","11b","12a","12b"],
    "英语": ["3a","3b","4a","4b","5a","5b","6a","6b","7a","7b","8a","8b","9a","9b",
             "10a","10b","11a","11b","12a","12b"],
    "物理": ["8a","8b","9a","9b","10a","10b","11a","11b","12a","12b"],
    "化学": ["9a","9b","10a","10b","11a","11b","12a","12b"],
    "生物": ["7a","7b","8a","8b","9a","9b","10a","10b","11a","11b","12a","12b"],
    "历史": ["7a","7b","8a","8b","9a","9b","10a","10b","11a","11b","12a","12b"],
    "地理": ["7a","7b","8a","8b","9a","9b","10a","10b","11a","11b"],
    "道德与法治": ["7a","7b","8a","8b","9a","9b","10a","10b","11a","11b","12a","12b"],
}


def load(p):
    with io.open(p, encoding="utf-8") as f:
        return json.load(f)


def dump(p, obj):
    with io.open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2))
        f.write("\n")


def main():
    dry = "--dry" in sys.argv
    only = None
    if "--only" in sys.argv:
        only = sys.argv[sys.argv.index("--only") + 1]

    books = {}
    for fn in sorted(os.listdir(KB)):
        if not fn.endswith(".json"):
            continue
        doc = load(os.path.join(KB, fn))
        meta = doc.get("meta") or {}
        key = (meta.get("subject"), meta.get("book_id"))
        if key[0] and key[1]:
            books[key] = (fn, doc)

    order = {}
    for key, pair in books.items():
        doc = pair[1]
        ks = sorted(doc.get("knowledge_points") or [],
                       key=lambda k: (k.get("chapter_no") or 0, k.get("id")))
        order[key] = [k["id"] for k in ks]

    total_added = 0
    changed_files = []
    for subject, bids in SUBJ_BOOKS.items():
        for i, bid in enumerate(bids):
            key = (subject, bid)
            if key not in books:
                continue
            fn, doc = books[key]
            if only and fn != only:
                continue
            ids = order[key]
            if not ids:
                continue
            added = 0
            by_id = {}
            for k in doc["knowledge_points"]:
                by_id[k["id"]] = k
            for j in range(1, len(ids)):
                kid = ids[j]
                pre = by_id[kid].get("prerequisites") or []
                if pre:
                    continue
                by_id[kid]["prerequisites"] = [{"id": ids[j - 1], "type": "hard"}]
                added += 1
            if i > 0:
                prev_key = (subject, bids[i - 1])
                if prev_key in order and order[prev_key]:
                    first = ids[0]
                    prev_last = order[prev_key][-1]
                    pre = by_id[first].get("prerequisites") or []
                    if not pre:
                        by_id[first]["prerequisites"] = [{"id": prev_last, "type": "soft"}]
                        added += 1
            if added:
                total_added += added
                changed_files.append((fn, added))
                if not dry:
                    dst = os.path.join(KB, fn)
                    if not os.path.isdir(BACKUP):
                        os.makedirs(BACKUP, exist_ok=True)
                    bpath = os.path.join(BACKUP, fn)
                    if not os.path.exists(bpath):
                        shutil.copy2(dst, bpath)
                    dump(dst, doc)

    for fn, n in changed_files:
        print("  %-22s 新增先修边 %d 条" % (fn, n))
    print("合计新增先修边 %d 条，涉及 %d 个文件%s"
          % (total_added, len(changed_files), "（dry-run）" if dry else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
