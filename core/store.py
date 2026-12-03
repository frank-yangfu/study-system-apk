"""SQLite 持久化层（仅标准库）。

设计要点：
- 单连接 + 可重入锁：满足 ThreadingHTTPServer 的多线程访问，避开 sqlite3 的线程限制；
- 数据库路径默认 <项目根>/runtime/study.db，可用环境变量 STUDY_DB 覆盖（自测常用临时文件）；
- 时间列一律存 UTC ISO8601 字符串（形如 2026-11-23T09:00:00Z）；
- answer / state / files 等结构化列以 JSON 文本存储（ensure_ascii=False）。

对应 docs/DATA_SCHEMA.md 的「运行时库」一节。
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_REL = Path("runtime") / "study.db"

_LOCK = threading.RLock()
# 多用户：每个线程（每个 HTTP 请求）独立的数据库路径与连接
_LOCAL = threading.local()

TABLES = ("attempts", "tutor_sessions", "tutor_turns", "exports")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id TEXT NOT NULL,
    kp_id       TEXT,
    answer      TEXT,
    correct     INTEGER NOT NULL DEFAULT 0,
    seconds     REAL,
    error_type  TEXT,
    attribution TEXT,
    paper_id    TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_kp      ON attempts(kp_id);
CREATE INDEX IF NOT EXISTS idx_attempts_q       ON attempts(question_id);
CREATE INDEX IF NOT EXISTS idx_attempts_created ON attempts(created_at);

CREATE TABLE IF NOT EXISTS tutor_sessions (
    id              TEXT PRIMARY KEY,
    question_id     TEXT,
    kp_id           TEXT,
    phase           TEXT,
    step_index      INTEGER DEFAULT 0,
    downgrade_count INTEGER DEFAULT 0,
    state           TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tutor_turns (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role       TEXT,
    choice     TEXT,
    text       TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_turns_session ON tutor_turns(session_id);

CREATE TABLE IF NOT EXISTS al_sessions (
    id         TEXT PRIMARY KEY,
    kp_id      TEXT,
    question_id TEXT,
    state      TEXT,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS exports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    dir        TEXT NOT NULL,
    files      TEXT,
    created_at TEXT NOT NULL
);
"""


# --------------------------------------------------------------------------
# 时间工具（UTC ISO8601）
# --------------------------------------------------------------------------
def utc_now_iso() -> str:
    """当前 UTC 时间，ISO8601 秒级精度，例如 2026-11-23T09:00:00Z。"""
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text):
    """解析 ISO8601/常见时间字符串，返回 UTC aware datetime；失败返回 None。"""
    if not text:
        return None
    s = str(text).strip()
    if not s:
        return None
    candidate = s
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    dt = None
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def days_since(text, now=None):
    """距今天数（float，非负）；解析失败返回 None。"""
    dt = parse_iso(text)
    if dt is None:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 86400.0)


# --------------------------------------------------------------------------
# 连接与建表
# --------------------------------------------------------------------------
def db_path() -> Path:
    """当前数据库文件路径：线程局部的用户库 > STUDY_DB 环境变量 > 默认库。"""
    user_db = getattr(_LOCAL, "db_path", None)
    if user_db:
        return Path(user_db)
    env = os.environ.get("STUDY_DB")
    if env:
        return Path(env)
    return ROOT / DEFAULT_DB_REL


def set_db_path(path) -> None:
    """切换当前线程使用的数据库（用于多用户数据隔离）。"""
    _LOCAL.db_path = str(path) if path else None
    close()


def clear_db_path() -> None:
    """恢复当前线程到默认数据库。"""
    _LOCAL.db_path = None
    close()


def display_db_path() -> str:
    """给 /api/health 用的展示路径（相对项目根，正斜杠）。"""
    p = db_path()
    try:
        rel = p.resolve().relative_to(ROOT)
        return str(rel).replace("\\", "/")
    except Exception:
        return str(p).replace("\\", "/")


