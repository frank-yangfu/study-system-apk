# -*- coding: utf-8 -*-
"""清理 fix_kb.py 留下的占位句，改成真实解析内容。"""
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "kb", "math_1a.json")
TARGET = "q_1a_4_1_03"

NEW_EXPLANATION = [
    "先看图：物体的上下两个面是一样大的圆形，侧面是弯曲的曲面。",
    "这样形状的物体叫圆柱，比如易拉罐、茶杯、铅笔的笔杆。",
    "题目给出的物体正是这个形状，所以答案是圆柱。",
]


def main():
    with io.open(PATH, encoding="utf-8") as f:
        doc = json.load(f)
    n = 0
    for q in doc.get("questions", []):
        if q.get("id") == TARGET:
            print("原题干:", q.get("stem"))
            print("原答案:", q.get("answer"))
            q["explanation"] = NEW_EXPLANATION
            n += 1
    with io.open(PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("已重写 %d 条" % n)


if __name__ == "__main__":
    main()
