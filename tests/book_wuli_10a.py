# -*- coding: utf-8 -*-
"""物理 10a：人教A版必修一（运动的描述/匀变速直线运动/相互作用/牛顿运动定律）。"""
import io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "kb", "wuli_10a.json")

KPS = []
QS = []


def kp(kid, name, ch_no, ch, sec, must, conf, types, signs, prereq=None, freq="mid"):
    KPS.append({
        "id": kid, "name": name, "subject": "物理", "stage": "高中",
        "grade": "高一", "book_id": "10a",
        "chapter_no": ch_no, "chapter": ch, "section": sec,
        "prerequisites": prereq or [],
        "xining_exam_frequency": freq, "xining_tag": "基础必会" if freq == "mid" else "高考高频",
        "mastery_threshold": 0.8,
        "must_know": must, "confusions": conf,
        "typical_types": types, "mastery_signs": signs,
    })


def q(kid, idx, stem, options, answer, steps, diff=2, diag=False, focus="concept_confusion", tags=None):
    QS.append({
        "id": "q_wuli_10a_%02d_%02d" % (int(kid.split("_")[-2]), idx),
        "kp_id": kid, "type": "single", "stem": stem,
        "options": options, "answer": [answer],
        "explanation": steps, "difficulty": diff,
        "is_diagnostic": diag, "error_focus": focus, "tags": tags or [],
    })


def f(kid, idx, stem, answers, steps, diff=2, diag=False, focus="concept_confusion", tags=None):
    QS.append({
        "id": "q_wuli_10a_%02d_%02d" % (int(kid.split("_")[-2]), idx),
        "kp_id": kid, "type": "fill", "stem": stem,
        "options": [], "answer": answers,
        "explanation": steps, "difficulty": diff,
        "is_diagnostic": diag, "error_focus": focus, "tags": tags or [],
    })


def j(kid, idx, stem, correct, steps, diff=2, diag=False, focus="concept_confusion", tags=None):
    QS.append({
        "id": "q_wuli_10a_%02d_%02d" % (int(kid.split("_")[-2]), idx),
        "kp_id": kid, "type": "judge", "stem": stem,
        "options": ["正确", "错误"], "answer": ["正确" if correct else "错误"],
        "explanation": steps, "difficulty": diff,
        "is_diagnostic": diag, "error_focus": focus, "tags": tags or [],
    })


# ---------------- 第一章 运动的描述 ----------------
kp("cnm_s_wuli_10a_1_1", "质点与参考系", 1, "第一章 运动的描述", "1.1 质点 参考系和坐标系",
   ["质点是用来代替物体的有质量的点，是理想化模型", "当物体的大小和形状对所研究的问题影响可忽略时才能把物体看作质点",
    "参考系是描述物体运动时假定不动的物体", "同一物体相对不同参考系，运动情况可能不同"],
   ["把研究地球公转时地球看作质点，把研究地球自转时也看作质点",
    "认为参考系必须是地面，实际上任何被选为不动的物体都可以作参考系"],
   ["判断某物体能否看作质点", "描述物体相对不同参考系的运动"],
   ["能说出判断质点的依据", "能说明选择不同参考系时运动描述的变化"])

q("cnm_s_wuli_10a_1_1", 1,
  "研究地球绕太阳公转的周期和轨道半径时，地球的大小可以忽略不计，此时应把地球看作（ ）",
  ["质点", "质点与几何体的组合", "点电荷", "不能简化"],
  "质点",
  ["地球直径约 1.3 万千米，而地球到太阳距离约 1.5 亿千米。", "地球大小相对轨道半径可忽略，且自转不影响公转周期。", "所以可把地球看作质点。"],
  2, True, "concept_confusion", ["质点", "理想化模型"])

j("cnm_s_wuli_10a_1_1", 2,
  "判断：研究地球自转的线速度时，可以把地球看作质点。（ ）",
  False,
  ["自转研究的是地球本身绕地轴转的快慢。", "此时地球的半径大小直接决定线速度的大小。", "不能忽略地球的大小，所以说法错误。"],
  2, True, "strategy_error", ["质点判断"])

f("cnm_s_wuli_10a_1_1", 3,
  "坐在行驶的汽车里的乘客，以____为参考系是静止的。",
  ["汽车", "车座", "车厢"],
  ["汽车里的乘客相对车座不发生位置变化。", "车座随汽车一起运动，始终相对静止。", "所以参考系是汽车（车座、车厢）。"],
  1, False, "knowledge_gap", ["参考系"])

