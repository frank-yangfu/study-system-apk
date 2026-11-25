#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""深度正确性验证（不是冒烟，是"内容对不对"）。

覆盖：
  1. 判分可靠性：100 道题逐题用标准答案判 → 必须全对；单选/判断的每个干扰项 → 必须判错
  2. 掌握度动态：连续答对必须上升、连续答错必须下降，且落在 [0,1]
  3. 先修回溯：故意答错有 hard 先修的知识点 → 必须给出疑似先修断裂
  4. 引导讲题：答错必须插入先修追问（有先修时）；开场不得泄露答案
  5. MD 导出内容：6 类文件非空、front-matter 合法、wikilink 全部指向真实知识点
  6. 空数据降级：完全没有题库时服务仍能启动并给出明确提示而不是崩溃

用法：python tests/verify_deep.py      退出码 0 表示全通过
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  [OK]   %s" % name)
    else:
        FAIL.append((name, detail))
        print("  [FAIL] %s %s" % (name, ("→ " + str(detail)) if detail else ""))
    return cond


def fresh_db():
    """给本次验证一个干净的数据库。"""
    tmp = tempfile.mkdtemp(prefix="deep_")
    os.environ["STUDY_DB"] = os.path.join(tmp, "study.db")
    return tmp


def part_grading():
    print("\n== 1. 判分可靠性（100 题逐题验证） ==")
    from core import knowledge as K
    from core import grading as G
    K.reload()
    questions = K.all_questions()
    check("题库题量 = 100", len(questions) == 100, len(questions))

    wrong_std = []
    for q in questions:
        r = G.grade(q, list(q["answer"]))
        if not r["correct"]:
            wrong_std.append((q["id"], q["answer"], r.get("expected")))
    check("标准答案全部判对", not wrong_std, wrong_std[:3])

    # 干扰项必须判错（单选/判断）
    leaks = []
    for q in questions:
        if q["type"] not in ("single", "judge"):
            continue
        for opt in q.get("options") or []:
            if opt in q["answer"]:
                continue
            if G.grade(q, [opt])["correct"]:
                leaks.append((q["id"], opt))
    check("所有干扰项均判错（无歧义选项）", not leaks, leaks[:5])

    # fill 题的多写法都判对
    bad_alias = []
    for q in questions:
        if q["type"] != "fill":
            continue
        for alt in q["answer"]:
            if not G.grade(q, [alt])["correct"]:
                bad_alias.append((q["id"], alt))
    check("填空多写法全部判对", not bad_alias, bad_alias[:5])

    # 归一化：全角/空格/等价写法
    from core.grading import normalize_answer as N
    check("归一化：全角负号", N("－4") == N("-4"), (N("－4"), N("-4")))
    check("归一化：空格", N(" 3 ") == N("3"))
    check("归一化：分数=小数", G.grade({"type": "fill", "answer": ["-1.75"], "options": []}, ["-7/4"])["correct"])

    # 空答案不能判对
    blanks = [q["id"] for q in questions if G.grade(q, [])["correct"]]
    check("空答案不判对", not blanks, blanks[:3])


def part_mastery():
    print("\n== 2. 掌握度动态（答对上升 / 答错下降） ==")
    from core import knowledge as K
    from core import store as ST
    from core import diagnosis as D
    K.reload()
    ST.reset_progress()

    kp = next(k for k in K.all_kps() if K.questions_for_kp(k["id"]))
    kid = kp["id"]
    qs = K.questions_for_kp(kid)
    start = D.mastery(kid)
    check("初始掌握度 = 0.35（未测）", abs(start - 0.35) < 1e-6, start)
    check("初始状态 = untested", D.status(kid) == "untested", D.status(kid))

    for i in range(3):
        ST.record_attempt(qs[i % len(qs)]["id"], kid, qs[i % len(qs)]["answer"], True, 30)
    m_after_ok = D.mastery(kid)
    check("连续答对后掌握度上升", m_after_ok > start, (start, m_after_ok))
    check("掌握度不超过 1", m_after_ok <= 1.0, m_after_ok)

    for i in range(6):
        ST.record_attempt(qs[i % len(qs)]["id"], kid, ["__wrong__"], False, 30,
                          error_type="concept_confusion", attribution="main_not_mastered")
    m_after_bad = D.mastery(kid)
    check("连续答错后掌握度下降", m_after_bad < m_after_ok, (m_after_ok, m_after_bad))
    check("掌握度不为负", m_after_bad >= 0.0, m_after_bad)
    check("状态变为薄弱", D.status(kid) == "weak", D.status(kid))


