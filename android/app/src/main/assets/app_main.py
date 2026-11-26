# -*- coding: utf-8 -*-
"""学习系统 Android 离线启动入口（Chaquopy）。

由 Java 端 MainActivity 调用：app_main.start(files_dir)

职责：
1. 把数据库 / 导出目录重定向到 Android 内部存储（assets 只读）；
2. 在后台线程启动 app.py 的 HTTP 服务；
3. 返回后由 Java 端加载 WebView。

零第三方依赖：仅用 Python 标准库。
"""

import os
import sys
import threading


def start(files_dir=None):
    """启动学习系统服务（非阻塞）。"""
    files_dir = files_dir or os.getcwd()

    # ---- 重定向可写目录到 Android 内部存储 ----
    # STUDY_DB：学习记录数据库（app.py / store.py 使用）
    os.environ["STUDY_DB"] = os.path.join(files_dir, "study.db")
    # STUDY_EXPORTS：导出目录（app.py 使用）
    os.environ["STUDY_EXPORTS"] = os.path.join(files_dir, "exports")

    # ---- 确保能 import 项目源码（assets 中的 app.py / core/）----
    ROOT = os.path.dirname(os.path.abspath(__file__))
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)

    def _serve():
        """后台线程：启动 HTTP 服务（阻塞运行，daemon 线程随进程退出）。"""
        import app
        app.main(["--port", "8765", "--host", "127.0.0.1", "--quiet"])

    t = threading.Thread(target=_serve, name="study-server", daemon=True)
    t.start()
    return True
