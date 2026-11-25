# -*- coding: utf-8 -*-
import io, json
p = "data/kb/_src/math_3a.json"
d = json.load(io.open(p, encoding="utf-8"))
for kp in d["kps"]:
    if kp["id"] == "cnm_p_3a_6_1":
        q = kp["qs"][2]
        q["stem"] = "小明计算 240×5 时，看到末尾是 0 就不乘，直接算 24×5=120 当作结果。正确的积是（ ）"
        q["options"] = ["120", "240", "1200", "12000"]
        q["answer"] = ["1200"]
        q["explanation"] = [
            "24×5 = 120，这一步算对了。",
            "240 末尾有 1 个 0，积的末尾也要补 1 个 0。",
            "120 补 1 个 0 得 1200，所以 240×5 = 1200。",
        ]
json.dump(d, io.open(p, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=2)
print("patched 3a")
