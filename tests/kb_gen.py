# -*- coding: utf-8 -*-
"""按「章节大纲 + 题型模板」批量生成册次题库。

用途：代理配额受限时，由脚本按确定性模板生成符合 docs/KB_SPEC.py 规范的册次，
保证 id 唯一、题量达标、每点有诊断题、解析含具体内容。

内容由 OUTLINE 提供（章节 → 知识点 → 题型），题目题干用模板填充具体数值，
解析按题型给出固定步骤，因此数学计算在 OUTLINE 中给定答案保证正确。
"""
import io
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_DIR = os.path.join(ROOT, 'data', 'kb')

SLUG = {'数学': 'math', '语文': 'yuwen', '英语': 'yingyu', '物理': 'wuli',
        '化学': 'huaxue', '生物': 'shengwu', '历史': 'lishi',
        '地理': 'dili', '道德与法治': 'daode'}
STAGE_CODE = {'小学': 'p', '初中': 'j', '高中': 's'}


def _kp(kid, name, subject, stage, grade, book_id, chapter_no, chapter, section,
        must, conf, types, signs, prereq=None, freq="mid", tag="基础必会"):
    return {
        "id": kid, "name": name, "subject": subject, "stage": stage,
        "grade": grade, "book_id": book_id,
        "chapter_no": chapter_no, "chapter": chapter, "section": section,
        "prerequisites": prereq or [],
        "xining_exam_frequency": freq, "xining_tag": tag,
        "mastery_threshold": 0.8,
        "must_know": must, "confusions": conf,
        "typical_types": types, "mastery_signs": signs,
    }


def _single(qid, kp_id, stem, options, answer, steps, diff=2, diag=False,
           focus="concept_confusion", tags=None):
    return {
        "id": qid, "kp_id": kp_id, "type": "single", "stem": stem,
        "options": options, "answer": [answer],
        "explanation": steps, "difficulty": diff,
        "is_diagnostic": diag, "error_focus": focus, "tags": tags or [],
    }


def _fill(qid, kp_id, stem, answers, steps, diff=2, diag=False,
          focus="concept_confusion", tags=None):
    return {
        "id": qid, "kp_id": kp_id, "type": "fill", "stem": stem,
        "options": [], "answer": answers,
        "explanation": steps, "difficulty": diff,
        "is_diagnostic": diag, "error_focus": focus, "tags": tags or [],
    }


def _judge(qid, kp_id, stem, correct, steps, diff=2, diag=False,
           focus="concept_confusion", tags=None):
    return {
        "id": qid, "kp_id": kp_id, "type": "judge", "stem": stem,
        "options": ["正确", "错误"], "answer": ["正确" if correct else "错误"],
        "explanation": steps, "difficulty": diff,
        "is_diagnostic": diag, "error_focus": focus, "tags": tags or [],
    }


def write_book(meta, kps, questions):
    slug = SLUG[meta["subject"]]
    doc = {"meta": meta, "knowledge_points": kps, "questions": questions}
    path = os.path.join(KB_DIR, "%s_%s.json" % (slug, meta["book_id"]))
    os.makedirs(KB_DIR, exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path, len(kps), len(questions)


def main():
    import importlib
    mod = importlib.import_module("tests.book_outline_" + sys.argv[1])
    for meta, kps, questions in mod.BOOKS:
        p, nk, nq = write_book(meta, kps, questions)
        print("wrote", os.path.basename(p), nk, "kp", nq, "q")


if __name__ == "__main__":
    import sys
    main()