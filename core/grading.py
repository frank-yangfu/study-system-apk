"""判分模块（仅标准库）。

判分规则（docs/API.md 第 6 节）：
- single / judge：与标准答案完全匹配（去首尾空白，忽略选项字母大小写）；
- fill：归一化后匹配——去空格、全角转半角、'=' 与 '＝'、分数与小数等价、
  '-' 与 '−'（负号不同码位）、带单位（"4 米"/"4米"/"4m" 与 "4" 等价）。

对外接口：
    normalize_answer(s) -> str
    grade(question, answer) -> {"correct": bool, "expected": list, "normalized": list}
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

# 全角→半角之外需要单独处理的高频数学字符
_CHAR_MAP = {
    "−": "-",   # U+2212 减号
    "–": "-",   # en dash
    "—": "-",   # em dash
    "－": "-",
    "＋": "+",
    "＝": "=",
    "×": "*",
    "÷": "/",
    "·": "*",
    "．": ".",
    "。": ".",
    "，": ",",
    "；": ";",
    "：": ":",
    "（": "(",
    "）": ")",
    "［": "[",
    "］": "]",
    "｛": "{",
    "｝": "}",
    "＜": "<",
    "＞": ">",
    "≠": "!=",
    "≤": "<=",
    "≥": ">=",
    "≈": "~=",
    "√": "sqrt",
    "　": " ",  # 全角空格
}

# 需要剥离的中文/英文单位（比较时单位不参与）
_UNITS = [
    "平方厘米", "立方厘米", "平方米", "立方米", "千米", "厘米", "毫米", "分米",
    "公里", "公顷", "平方", "立方",
    "度", "元", "米", "克", "吨", "升", "秒", "分", "时",
    "cm3", "cm2", "cm", "mm", "km", "kg", "ml", "dm",
    "°c", "°", "m", "g", "l", "s", "h", "t",
]

# 题目里常见的“填空题括号”噪音
_BRACKETS = ("（ ）", "( )", "（  ）", "(  )", "____", "___", "__", "_", "？", "?", "。", "．")
_EMPTY_TOKENS = {"", "空", "无", "略", "略。", "不知道", "不会", "-"}

_SEP_RE = re.compile(r"[\s,;，；]+")
_FRACTION_RE = re.compile(r"^(-?\d+)\s*/\s*(-?\d+)$")
_EQUATION_RE = re.compile(r"^[a-z]\s*=")
_TRAILING_EQ_RE = re.compile(r"=\s*$")


def _to_halfwidth(text: str) -> str:
    """全角字符转半角（NFKC 之外再兜底处理）。"""
    out = []
    for ch in text:
        code = ord(ch)
        if code == 0x3000:
            out.append(" ")
        elif 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        else:
            out.append(ch)
    return "".join(out)


def _strip_units(s: str) -> str:
    """剥离末尾单位：4米 → 4，2平方米 → 2。"""
    changed = True
    while changed and s:
        changed = False
        for unit in _UNITS:
            if s.endswith(unit) and len(s) > len(unit):
                s = s[: -len(unit)].strip()
                changed = True
                break
    return s


def _strip_noise(s: str) -> str:
    for token in _BRACKETS:
        s = s.replace(token, "")
    s = s.strip()
    if _TRAILING_EQ_RE.search(s):
        s = _TRAILING_EQ_RE.sub("", s).strip()
    s = _EQUATION_RE.sub("", s) if _EQUATION_RE.match(s) else s
    return s


def _decimal_str(num: Decimal) -> str:
    """把 Decimal 规范成可比较字符串：去尾零，整数值不带小数点。"""
    try:
        if num == num.to_integral_value():
            return str(num.quantize(Decimal(1)))
    except InvalidOperation:
        return str(num)
    text = format(num.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _fraction_to_decimal(s: str):
    """'3/4' → '0.75'；不是纯分数则返回 None。"""
    m = _FRACTION_RE.match(s)
    if not m:
        return None
    den = int(m.group(2))
    if den == 0:
        return None
    try:
        return _decimal_str(Decimal(int(m.group(1))) / Decimal(den))
    except (InvalidOperation, ZeroDivisionError):
        return None


def normalize_answer(s) -> str:
    """答案归一化：用于比较，不用于展示。

    步骤：转字符串 → 全角转半角 → 去括号噪音/问号 → 合并空白
         → 去末尾等号与单位 → 分数转小数 → 去正号与数字前导零。
    """
    if s is None:
        return ""
    if isinstance(s, bool):
        return "正确" if s else "错误"
    if isinstance(s, (list, tuple)):
        s = s[0] if s else ""
    text = str(s)
    text = _to_halfwidth(text)
    text = unicodedata.normalize("NFKC", text)
    text = "".join(_CHAR_MAP.get(ch, ch) for ch in text)
    text = text.strip().lower()
    text = _strip_noise(text)
    text = _SEP_RE.sub("", text)
    text = _strip_units(text)
    text = _SEP_RE.sub("", text)
    if not text:
        return ""

    # 分数与小数等价：3/4 ≡ 0.75
    frac = _fraction_to_decimal(text)
    if frac is not None:
        return frac

    # 纯数值：规范化正负号与多余零（+4 / 04 / 4.0 都等价于 4）
    numeric = text
    if numeric.startswith("+"):
        numeric = numeric[1:]
    try:
        if re.fullmatch(r"-?\d+(\.\d+)?", numeric):
            return _decimal_str(Decimal(numeric))
    except InvalidOperation:
        pass
    return numeric


def _as_list(answer) -> list:
    if answer is None:
        return []
    if isinstance(answer, (list, tuple)):
        return [str(x) for x in answer]
    return [str(answer)]


def grade(question, answer) -> dict:
    """判分。

    参数：
        question: 题目 dict（需要 type / answer），可为 None（此时只要学生答了就判错）
        answer:   学生答案，list[str] 或 str
    返回：
        {"correct": bool, "expected": list[str], "normalized": list[str]}
        normalized 为学生答案归一化后的结果。
    """
    given = _as_list(answer)
    expected = _as_list((question or {}).get("answer"))
    normalized = [normalize_answer(x) for x in given]
    qtype = ((question or {}).get("type") or "single").strip().lower()

    if not question:
        return {"correct": False, "expected": [], "normalized": normalized}

    if qtype in ("single", "judge"):
        # 精确匹配：允许学生提交选项文本或选项字母（A/B/C/D）
        exp_set = {x.strip() for x in expected}
        exp_norm = {normalize_answer(x) for x in expected}
        options = [str(o) for o in (question.get("options") or [])]
        ok = False
        for raw, norm in zip(given, normalized):
            cand = raw.strip()
            if cand in exp_set or (norm and norm in exp_norm):
                ok = True
                break
            # 支持提交选项字母 "B"
            if len(cand) == 1 and cand.isalpha() and len(expected) == 1:
                idx = ord(cand.upper()) - ord("A")
                if 0 <= idx < len(options) and options[idx] in exp_set:
                    ok = True
                    break
        return {"correct": ok, "expected": expected, "normalized": normalized}

    # fill：任一可接受答案命中即正确
    exp_norm = [normalize_answer(x) for x in expected]
    exp_norm = [x for x in exp_norm if x != ""]
    for raw, norm in zip(given, normalized):
        if not norm:
            continue
        if norm in exp_norm:
            return {"correct": True, "expected": expected, "normalized": normalized}
        # 多空题：学生答案用逗号/分号分隔多段时，逐段比对（顺序敏感）
        parts = [normalize_answer(p) for p in re.split(r"[,;，；]", raw)]
        parts = [p for p in parts if p != ""]
        if len(parts) > 1 and parts == exp_norm:
            return {"correct": True, "expected": expected, "normalized": normalized}
    # 多空标准答案本身写成 "2,3" 的兼容
    if len(expected) == 1 and len(given) == 1:
        exp_parts = [normalize_answer(p) for p in re.split(r"[,;，；]", expected[0])]
        exp_parts = [p for p in exp_parts if p != ""]
        stu_parts = [normalize_answer(p) for p in re.split(r"[,;，；]", given[0])]
        stu_parts = [p for p in stu_parts if p != ""]
        if len(exp_parts) > 1 and stu_parts == exp_parts:
            return {"correct": True, "expected": expected, "normalized": normalized}
    return {"correct": False, "expected": expected, "normalized": normalized}


def is_blank_answer(answer) -> bool:
    """判断学生是否算作“未作答”。"""
    given = _as_list(answer)
    if not given:
        return True
    return all(normalize_answer(x) in _EMPTY_TOKENS for x in given)
