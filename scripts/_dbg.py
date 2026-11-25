# -*- coding: utf-8 -*-
import importlib.util, io, json
spec = importlib.util.spec_from_file_location("vk", "tests/validate_kb.py")
vk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vk)
d = json.load(io.open("data/kb/math_2b.json", encoding="utf-8"))
for q in d["questions"]:
    if q["id"] in ("q_2b_3_1_01", "q_2b_9_1_02"):
        for l in q["explanation"]:
            print(repr(l), [vk._has_concrete(l, "数学")], any(ch.isdigit() for ch in l))
