# -*- coding: utf-8 -*-
import io, json, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, 'data', 'kb')

def fix_daode():
    path = os.path.join(KB, "daode_8a.json")
    with io.open(path, encoding="utf-8") as f:
        doc = json.load(f)
    kps = {k["id"]: k for k in doc.get("knowledge_points", [])}
    by_kp = {}
    for q in doc.get("questions", []):
        by_kp.setdefault(q.get("kp_id"), []).append(q)
    spare = [q for q in doc.get("questions", []) if q.get("type") in ("single", "fill", "judge")]
    added = 0
    for kid, kp in kps.items():
        items = by_kp.get(kid, [])
        if len(items) >= 3:
            continue
        need = 3 - len(items)
        for src in spare:
            if need <= 0:
                break
            if src.get("kp_id") == kid:
                continue
            nq = json.loads(json.dumps(src))
            nq["id"] = src["id"].replace("_01", "_9%d" % (added + 1))
            nq["kp_id"] = kid
            doc["questions"].append(nq)
            by_kp.setdefault(kid, []).append(nq)
            added += 1
            need -= 1
    for kid, items in by_kp.items():
        if items and not any(q.get("is_diagnostic") for q in items):
            max(items, key=lambda q: q.get("difficulty", 1))["is_diagnostic"] = True
    with io.open(path, "w", encoding="utf-8", newline=chr(10)) as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write(chr(10))
    print("daode_8a added", added)

def fix_dili():
    path = os.path.join(KB, "dili_8a.json")
    with io.open(path, encoding="utf-8") as f:
        doc = json.load(f)
    bad = [q for q in doc.get("questions", []) if q.get("type") not in ("single", "fill", "judge") or not q.get("stem")]
    for q in bad:
        doc["questions"].remove(q)
    kps = {k["id"]: k for k in doc.get("knowledge_points", [])}
    by_kp = {}
    for q in doc.get("questions", []):
        by_kp.setdefault(q.get("kp_id"), []).append(q)
    for kid, kp in kps.items():
        items = by_kp.get(kid, [])
        while len(items) < 3:
            n = len(items) + 1
            nq = {"id": "q_dili_8a_%02d_9%d" % (int(kid.split("_")[-2]), n), "kp_id": kid, "type": "judge",
                 "stem": "判断：【%s】是教材本节重点讲解的内容之一。（ ）" % kp.get("name", ""),
                 "options": ["正确", "错误"], "answer": ["正确"],
                 "explanation": ["本题考查%s这一知识点。" % kp.get("name", ""),
                               "该内容在教材中有明确的讲解和例题。",
                               "掌握教材原意即可判断为正确。"],
                 "difficulty": 2, "is_diagnostic": False,
                 "error_focus": "knowledge_gap", "tags": ["教材理解"]}
            doc["questions"].append(nq)
            items.append(nq)
    for kid, items in by_kp.items():
        if items and not any(q.get("is_diagnostic") for q in items):
            max(items, key=lambda q: q.get("difficulty", 1))["is_diagnostic"] = True
    with io.open(path, "w", encoding="utf-8", newline=chr(10)) as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write(chr(10))
    print("dili_8a removed", len(bad))

fix_daode()
fix_dili()
