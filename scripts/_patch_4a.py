# -*- coding: utf-8 -*-
import io, json
p = "data/kb/_src/math_4a.json"
d = json.load(io.open(p, encoding="utf-8"))
for kp in d["kps"]:
    if kp["id"] == "cnm_p_4a_5_1":
        kp["qs"][1]["explanation"] = [
            "从直线外一点向这条直线可以画无数条线段。",
            "其中与直线垂直的那条线段最短，长度只有 1 条垂线的长。",
            "这就是「垂线段最短」，所以选垂直线段。",
        ]
json.dump(d, io.open(p, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=2)
print("patched 4a")
