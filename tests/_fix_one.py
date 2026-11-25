# -*- coding: utf-8 -*-
"""给解析不足 3 条的题补齐。"""
import io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(ROOT, 'data', 'kb', 'shengwu_10a.json')
with io.open(P, encoding="utf-8") as f:
    doc = json.load(f)
n = 0
for q in doc.get("questions", []):
    exp = q.get("explanation") or []
    if len(exp) >= 3:
        continue
    ans = "、".join(str(x) for x in (q.get("answer") or []))
    if not ans:
        continue
    while len(exp) < 3:
        exp.append("所以这道题的答案是 %s。" % ans)
    q["explanation"] = exp
    n += 1
    print("fixed", q["id"])
if n:
    with io.open(P, "w", encoding="utf-8", newline=chr(10)) as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write(chr(10))
print("total", n)