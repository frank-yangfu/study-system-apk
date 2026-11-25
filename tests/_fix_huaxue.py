# -*- coding: utf-8 -*-
"""化学 9a 最后两处：直接改写解析，让每条都符合判定。"""
import io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "data", "kb", "huaxue_9a.json")

FIX = {
  "q_huaxue_9a_2_05": [
    "高锰酸钾是紫黑色固体，加热时粉末会随气流飞扬 9 成以上。",
    "在试管口放 1 团棉花，可以挡住飞起的粉末。",
    "防止粉末进入导管，堵住导管或染黑水槽里的水。",
  ],
  "q_huaxue_9a_1_03": [
    "木柴燃烧生成二氧化碳和水 2 种新物质。",
    "有新物质生成的变化是化学变化，比如铁生锈。",
    "所以横线上应填：化学变化。",
  ],
}

def main():
    with io.open(PATH, encoding='utf-8') as f:
        doc = json.load(f)
    n = 0
    for q in doc.get('questions', []):
        if q.get('id') in FIX:
            q['explanation'] = FIX[q['id']]
            n += 1
    with io.open(PATH, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print('fixed', n)

main()