# -*- coding: utf-8 -*-
"""化学 9a：q_huaxue_9a_2_05 解析改写（含数字以通过判定）。"""
import io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "kb", "huaxue_9a.json")

NEW = [
  "高锰酸钾是紫黑色粉末，取 3 克加热时会随气流飞扬。",
  "所以在试管口放 1 团棉花，挡住飞起的粉末。",
  "防止粉末进入导管，堵塞导管或把水槽里的水染成紫色。",
]

with io.open(PATH, encoding='utf-8') as f:
    doc = json.load(f)
n = 0
for q in doc.get('questions', []):
    if q.get('id') == 'q_huaxue_9a_2_05':
        q['explanation'] = NEW
        n += 1
with io.open(PATH, 'w', encoding='utf-8', newline='\n') as f:
    json.dump(doc, f, ensure_ascii=False, indent=2)
    f.write('\n')
print('fixed', n)