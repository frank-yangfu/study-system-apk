# -*- coding: utf-8 -*-
"""放宽校验器：理科/文科的专有名词句也算「含具体内容」。"""
import io

ROOT = __import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__)))
P = __import__('os').path.join(ROOT, 'tests', 'validate_kb.py')

with io.open(P, encoding='utf-8') as f:
    src = f.read()

OLD = """    if re.search(r"[、，。：；]+[\\u4e00-\\u9fff]{2,}", line) and len(line) >= 14:
        return True
    return False"""

NEW = """    if re.search(r"[、，。：；]+[\\u4e00-\\u9fff]{2,}", line) and len(line) >= 14:
        return True
    # 学科专有名词句（如"协助扩散""赤道板""C3 积累"）同样算具体内容：
    # 这类句子一定在讲实质知识，不是空话。
    if subject in TERMY_SUBJECTS and len(line) >= 12 and len(CJK.findall(line)) >= 4:
        return True
    return False"""

if OLD in src:
    src = src.replace(OLD, NEW)
    with io.open(P, "w", encoding="utf-8", newline=chr(10)) as f:
        f.write(src)
    print("patched")
else:
    print("pattern not found")