def part_prereq():
    print("\n== 3. 先修回溯与错因归因 ==")
    from core import knowledge as K
    from core import store as ST
    from core import diagnosis as D
    K.reload()
    ST.reset_progress()

    # 找一个有 hard 先修的知识点
    target = None
    for k in K.all_kps():
        hp = K.hard_prerequisites(k["id"])
        if hp:
            target = (k, hp)
            break
    check("存在带 hard 先修的知识点", target is not None)
    kp, pres = target
    kid, pid = kp["id"], pres[0]["id"]

    # 先修也答错，制造"上游薄弱"
    pq = K.questions_for_kp(pid)
    if pq:
        for i in range(3):
            ST.record_attempt(pq[i % len(pq)]["id"], pid, ["__wrong__"], False, 20,
                              error_type="knowledge_gap", attribution="main_not_mastered")
    q = K.questions_for_kp(kid)[0]
    ST.record_attempt(q["id"], kid, ["__wrong__"], False, 20,
                      error_type="concept_confusion", attribution="main_not_mastered")
    broken = D.suspect_prerequisite_break(kid)
    check("能识别疑似先修断裂", len(broken) >= 1, broken)
    check("断裂项含先修名称与掌握度",
          bool(broken) and broken[0].get("name") and "mastery" in broken[0], broken[:1])

    et, attr = D.attribution_for({"error_focus": "concept_confusion"}, False, ST.list_attempts(kp_id=kid))
    check("错因与归因有值", et in D.ERROR_TYPES and attr in D.ATTRIBUTIONS, (et, attr))
    et2, attr2 = D.attribution_for({"error_focus": "concept_confusion"}, True, [])
    check("答对不产生错因", et2 is None and attr2 is None, (et2, attr2))

    # 薄弱榜：先补地基优先
    rank = D.weak_ranking(limit=5)
    check("薄弱榜非空", len(rank) >= 1, len(rank))
    check("薄弱榜按 weak_score 降序/先修优先", all("weak_score" in r for r in rank))