q("cnm_s_wuli_10a_1_1", 4,
  "一列火车以 20 m/s 的速度沿平直公路行驶，坐在车上的人以地面为参考系的速度是（ ）",
  ["0", "20 m/s", "-20 m/s", "无法确定"],
  "20 m/s",
  ["人的位置随火车一起沿公路运动。", "以地面为参考系时，人相对地面的速度等于火车速度。", "火车速度为 20 m/s，所以人的速度也是 20 m/s。"],
  2, False, "concept_confusion", ["速度合成"])

# ---------------- 第二章 匀变速直线运动 ----------------
kp("cnm_s_wuli_10a_2_1", "加速度与匀变速直线运动", 2, "第二章 匀变速直线运动", "2.1 加速度",
   ["加速度是速度的变化量与时间之比，a = Δv/Δt", "加速度方向与速度变化方向相同，与物体运动方向不一定相同",
    "加速度是矢量，单位是 m/s²", "加速度不变的运动叫匀变速直线运动"],
   ["认为加速度大速度就大", "认为加速度方向一定与速度方向相同，比如刹车时加速度向前而速度向后"],
   ["计算加速度", "判断物体做加速还是减速运动"],
   ["能根据速度变化判断加速度方向", "能区分加速度与速度两个概念"])

q("cnm_s_wuli_10a_2_1", 1,
  "汽车以 10 m/s 的速度行驶，刹车后 4 s 停下，则汽车的加速度大小是（ ）",
  ["0.4 m/s²", "2.5 m/s²", "40 m/s²", "10 m/s²"],
  "2.5 m/s²",
  ["初速度 v₀ = 10 m/s，末速度 v = 0。", "由 a = Δv/Δt = (0 - 10) m/s ÷ 4 s 得 2.5 m/s²。", "加速度大小是 2.5 m/s²，方向与速度方向相反。"],
  2, True, "calculation_slip", ["加速度计算"])

f("cnm_s_wuli_10a_2_1", 2,
  "一物体做匀变速直线运动，初速度为 2 m/s，加速度为 3 m/s²，则 4 s 内的速度变化量是____ m/s。",
  ["12", "12 m/s"],
  ["速度变化量 Δv = a·t。", "代入得 Δv = 3 m/s² × 4 s = 12 m/s。", "所以速度变化量是 12 m/s。"],
  2, False, "calculation_slip", ["速度变化"])

j("cnm_s_wuli_10a_2_1", 3,
  "判断：汽车刹车时速度不断减小，所以它的加速度方向与运动方向相同。（ ）",
  False,
  ["刹车时速度在减小，但速度方向没有改变。", "加速度方向由速度变化量决定，减小意味着加速度与速度反向。", "所以加速度方向与运动方向相反，该说法错误。"],
  2, True, "concept_confusion", ["加速度方向"])

q("cnm_s_wuli_10a_2_1", 4,
  "关于加速度和速度的关系，下列说法正确的是（ ）",
  ["加速度大，速度一定大", "加速度大，速度变化一定快", "速度大，加速度一定大", "加速度等于速度的变化量"],
  "加速度大，速度变化一定快",
  ["加速度衡量速度变化的快慢，数值大表示变化快。", "加速度大小与速度本身大小没有必然联系。", "加速度等于速度变化量与时间之比，不是速度变化量本身。"],
  3, False, "concept_confusion", ["加速度意义"])

# ---------------- 第三章 相互作用 ----------------
kp("cnm_s_wuli_10a_3_1", "重力与弹力", 3, "第三章 相互作用——力", "3.1 重力",
   ["重力是由于地球的吸引而使物体受到的力，大小 G = mg", "重力方向总是竖直向下", "重力作用在物体上，重心是物体的中心",
    "g 取 10 N/kg，重力单位是牛顿"],
   ["认为重力方向指向地心", "把重力与质量混淆，G = mg 而不是 G = m"],
   ["计算物体受到的重力", "判断重力方向"],
   ["能正确使用 G = mg 计算", "能说明重力和支持力的区别"])

q("cnm_s_wuli_10a_3_1", 1,
  "一个质量为 5 kg 的物体放在水平地面上，它受到的重力大小是（ ）",
  ["5 N", "50 N", "0.5 N", "9.8 N"],
  "50 N",
  ["物体质量 m = 5 kg。", "由 G = mg = 5 kg × 10 N/kg 得 50 N。", "所以物体受到的重力是 50 N。"],
  2, True, "calculation_slip", ["重力计算"])

