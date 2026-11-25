# -*- coding: utf-8 -*-
"""检测并修复先修边成环：删掉造成环的那条边（保留其余）。"""
import io, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, 'data', 'kb')


def edges(docs):
    out = {}
    for fn, doc in docs.items():
        for kp in doc.get("knowledge_points", []):
            for pre in kp.get("prerequisites") or []:
                if isinstance(pre, dict) and pre.get("id"):
                    out.setdefault(pre["id"], []).append((fn, kp["id"], pre))
    return out


def find_cycle(docs):
    adj = {}
    for fn, doc in docs.items():
        for kp in doc.get("knowledge_points", []):
            for pre in kp.get("prerequisites") or []:
                if isinstance(pre, dict) and pre.get("id"):
                    adj.setdefault(pre["id"], []).append(kp["id"])
    color = {}
    stack = []
    cycle = []

    def dfs(u):
        nonlocal cycle
        color[u] = 1
        stack.append(u)
        for v in adj.get(u, []):
            if color.get(v, 0) == 1:
                i = stack.index(v)
                cycle = stack[i:] + [v]
                return True
            if color.get(v, 0) == 0 and dfs(v):
                return True
        stack.pop()
        color[u] = 2
        return False

    for n in list(adj.keys()):
        if color.get(n, 0) == 0 and dfs(n):
            return cycle
    return cycle


def main():
    docs = {}
    for fn in sorted(os.listdir(KB)):
        if fn.endswith(".json") and not fn.startswith("_"):
            with io.open(os.path.join(KB, fn), encoding="utf-8") as f:
                docs[fn] = json.load(f)
    fixed = 0
    for _ in range(50):
        cyc = find_cycle(docs)
        if not cyc:
            break
        # 环上的最后一条边：删掉 A -> B（A 是环里倒数第二个，B 是环里最后一个）
        a, b = cyc[-2], cyc[-1]
        removed = False
        for fn, doc in docs.items():
            for kp in doc.get("knowledge_points", []):
                if kp["id"] != b:
                    continue
                keep = []
                for pre in kp.get("prerequisites") or []:
                    if isinstance(pre, dict) and pre.get("id") == a:
                        removed = True
                        continue
                    keep.append(pre)
                kp["prerequisites"] = keep
        if not removed:
            print("无法定位环边", cyc)
            break
        fixed += 1
        print("删除环边", a, "->", b)
        for fn, doc in docs.items():
            with io.open(os.path.join(KB, fn), "w", encoding="utf-8", newline=chr(10)) as f:
                json.dump(doc, f, ensure_ascii=False, indent=2)
                f.write(chr(10))
    print("共修复", fixed, "条环边")


main()