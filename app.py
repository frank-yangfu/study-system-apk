#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全学段 AI 语音学习系统 · 服务端入口（小学到高中，9 学科 130 册）。

零第三方依赖：Python 标准库（http.server + sqlite3）。
运行：python app.py --port 8765     然后浏览器打开 http://127.0.0.1:8765
自检：python app.py --selftest
"""

import argparse
import json
import os
import sys
import time
import threading
import mimetypes
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT, "web")
DATA_DIR = os.path.join(ROOT, "data")
EXPORT_DIR = os.environ.get("STUDY_EXPORTS") or os.path.join(ROOT, "exports")
MAX_BODY = 8 * 1024 * 1024

# ---- 速率限制（防暴力破解：密码 / PIN / 注册枚举）----
_RATE_LIMIT = {
    # 每 (窗口秒数) 内最多 (次数)
    "auth": (60, 10),      # 登录/注册：60 秒内 10 次
    "focus": (60, 20),     # PIN 校验：60 秒内 20 次
    "write": (60, 300),    # 写操作：60 秒内 300 次（正常做题不受影响）
}
_RATE_BUCKETS = {}
_RATE_LOCK = threading.Lock()


def _rate_check(bucket):
    """返回 True 表示允许本次请求；False 表示超限。"""
    window, limit = _RATE_LIMIT.get(bucket, (60, 30))   # window=秒, limit=次数
    now = time.time()
    with _RATE_LOCK:
        hits = [t for t in _RATE_BUCKETS.get(bucket, []) if now - t < window]
        if len(hits) >= limit:
            _RATE_BUCKETS[bucket] = hits
            return False
        hits.append(now)
        _RATE_BUCKETS[bucket] = hits
        return True

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Windows 控制台 GBK 会让 emoji / 生僻字触发 UnicodeEncodeError，统一容错
for _name in ("stdout", "stderr"):
    try:
        getattr(sys, _name).reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from core import knowledge as K
from core import diagnosis as D
from core import tts as TTS
from core import lecture as LECT
from core import al as AL
from core import grading as G
from core import tutor as T
from core import md_export as M
from core import speakable as S
from core import store as ST
from core import auth as AUTH
from core import llm as LLM
from core import geometry as GEO

VERSION = "1.0.0"

# 内容安全策略：禁止外部脚本/样式注入（本系统全部为本地静态资源）
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' data: blob:; "
    "connect-src 'self'; "
    "font-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)


def self_user_id():
    """当前登录用户 id（由 Handler 设置）。"""
    return getattr(_CURRENT_USER, "user_id", None)


def current_username():
    """当前登录用户名（模块级 API 用）。"""
    return getattr(_CURRENT_USER, "username", "") or ""


def current_client_ip():
    """当前请求来源 IP（模块级 API 用）。"""
    return getattr(_CURRENT_USER, "ip", "") or ""


class _CurrentUser(threading.local):
    """按线程保存当前登录用户（多请求并发时互不干扰）。"""
    user_id = None
    username = ""
    ip = ""


_CURRENT_USER = _CurrentUser()


def _json_default(o):
    if isinstance(o, (set, tuple)):
        return list(o)
    return str(o)


class ApiError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# --------------------------------------------------------------------------
# 路由
# --------------------------------------------------------------------------

def api_health(q, body):
    return {
        "ok": True,
        "version": VERSION,
        "kp_count": len(K.all_kps()),
        "question_count": sum(len(K.questions_for_kp(k["id"])) for k in K.all_kps()),
        "data_issues": K.validate(),
        "db": "user-scoped",   # 不暴露本地路径（安全）
    }


def api_subjects(q, body):
    """学科 → 学段 → 册次 的完整目录树（含每册知识点数）。"""
    books = K.books()
    tree = {}
    for b in books:
        subj = b.get("subject") or "数学"
        stage = b.get("stage") or "初中"
        tree.setdefault(subj, {}).setdefault(stage, []).append({
            "id": b.get("id"),
            "name": b.get("name") or b.get("id"),
            "grade": b.get("grade") or "",
            "term": b.get("term") or "",
            "kp_count": len(K.book_kps(b.get("id"))),
        })
    # 学科排序：数学、语文、英语、物理、化学、生物、历史、地理、道德与法治
    order = ["数学", "语文", "英语", "物理", "化学", "生物", "历史", "地理", "道德与法治"]
    subjects = []
    for subj in sorted(tree.keys(), key=lambda s: (order.index(s) if s in order else 99)):
        stages = []
        for stage in ("小学", "初中", "高中"):
            if stage not in tree[subj]:
                continue
            bs = sorted(tree[subj][stage], key=lambda x: x["id"])
            stages.append({"stage": stage, "books": bs,
                           "kp_total": sum(x["kp_count"] for x in bs)})
        subjects.append({
            "subject": subj,
            "stages": stages,
            "kp_total": sum(s["kp_total"] for s in stages),
        })
    return {
        "ok": True,
        "subjects": subjects,
        "stats": {
            "subject_count": len(subjects),
            "book_count": len(books),
            "kp_count": len(K.all_kps()),
            "question_count": sum(len(K.questions_for_kp(k["id"])) for k in K.all_kps()),
        },
    }


def api_overview(q, body):
    data = D.overview()
    book_id = (q.get("book_id") or [None])[0]
    subject = (q.get("subject") or [None])[0]
    if book_id:
        bk = K.book_kps(book_id, subject=subject)
        kp_ids = {k["id"] for k in bk}
        chs = {k.get("chapter_no") for k in bk}
        data["weak_top"] = [w for w in data.get("weak_top", []) if w.get("kp_id") in kp_ids][:5]
        data["by_chapter"] = [c for c in data.get("by_chapter", []) if c.get("chapter_no") in chs]
        data["recent"] = [r for r in data.get("recent", []) if r.get("kp_id") in kp_ids][:10]
    # 章节平均分里包含「未测」知识点的占位掌握度（0.35），单看会误导；
    # 这里补一份「只统计已测知识点」的平均分与已测数量，前端优先展示这份。
    for row in data.get("by_chapter") or []:
        kps = K.chapter_kps(row.get("chapter_no"))
        tested = [k["id"] for k in kps if D.status(k["id"]) != "untested"]
        row["tested"] = len(tested)
        row["avg_tested_mastery"] = (
            round(sum(D.mastery(k) for k in tested) / len(tested), 3) if tested else None
        )
    return {"ok": True, **data}


def api_graph(q, body):
    data = D.graph()
    book_id = (q.get("book_id") or [None])[0]
    subject = (q.get("subject") or [None])[0]
    if book_id or subject:
        keep = set()
        for k in K.all_kps():
            if book_id and k.get("book_id") != book_id:
                continue
            if subject and k.get("subject") != subject:
                continue
            keep.add(k["id"])
        data["nodes"] = [n for n in data.get("nodes", []) if n["id"] in keep]
        data["edges"] = [e for e in data.get("edges", [])
                         if e.get("from") in keep and e.get("to") in keep]
    return {"ok": True, **data}


def api_kp(kp_id, q, body):
    kp = K.kp(kp_id)
    if not kp:
        raise ApiError("not_found", "知识点不存在：%s" % kp_id, 404)
    stats = D.kp_stats(kp_id)
    card = M.kp_card_markdown(kp_id)

    def _rel(edges):
        return [
            {
                "id": e["id"], "name": e.get("name") or K.kp_name(e["id"]),
                "type": e.get("type") or "hard", "mastery": round(D.mastery(e["id"]), 3),
                "status": D.status(e["id"]),
            }
            for e in edges
        ]

    return {
        "ok": True,
        "kp": {**kp, **stats,
               "prerequisites": _rel(K.prerequisites(kp_id)),
               "successors": _rel(K.successors(kp_id))},
        "questions": [
            {
                "id": x["id"], "type": x["type"], "difficulty": x["difficulty"],
                "is_diagnostic": x.get("is_diagnostic", False), "stem": x["stem"],
            }
            for x in K.questions_for_kp(kp_id)
        ],
        "mistakes": D.mistakes(kp_id=kp_id).get("groups", []),
        "card_md": card,
        "lecture": LECT.kp_lecture(kp_id),
    }


def api_practice(q, body):
    mode = (q.get("mode") or ["kp"])[0]
    kp_id = (q.get("kp_id") or [None])[0]
    chapter_no = q.get("chapter_no")
    chapter_no = int(chapter_no[0]) if chapter_no else None
    book_id = (q.get("book_id") or [None])[0]
    count = int((q.get("count") or ["5"])[0])
    question_id = (q.get("question_id") or [None])[0]
    subject = (q.get("subject") or [None])[0]
    paper = K.build_paper(mode, kp_id=kp_id, chapter_no=chapter_no, book_id=book_id,
                          count=count, question_id=question_id, subject=subject)
    if not paper or not paper.get("questions"):
        raise ApiError("no_questions", "没有可用的题目", 404)
    return {"ok": True, **paper}


def api_attempt(q, body):
    qid = body.get("question_id")
    if not qid:
        raise ApiError("bad_request", "缺少 question_id")
    qs = K.question(qid)
    if not qs:
        raise ApiError("not_found", "题目不存在：%s" % qid, 404)
    answer = body.get("answer") or []
    if isinstance(answer, str):
        answer = [answer]
    seconds = int(body.get("seconds") or 0)
    kp_id = qs["kp_id"]
    before = D.mastery(kp_id)
    g = G.grade(qs, answer)
    prior = D.attempts_for_kp(kp_id)
    error_type, attribution = D.attribution_for(qs, g["correct"], prior)
    if not g["correct"] and not error_type:
        error_type = qs.get("error_focus") or "concept_confusion"
        attribution = attribution or "main_not_mastered"
    attempt = ST.record_attempt(
        question_id=qid, kp_id=kp_id, answer=answer, correct=g["correct"], seconds=seconds,
        error_type=None if g["correct"] else error_type,
        attribution=None if g["correct"] else attribution,
        paper_id=body.get("paper_id"),
    )
    after = D.mastery(kp_id)
    prereq = D.prereq_check(kp_id) if not g["correct"] else []
    suggestion = _suggest(g["correct"], kp_id, after, prereq)
    return {
        "ok": True,
        "correct": g["correct"],
        "expected": g["expected"],
        "explanation": qs.get("explanation", []),
        "error_type": None if g["correct"] else error_type,
        "error_type_cn": ERROR_CN.get(error_type) if error_type else None,
        "attribution": None if g["correct"] else attribution,
        "attribution_cn": ATTR_CN.get(attribution) if attribution else None,
        "kp": {
            "id": kp_id, "name": (K.kp(kp_id) or {}).get("name", ""),
            "mastery_before": round(before, 3), "mastery_after": round(after, 3),
            "status": D.status(kp_id), "attempt_id": attempt.get("id") if isinstance(attempt, dict) else None,
        },
        "prereq_check": prereq,
        "suggestion": suggestion,
    }


ERROR_CN = {
    "concept_confusion": "概念混淆",
    "calculation_slip": "计算失误",
    "careless_reading": "审题遗漏",
    "strategy_error": "策略错误",
    "knowledge_gap": "知识缺口",
}
ATTR_CN = {
    "main_not_mastered": "主知识点未掌握",
    "prerequisite_broken": "先修知识点断裂",
    "secondary_interference": "副知识点干扰",
}


def _suggest(correct, kp_id, mastery, prereq):
    if correct:
        if mastery >= 0.8:
            return {"type": "advance", "text": "这个知识点已经很稳了，去做章测检验一下吧。"}
        return {"type": "next_question", "text": "答对了，再来一道同类题巩固一下。"}
    if prereq:
        top = prereq[0]
        return {
            "type": "fix_prerequisite",
            "text": "先别急着刷这道题：你的【%s】掌握度只有 %.0f%%，先回看那个知识点更划算。" % (top["name"], top["mastery"] * 100),
        }
    return {"type": "review", "text": "这题的关键在知识点卡里，先花 2 分钟看一遍「易混点」再回来。"}


def api_tutor_start(q, body):
    r = T.start(question_id=body.get("question_id"), kp_id=body.get("kp_id"))
    return {"ok": True, **r}


def api_tutor_reply(q, body):
    sid = body.get("session_id")
    if not sid:
        raise ApiError("bad_request", "缺少 session_id")
    r = T.reply(sid, choice=body.get("choice"), text=body.get("text"), action=body.get("action"))
    return {"ok": True, **r}


def api_tutor_answer(q, body):
    """提交讲题中的答题（先答题、再讲题）。"""
    sid = body.get("session_id")
    if not sid:
        raise ApiError("bad_request", "缺少 session_id")
    answer = body.get("answer")
    if answer is None:
        raise ApiError("bad_request", "缺少 answer")
    try:
        r = T.submit_answer(sid, answer)
    except ValueError as e:
        raise ApiError("bad_request", str(e))
    return {"ok": True, **r}


def api_tutor_get(sid, q, body):
    r = T.get(sid)
    if not r:
        raise ApiError("not_found", "讲题会话不存在", 404)
    return {"ok": True, **r}


def api_tutor_finish(q, body):
    sid = body.get("session_id")
    if not sid:
        raise ApiError("bad_request", "缺少 session_id")
    return {"ok": True, **T.finish(sid)}


# --------------------------------------------------------------------------
# AL 语音对话模式
# --------------------------------------------------------------------------

def api_al_start(q, body):
    """开一段 AL 对话。body: {kp_id?, question_id?}"""
    r = AL.start(kp_id=body.get("kp_id"), question_id=body.get("question_id"))
    return {"ok": True, **r}


def api_al_say(q, body):
    """学生说一句话。body: {session_id, text?, choice?}"""
    sid = body.get("session_id")
    if not sid:
        raise ApiError("bad_request", "缺少 session_id")
    text = body.get("text")
    choice = body.get("choice")
    if not text and not choice:
        raise ApiError("bad_request", "text 与 choice 至少给一个")
    try:
        r = AL.say(sid, text=text, choice=choice)
    except ValueError as e:
        raise ApiError("bad_request", str(e))
    return {"ok": True, **r}


def api_al_next(q, body):
    """POST 切到下一题（覆盖该知识点全部题型）。"""
    sid = body.get("session_id")
    if not sid:
        raise ApiError("bad_request", "缺少 session_id")
    try:
        r = AL.next_question(sid)
    except ValueError as e:
        raise ApiError("bad_request", str(e))
    return {"ok": True, **r}


def api_al_get(sid, q, body):
    r = AL.get(sid)
    if not r:
        raise ApiError("not_found", "AL 会话不存在", 404)
    return {"ok": True, **r}


def api_al_reset(q, body):
    sid = body.get("session_id")
    if not sid:
        raise ApiError("bad_request", "缺少 session_id")
    try:
        r = AL.reset(sid)
    except ValueError as e:
        raise ApiError("bad_request", str(e))
    return {"ok": True, **r}


def api_lecture(kp_id, q, body):
    """知识点讲解稿（可直接朗读的分段脚本）。"""
    data = LECT.kp_lecture(kp_id)
    if not data.get("kp_name"):
        raise ApiError("not_found", "知识点不存在：%s" % kp_id, 404)
    return {"ok": True, **data}


def api_mistakes(q, body):
    kp_id = (q.get("kp_id") or [None])[0]
    return {"ok": True, **D.mistakes(kp_id=kp_id)}


def api_plan(q, body):
    return {"ok": True, **D.plan()}


def api_focus_settings(q, body):
    """GET 家长设置：是否已设 PIN、最短专注时长。"""
    return {"ok": True, **AUTH.get_focus_settings(self_user_id())}


def api_settings_get(q, body):
    """GET 统一设置面板数据：账号 / 专注 / LLM / 语音。"""
    uid = self_user_id()
    llm = AUTH.get_llm_settings(uid)
    masked = ""
    if llm.get("api_key"):
        k = llm["api_key"]
        masked = (k[:6] + "..." + k[-4:]) if len(k) > 12 else "***"
    return {
        "ok": True,
        "account": {"username": current_username()},
        "focus": AUTH.get_focus_settings(uid),
        "llm": {
            "provider": llm.get("provider", ""),
            "base_url": llm.get("base_url", ""),
            "model": llm.get("model", ""),
            "has_key": bool(llm.get("api_key")),
            "masked_key": masked,
            "available": LLM.available(),
            "last_error": LLM.last_error(),
            "providers": LLM.list_providers(),
        },
        "voice": {
            "tts_status": TTS.stats(),
            "supported_browser": hasattr(__import__("webbrowser"), "__name__"),
        },
    }


def api_settings_llm(q, body):
    """POST 保存 LLM 接入配置；body: {provider, base_url, model, api_key?, enabled}"""
    uid = self_user_id()
    provider = str(body.get("provider") or "").strip()
    base_url = str(body.get("base_url") or "").strip()
    model = str(body.get("model") or "").strip()
    # 选了预设但没填 url/model 时，用预设补全
    if provider in LLM.PROVIDERS and (not base_url or not model):
        preset = LLM.PROVIDERS[provider]
        base_url = base_url or preset["base_url"]
        model = model or preset["model"]
    # api_key 不传则保持原值
    api_key = body.get("api_key")
    if api_key is not None:
        api_key = str(api_key).strip()
        if api_key == "__KEEP__":
            api_key = None
    enabled = body.get("enabled")
    if enabled is False:
        AUTH.clear_llm_settings(uid)
        LLM.clear()
        AUTH.log_audit(uid, current_username(), "llm_disabled", provider)
        return {"ok": True, "enabled": False}
    AUTH.set_llm_settings(uid, provider, base_url, model, api_key)
    s = AUTH.get_llm_settings(uid)
    LLM.configure(s.get("provider"), s.get("base_url"), s.get("model"), s.get("api_key"))
    AUTH.log_audit(uid, current_username(), "llm_saved",
                   "%s / %s" % (provider, model))
    return {"ok": True, "enabled": True, "available": LLM.available()}


def api_settings_llm_test(q, body):
    """POST 连通性测试：发一句最小请求，看能否拿到回复。"""
    uid = self_user_id()
    s = AUTH.get_llm_settings(uid)
    LLM.configure(s.get("provider"), s.get("base_url"), s.get("model"), s.get("api_key"))
    if not LLM.available():
        return {"ok": False, "error": "尚未配置 API Key"}
    text = body.get("text") or "你好，请回复「连接成功」四个字。"
    out = LLM.reply("你是学习助手，只用中文简短回复。", text)
    if out is None:
        return {"ok": False, "error": LLM.last_error() or "调用失败"}
    return {"ok": True, "reply": out}


def api_audit_list(q, body):
    """GET 审计日志。scope=own（默认）/all"""
    scope = (q.get("scope") or ["own"])[0]
    uid = None if scope == "all" else self_user_id()
    return {"ok": True, "items": AUTH.list_audit(uid, limit=200)}


def api_audit_clear(q, body):
    """POST 清空审计日志。"""
    scope = (body.get("scope") or ["own"])[0]
    uid = None if scope == "all" else self_user_id()
    AUTH.clear_audit(uid)
    return {"ok": True}


def api_focus_set_pin(q, body):
    """POST 设置家长 PIN（4-6 位数字；空字符串表示关闭校验）。"""
    try:
        AUTH.set_parent_pin(self_user_id(), body.get("pin"))
    except ValueError as e:
        raise ApiError("bad_request", str(e))
    AUTH.log_audit(self_user_id(), current_username(), "focus_pin_set",
                   "已设置" if body.get("pin") else "已清除", current_client_ip())
    return {"ok": True, **AUTH.get_focus_settings(self_user_id())}


def api_focus_check_pin(q, body):
    """POST 校验家长 PIN。"""
    ok = AUTH.check_parent_pin(self_user_id(), body.get("pin"))
    return {"ok": True, "valid": bool(ok)}


def api_focus_set_minutes(q, body):
    """POST 设置专注最短时长（分钟，0 = 不限制）。"""
    try:
        m = AUTH.set_focus_minutes(self_user_id(), body.get("minutes"))
    except ValueError as e:
        raise ApiError("bad_request", str(e))
    AUTH.log_audit(self_user_id(), current_username(), "focus_minutes_set",
                   "%s 分钟" % m, current_client_ip())
    return {"ok": True, "focus_minutes": m}


def api_geometry(q, body):
    """GET 根据题干生成几何示意图 SVG。"""
    stem = (q.get("stem") or [""])[0]
    if not stem:
        return {"ok": True, "svg": None}
    svg = GEO.build_svg(stem)
    return {"ok": True, "svg": svg, "has_geometry": GEO.has_geometry(stem)}


def api_speakable(q, body):
    text = (q.get("text") or [""])[0]
    return {"ok": True, "text": S.to_speakable(text)}


# --------------------------------------------------------------------------
# 语音合成（neural TTS，可选依赖；不可用时前端自动回落 Web Speech）
# --------------------------------------------------------------------------

def api_tts_status(q, body):
    return {"ok": True, **TTS.stats()}


def api_tts_clear(q, body):
    n = TTS.clear_cache()
    return {"ok": True, "removed": n, **TTS.stats()}


def _audio_bytes(text, voice, rate, pitch):
    """合成音频；不可用 / 失败返回 (None, 原因)。"""
    data = TTS.synthesize(text, voice=voice, rate=rate, pitch=pitch)
    if not data:
        if not TTS.available():
            return None, "neural_tts_unavailable"
        return None, "synthesis_failed"
    return data, None


def api_tts_warm(q, body):
    """POST /api/tts/warm  批量预合成，避免逐句播放时的 1–3 秒等待。

    请求：{"texts": ["...", "..."], "voice": null, "rate": null}
    返回：{"ok": true, "warmed": 3, "skipped": 0, "failed": []}
    预合成在后台线程池里跑，接口本身很快返回（不等全部完成）。
    """
    texts = body.get("texts") or []
    if not isinstance(texts, list):
        raise ApiError("bad_request", "texts 必须是数组")
    texts = [str(t) for t in texts if str(t or "").strip()][:40]
    voice = body.get("voice")
    rate = body.get("rate")
    if not TTS.available():
        return {"ok": True, "warmed": 0, "skipped": len(texts), "reason": "neural_tts_unavailable"}

    keys = [TTS.cache_key(TTS.clean_text(t), voice, rate, None) for t in texts]
    todo = [t for t, k in zip(texts, keys) if not TTS.cached(k)]
    if todo:
        t = threading.Thread(target=lambda: [TTS.synthesize(x, voice=voice, rate=rate) for x in todo], daemon=True)
        t.start()
    return {"ok": True, "warmed": len(todo), "skipped": len(texts) - len(todo), "failed": []}


def api_export(q, body):
    types = body.get("types") or ["kp_cards", "mistakes", "chapter_tests", "book_test", "overview", "plan"]
    chapter_no = body.get("chapter_no")
    book_id = body.get("book_id") or "7a"
    subject = body.get("subject")
    r = M.export(types, chapter_no=chapter_no, book_id=book_id, subject=subject)
    ST.record_export(r.get("dir"), r.get("files"))
    return {"ok": True, **r}


def api_exports(q, body):
    return {"ok": True, "exports": ST.list_exports()}


def api_export_file(q, body):
    """读取导出目录里的 Markdown。path 可为相对导出目录（知识点卡/x.md），
    也可显式带时间戳目录（20261123-180314/知识点卡/x.md）。"""
    rel = (q.get("path") or [""])[0].replace("\\", "/").strip("/")
    base = os.path.abspath(EXPORT_DIR)
    if rel.startswith("exports/"):
        rel = rel[len("exports/"):]
    if not rel:
        raise ApiError("bad_request", "缺少 path 参数")
    candidates = [rel]
    if not os.path.isdir(os.path.join(base, rel.split("/")[0])):
        # 没带目录前缀时：优先最新一次导出，再依次往前找
        try:
            dirs = sorted((d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))), reverse=True)
        except OSError:
            dirs = []
        candidates.extend(os.path.join(d, rel) for d in dirs)
    for cand in candidates:
        target = os.path.abspath(os.path.join(base, cand))
        if not target.startswith(base + os.sep) or not os.path.isfile(target):
            continue
        with open(target, "r", encoding="utf-8") as f:
            return {"ok": True, "path": cand.replace(os.sep, "/"), "content": f.read()}
    raise ApiError("not_found", "导出文件不存在：%s" % rel, 404)


def api_reset(q, body):
    ST.reset_progress()
    AUTH.log_audit(self_user_id(), current_username(), "reset_progress", "清空学习进度与错题本", current_client_ip())
    return {"ok": True, "message": "学习进度与错题本已清空（题库与知识点未变）。"}


ROUTES_GET = [
    ("/api/health", api_health),
    ("/api/subjects", api_subjects),
    ("/api/tts/status", api_tts_status),
    ("/api/tts/clear", api_tts_clear),
    ("/api/overview", api_overview),
    ("/api/graph", api_graph),
    ("/api/practice", api_practice),
    ("/api/mistakes", api_mistakes),
    ("/api/plan", api_plan),
    ("/api/focus/settings", api_focus_settings),
    ("/api/settings", api_settings_get),
    ("/api/audit/list", api_audit_list),
    ("/api/speakable", api_speakable),
    ("/api/geometry", api_geometry),
    ("/api/exports", api_exports),
    ("/api/export/file", api_export_file),
]
ROUTES_POST = [
    ("/api/tts/warm", api_tts_warm),
    ("/api/attempt", api_attempt),
    ("/api/tutor/start", api_tutor_start),
    ("/api/tutor/reply", api_tutor_reply),
    ("/api/tutor/answer", api_tutor_answer),
    ("/api/al/start", api_al_start),
    ("/api/al/say", api_al_say),
    ("/api/al/reset", api_al_reset),
    ("/api/al/next", api_al_next),
    ("/api/tutor/finish", api_tutor_finish),
    ("/api/export", api_export),
    ("/api/reset", api_reset),
    ("/api/focus/set-pin", api_focus_set_pin),
    ("/api/settings/llm", api_settings_llm),
    ("/api/settings/llm/test", api_settings_llm_test),
    ("/api/audit/clear", api_audit_clear),
    ("/api/focus/check-pin", api_focus_check_pin),
    ("/api/focus/set-minutes", api_focus_set_minutes),
]


# --------------------------------------------------------------------------
# HTTP 处理器
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "StudySystem/" + VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if not QUIET:
            sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # ---- 基础工具 ----
    def _send(self, status, payload, ctype="application/json; charset=utf-8"):
        if isinstance(payload, (dict, list)):
            raw = json.dumps(payload, ensure_ascii=False, default=_json_default).encode("utf-8")
        else:
            raw = payload
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", _CSP)
        self.end_headers()
        # HEAD 请求只回头部，不回 body（长度仍按真实内容给）
        if getattr(self, "_head_only", False):
            return
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, status, payload):
        self._send(status, payload)

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ApiError("too_large", "请求体太大", 413)
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            raise ApiError("bad_json", "请求体不是合法 JSON")

    # ---- 分发 ----
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    @property
    def client_ip(self):
        """客户端 IP（BaseHTTPRequestHandler.client_address 是元组，勿同名遮蔽）。"""
        try:
            return self.client_address[0]
        except Exception:
            return ""

    def _read_token(self):
        auth = self.headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        cookie = self.headers.get("Cookie") or ""
        for part in cookie.split(";"):
            key, _, val = part.strip().partition("=")
            if key.strip() == "token":
                return val.strip()
        # 兜底：<audio> / <img> 等无法自定义 Header 的资源请求，用 query 传 token
        try:
            qs = urllib.parse.urlparse(self.path).query
            qtok = (urllib.parse.parse_qs(qs).get("token") or [""])[0]
            if qtok:
                return qtok.strip()
        except Exception:
            pass
        return ""

    def _prepare_auth(self):
        """解析登录态，并为当前请求切换到该用户的数据隔离库。"""
        self._token = ""
        self._user = None
        try:
            _CURRENT_USER.ip = self.client_address[0]
        except Exception:
            _CURRENT_USER.ip = ""
        try:
            self._token = self._read_token()
            if self._token:
                self._user = AUTH.user_by_token(self._token)
            if self._user:
                ST.set_db_path(AUTH.user_db_path(self._user["id"]))
                _CURRENT_USER.user_id = self._user["id"]
                _CURRENT_USER.username = self._user.get("username", "")
            else:
                ST.clear_db_path()
                _CURRENT_USER.user_id = None
                _CURRENT_USER.username = ""
        except Exception:
            traceback.print_exc()
            self._user = None
            self._token = ""
            try:
                ST.clear_db_path()
            except Exception:
                pass

    def _handle_auth(self, method, path, query, body):
        try:
            # 登录/注册限流，防暴力破解与用户枚举
            if path in ("/api/auth/login", "/api/auth/register"):
                if not _rate_check("auth"):
                    return self._send_json(429, {"ok": False, "error": {"code": "rate_limited", "message": "尝试过于频繁，请稍后再试"}})
            # PIN 校验限流，防 PIN 穷举
            if path == "/api/focus/check-pin":
                if not _rate_check("focus"):
                    return self._send_json(429, {"ok": False, "error": {"code": "rate_limited", "message": "尝试过于频繁，请稍后再试"}})
            if path == "/api/auth/me":
                if not self._user:
                    return self._send_json(401, {"ok": False, "error": {"code": "unauthorized", "message": "未登录"}})
                return self._send_json(200, {"ok": True, "user": self._user})
            if path == "/api/auth/register":
                if method != "POST":
                    return self._send_json(405, {"ok": False, "error": {"code": "method_not_allowed", "message": "请用 POST"}})
                AUTH.register(body.get("username"), body.get("password"))
                result = AUTH.login(body.get("username"), body.get("password"))
                AUTH.log_audit(result["user"]["id"], result["user"]["username"], "register", "", current_client_ip())
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/auth/login":
                if method != "POST":
                    return self._send_json(405, {"ok": False, "error": {"code": "method_not_allowed", "message": "请用 POST"}})
                try:
                    result = AUTH.login(body.get("username"), body.get("password"))
                except ValueError as e:
                    AUTH.log_audit(None, body.get("username"), "login_failed", str(e), current_client_ip())
                    raise
                AUTH.log_audit(result["user"]["id"], result["user"]["username"], "login_ok", "", current_client_ip())
                return self._send_json(200, {"ok": True, **result})
            if path == "/api/auth/logout":
                if method != "POST":
                    return self._send_json(405, {"ok": False, "error": {"code": "method_not_allowed", "message": "请用 POST"}})
                AUTH.log_audit(self_user_id(), current_username(), "logout", "", current_client_ip())
                AUTH.logout(self._token)
                return self._send_json(200, {"ok": True})
            return self._send_json(404, {"ok": False, "error": {"code": "not_found", "message": "未知认证接口"}})
        except ValueError as e:
            return self._send_json(400, {"ok": False, "error": {"code": "bad_request", "message": str(e)}})
        except Exception as e:
            traceback.print_exc()
            return self._send_json(500, {"ok": False, "error": {"code": "internal_error", "message": str(e)}})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        self._prepare_auth()
        try:
            if path.startswith("/api/auth/"):
                return self._handle_auth("GET", path, query, {})
            if path.startswith("/api/"):
                if not self._user and path != "/api/health":
                    return self._send_json(401, {"ok": False, "error": {"code": "unauthorized", "message": "请先登录"}})
                if path == "/api/tts":
                    return self._serve_tts(query)
                return self._handle_api("GET", path, query, {})
            # favicon 缺省时返回 204，避免浏览器控制台反复报 404
            if path in ("/favicon.ico", "/favicon.png"):
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path == "/" or path == "/index.html":
                return self._serve_static("index.html")
            return self._serve_static(path.lstrip("/"))
        finally:
            try:
                ST.close()
            except Exception:
                pass

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        try:
            body = self._read_body()
        except ApiError as e:
            return self._send_json(e.status, {"ok": False, "error": {"code": e.code, "message": e.message}})
        self._prepare_auth()
        try:
            if path.startswith("/api/auth/"):
                return self._handle_auth("POST", path, query, body)
            if path.startswith("/api/"):
                if not self._user:
                    return self._send_json(401, {"ok": False, "error": {"code": "unauthorized", "message": "请先登录"}})
                return self._handle_api("POST", path, query, body)
            return self._send_json(404, {"ok": False, "error": {"code": "not_found", "message": "未知接口"}})
        finally:
            try:
                ST.close()
            except Exception:
                pass

    # 其它 HTTP 方法统一回 JSON 404，避免默认 501 HTML 泄露服务器实现信息。
    def do_PUT(self):
        self._send_json(404, {"ok": False, "error": {"code": "method_not_allowed", "message": "不支持的请求方法"}})

    def do_DELETE(self):
        self._send_json(404, {"ok": False, "error": {"code": "method_not_allowed", "message": "不支持的请求方法"}})

    def do_PATCH(self):
        self._send_json(404, {"ok": False, "error": {"code": "method_not_allowed", "message": "不支持的请求方法"}})

    def do_HEAD(self):
        # HEAD 语义上等同 GET，只是不返回 body：委派给 do_GET 并置位标记
        self._head_only = True
        try:
            return self.do_GET()
        finally:
            self._head_only = False

    def _handle_api(self, method, path, query, body):
        try:
            # 限流：PIN 校验 + 所有写操作（防暴力破解 / 刷数据）
            if path == "/api/focus/check-pin":
                if not _rate_check("focus"):
                    return self._send_json(429, {"ok": False, "error": {"code": "rate_limited", "message": "尝试过于频繁，请稍后再试"}})
            elif method == "POST":
                if not _rate_check("write"):
                    return self._send_json(429, {"ok": False, "error": {"code": "rate_limited", "message": "操作过于频繁，请稍后再试"}})
            if method == "GET":
                if path.startswith("/api/kp/"):
                    return self._send_json(200, api_kp(path[len("/api/kp/"):], query, body))
                if path.startswith("/api/lecture/"):
                    return self._send_json(200, api_lecture(path[len("/api/lecture/"):], query, body))
                if path.startswith("/api/al/"):
                    return self._send_json(200, api_al_get(path[len("/api/al/"):], query, body))
                if path.startswith("/api/tutor/"):
                    return self._send_json(200, api_tutor_get(path[len("/api/tutor/"):], query, body))
                for route, fn in ROUTES_GET:
                    if path == route:
                        return self._send_json(200, fn(query, body))
            else:
                for route, fn in ROUTES_POST:
                    if path == route:
                        return self._send_json(200, fn(query, body))
            return self._send_json(404, {"ok": False, "error": {"code": "not_found", "message": "未知接口：" + path}})
        except ApiError as e:
            return self._send_json(e.status, {"ok": False, "error": {"code": e.code, "message": e.message}})
        except Exception as e:  # 单个请求失败不能拖垮服务
            traceback.print_exc()
            return self._send_json(500, {"ok": False, "error": {"code": "internal_error", "message": str(e)}})

    def _serve_tts(self, query):
        """GET /api/tts?text=...&voice=...&rate=...&pitch=...

        成功：200 + audio/mpeg（前端 <audio> 直接播）
        失败：200 + JSON（ok=false），前端据此回落到浏览器语音
        """
        text = (query.get("text") or [""])[0].strip()
        voice = (query.get("voice") or [None])[0]
        rate = (query.get("rate") or [None])[0]
        pitch = (query.get("pitch") or [None])[0]
        if not text:
            return self._send_json(400, {"ok": False, "error": {"code": "bad_request", "message": "缺少 text"}})
        if len(text) > 2000:
            text = text[:2000]
        data, reason = _audio_bytes(text, voice, rate, pitch)
        if not data:
            return self._send_json(200, {"ok": False, "fallback": "browser", "reason": reason})
        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _serve_static(self, rel):
        base = os.path.abspath(WEB_DIR)
        target = os.path.abspath(os.path.join(base, rel or "index.html"))
        if not target.startswith(base) or not os.path.isfile(target):
            return self._send(404, "<h1>404</h1><p>页面不存在</p>".encode("utf-8"), "text/html; charset=utf-8")
        ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        with open(target, "rb") as f:
            raw = f.read()
        self._send(200, raw, ctype)


QUIET = False


# --------------------------------------------------------------------------
# 自检 / 入口
# --------------------------------------------------------------------------

def selftest():
    """内置自检：数据完整性 + 关键接口可用。返回退出码。"""
    problems = []
    issues = K.validate()
    kps = K.all_kps()
    print("知识点 %d 个，题目 %d 道" % (len(kps), sum(len(K.questions_for_kp(k["id"])) for k in kps)))
    if issues:
        print("数据问题 %d 条：" % len(issues))
        for i in issues[:20]:
            print("  -", i)
        problems.extend(issues)
    if not kps:
        problems.append("没有知识点数据")
    if kps:
        did = kps[0]["id"]
        try:
            api_health({}, {})
            api_overview({}, {})
            api_graph({}, {})
            api_kp(did, {}, {})
            api_practice({"kp_id": [did]}, {})
            api_mistakes({}, {})
            api_plan({}, {})
            api_speakable({"text": ["根号下 x 减 2 不等于 0"]}, {})
            sid = api_tutor_start({}, {"kp_id": did})["session_id"]
            api_tutor_get(sid, {}, {})
            api_tutor_reply({}, {"session_id": sid, "choice": "thought"})
            api_tutor_finish({}, {"session_id": sid})
        except Exception as e:
            traceback.print_exc()
            problems.append("接口自检失败：%s" % e)
    if problems:
        print("自检失败：%d 个问题" % len(problems))
        return 1
    print("自检通过。")
    return 0


def seed_demo(seed=20261123, target_accuracy=0.72):
    """演示数据：模拟一名学生做一轮练习（含错题与讲题），方便首次打开就能看到完整闭环。

    - 按知识点顺序选前 14 个知识点，每点做 2 道题；
    - 用确定性随机决定对错（target_accuracy 控制正确率），错题按题目的 error_focus 归因；
    - 记录时间戳往前铺 10 天，便于观察「最近时效权重」。
    用法：python app.py --seed-demo
    """
    import random
    rnd = random.Random(seed)
    kps = [k for k in K.all_kps() if K.questions_for_kp(k["id"])]
    picked = kps[:14]
    total = right = 0
    now = time.time()
    for ki, kp in enumerate(picked):
        qs = K.questions_for_kp(kp["id"])
        diag = [q for q in qs if q.get("is_diagnostic")] or qs
        chosen = (diag[:1] + [q for q in qs if q not in diag][:1])[:2]
        for qi, q in enumerate(chosen):
            correct = rnd.random() < target_accuracy
            ans = list(q.get("answer") or [])
            if not correct:
                if q.get("options"):
                    wrong = [o for o in q["options"] if o not in ans]
                    ans = [rnd.choice(wrong)] if wrong else ["(未作答)"]
                else:
                    ans = ["?%d" % (qi + 1)]
            err = None if correct else (q.get("error_focus") or "concept_confusion")
            attr = None if correct else ("main_not_mastered" if qi == 0 else "secondary_interference")
            # 时间往前铺：越靠后的知识点越近
            days_ago = max(0, 9 - ki // 2)
            ts = now - days_ago * 86400 - rnd.randint(0, 3600)
            iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
            ST.record_attempt(
                question_id=q["id"], kp_id=kp["id"], answer=ans, correct=correct,
                seconds=rnd.randint(25, 150), error_type=err, attribution=attr,
                created_at=iso,
            )
            total += 1
            right += 1 if correct else 0
    print("演示数据已写入：%d 次作答，正确率 %.0f%%（%d 个知识点）" % (total, 100.0 * right / max(total, 1), len(picked)))
    return 0


def main(argv=None):
    global QUIET
    ap = argparse.ArgumentParser(description="全学段 AI 语音学习系统（小学到高中）")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--seed-demo", action="store_true", help="写入一批演示学习数据（不会重复累加，先清空再写）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    QUIET = args.quiet

    ST.init_db()
    if args.seed_demo:
        ST.reset_progress()
        return seed_demo()
    if args.selftest:
        return selftest()

    os.makedirs(EXPORT_DIR, exist_ok=True)
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    url = "http://%s:%d" % ("127.0.0.1" if args.host in ("0.0.0.0", "") else args.host, args.port)
    print("=" * 52)
    print(" 全学段 AI 语音学习系统 · 小学到高中")
    print(" 知识点 %d 个 / 题目 %d 道" % (len(K.all_kps()), sum(len(K.questions_for_kp(k["id"])) for k in K.all_kps())))
    print(" 打开：%s" % url)
    print(" 停止：Ctrl+C")
    print("=" * 52)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
