# -*- coding: utf-8 -*-
"""按知识点+题号修补源文件中的解析（批量生成时快速改错用）。

用法：python scripts/kb_patch.py data/kb/_src/math_2a.json data/kb/_src/_fix_2a.json

_fix_<book>.json 格式：
{"cnm_p_2a_1_1": {"2": ["解析1", "解析2", "解析3"]},
 "cnm_p_2a_3_1": {"3": [...]}}
键是知识点 id，内层键是题号（qs 中的第几题，从 1 开始），值是新的 explanation 数组。
"""
import io
import json
import sys


def main():
    src_path, fix_path = sys.argv[1], sys.argv[2]
    src = json.load(io.open(src_path, encoding="utf-8"))
    fixes = json.load(io.open(fix_path, encoding="utf-8"))
    done = 0
    for kp in src["kps"]:
        f = fixes.get(kp["id"])
        if not f:
            continue
        for idx, exp in f.items():
            kp["qs"][int(idx) - 1]["explanation"] = exp
            done += 1
    json.dump(src, io.open(src_path, "w", encoding="utf-8", newline="\n"),
              ensure_ascii=False, indent=2)
    print("patched %d explanations in %s" % (done, src_path))
    missing = set(fixes) - {kp["id"] for kp in src["kps"]}
    if missing:
        print("未找到知识点:", missing)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
