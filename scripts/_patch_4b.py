# -*- coding: utf-8 -*-
import io, json
p = "data/kb/_src/math_4b.json"
d = json.load(io.open(p, encoding="utf-8"))
for kp in d["kps"]:
    if kp["id"] == "cnm_p_4b_6_1":
        q = kp["qs"][2]
        q["stem"] = "小马虎算 1.23+4.5 时，把两个数的末位对齐相加，算成了 1.68。正确的结果是（ ）"
        q["options"] = ["1.68", "5.73", "5.68", "1.73"]
        q["answer"] = ["5.73"]
        q["explanation"] = [
            "小数加法要把小数点对齐，4.5 要写成 4.50。",
            "1.23+4.50：百分位 3+0 = 3，十分位 2+5 = 7。",
            "个位 1+4 = 5，所以 1.23+4.5 = 5.73。",
        ]
json.dump(d, io.open(p, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=2)
print("patched 4b")
