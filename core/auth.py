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
