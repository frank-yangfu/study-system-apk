# -*- coding: utf-8 -*-
"""刷新册次目录：data/knowledge_graph.json 的 books 字段。

背景
----
知识点与题目已按学科拆到 data/kb/<学科slug>_<册次>.json，
data/knowledge_graph.json 只保留「册次目录」——每册的 id/名称/年级/上下册/学段/学科。
目录只登记**实际有数据**的册次，避免 UI 出现点进去是空的册次。

用法：
    python scripts/kb_index.py          # 刷新目录
    python scripts/kb_index.py --check   # 只检查是否与实际一致（不改文件）
"""
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.curriculum_spec import BOOK_META, SUBJECT_BOOKS  # noqa: E402

DATA = os.path.join(ROOT, "data")
KB_DIR = os.path.join(DATA, "kb")
GRAPH = os.path.join(DATA, "knowledge_graph.json")

SLUG = {"数学": "math", "语文": "yuwen", "英语": "yingyu", "物理": "wuli",
        "化学": "huaxue", "生物": "shengwu", "历史": "lishi",
        "地理": "dili", "道德与法治": "daode"}
SUBJECT_ORDER = ["数学", "语文", "英语", "物理", "化学", "生物",
                 "历史", "地理", "道德与法治"]


def scan_books():
    """扫描 data/kb/，返回 [(subject, book_id, grade)]，按学科顺序 + 册次顺序。"""
    found = []
    for fn in sorted(os.listdir(KB_DIR)):
        if not fn.endswith(".json"):
            continue
        with io.open(os.path.join(KB_DIR, fn), encoding="utf-8") as f:
            doc = json.load(f)
        meta = doc.get("meta") or {}
        subject = meta.get("subject")
        bid = meta.get("book_id")
        if not subject or not bid or subject not in SLUG:
            continue
        if not doc.get("knowledge_points"):
            continue
        found.append((subject, bid, meta.get("grade") or ""))
    # 按 SUBJECT_BOOKS 的学科/册次顺序排序
    order = {}
    for si, subject in enumerate(SUBJECT_ORDER):
        for bi, bid in enumerate(SUBJECT_BOOKS.get(subject, [])):
            order[(subject, bid)] = (si, bi)
    found.sort(key=lambda x: order.get((x[0], x[1]), (99, 99)))
    return found


def build_books(found):
    books = []
    for subject, bid, grade in found:
        bm = BOOK_META.get(bid) or {}
        books.append({
            "id": bid,
            "name": bm.get("name") or grade or bid,
            "grade": bm.get("grade") or "",
            "term": bm.get("term") or "",
            "stage": bm.get("stage") or "",
            "subject": subject,
        })
    return books


def main():
    check_only = "--check" in sys.argv
    found = scan_books()
    books = build_books(found)

    with io.open(GRAPH, encoding="utf-8") as f:
        graph = json.load(f)
    old = graph.get("books") or []

    same = (old == books)
    if same:
        print("册次目录已是最新：%d 册" % len(books))
        return 0
    if check_only:
        print("册次目录与实际不一致：现有 %d 册，实际 %d 册" % (len(old), len(books)))
        old_ids = {(b.get("subject"), b.get("id")) for b in old}
        new_ids = {(b.get("subject"), b.get("id")) for b in books}
        for x in sorted(new_ids - old_ids):
            print("  缺:", x)
        for x in sorted(old_ids - new_ids):
            print("  多:", x)
        return 1

    graph["books"] = books
    graph.setdefault("meta", {})["version"] = "2.0.0"
    graph["meta"]["note"] = ("册次目录；知识点与题目按学科拆到 "
                             "data/kb/<学科slug>_<册次>.json")
    graph["knowledge_points"] = []
    with io.open(GRAPH, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(graph, ensure_ascii=False, indent=2))
        f.write("\n")
    print("册次目录已刷新：%d 册" % len(books))
    return 0


if __name__ == "__main__":
    sys.exit(main())