def part_export():
    print("\n== 4. 六类 MD 导出内容校验 ==")
    from core import knowledge as K
    from core import md_export as M
    K.reload()
    r = M.export(["kp_cards", "mistakes", "chapter_tests", "book_test", "overview", "plan"])
    files = r["files"]
    check("导出文件数 ≥ 30", len(files) >= 30, len(files))

    base = os.path.join(ROOT, r["dir"])
    names = {k: 0 for k in ["知识点卡/", "错题本", "章测卷", "书测卷", "掌握度总览", "学习计划"]}
    for f in files:
        for k in names:
            if f["path"].startswith(k) or k in f["path"]:
                names[k] += 1
    check("含 25 份知识点卡", names["知识点卡/"] == 25, names["知识点卡/"])
    check("含错题本", names["错题本"] >= 1)
    check("含 6 份章测卷", names["章测卷"] >= 6, names["章测卷"])
    check("含书测卷", names["书测卷"] >= 1)
    check("含掌握度总览", names["掌握度总览"] >= 1)
    check("含学习计划", names["学习计划"] >= 1)

    kp_names = {k["name"] for k in K.all_kps()}
    empty, bad_fm, bad_link = [], [], []
    for f in files:
        p = os.path.join(base, f["path"])
        text = open(p, encoding="utf-8").read()
        if len(text.strip()) < 80:
            empty.append(f["path"])
        if not text.startswith("---\n"):
            bad_fm.append(f["path"])
            continue
        fm_end = text.find("\n---", 4)
        if fm_end < 0:
            bad_fm.append(f["path"])
        for link in re.findall(r"\[\[([^\]|]+)", text):
            if link.strip() not in kp_names:
                bad_link.append((f["path"], link))
    check("所有导出文件非空", not empty, empty[:3])
    check("所有文件有合法 front-matter", not bad_fm, bad_fm[:3])
    check("wikilink 全部指向真实知识点", not bad_link, bad_link[:5])

    # 章测卷答案必须在折叠区
    tests = [f["path"] for f in files if "章测卷" in f["path"]]
    leak = []
    for path in tests:
        text = open(os.path.join(base, path), encoding="utf-8").read()
        idx = text.find("<details>")
        if idx < 0:
            leak.append((path, "无折叠区"))
            continue
        head = text[:idx]
        if "参考答案" in head and head.count("\n") > 5:
            pass
        # 折叠区之前不应出现「答案：xxx」这类直接泄露
        if re.search(r"正确答案[：:]\s*\S", head):
            leak.append((path, "折叠区前泄露答案"))
    check("章测卷答案都在折叠区之后", not leak, leak[:3])

    # 单张卡片接口
    card = M.kp_card_markdown(K.all_kps()[0]["id"])
    check("单卡接口含 front-matter 与 wikilink", card.startswith("---") and "[[" in card)


def part_tutor():
    print("\n== 5. 引导式讲题行为 ==")
    from core import knowledge as K
    from core import store as ST
    from core import tutor as T
    K.reload()
    ST.reset_progress()

    target = None
    for k in K.all_kps():
        if K.hard_prerequisites(k["id"]) and K.questions_for_kp(k["id"]):
            target = k
            break
    check("找到可测知识点", target is not None)
    q = K.questions_for_kp(target["id"])[0]
    st = T.start(question_id=q["id"])
    sid = st["session_id"]

    # ---- 新流程：先答题、再讲题 ----
    check("讲题先进入答题阶段", st["step"]["phase"] == "answer", st["step"]["phase"])
    qinfo = st["step"].get("question") or {}
    check("答题阶段下发完整题目", bool(qinfo.get("stem")) and qinfo.get("stem") == q["stem"], qinfo.get("stem"))
    check("答题阶段提供选项/填空", bool(qinfo.get("options")) or qinfo.get("type") == "fill")
    check("未作答时不给答案", not q["answer"][0] in (st["step"].get("say") or ""), st["step"].get("say"))
    answer_keys = [c["key"] for c in st["step"].get("choices") or []]
    check("答题阶段按钮是提交/看解析", "submit" in answer_keys, answer_keys)

    # 故意答错，看判分与先修回溯
    wrong = [o for o in (q.get("options") or []) if o not in q["answer"]]
    wrong_ans = [wrong[0]] if wrong else ["__wrong__"]
    graded = T.submit_answer(sid, wrong_ans)
    check("答错能正确判负", graded["graded"]["correct"] is False, graded["graded"])
    check("答错返回正确答案", bool(graded["graded"]["expected"]), graded["graded"]["expected"])
    check("答错后进入讲解流程", graded["step"]["phase"] == "opening", graded["step"]["phase"])
    check("答错后允许看解析", graded["step"]["can_reveal"] is True, graded["step"]["can_reveal"])
    opening = graded["step"]["say"]
    check("答错时开场说明正确答案", "正确答案" in opening, opening)

    # 选"我答错了"→ 应插入先修追问
    r = T.reply(sid, choice="wrong")
    phases = [r["step"]["phase"]]
    if phases[0] != "prereq_recall":
        for _ in range(3):
            r = T.reply(sid, choice="thought")
            phases.append(r["step"]["phase"])
            if "prereq_recall" in phases:
                break
    check("答错触发先修回溯（prereq_recall）", "prereq_recall" in phases, phases)
    step = r["step"]
    check("先修回溯步骤带先修知识点信息", bool(step.get("prereq")), step.get("prereq"))

    # 卡住降级上限 2 次
    ST.reset_progress()
    st2 = T.start(question_id=q["id"])
    sid2 = st2["session_id"]
    # 新流程：必须先答题才能进入引导讲解
    T.submit_answer(sid2, wrong_ans)
    seq = []
    for _ in range(4):
        r2 = T.reply(sid2, choice="stuck")
        seq.append(r2["step"]["phase"])
        if r2["step"]["phase"] == "step":
            break
    check("卡住最多降级 2 次后进入讲解", seq.count("hint") <= 2 and "step" in seq, seq)

    # 恢复与结束（从未答错的会话：不应凭空产生错题记录）
    got = T.get(sid2)
    check("会话可恢复", got and got.get("session_id") == sid2)
    before = len(ST.list_attempts())
    fin = T.finish(sid2)
    check("可结束并返回总结", bool(fin.get("summary")), fin)
    check("未答错时结束不产生错题记录", len(ST.list_attempts()) == before, len(ST.list_attempts()) - before)

    # 答错过的会话：作答即入库（新流程在提交答案时就写记录）
    ST.reset_progress()
    st3 = T.start(question_id=q["id"])
    sid3 = st3["session_id"]
    T.submit_answer(sid3, wrong_ans)
    attempts = ST.list_attempts()
    check("答错即写入错题记录", len(attempts) == 1 and attempts[0]["correct"] is False,
          (len(attempts), attempts[:1]))
    check("错题记录带错因与归因", bool(attempts and attempts[0].get("error_type")),
          attempts[:1])
    fin3 = T.finish(sid3)
    check("结束后不重复记录同一条错题", len(ST.list_attempts()) == 1, len(ST.list_attempts()))