def _open(path: Path) -> sqlite3.Connection:
    path_str = str(path)
    if path_str != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path_str, check_same_thread=False, timeout=15.0)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys=ON")
    except sqlite3.Error:
        pass
    return c


def _connect_locked() -> sqlite3.Connection:
    path = db_path()
    key = str(path)
    existing = getattr(_LOCAL, "conn", None)
    if existing is not None and getattr(_LOCAL, "conn_path", None) == key:
        return existing
    if existing is not None:
        try:
            existing.close()
        except Exception:
            pass
        _LOCAL.conn = None
    new_conn = _open(path)
    _LOCAL.conn = new_conn
    _LOCAL.conn_path = key
    new_conn.executescript(_SCHEMA)
    new_conn.commit()
    return new_conn


def init_db() -> Path:
    """建库建表（幂等），返回数据库路径。"""
    with _LOCK:
        _connect_locked()
        return db_path()


def conn() -> sqlite3.Connection:
    """返回共享连接（懒初始化）。直接使用时请自行保证线程安全，优先用本模块函数。"""
    with _LOCK:
        return _connect_locked()


def _loads(text, default):
    if text is None or text == "":
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


def _dumps(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return json.dumps(str(value), ensure_ascii=False)


# --------------------------------------------------------------------------
# 作答记录
# --------------------------------------------------------------------------
def _attempt_row(row) -> dict:
    d = dict(row)
    d["answer"] = _loads(d.get("answer"), [])
    d["correct"] = bool(d.get("correct"))
    try:
        d["seconds"] = float(d["seconds"]) if d.get("seconds") is not None else 0.0
    except (TypeError, ValueError):
        d["seconds"] = 0.0
    return d


def record_attempt(question_id, kp_id, answer, correct, seconds=0,
                   error_type=None, attribution=None, paper_id=None,
                   created_at=None) -> dict:
    """写入一条作答记录并返回该记录 dict。

    created_at：可选的 UTC ISO8601 时间戳，仅用于导入历史/演示数据；默认取当前时间。
    """
    answer_list = answer if isinstance(answer, list) else ([] if answer is None else [answer])
    answer_list = [str(x) for x in answer_list]
    try:
        seconds_val = float(seconds or 0)
    except (TypeError, ValueError):
        seconds_val = 0.0
    now = str(created_at) if created_at else utc_now_iso()
    with _LOCK:
        c = _connect_locked()
        cur = c.execute(
            "INSERT INTO attempts (question_id, kp_id, answer, correct, seconds,"
            " error_type, attribution, paper_id, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(question_id), kp_id, _dumps(answer_list), 1 if correct else 0,
             seconds_val, error_type, attribution, paper_id, now),
        )
        c.commit()
        rid = cur.lastrowid
    return {
        "id": rid,
        "question_id": str(question_id),
        "kp_id": kp_id,
        "answer": answer_list,
        "correct": bool(correct),
        "seconds": seconds_val,
        "error_type": error_type,
        "attribution": attribution,
        "paper_id": paper_id,
        "created_at": now,
    }


def list_attempts(kp_id=None, limit=500) -> list:
    """最近作答（新→旧）。limit=None 表示不限量（供 overview 统计用）。"""
    sql = "SELECT * FROM attempts"
    params = []
    if kp_id:
        sql += " WHERE kp_id = ?"
        params.append(kp_id)
    sql += " ORDER BY id DESC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    with _LOCK:
        c = _connect_locked()
        rows = c.execute(sql, params).fetchall()
    return [_attempt_row(r) for r in rows]


def count_attempts(kp_id=None) -> int:
    sql = "SELECT COUNT(1) AS n FROM attempts"
    params = []
    if kp_id:
        sql += " WHERE kp_id = ?"
        params.append(kp_id)
    with _LOCK:
        c = _connect_locked()
        row = c.execute(sql, params).fetchone()
    return int(row["n"]) if row else 0


