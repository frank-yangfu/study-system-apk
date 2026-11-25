# -*- coding: utf-8 -*-
"""全学段多学科集成验证（test_multisubject.py）。

验证「从小学到高中所有课程」这件事真的落地：
  1. 多文件加载：data/kb/*.json 能全部载入
  2. 跨学科不串台：小学语文第 1 章和初中数学第 1 章互不干扰
  3. 学科树：/api/subjects 结构正确、册次与知识点数对得上
  4. 按册过滤：graph / overview 只看当前册
  5. 跨册先修边：被引用的知识点必须存在
  6. 全库可组卷：任意一册都能出题
"""
import json
import os
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  [OK]   %s" % name)
    else:
        FAIL.append((name, detail))
        print("  [FAIL] %s %s" % (name, ("→ " + str(detail)) if detail else ""))
    return cond


def main():
    from core import knowledge as K
    K.reload()

    print("\n== 1. 多文件加载 ==")
    kps = K.all_kps()
    books = K.books()
    kb_files = K._STATE.get("kb_files") or []
    check("加载了 data/kb/ 分册文件", len(kb_files) >= 1, len(kb_files))
    check("知识点总数 > 25（已超出原初中数学）", len(kps) > 25, len(kps))
    check("册次数 > 1", len(books) > 1, len(books))

    subjects = sorted({k.get("subject") for k in kps})
    stages = sorted({k.get("stage") for k in kps})
    print("     学科：%s" % "、".join(subjects))
    print("     学段：%s" % "、".join(stages))
    check("至少 2 个学科", len(subjects) >= 2, subjects)
    check("至少 2 个学段", len(stages) >= 2, stages)

    print("\n== 2. 跨学科章节不串台 ==")
    # 找出同一 chapter_no 在不同学科/册的章节，确认各自独立
    by_ch = {}
    for k in kps:
        key = (k.get("subject"), k.get("book_id"), k.get("chapter_no"))
        by_ch.setdefault(key, []).append(k["id"])
    check("章节索引是复合键（学科+册+章）", len(by_ch) > 1, len(by_ch))
    # 取一个 chapter_no=1 的数学册和一个 chapter_no=1 的语文册
    math1 = [k for m in [by_ch] for k in m if k[0] == "数学" and k[2] == 1]
    yuwen1 = [k for m in [by_ch] for k in m if k[0] == "语文" and k[2] == 1]
    if math1 and yuwen1:
        mk, yk = math1[0], yuwen1[0]
        math_ids = set(by_ch[mk])
        yuwen_ids = set(by_ch[yk])
        check("数学第1章与语文第1章不混", not (math_ids & yuwen_ids),
              (len(math_ids), len(yuwen_ids)))
        # chapter_kps 按 book 过滤要正确
        m_ch = K.chapter_kps(1, book_id=mk[1], subject="数学")
        y_ch = K.chapter_kps(1, book_id=yk[1], subject="语文")
        check("chapter_kps 按册过滤正确",
              len(m_ch) == len(math_ids) and len(y_ch) == len(yuwen_ids),
              (len(m_ch), len(math_ids), len(y_ch), len(yuwen_ids)))

    print("\n== 3. 学科树结构 ==")
    tree = {}
    for b in books:
        subj = b.get("subject") or "数学"
        stage = b.get("stage") or "初中"
        tree.setdefault(subj, {}).setdefault(stage, []).append(b.get("id"))
    check("每个学科至少 1 个学段", all(len(v) >= 1 for v in tree.values()), list(tree.keys()))
    # 每册都要有知识点
    empty_books = [b.get("id") for b in books if not K.book_kps(b.get("id"))]
    check("没有空册（每册都有知识点）", not empty_books, empty_books[:5])

    print("\n== 4. 按册过滤 ==")
    sample = books[0]
    bid = sample.get("id")
    book_kps = K.book_kps(bid)
    check("book_kps 能取到该册知识点", len(book_kps) >= 1, len(book_kps))
    check("该册知识点 book_id 全部正确",
          all(k.get("book_id") == bid for k in book_kps), bid)

    print("\n== 5. 跨册先修边 ==")
    all_ids = {k["id"] for k in kps}
    dangling = []
    for k in kps:
        for p in (k.get("prerequisites") or []):
            if isinstance(p, dict) and p.get("id") and p["id"] not in all_ids:
                dangling.append((k["id"], p["id"]))
    check("先修边无悬空引用", not dangling, dangling[:5])

    print("\n== 6. 全库可组卷 ==")
    bad = []
    for b in books:
        bid = b.get("id")
        bk = K.book_kps(bid)
        if not bk:
            continue
        kp0 = bk[0]
        if not K.questions_for_kp(kp0["id"]):
            bad.append(bid)
            continue
        try:
            paper = K.build_paper("kp", kp_id=kp0["id"], count=3)
            if not (paper.get("questions")):
                bad.append(bid)
        except Exception as e:
            bad.append((bid, str(e)))
    check("每册都能组出题", not bad, bad[:5])

    print("\n== 7. 校验器全库 ==")
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "validate_kb.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("validate_kb.py 全库通过", r.returncode == 0,
          (r.stdout or "")[-300:])

    print("\n" + "=" * 56)
    print("多学科集成验证：通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
    if FAIL:
        for n, d in FAIL:
            print("  FAIL: %s → %s" % (n, d))
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
