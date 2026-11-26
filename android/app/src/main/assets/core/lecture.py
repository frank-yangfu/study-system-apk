# -*- coding: utf-8 -*-
"""知识点讲解稿（lecture）：把知识点卡内容组织成「可朗读的讲解脚本」。

知识点卡原本是给眼睛看的：分条列点、带括号、带符号。直接朗读会很生硬。
这一层把它改写成口语化的讲解稿——先讲这是什么，再讲怎么用，
然后提醒最容易错的坑，最后给出「你学会了会是什么样」。

对外接口：
    kp_lecture(kp_id) -> dict
        {
          "kp_id", "kp_name", "title",
          "sections": [{"key","title","sentences":[...],"text"}],
          "full_text": "..."    # 全文，供「整段连读」
        }
"""

from . import knowledge as K
from . import speakable as SP

# 各分区的口语化标题
SECTION_TITLES = {
    "intro": "开场",
    "must_know": "必须掌握",
    "confusions": "易混点",
    "typical_types": "典型题型",
    "mastery_signs": "掌握标志",
}


def _clean(text):
    """去掉条目里不适合朗读的装饰性标点。"""
    s = str(text or "").strip()
    for ch in ("「", "」", "『", "』", "【", "】"):
        s = s.replace(ch, "")
    return s.strip("　 。，、；：")


def _join(items, sep="；"):
    return sep.join(_clean(x) for x in items if _clean(x))


def _intro(kp, status_cn, mastery):
    name = kp.get("name") or "这个知识点"
    chapter = kp.get("chapter") or ""
    section = kp.get("section") or ""
    where = ""
    if chapter and section and section not in chapter:
        where = "这一节在%s的%s。" % (chapter, section)
    elif chapter:
        where = "这一节在%s。" % chapter

    if status_cn == "未测":
        state_line = "你还没有练过这个知识点，我们先把它讲清楚，再去做几道题检验。"
    elif mastery >= 80:
        state_line = "你目前的掌握度是百分之%d，已经比较稳了，这一遍可以当作复习。" % mastery
    elif mastery >= 55:
        state_line = "你目前的掌握度是百分之%d，基本会了但还不够稳，重点听易混点那一节。" % mastery
    else:
        state_line = "你目前的掌握度是百分之%d，说明这里还有漏洞，我们一步一步来。" % mastery

    return ["今天讲【%s】。" % name, where, state_line]


def _must_know(kp):
    items = kp.get("must_know") or []
    if not items:
        return []
    out = ["先说要记住的几条核心内容。"]
    for i, raw in enumerate(items, start=1):
        out.append("第%d条，%s。" % (i, _clean(raw)))
    return out


def _confusions(kp):
    items = kp.get("confusions") or []
    if not items:
        return []
    out = ["下面是这一节最容易出错的地方，做题前一定要过一遍。"]
    for i, raw in enumerate(items, start=1):
        out.append("易错点%d：%s。" % (i, _clean(raw)))
    out.append("如果你在这几处栽过跟头，说明概念还要再抠一遍。")
    return out


def _typical_types(kp):
    items = kp.get("typical_types") or []
    if not items:
        return []
    out = ["考试一般会这样考你。"]
    for i, raw in enumerate(items, start=1):
        out.append("题型%d：%s。" % (i, _clean(raw)))
    return out


def _mastery_signs(kp):
    items = kp.get("mastery_signs") or []
    if not items:
        return []
    out = ["怎么判断自己真的学会了？看这几条。"]
    for i, raw in enumerate(items, start=1):
        out.append("第%d条，%s。" % (i, _clean(raw)))
    out.append("如果这几条都能自己做到，这个知识点就算过关。")
    return out


def kp_lecture(kp_id) -> dict:
    """生成知识点讲解稿。知识点不存在时返回空结构。"""
    kp = K.kp(kp_id)
    if not kp:
        return {"kp_id": kp_id, "kp_name": "", "title": "", "sections": [], "full_text": ""}

    # 掌握度与状态（依赖 diagnosis，缺失时降级）
    mastery, status_cn = 0.0, "未测"
    try:
        from . import diagnosis as D
        mastery = int(round(D.mastery(kp_id) * 100))
        status_cn = D.STATUS_CN.get(D.status(kp_id), "未测")
    except Exception:
        pass

    builders = [
        ("intro", lambda: _intro(kp, status_cn, mastery)),
        ("must_know", lambda: _must_know(kp)),
        ("confusions", lambda: _confusions(kp)),
        ("typical_types", lambda: _typical_types(kp)),
        ("mastery_signs", lambda: _mastery_signs(kp)),
    ]

    sections, full = [], []
    for key, build in builders:
        try:
            raw = build()
        except Exception:
            raw = []
        raw = [x for x in raw if x and str(x).strip()]
        if not raw:
            continue
        # 每条都过一遍数学符号语音化，保证可直接朗读
        spoken = SP.to_speakable_steps(raw)
        sections.append({
            "key": key,
            "title": SECTION_TITLES.get(key, key),
            "sentences": spoken,
            "text": "".join(spoken),
        })
        full.extend(spoken)

    title = "知识点讲解 · %s" % (kp.get("name") or kp_id)
    return {
        "kp_id": kp_id,
        "kp_name": kp.get("name") or "",
        "title": title,
        "sections": sections,
        "full_text": "".join(full),
        "sentence_count": len(full),
    }


if __name__ == "__main__":  # 手工检查：python -m core.lecture
    import json
    ks = K.all_kps()
    if ks:
        data = kp_lecture(ks[0]["id"])
        print(json.dumps(data, ensure_ascii=False, indent=2)[:2000])
