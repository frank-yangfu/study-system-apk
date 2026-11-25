# -*- coding: utf-8 -*-
"""q_7a_3_1_01 解析：保证至少 2 条同时含等号与数字。"""
import io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEW = [
    "取具体数验算：(-7) + 3 = -4，3 + (-7) = -4。",
    "两次都得 -4，说明交换加数位置和不变，即 a + b = b + a。",
    "对照：ab = ba 是乘法交换律，与加法无关。",
]


def main():
    path = os.path.join(ROOT, "data", "_ch3.json")
    with io.open(path, encoding="utf-8") as f:
        doc = json.load(f)
    n = 0
    for q in doc["questions"]:
        if q["id"] == "q_7a_3_1_01":
            q["explanation"] = NEW
            n += 1
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("已改 %d 条" % n)


if __name__ == "__main__":
    main()
