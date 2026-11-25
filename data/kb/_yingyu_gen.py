# -*- coding: utf-8 -*-
"""Build four yingyu KB JSON files from data/kb/_yingyu_books_data.json."""
import io, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "_yingyu_books_data.json")

STAGE_CODE = {"小学": "p", "高中": "s"}

def build(book, extras=None):
    meta = book["meta"]
    code = STAGE_CODE[meta["stage"]]
    bid = meta["book_id"]
    kps, qs = [], []
    kps_data = list(book["kps"]) + list((extras or {}).get(bid, []))
    for kp in kps_data:
        kid = "cnm_%s_yingyu_%s_%s_%s" % (code, bid, kp["ch"], kp["n"])
        item = {
            "id": kid,
            "name": kp["name"],
            "subject": "英语",
            "stage": meta["stage"],
            "grade": meta["grade"],
            "book_id": bid,
            "chapter_no": kp["ch"],
            "chapter": kp["chapter"],
            "section": kp["section"],
            "prerequisites": kp.get("prereq", []),
            "xining_exam_frequency": kp["freq"],
            "xining_tag": kp["tag"],
            "mastery_threshold": 0.85,
            "must_know": kp["must_know"],
            "confusions": kp["confusions"],
            "typical_types": kp["typical_types"],
            "mastery_signs": kp["mastery_signs"],
        }
        kps.append(item)
        for idx, q in enumerate(kp["questions"], 1):
            qid = "q_yingyu_%s_%s_%s_%02d" % (bid, kp["ch"], kp["n"], idx)
            qs.append({
                "id": qid,
                "kp_id": kid,
                "type": q["type"],
                "stem": q["stem"],
                "options": q["options"],
                "answer": q["answer"],
                "explanation": q["explanation"],
                "difficulty": q["difficulty"],
                "is_diagnostic": bool(q.get("diagnostic", False)),
                "error_focus": q["focus"],
                "tags": q["tags"],
            })
    return {"meta": meta, "knowledge_points": kps, "questions": qs}

def main():
    with io.open(DATA, encoding="utf-8") as f:
        books = json.load(f)
    extras_path = os.path.join(HERE, "_yingyu_extra_kps.json")
    extras = {}
    if os.path.exists(extras_path):
        with io.open(extras_path, encoding="utf-8") as f:
            extras = json.load(f)
    for book in books:
        bid = book["meta"]["book_id"]
        out = os.path.join(HERE, "yingyu_%s.json" % bid)
        doc = build(book, extras)
        with io.open(out, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("wrote", out, len(doc["knowledge_points"]), "kps", len(doc["questions"]), "qs")

if __name__ == "__main__":
    main()
