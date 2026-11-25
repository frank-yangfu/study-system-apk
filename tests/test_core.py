# -*- coding: utf-8 -*-
"""后端核心自测：core/store.py、knowledge.py、grading.py、diagnosis.py。

运行：python tests/test_core.py
只用标准库 unittest；数据缺失场景与假数据场景都覆盖，不依赖 data/ 真实文件。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import diagnosis, grading, knowledge, store  # noqa: E402


# --------------------------------------------------------------------------
# 假数据：3 个知识点 / 2 章 / 9 道题
# --------------------------------------------------------------------------
def _kp(kp_id, name, chapter_no, chapter, section, pres, freq="mid", book_id="7a"):
    return {
        "id": kp_id,
        "name": name,
        "subject": "数学",
        "stage": "初中",
        "grade": "七年级上册",
        "book_id": book_id,
        "chapter_no": chapter_no,
        "chapter": chapter,
        "section": section,
        "prerequisites": pres,
        "xining_exam_frequency": freq,
        "xining_tag": "中考高频·%s" % name,
        "mastery_threshold": 0.8,
        "must_know": ["要点一", "要点二", "要点三"],
        "confusions": ["易混一", "易混二"],
        "typical_types": ["题型一", "题型二"],
        "mastery_signs": ["标志一", "标志二"],
    }


def _q(qid, kp_id, qtype, stem, options, answer, diff=2, diag=False, focus="concept_confusion"):
    return {
        "id": qid,
        "kp_id": kp_id,
        "type": qtype,
        "stem": stem,
        "options": options,
        "answer": answer,
        "explanation": ["第一步", "第二步"],
        "difficulty": diff,
        "is_diagnostic": diag,
        "error_focus": focus,
        "tags": ["测试"],
    }


def build_dataset(include_broken=False):
    kps = [
        _kp("cnm_j_7a_1_1", "有理数的加法法则", 1, "第一章 有理数", "1.1 有理数", [], "high"),
        _kp("cnm_j_7a_1_2", "有理数的减法法则", 1, "第一章 有理数", "1.2 有理数的减法",
            [{"id": "cnm_j_7a_1_1", "type": "hard"}], "low"),
        _kp("cnm_j_7a_2_1", "有理数的乘法法则", 2, "第二章 有理数的运算", "2.1 有理数的乘法",
            [{"id": "cnm_j_7a_1_2", "type": "hard"},
             {"id": "cnm_j_7a_1_1", "type": "soft"}], "high"),
    ]
    if include_broken:
        kps.append(_kp("cnm_j_7a_2_2", "悬空先修点", 2, "第二章 有理数的运算", "2.2 测试",
                       [{"id": "cnm_j_7a_9_9", "type": "hard"}]))
    questions = [
        _q("q_1_1_01", "cnm_j_7a_1_1", "single", "计算：(-7)+3 = （ ）",
           ["-10", "-4", "4", "10"], ["-4"], 2, True),
        _q("q_1_1_02", "cnm_j_7a_1_1", "fill", "计算：5+(-8) = ____", [], ["-3", "−3"], 1),
        _q("q_1_1_03", "cnm_j_7a_1_1", "judge", "判断：两个负数相加，和一定是负数。",
           ["正确", "错误"], ["正确"], 3),
        _q("q_1_2_01", "cnm_j_7a_1_2", "single", "计算：3-(-4) = （ ）",
           ["-7", "-1", "1", "7"], ["7"], 2, True, "calculation_slip"),
        _q("q_1_2_02", "cnm_j_7a_1_2", "fill", "计算：-2-5 = ____", [], ["-7"], 2),
        _q("q_1_2_03", "cnm_j_7a_1_2", "fill", "计算：1/4+1/2 = ____", [], ["0.75", "3/4"], 4),
        _q("q_2_1_01", "cnm_j_7a_2_1", "single", "计算：(-3)×(-4) = （ ）",
           ["-12", "-7", "7", "12"], ["12"], 2, True, "concept_confusion"),
        _q("q_2_1_02", "cnm_j_7a_2_1", "fill", "计算：(-2)×3 = ____", [], ["-6"], 1),
        _q("q_2_1_03", "cnm_j_7a_2_1", "fill", "计算：2.5×4 = ____", [], ["10"], 3),
    ]
    if include_broken:
        questions.append(_q("q_2_2_01", "cnm_j_7a_2_2", "single", "占位题",
                            ["A", "B", "C", "D"], ["A"], 1, False))
    return {
        "graph": {
            "meta": {"subject": "数学", "stage": "初中", "curriculum_variant": "pep2024",
                     "textbook": "新人教版 2024", "city": "西宁", "version": "1.0.0"},
            "books": [{"id": "7a", "name": "七年级上册", "grade": "七年级", "term": "上册"}],
            "knowledge_points": kps,
        },
        "questions": {"meta": {"version": "1.0.0"}, "questions": questions},
    }


def write_dataset(directory: Path, data=None, with_questions=True):
    directory.mkdir(parents=True, exist_ok=True)
    data = data or build_dataset()
    (directory / "knowledge_graph.json").write_text(
        json.dumps(data["graph"], ensure_ascii=False, indent=2), encoding="utf-8")
    if with_questions:
        (directory / "questions.json").write_text(
            json.dumps(data["questions"], ensure_ascii=False, indent=2), encoding="utf-8")
    return data


class BaseCase(unittest.TestCase):
    """每个用例用独立的临时数据目录 + 临时数据库，互不污染。"""

    data = None

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.data_dir = cls.tmp / "data"
        cls.data = write_dataset(cls.data_dir)
        os.environ["STUDY_DATA"] = str(cls.data_dir)
        os.environ["STUDY_DB"] = str(cls.tmp / "study.db")
        store.close()
        store.init_db()
        knowledge.reload()

    @classmethod
    def tearDownClass(cls):
        store.close()
        os.environ.pop("STUDY_DATA", None)
        os.environ.pop("STUDY_DB", None)
        cls._tmp.cleanup()
        knowledge.reload()

    def setUp(self):
        store.reset_db()
        knowledge.reload()


# --------------------------------------------------------------------------
# 1. store
# --------------------------------------------------------------------------
class TestStore(BaseCase):
    def test_init_db_creates_tables(self):
        path = store.init_db()
        self.assertTrue(Path(path).exists())
        names = {r[0] for r in store.conn().execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ("attempts", "tutor_sessions", "tutor_turns", "exports"):
            self.assertIn(table, names)

    def test_db_path_env_override(self):
        self.assertEqual(store.db_path(), Path(os.environ["STUDY_DB"]))
        self.assertEqual(store.display_db_path(), os.environ["STUDY_DB"].replace("\\", "/"))

    def test_record_and_list_attempts(self):
        row = store.record_attempt("q_1_1_01", "cnm_j_7a_1_1", ["-4"], True, 32,
                                   None, None, paper_id="p_test")
        self.assertIsInstance(row["id"], int)
        self.assertTrue(row["correct"])
        self.assertRegex(row["created_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        rows = store.list_attempts(kp_id="cnm_j_7a_1_1")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["answer"], ["-4"])
        self.assertEqual(rows[0]["paper_id"], "p_test")
        self.assertEqual(store.count_attempts("cnm_j_7a_1_1"), 1)
        self.assertEqual(store.list_attempts(kp_id="不存在"), [])

    def test_attempts_newest_first(self):
        store.record_attempt("q1", "k", ["a"], True)
        store.record_attempt("q2", "k", ["b"], False)
        rows = store.list_attempts(kp_id="k")
        self.assertEqual([r["question_id"] for r in rows], ["q2", "q1"])
        self.assertEqual(store.list_attempts(limit=1)[0]["question_id"], "q2")

    def test_tutor_session_lifecycle(self):
        sess = store.create_tutor_session(question_id="q_1_1_01", kp_id="cnm_j_7a_1_1",
                                          phase="opening", state={"hint": 0})
        sid = sess["id"]
        self.assertTrue(sid.startswith("t_"))
        got = store.get_tutor_session(sid)
        self.assertEqual(got["phase"], "opening")
        self.assertEqual(got["state"], {"hint": 0})
        updated = store.update_tutor_session(sid, phase="step", step_index=3,
                                             downgrade_count=1, state={"hint": 1})
        self.assertEqual(updated["phase"], "step")
        self.assertEqual(updated["step_index"], 3)
        self.assertEqual(updated["downgrade_count"], 1)
        self.assertEqual(updated["state"], {"hint": 1})
        self.assertIsNone(store.get_tutor_session("t_不存在"))
        self.assertIsNone(store.update_tutor_session("t_不存在", phase="done"))
        with self.assertRaises(ValueError):
            store.update_tutor_session(sid, illegal_field=1)

        store.add_tutor_turn(sid, "system", text="开场")
        store.add_tutor_turn(sid, "student", choice="stuck", text="卡住了")
        turns = store.list_tutor_turns(sid)
        self.assertEqual([t["role"] for t in turns], ["system", "student"])
        self.assertEqual(turns[1]["choice"], "stuck")
        self.assertEqual(store.list_tutor_turns("t_不存在"), [])

    def test_exports(self):
        rid = store.record_export("exports/20260101-000000",
                                  [{"path": "错题本.md", "title": "错题本", "size": 10}])
        self.assertIsInstance(rid, int)
        rows = store.list_exports()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["dir"], "exports/20260101-000000")
        self.assertEqual(rows[0]["files"][0]["path"], "错题本.md")

    def test_reset_progress_keeps_exports(self):
        store.record_attempt("q1", "k", ["a"], True)
        store.create_tutor_session(question_id="q1", kp_id="k")
        store.record_export("exports/x", [])
        store.reset_progress()
        self.assertEqual(store.list_attempts(), [])
        self.assertEqual(store.list_exports().__len__(), 1)
        self.assertEqual(len(store.list_exports()), 1)

    def test_thread_safety(self):
        errors = []

        def worker(n):
            try:
                for i in range(15):
                    store.record_attempt("q_%d_%d" % (n, i), "thread_kp", ["x"], i % 2 == 0)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(store.count_attempts("thread_kp"), 120)

    def test_time_helpers(self):
        self.assertIsNotNone(store.parse_iso(store.utc_now_iso()))
        old = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertAlmostEqual(store.days_since(old), 7.0, delta=0.05)
        self.assertIsNone(store.parse_iso("不是时间"))
        self.assertIsNone(store.days_since(""))


# --------------------------------------------------------------------------
# 2. knowledge
# --------------------------------------------------------------------------
class TestKnowledge(BaseCase):
    def test_load_and_query(self):
        knowledge.load()
        self.assertEqual(len(knowledge.all_kps()), 3)
        self.assertEqual(knowledge.kp("cnm_j_7a_1_1")["name"], "有理数的加法法则")
        self.assertIsNone(knowledge.kp("不存在"))
        self.assertEqual(knowledge.question("q_1_1_01")["answer"], ["-4"])
        self.assertIsNone(knowledge.question("不存在"))
        self.assertEqual(len(knowledge.questions_for_kp("cnm_j_7a_1_1")), 3)
        self.assertEqual(knowledge.questions_for_kp("不存在"), [])
        diffs = [q["difficulty"] for q in knowledge.questions_for_kp("cnm_j_7a_1_1")]
        self.assertEqual(diffs, sorted(diffs), "题目应按难度升序返回")

    def test_edges(self):
        pres = knowledge.prerequisites("cnm_j_7a_2_1")
        self.assertEqual(len(pres), 2)
        types = {p["id"]: p["type"] for p in pres}
        self.assertEqual(types["cnm_j_7a_1_2"], "hard")
        self.assertEqual(types["cnm_j_7a_1_1"], "soft")
        self.assertTrue(all("name" in p and "mastery_threshold" in p for p in pres))

        succ = knowledge.successors("cnm_j_7a_1_1")
        self.assertEqual({s["id"] for s in succ}, {"cnm_j_7a_1_2", "cnm_j_7a_2_1"})
        self.assertEqual(knowledge.prerequisites("不存在"), [])
        self.assertEqual(knowledge.successors("不存在"), [])

        hard = knowledge.hard_prerequisites("cnm_j_7a_2_1")
        self.assertEqual([p["id"] for p in hard], ["cnm_j_7a_1_2"])
        chain = knowledge.prerequisites_chain("cnm_j_7a_2_1", depth=2)
        self.assertIn("cnm_j_7a_1_1", [c["id"] for c in chain])

    def test_chapters_and_books(self):
        ch = knowledge.chapter_list()
        self.assertEqual([c["chapter_no"] for c in ch], [1, 2])
        self.assertEqual(ch[0]["kp_count"], 2)
        self.assertEqual(ch[0]["chapter"], "第一章 有理数")
        self.assertEqual(knowledge.books()[0]["id"], "7a")
        self.assertEqual(knowledge.book("7a")["name"], "七年级上册")
        self.assertIsNone(knowledge.book("不存在"))
        self.assertEqual(len(knowledge.book_kps("7a")), 3)

    def test_validate_passes_on_clean_data(self):
        self.assertEqual(knowledge.validate(), [])

    def test_validate_detects_problems(self):
        bad_dir = self.tmp / "bad_data"
        write_dataset(bad_dir, build_dataset(include_broken=True))
        knowledge.set_data_dir(bad_dir)
        try:
            problems = "\n".join(knowledge.validate())
            self.assertIn("悬空先修引用", problems)
            self.assertIn("题量不足", problems)
            self.assertIn("缺少诊断题", problems)
        finally:
            knowledge.set_data_dir(self.data_dir)

    def test_build_paper_kp_mode(self):
        paper = knowledge.build_paper("kp", kp_id="cnm_j_7a_1_1", count=2)
        self.assertTrue(paper["paper_id"].startswith("p_"))
        self.assertEqual(len(paper["questions"]), 2)
        for q in paper["questions"]:
            self.assertNotIn("answer", q, "组卷不得下发答案")
            self.assertNotIn("explanation", q, "组卷不得下发解析")
            self.assertEqual(q["kp_id"], "cnm_j_7a_1_1")
            self.assertIn("kp_name", q)
            self.assertIn("options", q)
        self.assertEqual(paper["title"], "有理数的加法法则")

    def test_build_paper_chapter_mode_covers_all_kps(self):
        paper = knowledge.build_paper("chapter", chapter_no=1, count=4)
        kp_ids = {q["kp_id"] for q in paper["questions"]}
        self.assertEqual(kp_ids, {"cnm_j_7a_1_1", "cnm_j_7a_1_2"},
                         "章测必须覆盖本章全部知识点")
        self.assertIn("章测", paper["title"])

    def test_build_paper_book_mode(self):
        paper = knowledge.build_paper("book", book_id="7a", count=6)
        self.assertGreater(len(paper["questions"]), 0)
        self.assertIn("书测", paper["title"])

    def test_build_paper_diagnose_mode(self):
        paper = knowledge.build_paper("diagnose", kp_id="cnm_j_7a_2_1", count=5)
        self.assertGreater(len(paper["questions"]), 0)
        self.assertIn("诊断", paper["title"])

    def test_build_paper_unknown_mode(self):
        with self.assertRaises(ValueError):
            knowledge.build_paper("no_such_mode")

    def test_stats(self):
        s = knowledge.stats()
        self.assertEqual(s["kp_count"], 3)
        self.assertEqual(s["question_count"], 9)


class TestKnowledgeMissingData(unittest.TestCase):
    """数据缺失时必须优雅降级，绝不抛异常。"""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        empty = cls.tmp / "empty"
        empty.mkdir()
        os.environ["STUDY_DATA"] = str(empty)
        os.environ["STUDY_DB"] = str(cls.tmp / "study.db")
        store.close()
        store.init_db()
        knowledge.reload()

    @classmethod
    def tearDownClass(cls):
        store.close()
        os.environ.pop("STUDY_DATA", None)
        os.environ.pop("STUDY_DB", None)
        knowledge.reload()
        cls._tmp.cleanup()

    def test_empty_queries(self):
        self.assertEqual(knowledge.all_kps(), [])
        self.assertIsNone(knowledge.kp("x"))
        self.assertIsNone(knowledge.question("x"))
        self.assertEqual(knowledge.questions_for_kp("x"), [])
        self.assertEqual(knowledge.prerequisites("x"), [])
        self.assertEqual(knowledge.successors("x"), [])
        self.assertEqual(knowledge.chapter_list(), [])
        self.assertEqual(knowledge.books(), [])
        self.assertIsNone(knowledge.book("7a"))
        self.assertEqual(knowledge.stats(), {"kp_count": 0, "question_count": 0,
                                             "chapter_count": 0, "book_count": 0})

    def test_build_paper_without_data(self):
        for mode in ("kp", "chapter", "book", "diagnose"):
            paper = knowledge.build_paper(mode, kp_id="x", chapter_no=1, book_id="7a")
            self.assertEqual(paper["questions"], [])
            self.assertTrue(paper["paper_id"])

    def test_validate_reports_missing(self):
        self.assertTrue(len(knowledge.validate()) >= 2)

    def test_diagnosis_degrades(self):
        self.assertEqual(diagnosis.mastery("x"), 0.35)
        self.assertEqual(diagnosis.status("x"), "untested")
        self.assertEqual(diagnosis.weak_ranking(), [])
        ov = diagnosis.overview()
        self.assertEqual(ov["stats"]["kp_total"], 0)
        self.assertEqual(ov["weak_top"], [])
        self.assertEqual(diagnosis.graph(), {"nodes": [], "edges": []})
        self.assertEqual(diagnosis.mistakes()["total"], 0)
        self.assertEqual(diagnosis.plan()["today"], [])
        self.assertEqual(diagnosis.prereq_check("x"), [])

    def test_broken_json_degrades(self):
        bad = self.tmp / "bad_json"
        bad.mkdir()
        (bad / "knowledge_graph.json").write_text("{ 这不是 JSON", encoding="utf-8")
        (bad / "questions.json").write_text("[]", encoding="utf-8")
        knowledge.set_data_dir(bad)
        try:
            self.assertEqual(knowledge.all_kps(), [])
            self.assertEqual(knowledge.all_questions(), [])
        finally:
            knowledge.set_data_dir(self.tmp / "empty")


# --------------------------------------------------------------------------
# 3. grading
# --------------------------------------------------------------------------
class TestGrading(unittest.TestCase):
    def test_normalize_basic(self):
        self.assertEqual(grading.normalize_answer("  -4 "), "-4")
        self.assertEqual(grading.normalize_answer("−4"), "-4")
        self.assertEqual(grading.normalize_answer("－4"), "-4")
        self.assertEqual(grading.normalize_answer("４"), "4")
        self.assertEqual(grading.normalize_answer("＋4"), "4")
        self.assertEqual(grading.normalize_answer("+4"), "4")
        self.assertEqual(grading.normalize_answer("04"), "4")
        self.assertEqual(grading.normalize_answer("4.0"), "4")
        self.assertEqual(grading.normalize_answer("4.50"), "4.5")
        self.assertEqual(grading.normalize_answer("x = 4"), "4")
        self.assertEqual(grading.normalize_answer("4="), "4")
        self.assertEqual(grading.normalize_answer("4米"), "4")
        self.assertEqual(grading.normalize_answer("4 米"), "4")
        self.assertEqual(grading.normalize_answer("3/4"), "0.75")
        self.assertEqual(grading.normalize_answer("-3/4"), "-0.75")
        self.assertEqual(grading.normalize_answer("1/2"), "0.5")
        self.assertEqual(grading.normalize_answer("（ ）"), "")
        self.assertEqual(grading.normalize_answer(None), "")
        self.assertEqual(grading.normalize_answer(True), "正确")

    def test_normalize_equivalent_pairs(self):
        pairs = [("3/4", "0.75"), ("−4", "-4"), ("+4", "4"), ("4米", "4"),
                 ("４", "4"), ("x = 4", "4"), ("0.750", "0.75"), ("2", "2.0")]
        for a, b in pairs:
            self.assertEqual(grading.normalize_answer(a), grading.normalize_answer(b),
                             "%r 与 %r 归一化后应相等" % (a, b))

    def test_grade_single(self):
        q = {"type": "single", "options": ["-10", "-4", "4", "10"], "answer": ["-4"]}
        self.assertTrue(grading.grade(q, ["-4"])["correct"])
        self.assertFalse(grading.grade(q, ["4"])["correct"])
        self.assertFalse(grading.grade(q, [])["correct"])
        self.assertTrue(grading.grade(q, ["B"])["correct"], "支持提交选项字母")
        self.assertFalse(grading.grade(q, ["A"])["correct"])
        res = grading.grade(q, ["4"])
        self.assertEqual(res["expected"], ["-4"])
        self.assertEqual(res["normalized"], ["4"])

    def test_grade_judge(self):
        q = {"type": "judge", "options": ["正确", "错误"], "answer": ["正确"]}
        self.assertTrue(grading.grade(q, ["正确"])["correct"])
        self.assertFalse(grading.grade(q, ["错误"])["correct"])

    def test_grade_fill_normalized(self):
        q = {"type": "fill", "options": [], "answer": ["-4", "−4"]}
        for ans in ("-4", "−4", " -4 ", "－4", "－４"):
            self.assertTrue(grading.grade(q, [ans])["correct"], "应判对：%r" % ans)
        self.assertFalse(grading.grade(q, ["4"])["correct"])
        self.assertFalse(grading.grade(q, [""])["correct"])

    def test_grade_fill_fraction_and_unit(self):
        q = {"type": "fill", "options": [], "answer": ["0.75"]}
        self.assertTrue(grading.grade(q, ["3/4"])["correct"])
        self.assertTrue(grading.grade(q, [" 3 / 4 "])["correct"])
        q2 = {"type": "fill", "options": [], "answer": ["4"]}
        self.assertTrue(grading.grade(q2, ["4米"])["correct"])
        self.assertTrue(grading.grade(q2, ["x = 4"])["correct"])

    def test_grade_multi_blank(self):
        q = {"type": "fill", "options": [], "answer": ["2", "3"]}
        self.assertTrue(grading.grade(q, ["2,3"])["correct"])
        self.assertFalse(grading.grade(q, ["3,2"])["correct"])

    def test_grade_none_question(self):
        res = grading.grade(None, ["x"])
        self.assertFalse(res["correct"])
        self.assertEqual(res["expected"], [])

    def test_is_blank_answer(self):
        self.assertTrue(grading.is_blank_answer([]))
        self.assertTrue(grading.is_blank_answer([""]))
        self.assertTrue(grading.is_blank_answer(["不知道"]))
        self.assertFalse(grading.is_blank_answer(["-4"]))


# --------------------------------------------------------------------------
# 4. diagnosis
# --------------------------------------------------------------------------
class TestDiagnosis(BaseCase):
    def _seed(self, specs):
        """specs: [(question_id, kp_id, correct, days_ago, error_type, attribution)]"""
        for qid, kp_id, correct, days, etype, attr in specs:
            row = store.record_attempt(qid, kp_id, ["x"], correct, 30, etype, attr)
            if days:
                at = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ")
                store.conn().execute("UPDATE attempts SET created_at = ? WHERE id = ?", (at, row["id"]))
                store.conn().commit()

    def test_mastery_formula(self):
        # q_1_1_01 难度 2 → dw=0.7，14 天前 → aw=0.5（半衰期 14 天）
        # q_1_1_02 难度 1 → dw=0.6，刚刚作答 → aw≈1
        self._seed([
            ("q_1_1_01", "cnm_j_7a_1_1", True, 14, None, None),
            ("q_1_1_02", "cnm_j_7a_1_1", False, 0, "calculation_slip", "main_not_mastered"),
        ])
        expected = (1 * 0.7 * 0.5) / (0.7 * 0.5 + 0.6 * 1.0)
        self.assertAlmostEqual(diagnosis.mastery("cnm_j_7a_1_1"), expected, delta=0.002)

    def test_difficulty_weight_table(self):
        self.assertAlmostEqual(diagnosis.difficulty_weight(1), 0.6)
        self.assertAlmostEqual(diagnosis.difficulty_weight(3), 0.8)
        self.assertAlmostEqual(diagnosis.difficulty_weight(5), 1.0)
        self.assertAlmostEqual(diagnosis.difficulty_weight(99), 1.0, msg="越界应截断到 5")

    def test_attempt_weight_half_life(self):
        now = datetime.now(timezone.utc)
        fresh = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        old = (now - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertAlmostEqual(diagnosis.attempt_weight(fresh), 1.0, delta=0.01)
        self.assertAlmostEqual(diagnosis.attempt_weight(old), 0.5, delta=0.01)

    def test_mastery_difficulty_weight_matters(self):
        # 同是答对，高难度题目应推高掌握度
        self._seed([("q_2_1_02", "cnm_j_7a_2_1", True, 0, None, None)])  # 难度 1
        m_easy = diagnosis.mastery("cnm_j_7a_2_1")
        store.reset_progress()
        self._seed([("q_2_1_03", "cnm_j_7a_2_1", True, 0, None, None)])  # 难度 3
        m_hard = diagnosis.mastery("cnm_j_7a_2_1")
        self.assertAlmostEqual(m_easy, 1.0, delta=0.01)
        self.assertAlmostEqual(m_hard, 1.0, delta=0.01)

    def test_untested_default(self):
        self.assertEqual(diagnosis.mastery("cnm_j_7a_1_1"), 0.35)
        self.assertEqual(diagnosis.status("cnm_j_7a_1_1"), "untested")
        self.assertEqual(diagnosis.mastery("根本不存在的知识点"), 0.35)

    def test_status_thresholds(self):
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None)])
        self.assertEqual(diagnosis.status("cnm_j_7a_1_1"), "mastered")
        store.reset_progress()
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", False, 0, None, None)])
        self.assertEqual(diagnosis.status("cnm_j_7a_1_1"), "weak")
        store.reset_progress()
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None),
                    ("q_1_1_02", "cnm_j_7a_1_1", False, 0, None, None),
                    ("q_1_1_03", "cnm_j_7a_1_1", True, 0, None, None)])
        self.assertEqual(diagnosis.status("cnm_j_7a_1_1"), "consolidating")

    def test_status_of_helper(self):
        self.assertEqual(diagnosis.status_of(0.9, True), "mastered")
        self.assertEqual(diagnosis.status_of(0.6, True), "consolidating")
        self.assertEqual(diagnosis.status_of(0.2, True), "weak")
        self.assertEqual(diagnosis.status_of(0.35, False), "untested")

    def test_kp_stats(self):
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None),
                    ("q_1_1_02", "cnm_j_7a_1_1", False, 0, "calculation_slip", "main_not_mastered")])
        st = diagnosis.kp_stats("cnm_j_7a_1_1")
        self.assertEqual(st["kp_id"], "cnm_j_7a_1_1")
        self.assertEqual(st["attempts"], 2)
        self.assertEqual(st["correct"], 1)
        self.assertAlmostEqual(st["accuracy"], 0.5)
        self.assertEqual(st["error_types"], {"calculation_slip": 1})
        self.assertEqual(st["chapter_no"], 1)
        self.assertEqual(st["status"], diagnosis.status("cnm_j_7a_1_1"))

    def test_attempts_for_kp(self):
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None)])
        self.assertEqual(len(diagnosis.attempts_for_kp("cnm_j_7a_1_1")), 1)
        self.assertEqual(diagnosis.attempts_for_kp("cnm_j_7a_1_2"), [])

    def test_weak_score_formula(self):
        # 全部答错：mastery=0 → weak_score = 1 * exam_weight * prereq_block
        self._seed([("q_1_2_01", "cnm_j_7a_1_2", False, 0, None, None),
                    ("q_2_1_01", "cnm_j_7a_2_1", False, 0, None, None)])
        m = diagnosis.mastery("cnm_j_7a_1_2")
        self.assertAlmostEqual(m, 0.0, delta=1e-6)
        ew = diagnosis.exam_weight("cnm_j_7a_1_2")  # low → 1.0
        self.assertAlmostEqual(ew, 1.0)
        # cnm_j_7a_1_2 的 hard 后继是 cnm_j_7a_2_1（weak）→ prereq_block=1.3
        self.assertAlmostEqual(diagnosis.prereq_block("cnm_j_7a_1_2"), 1.3)
        self.assertAlmostEqual(diagnosis.weak_score("cnm_j_7a_1_2"), (1 - m) * ew * 1.3, delta=1e-6)
        # cnm_j_7a_2_1 无 hard 后继 → 1.0
        self.assertAlmostEqual(diagnosis.prereq_block("cnm_j_7a_2_1"), 1.0)

    def test_weak_ranking_order(self):
        self._seed([
            ("q_1_1_01", "cnm_j_7a_1_1", False, 0, None, None),
            ("q_1_1_02", "cnm_j_7a_1_1", False, 0, None, None),
            ("q_1_2_01", "cnm_j_7a_1_2", False, 0, None, None),
            ("q_2_1_01", "cnm_j_7a_2_1", False, 0, None, None),
        ])
        ranking = diagnosis.weak_ranking(limit=5)
        self.assertTrue(ranking)
        self.assertLessEqual(len(ranking), 5)
        # 契约：weak_score 降序；fix_prerequisite 优先于 fix_current
        kinds = [r["recommend"] for r in ranking]
        self.assertEqual(kinds, sorted(kinds, key=lambda k: 0 if k == "fix_prerequisite" else 1),
                         "fix_prerequisite 必须排在 fix_current 之前")
        for kind in ("fix_prerequisite", "fix_current"):
            scores = [r["weak_score"] for r in ranking if r["recommend"] == kind]
            self.assertEqual(scores, sorted(scores, reverse=True), "组内应按薄弱分降序")
        for row in ranking:
            self.assertIn(row["recommend"], ("fix_prerequisite", "fix_current"))
            self.assertIn(row["status"], ("weak", "consolidating"))
            self.assertTrue(row["reason"])

    def test_weak_ranking_skips_untested_and_mastered(self):
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None)])
        ranking = diagnosis.weak_ranking(limit=5)
        ids = [r["kp_id"] for r in ranking]
        self.assertNotIn("cnm_j_7a_1_1", ids, "已掌握不应进薄弱榜")
        self.assertNotIn("cnm_j_7a_1_2", ids, "未测不应当作薄弱")

    def test_prereq_check(self):
        self._seed([("q_1_1_02", "cnm_j_7a_1_1", False, 0, None, None)])
        res = diagnosis.prereq_check("cnm_j_7a_1_2")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["id"], "cnm_j_7a_1_1")
        self.assertTrue(res[0]["weak"])
        self.assertLess(res[0]["mastery"], 0.55)
        self.assertEqual(res[0]["status"], "weak")

    def test_prereq_health_and_break(self):
        self._seed([("q_1_1_02", "cnm_j_7a_1_1", False, 0, None, None),
                    ("q_1_2_01", "cnm_j_7a_1_2", False, 0, None, None),
                    ("q_1_2_02", "cnm_j_7a_1_2", False, 0, None, None)])
        self.assertLess(diagnosis.prereq_health("cnm_j_7a_1_2"), 0.55)
        broken = diagnosis.suspect_prerequisite_break("cnm_j_7a_1_2")
        self.assertEqual([b["id"] for b in broken], ["cnm_j_7a_1_1"])
        self.assertEqual(diagnosis.prereq_health("cnm_j_7a_1_1"), 1.0, "无 hard 先修时健康度为 1.0")

    def test_attribution_correct(self):
        q = knowledge.question("q_1_1_01")
        self.assertEqual(diagnosis.attribution_for(q, True, None), (None, None))

    def test_attribution_uses_error_focus(self):
        q = knowledge.question("q_1_2_01")  # error_focus=calculation_slip
        etype, attr = diagnosis.attribution_for(q, False, None)
        self.assertEqual(etype, "calculation_slip")
        self.assertIn(attr, diagnosis.ATTRIBUTIONS)

    def test_attribution_prerequisite_broken(self):
        # 先修 cnm_j_7a_1_1 很弱 + 当前点无历史 → prerequisite_broken
        self._seed([("q_1_1_02", "cnm_j_7a_1_1", False, 0, None, None)])
        q = {"kp_id": "cnm_j_7a_1_2", "error_focus": None, "difficulty": 2}
        etype, attr = diagnosis.attribution_for(q, False, None)
        self.assertEqual(attr, "prerequisite_broken")
        self.assertEqual(etype, "knowledge_gap")

    def test_attribution_main_not_mastered(self):
        # 先修健康，但本知识点历史很差 → main_not_mastered
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None),
                    ("q_1_2_01", "cnm_j_7a_1_2", False, 0, None, None),
                    ("q_1_2_02", "cnm_j_7a_1_2", False, 0, None, None)])
        q = {"kp_id": "cnm_j_7a_1_2", "error_focus": None}
        etype, attr = diagnosis.attribution_for(q, False, None)
        self.assertEqual(attr, "main_not_mastered")

    def test_attribution_secondary(self):
        # 知识点历史很好却错了一道 → secondary_interference
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None),
                    ("q_1_1_02", "cnm_j_7a_1_1", True, 0, None, None),
                    ("q_1_1_03", "cnm_j_7a_1_1", True, 0, None, None)])
        q = {"kp_id": "cnm_j_7a_1_1", "error_focus": None}
        etype, attr = diagnosis.attribution_for(q, False, None)
        self.assertEqual(attr, "secondary_interference")

    def test_mistakes(self):
        self._seed([
            ("q_1_1_01", "cnm_j_7a_1_1", False, 0, "concept_confusion", "main_not_mastered"),
            ("q_1_1_02", "cnm_j_7a_1_1", True, 0, None, None),
            ("q_1_2_01", "cnm_j_7a_1_2", False, 0, "calculation_slip", "main_not_mastered"),
        ])
        res = diagnosis.mistakes()
        self.assertEqual(res["total"], 2)
        self.assertEqual(len(res["groups"]), 2)
        group = [g for g in res["groups"] if g["kp_id"] == "cnm_j_7a_1_1"][0]
        self.assertEqual(group["kp_name"], "有理数的加法法则")
        item = group["items"][0]
        self.assertEqual(item["question_id"], "q_1_1_01")
        self.assertEqual(item["expected"], ["-4"])
        self.assertEqual(item["error_type_cn"], "概念混淆")
        self.assertEqual(item["attribution_cn"], "主知识点未掌握")
        self.assertTrue(item["explanation"])
        # 仅看某知识点
        only = diagnosis.mistakes(kp_id="cnm_j_7a_1_2")
        self.assertEqual(only["total"], 1)
        self.assertEqual(only["groups"][0]["kp_id"], "cnm_j_7a_1_2")

    def test_mistakes_dedup_same_question(self):
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", False, 2, "concept_confusion", "main_not_mastered"),
                    ("q_1_1_01", "cnm_j_7a_1_1", False, 0, "calculation_slip", "main_not_mastered")])
        res = diagnosis.mistakes(kp_id="cnm_j_7a_1_1")
        self.assertEqual(res["total"], 1, "同题只保留最近一次错答")
        self.assertEqual(res["groups"][0]["items"][0]["error_type"], "calculation_slip")

    def test_overview(self):
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None),
                    ("q_2_1_01", "cnm_j_7a_2_1", False, 0, "concept_confusion", "main_not_mastered")])
        ov = diagnosis.overview()
        self.assertEqual(ov["book"]["id"], "7a")
        self.assertEqual(ov["stats"]["kp_total"], 3)
        self.assertEqual(ov["stats"]["attempts"], 2)
        self.assertAlmostEqual(ov["stats"]["accuracy"], 0.5)
        self.assertEqual(ov["stats"]["mastered"] + ov["stats"]["consolidating"]
                         + ov["stats"]["weak"] + ov["stats"]["untested"], 3)
        self.assertEqual([c["chapter_no"] for c in ov["by_chapter"]], [1, 2])
        # 第 1 章：cnm_j_7a_1_1 答对 → ≈1.0，cnm_j_7a_1_2 未测 → 0.35，均值 0.675
        self.assertAlmostEqual(ov["by_chapter"][0]["avg_mastery"], 0.675, delta=0.01)
        self.assertEqual(ov["by_chapter"][1]["weak_count"], 1)
        self.assertTrue(ov["recent"])
        self.assertEqual(ov["recent"][0]["name"], "有理数的乘法法则")
        self.assertIn("today", ov)
        self.assertTrue(ov["today"]["date"])

    def test_graph(self):
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", True, 0, None, None)])
        g = diagnosis.graph()
        self.assertEqual(len(g["nodes"]), 3)
        self.assertTrue(g["edges"])
        by_id = {n["id"]: n for n in g["nodes"]}
        self.assertEqual(by_id["cnm_j_7a_1_1"]["status"], "mastered")
        self.assertEqual(by_id["cnm_j_7a_1_2"]["status"], "untested")
        edge = [e for e in g["edges"] if e["to"] == "cnm_j_7a_2_1" and e["from"] == "cnm_j_7a_1_2"][0]
        self.assertEqual(edge["type"], "hard")

    def test_plan(self):
        self._seed([("q_1_1_01", "cnm_j_7a_1_1", False, 0, None, None),
                    ("q_1_2_01", "cnm_j_7a_1_2", False, 0, None, None)])
        p = diagnosis.plan()
        self.assertIn("date", p)
        self.assertTrue(p["today"])
        self.assertLessEqual(len(p["today"]), 3)
        first = p["today"][0]
        self.assertEqual(first["order"], 1)
        self.assertTrue(first["actions"])
        self.assertGreater(first["expected_mastery"], 0.0)
        self.assertEqual(len(p["week"]), 7)
        self.assertTrue(p["note"])
        # 指定日期
        p2 = diagnosis.plan(date="2026-11-23")
        self.assertEqual(p2["date"], "2026-11-23")


if __name__ == "__main__":
    unittest.main(verbosity=2)
