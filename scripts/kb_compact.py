# -*- coding: utf-8 -*-
"""紧凑格式 KB 源 -> 标准 JSON。

源文件是纯文本，一行一条记录，字段用 | 分隔，列表内用 ; 分隔：

  KP|<章号>|<序号>|<名称>|<章节>|<小节>|<频率>|<标签>|<必须掌握;...>|<易混;...>|<典型题型;...>|<掌握标志;...>
  Q|<章号>|<序号>|<题型>|<难度>|<诊断0/1>|<错因>|<题干>|<选项1>;<选项2>;...|<答案>|<解析1>;...|<标签>

这样写一册约 70 行，比 JSON 省一半篇幅，便于批量生成与人工校对。
用法：
    python scripts/kb_compact.py data/kb/_src/compact/<slug>_<book>.txt
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "kb")

ERROR_FOCUS = {"concept_confusion", "calculation_slip", "careless_reading",
               "strategy_error", "knowledge_gap"}


def split(text, sep="|"):
    return [x.strip() for x in text.split(sep)]


def splitlist(text):
    if not text or text == "-":
        return []
    return [x.strip().replace("‖", "|") for x in text.split(";") if x.strip()]


def splitopt(text):
    """选项/答案列表：用 ‖ 分隔（选项里常含分号）。

    注意：整体字段在 split() 里已把转义的 ‖ 还原成 |，
    所以这里再按 ‖ 分割会失败——改为按记录级分隔处理：
    选项内部用 ‖，因此在 split() 之前不能还原。
    """
    if not text or text == "-":
        return []
    return [x.strip() for x in text.split("‖") if x.strip()]


def build(src_path, meta):
    with io.open(src_path, encoding="utf-8") as f:
        raw = f.read()
    kps, qs = [], []
    qcount = {}
    for lineno, line in enumerate(raw.split("\n"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = split(line)
        kind = parts[0]
        try:
            if kind == "KP":
                (_, ch, sn, name, chapter, section, freq, tag,
                 must, conf, types, signs) = parts[:12]
                kid = "cnm_%s_%s_%s_%d_%d" % (meta["code"], meta["slug"],
                                                 meta["book"], int(ch), int(sn))
                kps.append({
                    "id": kid, "name": name, "subject": meta["subject"],
                    "stage": meta["stage"], "grade": meta["grade"],
                    "book_id": meta["book"], "chapter_no": int(ch),
                    "chapter": chapter, "section": section,
                    "prerequisites": [],
                    "xining_exam_frequency": freq,
                    "xining_tag": tag, "mastery_threshold": 0.85,
                    "must_know": splitlist(must), "confusions": splitlist(conf),
                    "typical_types": splitlist(types),
                    "mastery_signs": splitlist(signs),
                })
            elif kind == "Q":
                (_, ch, sn, qtype, diff, diag, ef, stem, options, answer,
                 expl, tags) = parts[:12]
                kp_id = "cnm_%s_%s_%s_%d_%d" % (meta["code"], meta["slug"],
                                                 meta["book"], int(ch), int(sn))
                n = qcount.get(kp_id, 0) + 1
                qcount[kp_id] = n
                qid = "q_%s_%s_%d_%d_%02d" % (meta["slug"], meta["book"],
                                              int(ch), int(sn), n)
                opts = splitopt(options)
                if qtype == "judge":
                    opts = ["正确", "错误"]
                elif qtype == "fill":
                    opts = []
                qs.append({
                    "id": qid, "kp_id": kp_id, "type": qtype, "stem": stem,
                    "options": opts, "answer": splitopt(answer),
                    "explanation": splitlist(expl), "difficulty": int(diff),
                    "is_diagnostic": diag == "1", "error_focus": ef,
                    "tags": splitlist(tags),
                })
            else:
                raise ValueError("未知记录类型 %r（第 %d 行）" % (kind, lineno))
        except Exception as e:
            raise ValueError("第 %d 行解析失败：%s\n  %s" % (lineno, e, line[:120]))

    doc = {"meta": meta, "knowledge_points": kps, "questions": qs}
    return doc


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    src = sys.argv[1]
    meta = {
        "subject": sys.argv[2], "slug": sys.argv[3], "book": sys.argv[4],
        "stage": sys.argv[5], "grade": sys.argv[6], "code": sys.argv[7],
        "version": "2.0.0",
    }
    doc = build(src, meta)
    sys.path.insert(0, os.path.join(ROOT, "_build"))
    from kbgen import Book
    b = Book(meta["subject"], meta["stage"], meta["grade"], meta["book"],
             meta["slug"], meta["code"])
    for kp in doc["knowledge_points"]:
        sn = int(kp["id"].rsplit("_", 2)[-1])
        b.kp(kp["chapter_no"], sn, kp["name"],
             kp["chapter"], kp["section"], must=kp["must_know"],
             conf=kp["confusions"], types=kp["typical_types"],
             signs=kp["mastery_signs"], freq=kp["xining_exam_frequency"],
             tag=kp["xining_tag"])
    # 兜底：若某知识点没有诊断题，把该点第一道题标为诊断题
    _seen = set()
    for q in doc["questions"]:
        _k = q["kp_id"]
        if q.get("is_diagnostic"):
            _seen.add(_k)
        elif _k not in _seen:
            q["is_diagnostic"] = True
            _seen.add(_k)

    for q in doc["questions"]:
        # kp_id = cnm_<code>_<slug>_<book>_<ch>_<sn>，取最后两段作为 (章, 序号)
        tail = q["kp_id"].rsplit("_", 2)[-2:]
        ch, sn = int(tail[0]), int(tail[1])
        b.q(ch, sn, q["type"], q["stem"], q["options"],
            q["answer"], q["explanation"], diff=q["difficulty"],
            diag=q["is_diagnostic"], ef=q["error_focus"], tags=q["tags"])
    b.dump()
    return 0


if __name__ == "__main__":
    sys.exit(main())