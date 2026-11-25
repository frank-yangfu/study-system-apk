# -*- coding: utf-8 -*-
import io, json
p = "data/kb/_src/math_1a.json"
d = json.load(io.open(p, encoding="utf-8"))
for kp in d["kps"]:
    if kp["id"] == "cnm_p_1a_4_1":
        kp["qs"][0]["explanation"] = [
            "正方体有 6 个面，6 个面都是完全一样的正方形。",
            "长方体也有 6 个面，一般前后 2 个面是长方形。",
            "题目说 6 个面都是正方形，所以是正方体。",
        ]
        kp["qs"][1]["explanation"] = [
            "球表面没有平平的面，各个方向都是圆的，能任意滚。",
            "圆柱只能沿 1 个方向滚动，不能任意滚。",
            "长方体、正方体有 6 个平面，只能滑动，所以选球。",
        ]
        kp["qs"][2]["explanation"] = [
            "易拉罐上下 2 个面都是大小相同的圆。",
            "侧面是弯曲的，能沿 1 个方向滚动。",
            "符合圆柱的特征，所以易拉罐的形状是圆柱。",
        ]
json.dump(d, io.open(p, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=2)
print("patched")
