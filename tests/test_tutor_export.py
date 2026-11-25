# -*- coding: utf-8 -*-
"""tutor / speakable / md_export 自测（仅标准库 unittest）。

运行：
    python -m unittest tests.test_tutor_export -v
或：
    python tests/test_tutor_export.py

说明：测试使用临时 sqlite 库（STUDY_DB 指向 tempfile），不污染 runtime/study.db；
导出目录写在项目 exports/ 下（契约要求的产物目录），仓库约定 exports/ 非版本控制。
"""

import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import md_export as M
from core import speakable as S
from core import tutor as T


class SpeakableTest(unittest.TestCase):
    """数学符号语音化：覆盖 CONTRACT 表格与扩充符号。"""

    def test_contract_table(self):
        # docs/CONTRACT.md 第 3.2 节的映射表必须逐项成立
        self.assertIn("根号下", S.to_speakable("\u221a(x-2)"))
        self.assertIn("不等于", S.to_speakable("x \u2260 0"))
        self.assertIn("大于等于", S.to_speakable("a \u2265 b"))
        self.assertIn("平方", S.to_speakable("x\u00b2"))
        self.assertIn("分之", S.to_speakable("1/(x-5)"))

    def test_contract_exact(self):
        self.assertEqual(S.to_speakable("\u221a(x-2)"), "根号下 x 减 2")
        self.assertEqual(S.to_speakable("x \u2260 0"), "x 不等于 0")
        self.assertEqual(S.to_speakable("a \u2265 b"), "a 大于等于 b")
        self.assertEqual(S.to_speakable("x\u00b2"), "x 的平方")
        self.assertIn("x 减 5 分之 1", S.to_speakable("1/(x-5)"))

    def test_power_square_cube(self):
        self.assertEqual(S.to_speakable("x^2"), "x 的平方")
        self.assertEqual(S.to_speakable("y^3"), "y 的立方")
        self.assertEqual(S.to_speakable("x\u00b3"), "x 的立方")
        self.assertIn("4 次方", S.to_speakable("x^4"))

    def test_arithmetic_symbols(self):
        got = S.to_speakable("2\u00d73 \u00f7 4 \u00b1 1")
        for word in ("乘以", "除以", "正负"):
            self.assertIn(word, got)

    def test_compare_and_geometry(self):
        cases = {
            "\u2248": "约等于",
            "\u2264": "小于等于",
            "\u2260": "不等于",
            "\u2234": "所以",
            "\u2235": "因为",
            "\u25b3": "三角形",
            "\u22a5": "垂直于",
            "\u2225": "平行于",
            "\u2220": "角",
        }
        for sym, word in cases.items():
            self.assertIn(word, S.to_speakable("a %s b" % sym), sym)

    def test_fraction_sqrt_abs(self):
        self.assertIn("分之", S.to_speakable("3/4"))
        self.assertIn("根号下", S.to_speakable("\u221ax"))
        self.assertIn("绝对值", S.to_speakable("|x| = 3"))

    def test_pi_and_greek(self):
        got = S.to_speakable("\u03c0 \u2248 3.14\uff0c\u03b1 \u03b2")
        self.assertIn("圆周率", got)
        self.assertIn("阿尔法", got)
        self.assertIn("贝塔", got)

    def test_parens_and_negative(self):
        self.assertIn("负", S.to_speakable("(-7)+3"))
        self.assertIn("括号", S.to_speakable("3\u00d7(2+1)"))

    def test_plain_chinese_untouched(self):
        text = "先判断符号，再算绝对值。"
        self.assertEqual(S.to_speakable(text), text)

    def test_empty(self):
        self.assertEqual(S.to_speakable(""), "")
        self.assertEqual(S.to_speakable(None), "")

    def test_steps(self):
        steps = ["\u221a(x-2) \u2265 0", "x \u2265 2"]
        got = S.to_speakable_steps(steps)
        self.assertEqual(len(got), 2)
        self.assertIn("根号下", got[0])
        self.assertIn("大于等于", got[1])
        self.assertEqual(S.to_speakable_steps(None), [])
        self.assertEqual(len(S.to_speakable_steps("x\u00b2")), 1)

    def test_idempotent(self):
        """已归一化文本再次调用应保持不变（链路中可能被多次调用）。"""
        for raw in ("(-7)+3 = -4", "x\u00b2 + 2x + 1 = 0", "\u221a(x-2) \u2264 3", "1/(x-5)"):
            once = S.to_speakable(raw)
            self.assertEqual(S.to_speakable(once), once, raw)

    def test_no_html_tag_mangling(self):
        got = S.to_speakable("<details>平方 x\u00b2</details>")
        self.assertIn("平方", got)
        self.assertIn("details", got)


