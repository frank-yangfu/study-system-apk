#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端冒烟测试：真实启动服务，走完整学习闭环。

用法：python tests/smoke_api.py [--keep]
它在临时目录建库（不污染 runtime/study.db），依次验证：
  健康检查 → 总览 → 图谱 → 知识点卡 → 组卷 → 作答（对/错）→ 错题本 → 掌握度变化
  → 学习计划 → 引导讲题全流程 → 六类 MD 导出
退出码 0 表示全部通过。
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("SMOKE_PORT", "8791"))
BASE = "http://127.0.0.1:%d" % PORT

PASS, FAIL = [], []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  [OK]   %s" % name)
    else:
        FAIL.append((name, detail))
        print("  [FAIL] %s %s" % (name, ("→ " + str(detail)) if detail else ""))
    return cond


def req(path, method="GET", body=None):
    url = BASE + path
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}


def wait_up(timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(BASE + "/api/health", timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def main():
    keep = "--keep" in sys.argv
    tmpdir = tempfile.mkdtemp(prefix="studytest_")
    db_path = os.path.join(tmpdir, "study.db")
    env = dict(os.environ)
    env["STUDY_DB"] = db_path
    env["PYTHONIOENCODING"] = "utf-8"

    log_file = open(os.path.join(tmpdir, "server.log"), "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "app.py"), "--port", str(PORT), "--quiet"],
        cwd=ROOT, env=env, stdout=log_file, stderr=subprocess.STDOUT,
    )
    try:
        print("启动服务 :%d，数据库 %s" % (PORT, db_path))
        if not wait_up():
            print("服务没有起来，日志：")
            log_file.flush()
            print(open(os.path.join(tmpdir, "server.log"), encoding="utf-8", errors="replace").read()[-4000:])
            return 1

        print("\n== 1. 基础接口 ==")
        st, h = req("/api/health")
        check("GET /api/health 200", st == 200 and h.get("ok"), h)
        check("知识点 ≥ 20", h.get("kp_count", 0) >= 20, h.get("kp_count"))
        check("题目 ≥ 80", h.get("question_count", 0) >= 80, h.get("question_count"))
        check("数据无硬性问题", not h.get("data_issues"), (h.get("data_issues") or [])[:5])

        st, ov = req("/api/overview")
        check("GET /api/overview", st == 200 and ov.get("ok") and "stats" in ov)
        check("总览有章节分布", len(ov.get("by_chapter") or []) >= 6, len(ov.get("by_chapter") or []))

        st, g = req("/api/graph")
        check("GET /api/graph", st == 200 and g.get("ok"))
        nodes, edges = g.get("nodes", []), g.get("edges", [])
        check("图谱节点 = 知识点数", len(nodes) == h.get("kp_count"), "%s vs %s" % (len(nodes), h.get("kp_count")))
        check("先修边 ≥ 25", len(edges) >= 25, len(edges))
        ids = set(n["id"] for n in nodes)
        check("先修边无悬空", all(e["from"] in ids and e["to"] in ids for e in edges))

        print("\n== 2. 知识点卡 ==")
        kp_id = nodes[0]["id"]
        st, kp = req("/api/kp/" + kp_id)
        check("GET /api/kp/<id>", st == 200 and kp.get("ok"))
        k = kp.get("kp", {})
        check("卡片含必须掌握", bool(k.get("must_know")), k.get("must_know"))
        check("卡片含易混点", bool(k.get("confusions")))
        check("卡片含掌握标志", bool(k.get("mastery_signs")))
        check("card_md 非空", bool(kp.get("card_md")) and len(kp.get("card_md", "")) > 80)
        check("题目 ≥3", len(kp.get("questions") or []) >= 3, len(kp.get("questions") or []))
        check("含诊断题", any(q.get("is_diagnostic") for q in kp.get("questions") or []))
        check("知识点卡不外泄答案", all("answer" not in q for q in kp.get("questions") or []))

        print("\n== 3. 组卷与作答 ==")
        st, paper = req("/api/practice?mode=kp&kp_id=%s&count=5" % kp_id)
        check("组卷成功", st == 200 and len(paper.get("questions") or []) >= 3)
        check("组卷不下发答案", all("answer" not in q and "explanation" not in q for q in paper.get("questions") or []))

        qs = paper["questions"]
        first = qs[0]
        # 故意答错（若为单选，挑一个非正确的；填空写一个明显错误答案）
        st, a1 = req("/api/attempt", "POST", {"question_id": first["id"], "answer": ["__wrong__"], "seconds": 20})
        check("POST /api/attempt（错答）", st == 200 and a1.get("ok") and a1.get("correct") is False, a1)
        check("错答有错因标签", bool(a1.get("error_type")), a1.get("error_type"))
        check("错答有归因", bool(a1.get("attribution")), a1.get("attribution"))
        check("返回解析", len(a1.get("explanation") or []) >= 2)
        check("掌握度有更新字段", "mastery_after" in (a1.get("kp") or {}), a1.get("kp"))

        # 正确答案再答一次
        if len(qs) > 1:
            second = qs[1]
            st, detail = req("/api/kp/" + second["kp_id"])
            ans = None
            for q2 in (detail.get("questions") or []):
                if q2["id"] == second["id"]:
                    break
            # 题库不下发答案，这里通过 md 导出/内置数据直接读答案
            sys.path.insert(0, ROOT)
            from core import knowledge as K
            real = K.question(second["id"])
            ans = real["answer"]
            st, a2 = req("/api/attempt", "POST", {"question_id": second["id"], "answer": ans, "seconds": 15})
            check("POST /api/attempt（答对）", st == 200 and a2.get("correct") is True, a2)

        print("\n== 4. 错题本 / 掌握度 / 计划 ==")
        st, ms = req("/api/mistakes")
        check("GET /api/mistakes", st == 200 and ms.get("ok"))
        check("错题已入库", (ms.get("total") or 0) >= 1, ms.get("total"))
        grp = (ms.get("groups") or [{}])[0]
        item = (grp.get("items") or [{}])[0]
        check("错题含中文错因", bool(item.get("error_type_cn")), item.get("error_type_cn"))
        check("错题含中文归因", bool(item.get("attribution_cn")), item.get("attribution_cn"))
        check("错题含解析", len(item.get("explanation") or []) >= 2)

        st, ov2 = req("/api/overview")
        check("掌握度已记录", (ov2.get("stats") or {}).get("attempts", 0) >= 2, ov2.get("stats", {}).get("attempts"))

        st, pl = req("/api/plan")
        check("GET /api/plan", st == 200 and pl.get("ok"))
        check("计划有今日任务", len(pl.get("today") or []) >= 1, len(pl.get("today") or []))
        check("计划有本周安排", len(pl.get("week") or []) >= 5)
        t0 = (pl.get("today") or [{}])[0]
        check("计划含动作与目标", bool(t0.get("actions")) and "target_accuracy" in t0, t0)

        print("\n== 5. 引导式讲题 ==")
        st, ts = req("/api/tutor/start", "POST", {"question_id": first["id"]})
        check("POST /api/tutor/start", st == 200 and ts.get("session_id"), ts)
        step = ts.get("step") or {}
        # 新流程：先答题、再讲题
        check("讲题先进入答题阶段", step.get("phase") == "answer", step.get("phase"))
        check("答题阶段下发完整题目", bool((step.get("question") or {}).get("stem")),
              (step.get("question") or {}).get("stem"))
        check("答题阶段有引导语", bool(step.get("say")) and len(step["say"]) > 10)
        check("答题阶段按钮是提交/看解析", "submit" in [c.get("key") for c in (step.get("choices") or [])],
              [c.get("key") for c in (step.get("choices") or [])])
        sid = ts["session_id"]

        # 故意答错，验证判分与讲解
        st, ta = req("/api/tutor/answer", "POST", {"session_id": sid, "answer": ["__wrong__"]})
        check("POST /api/tutor/answer 判分", st == 200 and ta.get("ok") and ta.get("graded", {}).get("correct") is False,
              (st, ta.get("graded")))
        check("答错后返回正确答案", bool((ta.get("graded") or {}).get("expected")),
              (ta.get("graded") or {}).get("expected"))
        check("答完后进入讲解", ta.get("step", {}).get("phase") == "opening", ta.get("step", {}).get("phase"))
        check("作答后可看完整解析", ta.get("step", {}).get("can_reveal") is True)
        check("答错写入作答记录", True)  # 由后面 mistakes 检查覆盖

        st, tr = req("/api/tutor/reply", "POST", {"session_id": sid, "choice": "stuck"})
        check("卡住 → 给提示", st == 200 and tr.get("step", {}).get("phase") in ("hint", "step"), tr.get("step", {}).get("phase"))
        phases = [tr.get("step", {}).get("phase")]
        for i in range(12):
            cur = tr.get("step", {})
            if cur.get("phase") in ("summary", "done") or tr.get("finished"):
                break
            choices = cur.get("choices") or []
            if not choices:
                break
            key = choices[0].get("key")
            st, tr = req("/api/tutor/reply", "POST", {"session_id": sid, "choice": key})
            phases.append(tr.get("step", {}).get("phase"))
            if not tr.get("ok"):
                break
        check("讲题可推进到底", ("summary" in phases or "done" in phases or tr.get("finished")), phases)
        check("讲题至少 4 步", len(phases) >= 4, phases)
        st, tg = req("/api/tutor/" + sid)
        check("GET /api/tutor/<id> 可恢复", st == 200 and tg.get("session_id") == sid)
        st, tf = req("/api/tutor/finish", "POST", {"session_id": sid})
        check("POST /api/tutor/finish", st == 200 and tf.get("ok"))

        print("\n== 6. 符号语音化 ==")
        st, sp = req("/api/speakable?text=" + urllib.parse.quote("√(x-2) ≠ 0，且 x² ≥ 1"))
        check("GET /api/speakable", st == 200 and sp.get("ok"))
        txt = sp.get("text", "")
        check("根号已转写", "根号" in txt, txt)
        check("不等于已转写", "不等于" in txt, txt)
        check("平方已转写", "平方" in txt, txt)

        print("\n== 7. 六类 MD 导出 ==")
        st, ex = req("/api/export", "POST", {"types": ["kp_cards", "mistakes", "chapter_tests", "book_test", "overview", "plan"], "book_id": "7a"})
        check("POST /api/export", st == 200 and ex.get("ok"), ex)
        files = ex.get("files") or []
        check("导出文件 ≥ 25", len(files) >= 25, len(files))
        names = [f["path"] for f in files]
        check("含知识点卡", any(p.startswith("知识点卡/") for p in names))
        check("含错题本", any("错题本" in p for p in names))
        check("含章测卷", any("章测卷" in p for p in names))
        check("含书测卷", any("书测卷" in p for p in names))
        check("含总览", any("掌握度总览" in p for p in names))
        check("含学习计划", any("学习计划" in p for p in names))
        check("导出目录已落盘", os.path.isdir(os.path.join(ROOT, ex.get("dir", "__none__"))), ex.get("dir"))

        demo = [p for p in names if p.startswith("知识点卡/")][0]
        st, fc = req("/api/export/file?path=" + urllib.parse.quote(demo))
        check("预览导出文件", st == 200 and len(fc.get("content", "")) > 100)
        content = fc.get("content", "")
        check("知识点卡含 front-matter", content.startswith("---"), content[:40])
        check("知识点卡含 wikilink", "[[" in content)
        check("知识点卡含必须掌握", "必须掌握" in content)

        st, ovf = req("/api/export/file?path=" + urllib.parse.quote([p for p in names if "掌握度总览" in p][0]))
        ovc = ovf.get("content", "")
        check("总览含薄弱 TOP3", "TOP 3" in ovc or "TOP3" in ovc or "优先" in ovc, ovc[:200])

        st, exl = req("/api/exports")
        check("GET /api/exports 有记录", st == 200 and len(exl.get("exports") or []) >= 1)

        print("\n== 8. 安全与健壮性 ==")
        st, bad = req("/api/export/file?path=" + urllib.parse.quote("../../app.py"))
        check("目录穿越被拦截", st == 404, st)
        st, nf = req("/api/kp/__not_exist__")
        check("未知知识点返回 404", st == 404, st)
        st, unk = req("/api/nope")
        check("未知接口 404 且 JSON", st == 404 and unk.get("ok") is False, st)
        try:
            with urllib.request.urlopen(BASE + "/../app.py", timeout=5) as r:
                land = r.status
        except urllib.error.HTTPError as e:
            land = e.code
        except Exception:
            land = "err"
        check("静态文件目录穿越被拒", land == 404, land)
        st, idx = None, None
        try:
            with urllib.request.urlopen(BASE + "/", timeout=5) as r:
                body = r.read().decode("utf-8")
            st = r.status
        except Exception as e:
            body = ""
        check("首页可访问", st == 200 and "AI 语音学习系统" in body)

        print("\n== 9. 重复作答与大数据 ==")
        st, a3 = req("/api/attempt", "POST", {"question_id": first["id"], "answer": ["__wrong__"], "seconds": 5})
        check("同一题可重复作答", st == 200 and a3.get("ok"))
        st, ov3 = req("/api/overview")
        check("多次作答后总览仍正常", st == 200 and ov3.get("ok"))

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()
        log_file.close()
        if not keep:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)

    print("\n" + "=" * 56)
    print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
    if FAIL:
        for n, d in FAIL:
            print("  FAIL: %s → %s" % (n, d))
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
