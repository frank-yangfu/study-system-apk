# -*- coding: utf-8 -*-
"""知识点 id 规范化：让 id 的章号与 chapter_no 对齐。

背景
----
KB_SPEC 要求 id 形如 cnm_<学段码>_<学科slug>_<册次>_<章号>_<序号>，
其中 <章号> 必须等于 chapter_no。早期生成的部分分册（dili_7b、yingyu_7a、
shengwu_10a）没有遵守，导致 36 个知识点的 id 章号与 chapter_no 不一致，
先修边引用也建立在一套错位的 id 上。

修复
----
按 (chapter_no, 册内序号) 重新编号 id，并同步更新：
  - 知识点自身的 id
  - 其他知识点 prerequisites 里指向它的引用
  - 题目 kp_id（指向本册知识点）
  - runtime/study.db 里引用这些 id 的历史作答/讲题记录

用法：
    python scripts/kb_normalize_ids.py           # 执行
    python scripts/kb_normalize_ids.py --dry     # 预览
"""
import io
import json
import os
import shutil
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
KB = os.path.join(DATA, "kb")
BACKUP = os.path.join(ROOT, "runtime", "kb_backup_ids")
DB = os.path.join(ROOT, "runtime", "study.db")


def load(p):
    with io.open(p, encoding="utf-8") as f:
        return json.load(f)


def dump(p, obj):
    with io.open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2))
        f.write("\n")


def main():
    dry = "--dry" in sys.argv
    if not os.path.isdir(BACKUP):
        os.makedirs(BACKUP, exist_ok=True)

    # 1) 收集全局 id 映射
    id_map = {}          # 旧 id -> 新 id
    per_file = {}        # 文件名 -> {旧 id: 新 id}
    for fn in sorted(os.listdir(KB)):
        if not fn.endswith(".json"):
            continue
        doc = load(os.path.join(KB, fn))
        kps = doc.get("knowledge_points") or []
        counter = {}
        m = {}
        for kp in kps:
            old = kp["id"]
            ch = kp["chapter_no"]
            counter[ch] = counter.get(ch, 0) + 1
            new = "%s_%d_%d" % (old.rsplit("_", 2)[0], ch, counter[ch])
            if new != old:
                m[old] = new
                id_map[old] = new
        per_file[fn] = m

    changed_files = [fn for fn, m in per_file.items() if m]
    if not changed_files:
        print("所有 id 的章号已与 chapter_no 一致，无需修改")
        return 0

    total_kp = sum(len(m) for m in per_file.values())
    print("需要修正的知识点 id：%d 个，涉及 %d 个文件" % (total_kp, len(changed_files)))
    for fn in changed_files:
        print("  %s：%d 个" % (fn, len(per_file[fn])))

    if dry:
        return 0

    # 2) 写回文件：改 id、改引用、改题目 kp_id
    for fn in changed_files:
        p = os.path.join(KB, fn)
        doc = load(p)
        m = per_file[fn]
        for kp in doc.get("knowledge_points") or []:
            kp["id"] = m.get(kp["id"], kp["id"])
            for pre in kp.get("prerequisites") or []:
                if isinstance(pre, dict) and pre.get("id") in m:
                    pre["id"] = m[pre["id"]]
        for q in doc.get("questions") or []:
            if q.get("kp_id") in m:
                q["kp_id"] = m[q["kp_id"]]
        bpath = os.path.join(BACKUP, fn)
        if not os.path.exists(bpath):
            shutil.copy2(p, bpath)
        dump(p, doc)
    print("已写回 %d 个文件" % len(changed_files))

    # 3) 数据库里的历史记录同步改名
    if os.path.exists(DB):
        con = sqlite3.connect(DB)
        cur = con.cursor()
        changed = 0
        try:
            for table, col in (("attempts", "question_id"), ("attempts", "kp_id"),
                               ("tutor_sessions", "question_id"),
                               ("tutor_sessions", "kp_id")):
                try:
                    cur.execute("SELECT %s FROM %s" % (col, table))
                except sqlite3.Error:
                    continue
                olds = {v for (v,) in cur.fetchall() if v in id_map}
                for old in olds:
                    cur.execute("UPDATE %s SET %s=? WHERE %s=?" % (table, col, col),
                                (id_map[old], old))
                    changed += max(cur.rowcount, 0)
            con.commit()
        finally:
            con.close()
        print("更新 runtime/study.db 历史记录 %d 行" % changed)

    return 0


if __name__ == "__main__":
    sys.exit(main())