# --------------------------------------------------------------------------
# 引导讲题会话
# --------------------------------------------------------------------------
def _session_row(row) -> dict:
    d = dict(row)
    d["state"] = _loads(d.get("state"), {})
    d["step_index"] = int(d.get("step_index") or 0)
    d["downgrade_count"] = int(d.get("downgrade_count") or 0)
    return d


def create_tutor_session(question_id=None, kp_id=None, phase="opening", step_index=0,
                         downgrade_count=0, state=None, session_id=None) -> dict:
    """新建讲题会话；session_id 不传则自动生成 t_xxx。"""
    now = utc_now_iso()
    sid = session_id or ("t_" + uuid.uuid4().hex[:12])
    state = state or {}
    with _LOCK:
        c = _connect_locked()
        c.execute(
            "INSERT OR REPLACE INTO tutor_sessions"
            " (id, question_id, kp_id, phase, step_index, downgrade_count, state, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sid, question_id, kp_id, phase, int(step_index), int(downgrade_count),
             _dumps(state), now, now),
        )
        c.commit()
    return {
        "id": sid,
        "question_id": question_id,
        "kp_id": kp_id,
        "phase": phase,
        "step_index": int(step_index),
        "downgrade_count": int(downgrade_count),
        "state": dict(state),
        "created_at": now,
        "updated_at": now,
    }


def get_tutor_session(session_id):
    """读取会话，不存在返回 None。"""
    if not session_id:
        return None
    with _LOCK:
        c = _connect_locked()
        row = c.execute("SELECT * FROM tutor_sessions WHERE id = ?", (str(session_id),)).fetchone()
    return _session_row(row) if row else None


