# -*- coding: utf-8 -*-
import io, json
p = "data/kb/_src/math_3b.json"
d = json.load(io.open(p, encoding="utf-8"))
for kp in d["kps"]:
    if kp["id"] == "cnm_p_3b_1_1":
        kp["qs"][1]["explanation"] = [
            "地图一般是按「上北下南、左西右东」的规则绘制的。",
            "所以地图的上方代表北方，下方代表南方。",
            "记住这条规定，看地图时就能判断 4 个方向。",
        ]
        kp["qs"][2]["explanation"] = [
            "小华家在学校东面，即从学校往东走 1 段能到小华家。",
            "反过来，从小华家往西走 1 段才能回到学校。",
            "所以学校在小华家的西面，方向正好相反。",
        ]
    if kp["id"] == "cnm_p_3b_6_1":
        q = kp["qs"][1]
        q["stem"] = "在 1900 年、2021 年、2024 年、2022 年这四个年份中，是闰年的是（ ）"
        q["explanation"] = [
            "闰年：年份是 4 的倍数，但整百年必须是 400 的倍数。",
            "2024÷4 = 506，2021÷4 和 2022÷4 都有余数。",
            "1900 是整百年却不能被 400 整除，所以闰年是 2024 年。",
        ]
    if kp["id"] == "cnm_p_3b_7_2":
        q = kp["qs"][2]
        q["stem"] = "小马虎算 5-1.6 时，先算 5-1=4，再把 6 直接写在后面，得到 4.6。正确的结果是（ ）"
        q["explanation"] = [
            "把 5 写成 5.0，小数点对齐再相减。",
            "十分位 0-6 不够减，从个位退 1 当 10：10-6 = 4。",
            "个位 4-1 = 3，所以 5-1.6 = 3.4。",
        ]
json.dump(d, io.open(p, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=2)
print("patched 3b")
