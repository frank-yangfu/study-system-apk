# -*- coding: utf-8 -*-
"""AL 语音对话模式 · 后端行为验证。

覆盖：
  1. 会话建立：带知识点/题目、快捷动作、开场白
  2. 意图识别：问怎么做/要提示/不会/要答案/讲解析/换一题/问候
  3. 苏格拉底保护：第一次要答案不给，第二次才给
  4. 作答判分：口语答案能正确识别（"我算出来是 2 个"），并写入作答记录
  5. 挫败共情：说「太难了」不催不怼，给降难度建议
  6. 持久化：GET 能恢复历史
  7. 健壮性：空消息被拒、不存在会话被拒、任意乱码不崩
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  [OK]   %s" % name)
    else:
        FAIL.append((name, detail))
        print("  [FAIL] %s %s" % (name, ("→ " + str(detail)) if detail else ""))
    return cond


def main():
    tmp = tempfile.mkdtemp(prefix="altest_")
    os.environ["STUDY_DB"] = os.path.join(tmp, "al.db")
    from core import store as ST, knowledge as K, al, grading as G
    ST.init_db()
    K.reload()

    print("\n== 1. 会话建立 ==")
    s = al.start()
    check("能建立 AL 会话", bool(s.get("session_id")))
    check("带出当前题目", bool((s.get("question") or {}).get("id")), (s.get("question") or {}).get("id"))
    check("有开场白", bool(s.get("greeting")) and len(s["greeting"]) > 8, s.get("greeting"))
    check("提供快捷动作", len(s.get("quick_actions") or []) >= 4,
          [a["label"] for a in s.get("quick_actions") or []])
    sid = s["session_id"]
    q = al._question((s.get("question") or {}).get("id"))
    check("题目有标准答案", bool(q and q.get("answer")), q.get("answer") if q else None)

    print("\n== 2. 意图识别 ==")
    cases = [
        ("你好", "greet"),
        ("这题怎么做", "ask_hint"),
        ("给我提示", "ask_hint"),
        ("我还是不会做", "express_stuck"),
        ("这道题太难了", "express_stuck"),
        ("为什么这么算", "ask_explain"),
        ("我还是不太懂", "ask_explain"),      # 「不懂」优先解释，不是放弃
        ("什么是负数", "ask_concept"),
        ("换一题", "ask_next"),
    ]
    for text, want in cases:
        intent, _ = al.detect_intent(text, q)
        check("意图「%s」→ %s" % (text, want), intent == want, intent)

    print("\n== 3. 苏格拉底保护：不轻易给答案 ==")
    s2 = al.start()
    sid2 = s2["session_id"]
    r1 = al.say(sid2, text="直接告诉我答案")
    check("第一次要答案：不给答案", "答案是" not in r1["reply"] or "先不直接给" in r1["reply"], r1["reply"][:60])
    check("第一次要答案：给说法而非答案", r1["intent"] == "ask_answer", r1["intent"])
    r2 = al.say(sid2, text="快给我答案")
    ans = "、".join(str(x) for x in (q.get("answer") or []))
    check("第二次要答案：才给答案", ans in r2["reply"] or "答案" in r2["reply"], r2["reply"][:70])

    print("\n== 4. 口语作答判分 ==")
    ST.reset_progress()
    s3 = al.start()
    sid3 = s3["session_id"]
    q3 = al._question((s3.get("question") or {}).get("id"))
    correct_ans = str(q3["answer"][0])
    # 构造一句口语化的正确回答
    spoken = "我算出来是 %s" % correct_ans
    r3 = al.say(sid3, text=spoken)
    check("识别为作答", r3["intent"] == "give_answer", r3["intent"])
    check("口语正确答案判对", "对了" in r3["reply"], r3["reply"][:60])
    attempts = ST.list_attempts()
    check("作答写入记录", len(attempts) >= 1, len(attempts))
    check("记录为正确", bool(attempts and attempts[0]["correct"]), attempts[:1])

    # 错误答案
    wrong_text = "我觉得是 99"
    r4 = al.say(sid3, text=wrong_text)
    check("错误答案判错", "不对" in r4["reply"] or "正确答案是" in r4["reply"], r4["reply"][:60])
    attempts2 = ST.list_attempts()
    check("错题也写入记录", len(attempts2) > len(attempts), len(attempts2))
    check("错题标记为不正确", attempts2[0]["correct"] is False, attempts2[0])

    print("\n== 5. 挫败共情 ==")
    s4 = al.start()
    r5 = al.say(s4["session_id"], text="太难了我不想做了")
    check("表达挫败不催促", "别急" in r5["reply"] or "提升点" in r5["reply"], r5["reply"][:60])
    check("挫败时给出可执行下一步", ("先" in r5["reply"]) or ("退一步" in r5["reply"]), r5["reply"][:80])

    print("\n== 6. 提示分层递进 ==")
    s5 = al.start()
    sid5 = s5["session_id"]
    h1 = al.say(sid5, choice="hint")
    lv1 = al.get(sid5)["hint_level"]
    h2 = al.say(sid5, choice="hint")
    lv2 = al.get(sid5)["hint_level"]
    check("连续要提示会升级层级", lv2 > lv1, (lv1, lv2))
    check("两级提示内容不同", h1["reply"] != h2["reply"], "same")

    print("\n== 7. 持久化与恢复 ==")
    got = al.get(sid)
    check("GET 能取回会话", bool(got and got.get("messages")))
    al._MEM.pop(sid5, None)               # 模拟进程重启
    got2 = al.get(sid5)
    check("重启后从 store 恢复", bool(got2 and got2.get("session_id") == sid5), got2 and got2.get("session_id"))

    print("\n== 8. 健壮性 ==")
    try:
        al.say(sid, text="   ")
        check("空消息应被拒绝", False, "未抛异常")
    except ValueError:
        check("空消息被拒绝", True)
    try:
        al.say("al_not_exist", text="你好")
        check("不存在会话应被拒绝", False, "未抛异常")
    except ValueError:
        check("不存在会话被拒绝", True)
    # 乱码/超长/符号
    for weird in ("？？？？", "asdfghjkl", "😀😀😀", "x" * 500, "等于多少？？？"):
        try:
            r = al.say(sid, text=weird)
            ok = bool(r.get("reply"))
        except Exception as e:
            ok = False
            print("     异常:", e)
        check("乱输入不崩：%s" % weird[:12], ok)

    print("\n== 9. 所有回复可直接朗读 ==")
    noisy = ("≠", "≥", "≤", "√", "²", "×", "÷")
    bad = []
    for m in al.get(sid).get("messages") or []:
        if m.get("role") == "al":
            for ch in noisy:
                if ch in (m.get("text") or ""):
                    bad.append((m["text"][:30], ch))
    check("AL 回复已过语音化（无未转写符号）", not bad, bad[:3])

    print("\n" + "=" * 56)
    print("AL 对话验证：通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
    if FAIL:
        for n, d in FAIL:
            print("  FAIL: %s → %s" % (n, d))
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
