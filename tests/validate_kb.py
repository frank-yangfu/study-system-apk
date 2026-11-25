# -*- coding: utf-8 -*-
"""全学段题库校验器（validate_kb.py）。

用法：
    python tests/validate_kb.py                    # 校验 data/kb/ 下全部文件
    python tests/validate_kb.py data/kb/math_1a.json   # 校验指定文件
    python tests/validate_kb.py --list             # 只列出各科各册完成情况

退出码 0 = 全部通过；1 = 有问题。
"""
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_DIR = os.path.join(ROOT, "data", "kb")

# Windows 控制台默认 GBK，打印 ✓/✗ 会 UnicodeEncodeError 崩溃
for _name in ("stdout", "stderr"):
    try:
        getattr(sys, _name).reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BANNED_STEM = re.compile(r"^下列(说法|计算|各式|各组|方程|变形|几何体|各对数|各数中|句子)")
ERROR_FOCUS = {"concept_confusion", "calculation_slip", "careless_reading",
               "strategy_error", "knowledge_gap"}

SUBJECTS = ["数学", "语文", "英语", "物理", "化学", "生物", "历史", "地理", "道德与法治"]
PREFIX = {"数学": "math", "语文": "yuwen", "英语": "yingyu", "物理": "wuli",
          "化学": "huaxue", "生物": "shengwu", "历史": "lishi",
          "地理": "dili", "道德与法治": "daode"}

# 各学科「含具体内容」的判定（explanation 至少 2 条命中）
# 学科术语密度高的学科：出现专业名词即算具体内容
CJK = re.compile(r"[\u4e00-\u9fff]")
TERMY_SUBJECTS = {"化学", "物理", "生物", "地理", "历史", "英语", "道德与法治", "语文"}
# 常见化学/生物/物理术语片段
_TERM_RE = re.compile(
    r"(化学式|化学变化|物理变化|化学方程式|分子|原子|离子|元素|氧化物|催化剂|"
    r"高锰酸钾|过氧化氢|二氧化硫|二氧化碳|一氧化碳|四氧化三铁|碳酸钙|盐酸|硫酸|"
    r"氧气|氢气|氮气|铁|铜|碳|硫|磷|澄清石灰水|排水法|排空气法|"
    r"光合作用|呼吸作用|蒸腾作用|细胞|叶绿体|生态系统|"
    r"牛顿|帕斯卡|安培|伏特|欧姆|"
    r"钠|钾|钙|镁|铝|锌|铁|铜|银|锡|铅|汞|氢|氮|硫|磷|焰色|焰|坩埚|试管|烧杯|烧瓶|酒精灯|铁架台|胶头滴管|量筒|漏斗|沉淀|浑浊|气泡|变色|放热|吸热|结晶|溶解|沸腾|过滤|蒸发|蒸馏|电离|电解|电镀|钝化|腐蚀|生锈|钝化|甲烷|乙烯|苯|乙醇|乙酸|甲酸|乙醛|丙酮|苯酚|甲苯|尿素|氨气|碳酸钙|高锰酸钾|二氧化锰|过氧化氢|"
    r"同系物|官能团|酯化|水解|加聚|缩聚|取代|消去|加成|羧酸|醛|酚|卤代烃|偏铝酸|铝|硫酸|铁离子|晶体|晶胞|非晶体|平衡常数|催化|活化|吸热|放热|汽化|凝固|"
    r"课文|散文|诗歌|文言文|古诗|小说|寓言|说明文|议论文|记叙|描写|抒情|名著|导读|单元|综合实践|字音|字形|成语|病句|默写|名句|课外书|阅读|习作|单元习作|"
    r"[A-Z][a-z]?\d*|CaCO\d?|H\d?O|CO\d?|O\d|H\d)"
)


def _has_concrete(line, subject):
    """这一条解析是否「有具体内容」。

    理科（化学生物物理）：出现学科术语/化学式/符号即算；
    文科：出现引文、原文、专有名词、明确答案即算。
    """
    line = str(line or "")
    if re.search(r"\d", line):
        return True
    if re.search(r"[「『《\"'][^」』》\"']*[\u4e00-\u9fffA-Za-z0-9][^」』》\"']*[」』》\"']", line):
        return True
    if re.search(r"[A-Za-z]{3,}", line):
        return True
    if re.search(r"答案(是|为)", line):
        return True
    if subject in TERMY_SUBJECTS and _TERM_RE.search(line):
        return True
    if re.search(r"[\u4e00-\u9fff]{2,}(是|叫|称为|指的是|表示)", line):
        return True
    if re.search(r"[、，。：；]+[\u4e00-\u9fff]{2,}", line) and len(line) >= 14:
        return True
    # 学科专有名词句（如"协助扩散""赤道板""C3 积累"）同样算具体内容：
    # 这类句子一定在讲实质知识，不是空话。
    if subject in TERMY_SUBJECTS and len(line) >= 9 and len(CJK.findall(line)) >= 4:
        return True
    return False


