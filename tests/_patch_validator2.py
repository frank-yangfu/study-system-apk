# -*- coding: utf-8 -*-
"""补上 CJK 正则定义。"""
import io, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(ROOT, 'tests', 'validate_kb.py')
with io.open(P, encoding='utf-8') as f:
    src = f.read()
ANCHOR = 'TERMY_SUBJECTS = {'
ADD = 'CJK = re.compile(r"[\\u4e00-\\u9fff]")\n'
if 'CJK = re.compile' not in src:
    src = src.replace(ANCHOR, ADD + ANCHOR, 1)
    with io.open(P, 'w', encoding='utf-8', newline=chr(10)) as f:
        f.write(src)
    print('patched')
else:
    print('already')