"""学习系统后端核心包。

子模块：
    store      SQLite 持久化（作答/讲题会话/导出记录）
    knowledge  知识图谱与题库查询、组卷
    grading    判分（单选/判断/填空归一化）
    diagnosis  掌握度、状态、错题归因、薄弱排序、总览/图谱/计划

使用方式：
    from core import knowledge, diagnosis, grading, store
    knowledge.load()
    store.init_db()

注意：本包只依赖 Python 标准库（零第三方依赖，离线可用）。
"""

from __future__ import annotations

__version__ = "1.0.0"

__all__ = ["store", "knowledge", "grading", "diagnosis", "__version__"]


def boot(data_dir=None, db_path=None):
    """一次性初始化：可选切换数据目录/数据库路径，然后加载数据 + 建表。

    返回 {"kp_count":..., "question_count":..., "db":...}，便于 app.py 打日志。
    """
    import os

    from . import diagnosis as _diagnosis
    from . import knowledge as _knowledge
    from . import store as _store

    if data_dir:
        os.environ["STUDY_DATA"] = str(data_dir)
    if db_path:
        os.environ["STUDY_DB"] = str(db_path)
    _store.close()
    _store.init_db()
    _knowledge.reload()
    stats = _knowledge.stats()
    return {
        "kp_count": stats.get("kp_count", 0),
        "question_count": stats.get("question_count", 0),
        "db": _store.display_db_path(),
    }