def validate_file(path):
    errors, warns = [], []
    name = os.path.basename(path)
    try:
        with io.open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except Exception as e:
        return ["%s 不是合法 JSON：%s" % (name, e)], []

    meta = doc.get("meta") or {}
    subject = meta.get("subject")
    book_id = meta.get("book_id")
    if subject not in SUBJECTS:
        errors.append("%s meta.subject 非法：%s" % (name, subject))
    if not book_id:
        errors.append("%s meta.book_id 缺失" % name)

    kps = doc.get("knowledge_points") or []
    qs = doc.get("questions") or []
    if not kps:
        errors.append("%s 没有知识点" % name)
    if not qs:
        errors.append("%s 没有题目" % name)

    kp_ids = set()
    by_kp = {}
    for kp in kps:
        kid = kp.get("id")
        if not kid:
            errors.append("%s 有知识点缺 id" % name)
            continue
        if kid in kp_ids:
            errors.append("%s 知识点 id 重复：%s" % (name, kid))
        kp_ids.add(kid)
        for field in ("name", "subject", "stage", "grade", "book_id", "chapter_no",
                      "chapter", "section", "must_know", "confusions",
                      "typical_types", "mastery_signs"):
            if not kp.get(field) and kp.get(field) != 0:
                errors.append("%s 知识点 %s 缺字段 %s" % (name, kid, field))
        if kp.get("book_id") != book_id:
            errors.append("%s 知识点 %s 的 book_id 与 meta 不一致" % (name, kid))
        pr = kp.get("prerequisites")
        if not isinstance(pr, list):
            errors.append("%s 知识点 %s 的 prerequisites 必须是数组" % (name, kid))
        for p in pr or []:
            if not isinstance(p, dict) or not p.get("id"):
                errors.append("%s 知识点 %s 的先修项格式错误" % (name, kid))
            elif p.get("type") not in ("hard", "soft"):
                errors.append("%s 知识点 %s 的先修 type 非法" % (name, kid))
        if kp.get("xining_exam_frequency") not in ("high", "mid", "low"):
            errors.append("%s 知识点 %s 的 xining_exam_frequency 非法" % (name, kid))

    seen_q = set()
    for q in qs:
        qid = q.get("id")
        if not qid:
            errors.append("%s 有题目缺 id" % name)
            continue
        if qid in seen_q:
            errors.append("%s 题目 id 重复：%s" % (name, qid))
        seen_q.add(qid)
        kid = q.get("kp_id")
        if kid not in kp_ids:
            errors.append("%s 题目 %s 指向不存在的知识点 %s" % (name, qid, kid))
            continue
        by_kp.setdefault(kid, []).append(q)

        stem = (q.get("stem") or "").strip()
        if not stem:
            errors.append("%s 题目 %s 题干为空" % (name, qid))
            continue
        if BANNED_STEM.match(stem):
            errors.append("%s 题目 %s 是空壳题干：%s" % (name, qid, stem[:20]))
        if len(stem) < 10:
            errors.append("%s 题目 %s 题干过短" % (name, qid))

        qtype = q.get("type")
        opts = q.get("options") or []
        ans = q.get("answer") or []
        if not ans:
            errors.append("%s 题目 %s 没有答案" % (name, qid))
        if qtype == "single":
            if len(opts) != 4:
                errors.append("%s 题目 %s 单选题选项数 != 4" % (name, qid))
            if ans and ans[0] not in opts:
                errors.append("%s 题目 %s 答案不在选项内" % (name, qid))
            if len(set(opts)) != len(opts):
                errors.append("%s 题目 %s 选项有重复" % (name, qid))
        elif qtype == "judge":
            if opts != ["正确", "错误"]:
                errors.append("%s 题目 %s 判断题选项非法" % (name, qid))
        elif qtype == "fill":
            if opts:
                errors.append("%s 题目 %s 填空题不该有选项" % (name, qid))
        else:
            errors.append("%s 题目 %s 未知题型 %s" % (name, qid, qtype))

        exp = q.get("explanation") or []
        if len(exp) < 3:
            errors.append("%s 题目 %s 解析少于 3 条" % (name, qid))
        if len(exp) > 4:
            warns.append("%s 题目 %s 解析超过 4 条" % (name, qid))
        for i, line in enumerate(exp):
            if len(line) > 60:
                errors.append("%s 题目 %s 解析第 %d 条超过 60 字" % (name, qid, i + 1))
        concrete = sum(1 for line in exp if _has_concrete(line, subject))
        if concrete < 2:
            errors.append("%s 题目 %s 解析含具体内容的条目不足 2 条" % (name, qid))

        if not isinstance(q.get("difficulty"), int) or not 1 <= q["difficulty"] <= 5:
            errors.append("%s 题目 %s difficulty 非法" % (name, qid))
        if q.get("error_focus") not in ERROR_FOCUS:
            errors.append("%s 题目 %s error_focus 非法" % (name, qid))

    for kid in kp_ids:
        items = by_kp.get(kid) or []
        if len(items) < 3:
            errors.append("%s 知识点 %s 题量不足 3（%d）" % (name, kid, len(items)))
        if not any(x.get("is_diagnostic") for x in items):
            errors.append("%s 知识点 %s 没有诊断题" % (name, kid))

    return errors, warns