class TutorTest(unittest.TestCase):
    """引导讲题状态机。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="study_test_")
        cls._old_db = os.environ.get("STUDY_DB")
        os.environ["STUDY_DB"] = os.path.join(cls.tmp, "study.db")
        from core import store as ST
        cls.ST = ST
        ST.init_db()
        ST.reset_progress()

    @classmethod
    def tearDownClass(cls):
        if cls._old_db is None:
            os.environ.pop("STUDY_DB", None)
        else:
            os.environ["STUDY_DB"] = cls._old_db
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # --- 新流程：讲题前必须先答题 ---
    def _answer(self, sid, q, correct=True):
        """在讲题会话里提交答案（correct=False 时故意答错）。"""
        ans = list(q.get("answer") or [])
        if not correct:
            if q.get("type") == "fill":
                ans = ["__wrong__"]
            else:
                wrong = [o for o in (q.get("options") or []) if o not in ans]
                ans = [wrong[0]] if wrong else ["__wrong__"]
        return T.submit_answer(sid, ans)

    def _start_answered(self, question_id=None, kp_id=None, correct=True):
        """开一个讲题会话并完成答题，返回 (result, question_dict)。"""
        from core import knowledge as K
        r = T.start(question_id=question_id, kp_id=kp_id)
        q = K.question(r["question_id"])
        return self._answer(r["session_id"], q, correct=correct), q

    def _first_kp_with_questions(self):
        from core import knowledge as K
        for kp in K.all_kps():
            if K.questions_for_kp(kp["id"]):
                return kp
        self.skipTest("题库为空，跳过讲题测试")

    def _hard_prereq_kp(self):
        from core import knowledge as K
        for kp in K.all_kps():
            if not K.questions_for_kp(kp["id"]):
                continue
            if any(p.get("type") == "hard" for p in K.prerequisites(kp["id"])):
                return kp
        return None

    def test_start_structure(self):
        kp = self._first_kp_with_questions()
        r = T.start(kp_id=kp["id"])
        self.assertIn("session_id", r)
        self.assertTrue(r["session_id"])
        self.assertTrue(r["title"])
        step = r["step"]
        # 新流程：打开讲题先进入 answer 阶段，学生必须先作答
        self.assertEqual(step["phase"], "answer")
        self.assertIn("kp_name", step)
        q = step.get("question") or {}
        self.assertTrue(q.get("stem"))
        self.assertIn(q.get("type"), ("single", "fill", "judge"))
        self.assertTrue(q.get("options") or q.get("type") == "fill")
        keys = [c["key"] for c in step["choices"]]
        self.assertIn("submit", keys)
        self.assertGreaterEqual(r["progress"]["index"], 1)
        self.assertGreaterEqual(r["progress"]["total"], 5)

    def test_answer_flow_correct(self):
        """答对：判分正确、写入作答记录、进入 opening、允许看解析。"""
        kp = self._first_kp_with_questions()
        r, q = self._start_answered(kp_id=kp["id"], correct=True)
        self.assertTrue(r["graded"]["correct"])
        self.assertEqual(r["step"]["phase"], "opening")
        self.assertTrue(r["step"]["can_reveal"])
        self.assertTrue(r["step"]["answered"])
        self.assertEqual(r["step"]["your_answer"], list(q["answer"]))
        self.assertGreaterEqual(len(self.ST.list_attempts()), 1)

    def test_answer_flow_wrong(self):
        """答错：判分错误、给出正确答案、进入 opening、带错因。"""
        kp = self._first_kp_with_questions()
        before = len(self.ST.list_attempts())
        r, q = self._start_answered(kp_id=kp["id"], correct=False)
        self.assertFalse(r["graded"]["correct"])
        self.assertTrue(r["graded"]["expected"])
        self.assertEqual(r["step"]["phase"], "opening")
        self.assertTrue(r["step"]["can_reveal"])
        self.assertEqual(len(self.ST.list_attempts()), before + 1)
        self.assertTrue(r["graded"].get("error_type"))

    def test_answer_empty_rejected(self):
        """空答案必须被拒绝，不能凭空判分。"""
        kp = self._first_kp_with_questions()
        r = T.start(kp_id=kp["id"])
        with self.assertRaises(ValueError):
            T.submit_answer(r["session_id"], [])
        with self.assertRaises(ValueError):
            T.submit_answer(r["session_id"], ["   "])

    def test_say_is_speakable_and_short(self):
        kp = self._first_kp_with_questions()
        r = T.start(kp_id=kp["id"])
        say = r["step"]["say"]
        self.assertTrue(say)
        for noisy in ("\u2260", "\u2265", "\u2264", "\u221a", "\u00b2", "\u00d7"):
            self.assertNotIn(noisy, say)
        sentences = [x for x in say.replace("\uff01", "\u3002").replace("\uff1f", "\u3002").split("\u3002") if x.strip()]
        self.assertLessEqual(len(sentences), 3, say)

    def test_full_walk_to_done(self):
        kp = self._first_kp_with_questions()
        r, _q = self._start_answered(kp_id=kp["id"], correct=False)
        sid = r["session_id"]
        phases = [r["step"]["phase"]]
        for _ in range(60):
            r = T.reply(sid, choice="thought")
            phases.append(r["step"]["phase"])
            if r["finished"]:
                break
        self.assertTrue(r["finished"], phases)
        self.assertEqual(r["step"]["phase"], "done")
        for expected in ("opening", "probe", "hint", "step", "summary", "done"):
            self.assertIn(expected, phases, phases)
        got = T.get(sid)
        self.assertEqual(got["finished"], True)
        fin = T.finish(sid)
        self.assertTrue(fin["summary"])
        self.assertEqual(fin["progress"]["percent"], 100)

    def test_downgrade_max_two(self):
        kp = self._first_kp_with_questions()
        r, _q = self._start_answered(kp_id=kp["id"], correct=False)
        sid = r["session_id"]
        r = T.reply(sid, choice="stuck")
        self.assertEqual(r["step"]["phase"], "hint")
        r = T.reply(sid, choice="unknown")
        self.assertEqual(r["step"]["phase"], "hint")
        r = T.reply(sid, choice="stuck")   # 第 3 次：额度用尽 → 直接进 step
        self.assertEqual(r["step"]["phase"], "step")
        self.assertEqual(T.get(sid)["downgrade_count"], 2)

    def test_step_say_before_answer(self):
        """step 阶段「先问后给」：ask 小步不得泄露该步解析原文。"""
        from core import knowledge as K
        target = None
        for kp in K.all_kps():
            qs = [q for q in K.questions_for_kp(kp["id"]) if len(q.get("explanation") or []) >= 2]
            if qs:
                target = (kp, qs[0])
                break
        if target is None:
            self.skipTest("没有多步解析的题目")
        kp, q = target
        r, q = self._start_answered(question_id=q["id"], correct=False)
        sid = r["session_id"]
        # opening → probe → hint → step 需要连续三次「想到了」
        r = T.reply(sid, choice="thought")
        r = T.reply(sid, choice="thought")
        r = T.reply(sid, choice="thought")
        self.assertEqual(r["step"]["phase"], "step")
        self.assertEqual(r["step"]["stage"], "ask")
        self.assertNotIn(q["explanation"][0], r["step"]["say"])
        r = T.reply(sid, choice="thought")
        self.assertEqual(r["step"]["stage"], "tell")
        # say 已过数学符号语音化（-2→负2、=→等于），比对前先对原文做同样处理
        from core import speakable as SP
        expect = SP.to_speakable(q["explanation"][0].rstrip("。"))
        self.assertIn(expect, r["step"]["say"])

    def test_probe_mentions_confusion(self):
        from core import knowledge as K
        kp = None
        for cand in K.all_kps():
            if K.questions_for_kp(cand["id"]) and (cand.get("confusions") or []):
                kp = cand
                break
        if kp is None:
            self.skipTest("知识点缺少易混点数据")
        r, _q = self._start_answered(kp_id=kp["id"], correct=False)
        r = T.reply(r["session_id"], choice="thought")
        self.assertEqual(r["step"]["phase"], "probe")
        self.assertIn("坑", r["step"]["say"])

    def test_reveal_payload_for_frontend(self):
        kp = self._first_kp_with_questions()
        r, _q = self._start_answered(kp_id=kp["id"], correct=False)
        sid = r["session_id"]
        T.reply(sid, choice="thought")
        T.reply(sid, choice="thought")
        out = T.reply(sid, action="reveal")
        self.assertIn("revealed", out)
        self.assertTrue(out["revealed"])
        self.assertEqual(len(out["revealed"]), len(out["step"]["reveal"]["spoken"]))

    def test_wrong_inserts_prereq_recall(self):
        kp = self._hard_prereq_kp()
        if kp is None:
            self.skipTest("数据中没有带 hard 先修的知识点")
        from core import knowledge as K
        qs = K.questions_for_kp(kp["id"])
        r, _q = self._start_answered(question_id=qs[0]["id"], correct=False)
        sid = r["session_id"]
        # opening -> probe 需要先推进一次，再答错
        r = T.reply(sid, choice="thought")
        r = T.reply(sid, choice="wrong", text="我算错了")
        self.assertEqual(r["step"]["phase"], "prereq_recall")
        self.assertIn("prereq", r["step"])
        self.assertTrue(r["step"]["prereq"]["name"])
        # 追问后能回到正常流程
        r = T.reply(sid, choice="thought")
        self.assertNotEqual(r["step"]["phase"], "prereq_recall")
        fin = T.finish(sid)
        self.assertTrue(fin["mistake_logged"])
        attempts = self.ST.list_attempts(kp_id=kp["id"])
        self.assertTrue(any(not a["correct"] for a in attempts))

    def test_wrong_without_prereq_advances(self):
        from core import knowledge as K
        target = None
        for kp in K.all_kps():
            if K.questions_for_kp(kp["id"]) and not [
                    p for p in K.prerequisites(kp["id"]) if p.get("type") == "hard"]:
                target = kp
                break
        if target is None:
            self.skipTest("数据中没有无 hard 先修的知识点")
        qs = K.questions_for_kp(target["id"])
        r, _q = self._start_answered(question_id=qs[0]["id"], correct=False)
        sid = r["session_id"]
        T.reply(sid, choice="thought")
        before = (T.get(sid) or {}).get("phase")
        r = T.reply(sid, choice="wrong")
        self.assertNotEqual(r["step"]["phase"], "prereq_recall")
        self.assertNotEqual(r["step"]["phase"], before)

    def test_reveal(self):
        kp = self._first_kp_with_questions()
        r, _q = self._start_answered(kp_id=kp["id"], correct=False)
        sid = r["session_id"]
        # 已作答后即可看解析（新流程：答过就有资格看答案）
        r = T.reply(sid, choice="thought")
        r = T.reply(sid, choice="thought")   # hint 阶段：can_reveal=True
        self.assertTrue(r["step"]["can_reveal"])
        r = T.reply(sid, action="reveal")
        self.assertTrue(r["step"]["revealed"])
        self.assertTrue(r["step"]["reveal"]["explanation"])
        self.assertTrue(r["step"]["reveal"]["spoken"])
        self.assertFalse(r["step"]["can_reveal"])

    def test_persistence_across_reload(self):
        kp = self._first_kp_with_questions()
        r, _q = self._start_answered(kp_id=kp["id"], correct=False)
        sid = r["session_id"]
        T.reply(sid, choice="thought")
        T._MEM.pop(sid, None)                 # 模拟进程重启：只靠 store 恢复
        got = T.get(sid)
        self.assertIsNotNone(got)
        self.assertEqual(got["session_id"], sid)
        self.assertEqual(got["step"]["phase"], "probe")

    def test_unknown_session(self):
        self.assertIsNone(T.get("t_not_exist"))
        with self.assertRaises(ValueError):
            T.reply("t_not_exist", choice="thought")
        with self.assertRaises(ValueError):
            T.finish("t_not_exist")

    def test_bad_question(self):
        with self.assertRaises(ValueError):
            T.start(question_id="q_not_exist")


class ExportTest(unittest.TestCase):
    """六类 MD 导出。"""

    @classmethod
    def setUpClass(cls):
        from core import knowledge as K
        cls.K = K
        if not K.all_kps():
            raise unittest.SkipTest("知识图谱为空，跳过导出测试")
        cls.types = ["kp_cards", "mistakes", "chapter_tests", "book_test", "overview", "plan"]
        cls.result = M.export(cls.types, book_id="7a", subject="数学")

    def test_result_shape(self):
        r = self.result
        self.assertTrue(r["dir"].startswith("exports/"))
        self.assertTrue(os.path.isdir(os.path.join(ROOT, r["dir"])))
        self.assertIsInstance(r["files"], list)
        self.assertIsInstance(r["preview"], list)

    def test_all_six_types_present(self):
        names = [f["path"] for f in self.result["files"]]
        self.assertTrue(any(p.startswith("知识点卡/") for p in names), names)
        self.assertTrue(any("错题本" in p for p in names), names)
        self.assertTrue(any("章测卷" in p for p in names), names)
        self.assertTrue(any("书测卷" in p for p in names), names)
        self.assertTrue(any("掌握度总览" in p for p in names), names)
        self.assertTrue(any("学习计划" in p for p in names), names)

    def test_kp_cards_cover_all_kps(self):
        # 导出按「学科 + 册次」过滤：卡片数应等于该册的知识点数
        cards = [p for p in self.result["files"] if p["path"].startswith("知识点卡/")]
        expected = len(self.K.book_kps("7a", subject="数学"))
        self.assertEqual(len(cards), expected)
        self.assertGreater(expected, 0)

    def test_card_content(self):
        kp = self.K.all_kps()[0]
        text = M.kp_card_markdown(kp["id"])
        self.assertTrue(text.startswith("---"))
        self.assertIn("title:", text)
        self.assertIn("type:", text)
        self.assertIn("date:", text)
        self.assertIn("tags:", text)
        self.assertIn("必须掌握", text)
        self.assertIn("易混点", text)
        self.assertIn("典型题型", text)
        self.assertIn("掌握标志", text)
        self.assertIn("掌握度", text)
        if self.K.prerequisites(kp["id"]) or self.K.successors(kp["id"]):
            self.assertIn("[[", text)
        self.assertIn(kp["name"], text)

    def test_wikilinks_resolve(self):
        names = {kp["name"] for kp in self.K.all_kps()}
        text = M.kp_card_markdown(self.K.all_kps()[-1]["id"])
        import re
        links = re.findall(r"\[\[([^\]]+)\]\]", text)
        self.assertTrue(links)
        for link in links:
            self.assertIn(link, names, "悬空 wikilink：%s" % link)

    def test_chapter_paper_folds_answers(self):
        paper = [f for f in self.result["files"] if "章测卷" in f["path"]][0]
        full = os.path.join(ROOT, self.result["dir"], paper["path"])
        with open(full, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("<details>", content)
        self.assertIn("</details>", content)
        head = content.split("<details>")[0]
        self.assertNotIn("答案：", head, "答案不应出现在折叠区之前")
        self.assertIn("章测卷", content)

    def test_chapter_filter(self):
        r = M.export(["chapter_tests"], chapter_no=2)
        names = [f["path"] for f in r["files"]]
        self.assertTrue(names)
        self.assertTrue(all("第二章" in n for n in names), names)

    def test_overview_has_top3(self):
        full = os.path.join(ROOT, self.result["dir"], "掌握度总览.md")
        with open(full, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("TOP 3", content)
        self.assertIn("| 知识点 |", content)
        self.assertIn("🟢", content)

    def test_plan_has_today_and_week(self):
        full = os.path.join(ROOT, self.result["dir"], "学习计划.md")
        with open(full, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("今日", content)
        self.assertIn("本周", content)

    def test_preview_not_too_large(self):
        for item in self.result["preview"]:
            self.assertIn("path", item)
            self.assertNotIn("\\", item["path"])
            self.assertLessEqual(len(item["content"]), 4000)

    def test_no_path_escape(self):
        self.assertIsNone(M.export_file("../../app.py"))
        self.assertIsNone(M.export_file(""))
        for item in self.result["files"]:
            self.assertFalse(item["path"].startswith("/"))
            self.assertNotIn("..", item["path"])

    def test_files_utf8_and_nonempty(self):
        for item in self.result["files"]:
            full = os.path.join(ROOT, self.result["dir"], item["path"])
            with open(full, "rb") as f:
                raw = f.read()
            self.assertGreater(len(raw), 0)
            raw.decode("utf-8")   # 不能抛异常

    def test_empty_types_means_all(self):
        r = M.export([])
        self.assertGreaterEqual(len(r["files"]), 29)

    def test_export_file_readback(self):
        rel = [f["path"] for f in self.result["files"] if "学习计划" in f["path"]][0]
        text = M.export_file(os.path.join(os.path.basename(self.result["dir"]), rel).replace("\\", "/"))
        self.assertTrue(text)
        self.assertIn("学习计划", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
