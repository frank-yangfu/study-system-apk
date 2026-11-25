# -*- coding: utf-8 -*-
"""把剩余 2 条解析改成每条都带等号算式。"""
import io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PATCHES = {
    "q_7a_3_1_01": [
        "取具体数验算：(-7) + 3 = -4，3 + (-7) = -4。",
        "两次结果相同，说明 a + b = b + a。",
        "同理 ab = ba 是乘法交换律，与加法无关。",
    ],
    "q_7a_3_2_02": [
        "「a 的 3 倍」即 a×3 = 3a。",
        "规范书写要省略乘号、数字在前：3×a = 3a。",
        "所以答案是 3a；写成 a3 不合规范。",
    ],
}


def main():
    changed = 0
    for name in ("_ch2.json", "_ch3.json"):
        path = os.path.join(ROOT, "data", name)
        if not os.path.isfile(path):
            continue
        with io.open(path, encoding="utf-8") as f:
            doc = json.load(f)
        dirty = False
        for q in doc.get("questions", []):
            if q.get("id") in PATCHES:
                q["explanation"] = PATCHES[q["id"]]
                dirty = True
                changed += 1
        if dirty:
            with io.open(path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(doc, f, ensure_ascii=False, indent=2)
                f.write("\n")
    print("已重写 %d 条" % changed)


if __name__ == "__main__":
    main()
