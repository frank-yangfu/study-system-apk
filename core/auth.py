# -*- coding: utf-8 -*-
"""用户认证与会话（仅标准库）。

设计
----
- 账号库：runtime/users.db（users / sessions 两张表）
- 每个用户的学习数据：runtime/users/<user_id>.db（独立 SQLite，天然隔离）
- 密码：PBKDF2-HMAC-SHA256 + 随机盐（20 万次迭代）
- 会话：随机 token，30 天有效，存 sessions 表

对外接口：
    register(username, password) -> dict(user)
    login(username, password) -> dict(user, token)
    user_by_token(token) -> dict | None
    logout(token) -> bool
    user_db_path(user_id) -> Path
    list_users() -> list
"""

import hashlib
import os
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 可写根目录：Android 上 assets 只读，必须用 STUDY_DATA_HOME 指向内部存储；
# 桌面端默认仍用项目内 runtime/。
_DATA_HOME = os.environ.get("STUDY_DATA_HOME")
RUNTIME = Path(_DATA_HOME) if _DATA_HOME else (ROOT / "runtime")
USERS_DB = RUNTIME / "users.db"
USERS_DIR = RUNTIME / "users"

_LOCK = threading.RLock()
_TOKEN_TTL_DAYS = 30
_PBKDF2_ROUNDS = 200000

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fa5]{2,24}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    username     TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    salt         TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    last_login_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS user_settings (
    user_id     INTEGER PRIMARY KEY,
    parent_pin  TEXT,
    focus_minutes INTEGER NOT NULL DEFAULT 0,
    updated_at  TEXT
);
CREATE TABLE IF NOT EXISTS llm_settings (
    user_id    INTEGER PRIMARY KEY,
    provider   TEXT NOT NULL DEFAULT '',
    base_url   TEXT NOT NULL DEFAULT '',
    model      TEXT NOT NULL DEFAULT '',
    api_key    TEXT NOT NULL DEFAULT '',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER,
    username   TEXT,
    action     TEXT NOT NULL,
    detail     TEXT,
    ip         TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_log(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_log(created_at);
"""


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open():
    RUNTIME.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(USERS_DB), check_same_thread=False, timeout=15.0)
    c.row_factory = sqlite3.Row
    c.executescript(_SCHEMA)
    c.commit()
    return c


def _hash_password(password, salt_hex):
    return hashlib.pbkdf2_hmac(
        "sha256",
        str(password).encode("utf-8"),
        bytes.fromhex(salt_hex),
        _PBKDF2_ROUNDS,
    ).hex()


def _user_row(row):
    if not row:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "created_at": row["created_at"],
        "last_login_at": row["last_login_at"],
    }


def validate_username(username):
    name = str(username or "").strip()
    if not _USERNAME_RE.match(name):
        raise ValueError("用户名需 2-24 位，仅限中文/字母/数字/下划线")
    return name


def validate_password(password):
    pwd = str(password or "")
    if len(pwd) < 4:
        raise ValueError("密码至少 4 位")
    if len(pwd) > 72:
        raise ValueError("密码过长")
    return pwd


def register(username, password):
    """注册新用户；用户名已存在时抛 ValueError。"""
    name = validate_username(username)
    pwd = validate_password(password)
    salt = secrets.token_hex(16)
    pwd_hash = _hash_password(pwd, salt)
    with _LOCK:
        c = _open()
        try:
            cur = c.execute(
                "INSERT INTO users (username, password_hash, salt, created_at) VALUES (?,?,?,?)",
                (name, pwd_hash, salt, _now_iso()),
            )
            c.commit()
            uid = cur.lastrowid
            row = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            user = _user_row(row)
        except sqlite3.IntegrityError:
            raise ValueError("用户名已被占用")
        finally:
            c.close()
    # 初始化该用户的学习库（建表）
    try:
        from . import store as _store
        _store.set_db_path(user_db_path(user["id"]))
        _store.init_db()
        _store.close()
    except Exception:
        pass
    return user


def login(username, password):
    """校验账号密码，成功返回 {user, token}；失败抛 ValueError。"""
    name = str(username or "").strip()
    pwd = str(password or "")
    if not name or not pwd:
        raise ValueError("请输入用户名和密码")
    with _LOCK:
        c = _open()
        try:
            row = c.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
            if not row:
                raise ValueError("用户名或密码错误")
            if _hash_password(pwd, row["salt"]) != row["password_hash"]:
                raise ValueError("用户名或密码错误")
            token = secrets.token_urlsafe(32)
            now = datetime.now(timezone.utc)
            expires = now + timedelta(days=_TOKEN_TTL_DAYS)
            c.execute(
                "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                (token, row["id"], now.strftime("%Y-%m-%dT%H:%M:%SZ"), expires.strftime("%Y-%m-%dT%H:%M:%SZ")),
            )
            c.execute("UPDATE users SET last_login_at=? WHERE id=?", (_now_iso(), row["id"]))
            c.commit()
            user = _user_row(row)
            user["last_login_at"] = _now_iso()
        finally:
            c.close()
    return {"user": user, "token": token}


def user_by_token(token):
    """由 token 查用户；过期/无效返回 None。"""
    token = str(token or "").strip()
    if not token:
        return None
    with _LOCK:
        c = _open()
        try:
            row = c.execute(
                "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token=?",
                (token,),
            ).fetchone()
            if not row:
                return None
            exp = c.execute("SELECT expires_at FROM sessions WHERE token=?", (token,)).fetchone()
            if exp and exp["expires_at"] < _now_iso():
                c.execute("DELETE FROM sessions WHERE token=?", (token,))
                c.commit()
                return None
            return _user_row(row)
        finally:
            c.close()


def logout(token):
    token = str(token or "").strip()
    if not token:
        return False
    with _LOCK:
        c = _open()
        try:
            cur = c.execute("DELETE FROM sessions WHERE token=?", (token,))
            c.commit()
            return cur.rowcount > 0
        finally:
            c.close()


def user_db_path(user_id):
    """该用户独立的学习数据库路径。"""
    USERS_DIR.mkdir(parents=True, exist_ok=True)
    return USERS_DIR / ("%s.db" % int(user_id))


def list_users():
    with _LOCK:
        c = _open()
        try:
            rows = c.execute("SELECT * FROM users ORDER BY id").fetchall()
            return [_user_row(r) for r in rows]
        finally:
            c.close()


def cleanup_expired():
    """清理过期会话（可选，启动时调用）。"""
    with _LOCK:
        c = _open()
        try:
            c.execute("DELETE FROM sessions WHERE expires_at < ?", (_now_iso(),))
            c.commit()
        finally:
            c.close()


# --------------------------------------------------------------------------
# 家长设置（专注模式 PIN / 时长锁定）
# --------------------------------------------------------------------------
def _get_settings(user_id):
    with _LOCK:
        c = _open()
        try:
            row = c.execute("SELECT * FROM user_settings WHERE user_id=?", (int(user_id),)).fetchone()
            if row:
                return dict(row)
            return {"user_id": int(user_id), "parent_pin": None, "focus_minutes": 0}
        finally:
            c.close()


def set_parent_pin(user_id, pin):
    """设置/修改家长 PIN（4-6 位数字）；传空串表示关闭 PIN 校验。"""
    text = str(pin or "").strip()
    if text:
        if not re.match(r"^\d{4,6}$", text):
            raise ValueError("PIN 需为 4-6 位数字")
        salt_hex = secrets.token_hex(16)
        stored = _hash_password(text, salt_hex) + "$" + salt_hex
    else:
        stored = None
    with _LOCK:
        c = _open()
        try:
            c.execute(
                "INSERT INTO user_settings (user_id, parent_pin, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET parent_pin=excluded.parent_pin, updated_at=excluded.updated_at",
                (int(user_id), stored, _now_iso()),
            )
            c.commit()
        finally:
            c.close()
    return True


def check_parent_pin(user_id, pin):
    """校验家长 PIN；未设置 PIN 时返回 True（不校验）。"""
    s = _get_settings(user_id)
    stored = s.get("parent_pin")
    if not stored:
        return True
    text = str(pin or "").strip()
    if not text:
        return False
    # 因每次哈希盐不同，需逐行比对；这里改为存 salt 形式
    try:
        parts = stored.split("$")
        if len(parts) == 2:
            return _hash_password(text, parts[1]) == parts[0]
    except Exception:
        pass
    return False


def set_focus_minutes(user_id, minutes):
    """设置专注模式最短时长（分钟）；0 表示不限制。"""
    try:
        m = max(0, int(minutes or 0))
    except (TypeError, ValueError):
        m = 0
    with _LOCK:
        c = _open()
        try:
            c.execute(
                "INSERT INTO user_settings (user_id, focus_minutes, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET focus_minutes=excluded.focus_minutes, updated_at=excluded.updated_at",
                (int(user_id), m, _now_iso()),
            )
            c.commit()
        finally:
            c.close()
    return m


def get_focus_settings(user_id):
    """给前端的设置视图（不返回 PIN 哈希）。"""
    s = _get_settings(user_id)
    return {
        "has_pin": bool(s.get("parent_pin")),
        "focus_minutes": int(s.get("focus_minutes") or 0),
    }


# --------------------------------------------------------------------------
# 大模型接入配置（每个用户独立）
# --------------------------------------------------------------------------
def _get_llm_settings(user_id):
    with _LOCK:
        c = _open()
        try:
            row = c.execute("SELECT * FROM llm_settings WHERE user_id=?", (int(user_id),)).fetchone()
            if row:
                return dict(row)
            return {"user_id": int(user_id), "provider": "", "base_url": "", "model": "", "api_key": ""}
        finally:
            c.close()


def set_llm_settings(user_id, provider="", base_url="", model="", api_key=None):
    """保存 LLM 接入配置。api_key=None 表示保持原值不变（前端不回传明文）。"""
    old = _get_llm_settings(user_id)
    key = old.get("api_key", "") if api_key is None else str(api_key or "").strip()
    with _LOCK:
        c = _open()
        try:
            c.execute(
                "INSERT INTO llm_settings (user_id, provider, base_url, model, api_key, updated_at) "
                "VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET provider=excluded.provider, base_url=excluded.base_url, "
                "model=excluded.model, api_key=excluded.api_key, updated_at=excluded.updated_at",
                (int(user_id), str(provider or "").strip(), str(base_url or "").strip(),
                 str(model or "").strip(), key, _now_iso()),
            )
            c.commit()
        finally:
            c.close()
    return True


def get_llm_settings(user_id):
    """返回 LLM 配置（api_key 为明文，仅供服务端调用 LLM 时使用）。"""
    return _get_llm_settings(user_id)


def clear_llm_settings(user_id):
    """关闭 LLM 增强。"""
    with _LOCK:
        c = _open()
        try:
            c.execute("DELETE FROM llm_settings WHERE user_id=?", (int(user_id),))
            c.commit()
        finally:
            c.close()
    return True


# --------------------------------------------------------------------------
# 审计日志
# --------------------------------------------------------------------------
def log_audit(user_id, username, action, detail="", ip=""):
    """记录一条审计日志（登录/失败/设置变更/数据重置等）。"""
    try:
        with _LOCK:
            c = _open()
            try:
                c.execute(
                    "INSERT INTO audit_log (user_id, username, action, detail, ip, created_at) VALUES (?,?,?,?,?,?)",
                    (int(user_id) if user_id else None, str(username or ""), str(action),
                     str(detail or "")[:400], str(ip or "")[:64], _now_iso()),
                )
                c.commit()
            finally:
                c.close()
    except Exception:
        pass   # 审计失败不能影响主流程


def list_audit(user_id=None, limit=100):
    """读取审计日志（own=仅本人 / all=全部）。"""
    with _LOCK:
        c = _open()
        try:
            if user_id is None:
                rows = c.execute(
                    "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM audit_log WHERE user_id=? ORDER BY id DESC LIMIT ?",
                    (int(user_id), int(limit))).fetchall()
            return [dict(r) for r in rows]
        finally:
            c.close()


def clear_audit(user_id=None):
    """清空审计日志。"""
    with _LOCK:
        c = _open()
        try:
            if user_id is None:
                c.execute("DELETE FROM audit_log")
            else:
                c.execute("DELETE FROM audit_log WHERE user_id=?", (int(user_id),))
            c.commit()
        finally:
            c.close()
    return True
