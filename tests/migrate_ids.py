# -*- coding: utf-8 -*-
"""全库 id 迁移：给分册文件的知识点/题目 id 加上学科前缀，消除跨学科冲突。

背景
----
不同学科共用同一套 book_id（数学 4a、语文 4a、英语 4a），早期生成的 id
（cnm_p_4a_1_1、q_4a_1_1_01）在不同学科间重复，导致知识点与题目互相覆盖。

迁移规则
--------
cnm_p_4a_1_1      -> cnm_p_math_4a_1_1
q_4a_1_1_01       -> q_math_4a_1_1_01

同时更新：
- 题目里的 kp_id
- 知识点里的 prerequisites（若指向被改名 id）
- 跨文件引用（全局映射）

用法：
    python tests/migrate_ids.py --dry     # 预览
    python tests/migrate_ids.py           # 执行（自动备份）
"""
import io
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_DIR = os.path.join(ROOT, "data", "kb")

SLUG = {"数学": "math", "语文": "yuwen", "英语": "yingyu", "物理": "wuli",
        "化学": "huaxue", "生物": "shengwu", "历史": "lishi",
        "地理": "dili", "道德与法治": "daode"}


def load_all():
    docs = {}
    for fn in sorted(os.listdir(KB_DIR)):
        if not fn.endswith(".json"):
            continue
        path = os.path.join(KB_DIR, fn)
        with io.open(path, encoding="utf-8") as f:
            docs[fn] = json.load(f)
    return docs


def new_id(old, slug):
    """cnm_p_4a_1_1 -> cnm_p_math_4a_1_1；q_4a_1_1_01 -> q_math_4a_1_1_01"""
    if old.startswith("cnm_"):
        parts = old.split("_")
        if len(parts) >= 4 and parts[2] != slug:
            return "_".join([parts[0], parts[1], slug] + parts[2:])
        return old
    if old.startswith("q_"):
        parts = old.split("_")
        if len(parts) >= 3 and parts[1] != slug:
            return "_".join([parts[0], slug] + parts[1:])
        return old
    return old


def main():
    dry = "--dry" in sys.argv
    docs = load_all()

    # 1) 建立 (文件, 旧 id) -> 新 id 映射
    file_map = {}
    old_to_files = {}          # 旧 id -> [文件名]
    for fn, doc in docs.items():
        slug = SLUG.get((doc.get("meta") or {}).get("subject") or "", "x")
        m = {}
        for kp in doc.get("knowledge_points") or []:
            m[kp["id"]] = new_id(kp["id"], slug)
            old_to_files.setdefault(kp["id"], []).append(fn)
        file_map[fn] = m

    # 2) 全局映射：优先同文件，其次同学科唯一来源
    def resolve(old, fn):
        if old in file_map.get(fn, {}):
            return file_map[fn][old]
        owners = old_to_files.get(old) or []
        if len(owners) == 1:
            return file_map[owners[0]].get(old, old)
        if owners:
            # 多来源时优先同学科
            slug = SLUG.get((docs[fn].get("meta") or {}).get("subject") or "", "x")
            for owner in owners:
                own_slug = SLUG.get((docs[owner].get("meta") or {}).get("subject") or "", "x")
                if own_slug == slug:
                    return file_map[owner].get(old, old)
        return old

    changed_kp = changed_q = 0
    backup_dir = os.path.join(ROOT, "runtime", "kb_backup_ids")
    if not dry:
        os.makedirs(backup_dir, exist_ok=True)

    for fn, doc in docs.items():
        slug = SLUG.get((doc.get("meta") or {}).get("subject") or "", "x")
        dirty = False

        for kp in doc.get("knowledge_points") or []:
            old = kp["id"]
            new = file_map[fn].get(old, old)
            if new != old:
                kp["id"] = new
                changed_kp += 1
                dirty = True
            # 先修引用
            for pre in kp.get("prerequisites") or []:
                if not isinstance(pre, dict):
                    continue
                pid = pre.get("id")
                if pid:
                    pre["id"] = resolve(pid, fn)
            # book_id 保持原样

        for q in doc.get("questions") or []:
            oldq = q["id"]
            newq = new_id(oldq, slug)
            if newq != oldq:
                q["id"] = newq
                changed_q += 1
                dirty = True
            kid = q.get("kp_id")
            if kid:
                q["kp_id"] = resolve(kid, fn)

        if dirty:
            if dry:
                print("· %-20s 将改 %d 个知识点 / 若干题目" % (fn, len(file_map[fn])))
            else:
                shutil.copy2(os.path.join(KB_DIR, fn), os.path.join(backup_dir, fn))
                with io.open(os.path.join(KB_DIR, fn), "w", encoding="utf-8", newline="\n") as f:
                    json.dump(doc, f, ensure_ascii=False, indent=2)
                    f.write("\n")
                print("✓ %-20s 已迁移" % fn)

    print()
    print("%s改名：知识点 %d 个，题目 %d 个" % ("[dry-run] " if dry else "", changed_kp, changed_q))
    if not dry:
        print("原文件已备份到 runtime/kb_backup_ids/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
