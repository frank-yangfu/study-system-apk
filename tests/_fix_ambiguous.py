# -*- coding: utf-8 -*-
"""修复 q_7a_3_2_03：选项「120÷x 小时」与正确答案归一化后相同（÷ 被等价成 /），
导致两个选项都能判对。改成真正错误的选项。"""
import io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "questions.json")

TARGET = "q_7a_3_2_03"
NEW_OPTIONS = ["120/x 小时", "120x 小时", "x/120 小时", "120-x 小时"]
NEW_EXPLANATION = [
    "时间 = 工作总量 ÷ 工作效率 = 120÷x。",
    "书写规范要求除法用分数线表示，120÷x = 120/x。",
    "当 x = 10 时，120/10 = 12 小时，与 120÷10 = 12 小时一致。",
    "所以写成 120/x 小时；写成 120x、x/120、120-x 都不对。",
]


def main():
    with io.open(PATH, encoding="utf-8") as f:
        doc = json.load(f)
    n = 0
    for q in doc["questions"]:
        if q["id"] == TARGET:
            q["options"] = NEW_OPTIONS
            q["answer"] = ["120/x 小时"]
            q["explanation"] = NEW_EXPLANATION
            n += 1
    with io.open(PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("已修复 %d 题" % n)


if __name__ == "__main__":
    main()
