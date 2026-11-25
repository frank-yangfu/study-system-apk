# -*- coding: utf-8 -*-
"""修复 3 处质量缺陷：2 个空壳题干 + 1 条超长解析。"""
import io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FIXES = {
  "yingyu_10a.json": {
    "q_yingyu_10a_3_2_03": {"explanation_fix": True},
    "q_yingyu_10a_5_1_02": {
      "stem": "句子 \"Tom plays basketball every day.\" 属于哪种基本句型（ ）",
    },
  },
  "yingyu_6a.json": {
    "q_yingyu_6a_2_2_01": {
      "stem": "句子 \"I often go to school by bus.\" 中频率副词 often 的位置（ ）",
    },
  },
}

def main():
    for fn, fixes in FIXES.items():
        path = os.path.join(ROOT, "data", "kb", fn)
        with io.open(path, encoding='utf-8') as f:
            doc = json.load(f)
        n = 0
        for q in doc.get('questions', []):
            fx = fixes.get(q.get('id'))
            if not fx:
                continue
            if 'stem' in fx:
                q['stem'] = fx['stem']
                n += 1
            if fx.get('explanation_fix'):
                exp = q.get('explanation') or []
                new_exp = []
                for line in exp:
                    if len(line) > 60:
                        # 在 60 字内截断到自然停顿
                        cut = line[:58]
                        for sep in ('，', '；', '。'):
                            i = cut.rfind(sep)
                            if i >= 30:
                                cut = cut[:i+1]
                                break
                        line = cut
                    new_exp.append(line)
                q['explanation'] = new_exp
                n += 1
        with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
            f.write('\n')
        print(fn, 'fixed', n)

main()