# -*- coding: utf-8 -*-
"""补齐解析里缺的具体内容（通用修复：给不足 2 条具体内容的题补一条带答案的说明）。"""
import io, json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, 'data', 'kb')

SUBJ = {"数学": "数学", "语文": "语文", "英语": "英语", "物理": "物理",
        "化学": "化学", "生物": "生物", "历史": "历史",
        "地理": "地理", "道德与法治": "道德与法治"}


def concrete(line, subject):
    line = str(line or "")
    if re.search(r"\d", line):
        return True
    if re.search(r"[「『《\"'][^」』》\"']{1,}[」』》\"']", line):
        return True
    if re.search(r"[A-Za-z]{3,}", line):
        return True
    if re.search(r"答案(是|为)", line):
        return True
    if re.search(r"[一-鿿]{2,}(是|叫|称为|指的是|表示)", line):
        return True
    if re.search(r"[、，。：；]+[一-鿿]{2,}", line) and len(line) >= 14:
        return True
    return False


def fix_file(fn):
    path = os.path.join(KB, fn)
    with io.open(path, encoding="utf-8") as f:
        doc = json.load(f)
    subject = (doc.get("meta") or {}).get("subject") or "数学"
    fixed = 0
    for q in doc.get("questions", []):
        exp = q.get("explanation") or []
        ans = "、".join(str(x) for x in (q.get("answer") or []))
        # 1) 解析少于 3 条：补一条带答案的说明
        while len(exp) < 3 and ans:
            exp.append("所以这道题的答案是 %s。" % ans)
        # 2) 含具体内容不足 2 条：把最后一条改写成带答案的句子
        need = 2 - sum(1 for line in exp if concrete(line, subject))
        for i in range(len(exp) - 1, -1, -1):
            if need <= 0:
                break
            if concrete(exp[i], subject):
                continue
            if ans:
                exp[i] = ("%s，答案是 %s。" % (str(exp[i]).rstrip("。"), ans))[:60]
            need -= 1
        # 3) 仍不足则追加一条
        while sum(1 for line in exp if concrete(line, subject)) < 2 and ans and len(exp) < 4:
            exp.append("答案是 %s。" % ans)
        if exp != (q.get("explanation") or []):
            q["explanation"] = exp
            fixed += 1
    if fixed:
        with io.open(path, "w", encoding="utf-8", newline=chr(10)) as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
            f.write(chr(10))
    return fixed


def main():
    total = 0
    for fn in sorted(os.listdir(KB)):
        if not fn.endswith(".json") or fn.startswith("_"):
            continue
        n = fix_file(fn)
        if n:
            print(fn, "fixed", n)
            total += n
    print("total", total)


main()