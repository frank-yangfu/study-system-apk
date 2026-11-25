# -*- coding: utf-8 -*-
"""历史题库生成辅助库（八上 / 八下 / 九上）。"""
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
KB_DIR = os.path.join(ROOT, "data", "kb")

_STATE = {"book_id": "", "grade": ""}


def setup(book_id, grade):
    _STATE["book_id"] = book_id
    _STATE["grade"] = grade


def kp(kid, name, chapter_no, chapter, section, prereq, freq, tag,
       must, conf, types, signs, threshold=0.85):
    return {
        "id": kid,
        "name": name,
        "subject": "历史",
        "stage": "初中",
        "grade": _STATE["grade"],
        "book_id": _STATE["book_id"],
        "chapter_no": chapter_no,
        "chapter": chapter,
        "section": section,
        "prerequisites": [{"id": p, "type": t} for p, t in prereq],
        "xining_exam_frequency": freq,
        "xining_tag": tag,
        "mastery_threshold": threshold,
        "must_know": must,
        "confusions": conf,
        "typical_types": types,
        "mastery_signs": signs,
    }


def q(qid, kpid, qtype, stem, options, answer, explanation, difficulty,
      is_diagnostic, error_focus, tags):
    return {
        "id": qid,
        "kp_id": kpid,
        "type": qtype,
        "stem": stem,
        "options": options,
        "answer": answer,
        "explanation": explanation,
        "difficulty": difficulty,
        "is_diagnostic": is_diagnostic,
        "error_focus": error_focus,
        "tags": tags,
    }


def write_book(filename, K, Q):
    doc = {
        "meta": {
            "subject": "历史",
            "book_id": _STATE["book_id"],
            "stage": "初中",
            "grade": _STATE["grade"],
            "version": "2.0.0",
        },
        "knowledge_points": K,
        "questions": Q,
    }
    p = os.path.join(KB_DIR, filename)
    with io.open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2))
        f.write("\n")
    print("written:", p, len(K), "kp", len(Q), "q")
