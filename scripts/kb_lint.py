# -*- coding: utf-8 -*-
"""全量显示校验问题（validate_kb 只显示前 6 条，本脚本全部列出）。"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("validate_kb", os.path.join(ROOT, "tests", "validate_kb.py"))
vk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vk)

files = [a for a in sys.argv[1:]]
if not files:
    kb_dir = os.path.join(ROOT, "data", "kb")
    files = [os.path.join(kb_dir, f) for f in sorted(os.listdir(kb_dir)) if f.endswith(".json")]

bad = 0
for f in files:
    p = f if os.path.isabs(f) else os.path.join(ROOT, f)
    errors, warns = vk.validate_file(p)
    print("%s: %d 个问题, %d 个提醒" % (os.path.basename(p), len(errors), len(warns)))
    for e in errors:
        print("  E", e)
    for w in warns:
        print("  W", w)
    bad += len(errors)
sys.exit(1 if bad else 0)