f("cnm_s_wuli_10a_3_1", 2,
  "质量为 0.5 kg 的书静止在水平桌面上，它受到的重力是____ N。",
  ["5", "5 N"],
  ["书的质量是 0.5 kg。", "由 G = mg = 0.5 kg × 10 N/kg 得 5 N。", "所以书受到的重力是 5 N。"],
  1, False, "calculation_slip", ["重力计算"])

q("cnm_s_wuli_10a_3_1", 3,
  "关于重力方向，下列说法正确的是（ ）",
  ["指向地面", "竖直向下", "指向地心", "与支持力方向相同"],
  "竖直向下",
  ["重力的方向是「竖直向下」，即指向水平面下方。", "只有在地球表面附近才简化为指向地心。", "重力与支持力是一对平衡力，方向相反。"],
  2, False, "concept_confusion", ["重力方向"])

j("cnm_s_wuli_10a_3_1", 4,
  "判断：静止在水平桌面上的书，受到的桌面支持力大小等于书受到的重力大小。（ ）",
  True,
  ["书静止，处于平衡状态。", "竖直方向上只有重力和支持力两个力。", "二力平衡大小相等，所以支持力等于重力。"],
  2, False, "strategy_error", ["二力平衡"])

# ---------------- 第四章 牛顿运动定律 ----------------
kp("cnm_s_wuli_10a_4_1", "牛顿第二定律", 4, "第四章 牛顿运动定律", "4.2 牛顿第二定律",
   ["牛顿第二定律：F 合 = ma，物体加速度与合外力成正比，与质量成反比", "F 合是物体所受所有外力的矢量和",
    "加速度方向与合外力方向相同", "单位是国际单位制，1 N = 1 kg·m/s²"],
   ["把 F 理解为某一个力而不是合力", "认为物体运动方向就是加速度方向"],
   ["用牛顿第二定律求解动力学问题", "根据受力分析求加速度"],
   ["能画出正确的受力图", "能用 F = ma 求解简单问题"])

q("cnm_s_wuli_10a_4_1", 1,
  "质量为 2 kg 的物体在水平面上受到水平方向 6 N 的拉力做匀速直线运动，它受到的摩擦力大小是（ ）",
  ["0 N", "2 N", "6 N", "12 N"],
  "6 N",
  ["物体做匀速直线运动，处于平衡状态。", "水平方向拉力与摩擦力是一对平衡力。", "所以摩擦力大小等于拉力 6 N。"],
  3, True, "concept_confusion", ["牛顿第二定律", "平衡状态"])

f("cnm_s_wuli_10a_4_1", 2,
  "质量为 4 kg 的物体在光滑水平面上受到 12 N 的水平拉力，它产生的加速度大小是____ m/s²。",
  ["3", "3 m/s²"],
  ["物体加速度由牛顿第二定律 a = F/m 求出。", "代入得 a = 12 N ÷ 4 kg = 3 m/s²。", "所以加速度大小是 3 m/s²。"],
  2, False, "calculation_slip", ["牛顿第二定律"])

j("cnm_s_wuli_10a_4_1", 3,
  "判断：物体做匀速圆周运动时，其速度大小不变，所以合力一定为零。（ ）",
  False,
  ["匀速圆周运动中速度方向时刻在改变。", "速度是矢量，方向改变就说明速度在变化。", "存在速度变化就有加速度，合外力不为零。"],
  3, True, "concept_confusion", ["合力"])

q("cnm_s_wuli_10a_4_1", 4,
  "关于牛顿第二定律，下列说法正确的是（ ）",
  ["合力越大物体速度一定越大", "质量越大物体加速度一定越小", "加速度方向与合外力方向相同", "牛顿第二定律对宏观低速物体适用"],
  "加速度方向与合外力方向相同",
  ["加速度方向由合外力决定，二者一定同向。", "合力越大加速度越大，但速度还与时间有关。", "质量越大加速度越小需要合力相同的前提。"],
  3, False, "concept_confusion", ["牛顿第二定律"])

doc = {"meta": META if False else {"subject": "物理", "book_id": "10a", "stage": "高中",
                                    "grade": "高一", "term": "上册", "version": "2.0.0"},
       "knowledge_points": KPS, "questions": QS}
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with io.open(OUT, "w", encoding="utf-8", newline=chr(10)) as fp:
    json.dump(doc, fp, ensure_ascii=False, indent=2)
    fp.write(chr(10))
print("wrote", OUT, len(KPS), "kp", len(QS), "q")