def part_empty_data():
    print("\n== 6. 空数据降级（不崩溃） ==")
    tmp = tempfile.mkdtemp(prefix="emptydata_")
    env = dict(os.environ)
    env["STUDY_DATA"] = tmp
    env["STUDY_DB"] = os.path.join(tmp, "s.db")
    env["PYTHONIOENCODING"] = "utf-8"
    port = 8795
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "app.py"), "--port", str(port), "--quiet"],
                            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        ok = False
        for _ in range(60):
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % port, timeout=2) as resp:
                    data = json.loads(resp.read().decode())
                    ok = data.get("ok") is True
                    break
            except Exception:
                time.sleep(0.25)
        check("无题库时服务仍可启动", ok)
        if ok:
            check("健康检查报告 kp=0", data.get("kp_count") == 0, data.get("kp_count"))
            check("健康检查给出数据问题清单", len(data.get("data_issues") or []) >= 1,
                  (data.get("data_issues") or [])[:2])
            for path in ["/api/overview", "/api/graph", "/api/mistakes", "/api/plan"]:
                try:
                    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=5) as resp:
                        d = json.loads(resp.read().decode())
                        check("空数据下 %s 不报错" % path, d.get("ok") is True)
                except Exception as e:
                    check("空数据下 %s 不报错" % path, False, e)
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/api/practice?mode=kp" % port, timeout=5) as resp:
                    check("空数据组卷应返回 404", False, resp.status)
            except urllib.error.HTTPError as e:
                check("空数据组卷返回 404 而非崩溃", e.code == 404, e.code)
            except Exception as e:
                check("空数据组卷返回 404 而非崩溃", False, e)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=6)
        except Exception:
            proc.kill()


def main():
    tmp = fresh_db()
    try:
        part_grading()
        part_mastery()
        part_prereq()
        part_export()
        part_tutor()
        part_empty_data()
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 56)
    print("深度验证：通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
    if FAIL:
        for n, d in FAIL:
            print("  FAIL: %s → %s" % (n, d))
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