def update_tutor_session(session_id, **fields):
    """更新会话字段（question_id/kp_id/phase/step_index/downgrade_count/state）。"""
    allowed = {"question_id", "kp_id", "phase", "step_index", "downgrade_count", "state"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError("不支持的会话字段：" + ", ".join(sorted(unknown)))
    if not session_id:
        return None
    sets, params = [], []
    for key in ("question_id", "kp_id", "phase"):
        if key in fields:
            sets.append(key + " = ?")
            params.append(fields[key])
    if "step_index" in fields:
        sets.append("step_index = ?")
        params.append(int(fields["step_index"] or 0))
    if "downgrade_count" in fields:
        sets.append("downgrade_count = ?")
        params.append(int(fields["downgrade_count"] or 0))
    if "state" in fields:
        sets.append("state = ?")
        params.append(_dumps(fields["state"] or {}))
    if not sets:
        return get_tutor_session(session_id)
    sets.append("updated_at = ?")
    params.append(utc_now_iso())
    params.append(str(session_id))
    with _LOCK:
        c = _connect_locked()
        cur = c.execute("UPDATE tutor_sessions SET " + ", ".join(sets) + " WHERE id = ?", params)
        c.commit()
        if cur.rowcount == 0:
            return None
    return get_tutor_session(session_id)


def add_tutor_turn(session_id, role, choice=None, text=None) -> dict:
    """追加一条对话轮次（role: system/student/assistant）。"""
    now = utc_now_iso()
    with _LOCK:
        c = _connect_locked()
        cur = c.execute(
            "INSERT INTO tutor_turns (session_id, role, choice, text, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (str(session_id), role, choice, text, now),
        )
        c.commit()
        rid = cur.lastrowid
    return {
        "id": rid,
        "session_id": str(session_id),
        "role": role,
        "choice": choice,
        "text": text,
        "created_at": now,
    }


def list_tutor_turns(session_id, limit=200) -> list:
    """会话轮次（旧→新）。"""
    if not session_id:
        return []
    sql = "SELECT * FROM tutor_turns WHERE session_id = ? ORDER BY id ASC"
    params = [str(session_id)]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    with _LOCK:
        c = _connect_locked()
        rows = c.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------
# AL 对话会话
# --------------------------------------------------------------------------
def save_al_session(session_id, state) -> int:
    """写入 / 更新一段 AL 对话会话（state 整体存 JSON）。"""
    if not session_id:
        return 0
    now = utc_now_iso()
    payload = _dumps(state)
    with _LOCK:
        c = _connect_locked()
        cur = c.execute(
            "INSERT INTO al_sessions (id, kp_id, question_id, state, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET kp_id=excluded.kp_id,"
            " question_id=excluded.question_id, state=excluded.state, updated_at=excluded.updated_at",
            (str(session_id), state.get("kp_id"), state.get("question_id"), payload, now, now),
        )
        c.commit()
        return cur.lastrowid or 1


def get_al_session(session_id):
    """读取一段 AL 对话会话；不存在返回 None。"""
    if not session_id:
        return None
    with _LOCK:
        c = _connect_locked()
        row = c.execute("SELECT * FROM al_sessions WHERE id = ?", (str(session_id),)).fetchone()
    if not row:
        return None
    return {
        "id": row["id"],
        "kp_id": row["kp_id"],
        "question_id": row["question_id"],
        "state": _loads(row["state"], {}),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_al_sessions(limit=20) -> list:
    """最近的 AL 会话（新 → 旧）。"""
    with _LOCK:
        c = _connect_locked()
        rows = c.execute(
            "SELECT id, kp_id, question_id, updated_at FROM al_sessions"
            " ORDER BY updated_at DESC LIMIT ?", (int(limit or 20),)
        ).fetchall()
    return [dict(r) for r in rows]


def reset_al_sessions() -> int:
    """清空 AL 会话，返回删除条数（供 reset_progress 调用）。"""
    with _LOCK:
        c = _connect_locked()
        cur = c.execute("DELETE FROM al_sessions")
        c.commit()
        return cur.rowcount or 0


# --------------------------------------------------------------------------
# 导出记录
# --------------------------------------------------------------------------
def record_export(dir, files) -> int:
    """记录一次导出，返回记录 id。files 可为 [{"path":..,"title":..,"size":..}]。"""
    with _LOCK:
        c = _connect_locked()
        cur = c.execute(
            "INSERT INTO exports (dir, files, created_at) VALUES (?, ?, ?)",
            (str(dir), _dumps(files or []), utc_now_iso()),
        )
        c.commit()
        return int(cur.lastrowid)


def list_exports(limit=100) -> list:
    """历史导出记录（新→旧）。"""
    sql = "SELECT * FROM exports ORDER BY id DESC"
    params = []
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    with _LOCK:
        c = _connect_locked()
        rows = c.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["files"] = _loads(d.get("files"), [])
        out.append(d)
    return out


# --------------------------------------------------------------------------
# 自测/重置辅助
# --------------------------------------------------------------------------
def reset_db() -> None:
    """清空所有业务表（仅供自测或“重置学习数据”使用）。"""
    with _LOCK:
        c = _connect_locked()
        for table in TABLES:
            c.execute("DELETE FROM " + table)
        try:
            c.execute("DELETE FROM sqlite_sequence WHERE name IN ('attempts', 'tutor_turns', 'exports')")
        except sqlite3.Error:
            pass
        c.commit()


def reset_progress() -> None:
    """清空学习进度：attempts / tutor_sessions / tutor_turns / al_sessions（保留 exports）。"""
    with _LOCK:
        c = _connect_locked()
        for table in ("attempts", "tutor_sessions", "tutor_turns", "al_sessions"):
            c.execute("DELETE FROM " + table)
        try:
            c.execute("DELETE FROM sqlite_sequence WHERE name IN ('attempts', 'tutor_turns')")
        except sqlite3.Error:
            pass
        c.commit()


def close() -> None:
    """关闭当前线程的连接（进程退出或切换数据库前调用）。"""
    with _LOCK:
        existing = getattr(_LOCAL, "conn", None)
        if existing is not None:
            try:
                existing.close()
            except Exception:
                pass
        _LOCAL.conn = None
        _LOCAL.conn_path = None
