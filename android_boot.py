# -*- coding: utf-8 -*-
"""Android 内嵌启动入口（Chaquopy）。

APK 启动时由 MainActivity 在后台线程调用 start(files_dir, port)：
- 把可写数据（sqlite 库、导出目录）指向 App 私有目录，避免写只读的安装目录
- 在本机回环地址起 HTTP 服务，WebView 载入 http://127.0.0.1:<port>/
业务逻辑完全复用 app.py 的 Handler，和 PC 端是同一套代码。
"""
import os


def start(files_dir, port=8765, host="127.0.0.1"):
    files_dir = str(files_dir)
    db_dir = os.path.join(files_dir, "runtime")
    exp_dir = os.path.join(files_dir, "exports")
    os.makedirs(db_dir, exist_ok=True)
    os.makedirs(exp_dir, exist_ok=True)

    # 必须在 import app 之前设置：EXPORT_DIR 是 app.py 的模块级常量
    os.environ["STUDY_DB"] = os.path.join(db_dir, "study.db")
    os.environ["STUDY_EXPORTS"] = exp_dir

    import app as server_app
    from http.server import ThreadingHTTPServer

    server_app.ST.init_db()
    httpd = ThreadingHTTPServer((host, int(port)), server_app.Handler)
    httpd.daemon_threads = True
    httpd.serve_forever()
    return 0