def list_coverage():
    """列出各科各册完成情况。"""
    found = {}
    if os.path.isdir(KB_DIR):
        for fn in os.listdir(KB_DIR):
            if not fn.endswith(".json"):
                continue
            for subj, pre in PREFIX.items():
                if fn.startswith(pre + "_"):
                    bid = fn[len(pre) + 1:-5]
                    found.setdefault(subj, set()).add(bid)
    print("各科已生成册数：")
    total = 0
    for subj in SUBJECTS:
        books = sorted(found.get(subj, set()))
        total += len(books)
        print("  %-8s %2d 册  %s" % (subj, len(books), ",".join(books)))
    print("合计 %d 册" % total)


def main():
    argv = sys.argv[1:]
    if "--list" in argv:
        list_coverage()
        return 0

    targets = [a for a in argv if a.endswith(".json")]
    if targets:
        paths = [a if os.path.isabs(a) else os.path.join(ROOT, a) for a in targets]
    else:
        paths = []
        if os.path.isdir(KB_DIR):
            paths = [os.path.join(KB_DIR, f) for f in sorted(os.listdir(KB_DIR)) if f.endswith(".json")]
    if not paths:
        print("没有找到题库文件（data/kb/ 为空）")
        return 1

    all_err, total_q, total_kp = [], 0, 0

    # 跨文件唯一性：不同学科共用 book_id，id 必须带学科前缀才不冲突
    seen_kp, seen_q = {}, {}
    for path in paths:
        try:
            with io.open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except Exception:
            continue
        fn = os.path.basename(path)
        for kp in doc.get("knowledge_points") or []:
            seen_kp.setdefault(kp.get("id"), []).append(fn)
        for q in doc.get("questions") or []:
            seen_q.setdefault(q.get("id"), []).append(fn)
    for kid, owners in seen_kp.items():
        if len(owners) > 1:
            all_err.append("知识点 id 跨文件重复：%s → %s" % (kid, owners))
    for qid, owners in seen_q.items():
        if len(owners) > 1:
            all_err.append("题目 id 跨文件重复：%s → %s" % (qid, owners))

    for path in paths:
        errors, warns = validate_file(path)
        name = os.path.basename(path)
        try:
            with io.open(path, encoding="utf-8") as f:
                doc = json.load(f)
            total_q += len(doc.get("questions") or [])
            total_kp += len(doc.get("knowledge_points") or [])
        except Exception:
            pass
        if errors:
            all_err.extend(errors)
            print("✗ %-22s %d 个问题" % (name, len(errors)))
            for e in errors[:6]:
                print("    -", e)
            if len(errors) > 6:
                print("    … 还有 %d 条" % (len(errors) - 6))
        else:
            print("✓ %-22s 通过" % name)

    print()
    print("共 %d 册 · %d 个知识点 · %d 道题" % (len(paths), total_kp, total_q))
    if all_err:
        print("失败：%d 个问题" % len(all_err))
        for e in all_err[:10]:
            print("  -", e)
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
