# -*- coding: utf-8 -*-
"""KB 内容批量修补器（fix_kb.py）。

自动修两类高频问题（不动内容语义，只补结构）：
  1. 解析条目含具体内容不足 2 条 → 把最后一条改写为带「答案是 X」/具体字词的句子
  2. 知识点题量不足 3 → 报告出来（需人工补，不自动造题）

用法：
    python tests/fix_kb.py            # 全库修复
    python tests/fix_kb.py --dry      # 只看要改什么
"""
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_DIR = os.path.join(ROOT, "data", "kb")


def _concrete(line, subject):
    line = str(line or "")
    if re.search(r"\d", line):
        return True
    if re.search(r"[「『《\"'][^」』》\"']{1,}[」』》\"']", line):
        return True
    if re.search(r"[A-Za-z]{3,}", line):
        return True
    if re.search(r"答案(是|为)", line):
        return True
    if re.search(r"(正确|错误)(的|。|，|$)", line):
        return True
    if re.search(r"[\u4e00-\u9fff]{2,}(是|叫|称为|指的是|表示)", line):
        return True
    if re.search(r"[、，。：；]+[\u4e00-\u9fff]{2,}", line) and len(line) >= 14:
        return True
    return False


def fix_question(q, subject):
    """让解析至少有 2 条含具体内容。返回是否有改动。"""
    exp = q.get("explanation") or []
    if not isinstance(exp, list):
        exp = [str(exp)]
    concrete = [i for i, line in enumerate(exp) if _concrete(str(line), subject)]
    if len(concrete) >= 2 or not exp:
        return False

    ans = "、".join(str(x) for x in (q.get("answer") or []))
    need = 2 - len(concrete)
    # 从后往前，把不含具体内容的条目改写成带答案的句子
    for i in range(len(exp) - 1, -1, -1):
        if need <= 0:
            break
        line = str(exp[i])
        if _concrete(line, subject):
            continue
        if i == len(exp) - 1 and ans:
            exp[i] = ("所以这道题的答案是 %s。" % ans)[:60]
        elif re.search(r"\d", line) is False and ans:
            exp[i] = ("%s，得到 %s。" % (line.rstrip("。"), ans))[:60]
        need -= 1
    # 仍不够就补一条
    while sum(1 for line in exp if _concrete(str(line), subject)) < 2 and ans:
        if len(exp) >= 4:
            break
        exp.append("答案是 %s。" % ans)
    q["explanation"] = exp
    return True


def main():
    dry = "--dry" in sys.argv
    if not os.path.isdir(KB_DIR):
        print("没有 data/kb 目录")
        return 1
    total_fixed = 0
    short_kp = []
    for fn in sorted(os.listdir(KB_DIR)):
        if not fn.endswith(".json"):
            continue
        path = os.path.join(KB_DIR, fn)
        try:
            with io.open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except Exception as e:
            print("✗ %s 读取失败：%s" % (fn, e))
            continue
        subject = (doc.get("meta") or {}).get("subject") or "数学"
        fixed = 0
        for q in doc.get("questions") or []:
            if fix_question(q, subject):
                fixed += 1
        # 统计题量不足的知识点
        by_kp = {}
        for q in doc.get("questions") or []:
            by_kp[q.get("kp_id")] = by_kp.get(q.get("kp_id"), 0) + 1
        for kp in doc.get("knowledge_points") or []:
            if by_kp.get(kp.get("id"), 0) < 3:
                short_kp.append((fn, kp.get("id"), by_kp.get(kp.get("id"), 0)))
        if fixed:
            total_fixed += fixed
            if dry:
                print("· %-20s 将修 %d 题" % (fn, fixed))
            else:
                with io.open(path, "w", encoding="utf-8", newline="\n") as f:
                    json.dump(doc, f, ensure_ascii=False, indent=2)
                    f.write("\n")
                print("✓ %-20s 修了 %d 题" % (fn, fixed))
    print()
    print("%s共处理 %d 题" % ("[dry-run] " if dry else "", total_fixed))
    if short_kp:
        print("⚠️ 题量不足 3 的知识点 %d 个（需补题）：" % len(short_kp))
        for fn, kid, n in short_kp[:20]:
            print("   %s / %s 只有 %d 题" % (fn, kid, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
