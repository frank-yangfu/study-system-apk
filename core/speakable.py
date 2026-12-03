# -*- coding: utf-8 -*-
"""数学符号语音化（speakable）。

把含数学符号的文本转写成中文 TTS 可直接朗读的文本，服务引导讲题与知识点朗读：

    to_speakable("√(x-2)")   -> "根号下 x 减 2"
    to_speakable("1/(x-5)")  -> "x 减 5 分之 1"
    to_speakable("x²")       -> "x 的平方"
    to_speakable("a ≠ b")    -> "a 不等于 b"

处理顺序很重要：先做结构识别（根号 / 分数 / 绝对值 / 乘方 / 下标 / 百分数 / 括号），
再做逐字符符号替换，最后处理运算符、负号与空白。对已归一化的文本再次调用，
结果保持不变（幂等），便于链路中多次调用。
"""

import re

# ---------------------------------------------------------------------------
# 符号朗读表：覆盖 docs/CONTRACT.md §3.2 表格全部符号，并扩充常用数学符号
# ---------------------------------------------------------------------------
SYMBOL_PHRASES = {
    # CONTRACT 表格要求
    "\u2260": "不等于",        # ≠
    "\u2265": "大于等于",      # ≥
    "\u2264": "小于等于",      # ≤
    # 常见运算与关系
    "\u00d7": "乘以",          # ×
    "\u00f7": "除以",          # ÷
    "\u00b1": "正负",          # ±
    "\u2248": "约等于",        # ≈
    "\u2261": "恒等于",        # ≡
    "\u2245": "约等于",        # ≅
    "\u224c": "全等于",        # ≌
    "\u223c": "相似于",        # ∼
    "\u221d": "正比于",        # ∝
    "\u00b7": "乘以",          # ·
    "\u22c5": "乘以",          # ⋅
    "\u00b2": "的平方",        # ²（乘方规则优先，留作兜底）
    "\u00b3": "的立方",        # ³
    # 推理与几何
    "\u2234": "所以",          # ∴
    "\u2235": "因为",          # ∵
    "\u25b3": "三角形",        # △
    "\u25b2": "三角形",        # ▲
    "\u22a5": "垂直于",        # ⊥
    "\u2225": "平行于",        # ∥
    "\u2220": "角",            # ∠
    "\u25e6": "度",            # ◦
    "\u00b0": "度",            # °
    "\u2229": "交集",          # ∩
    "\u222a": "并集",          # ∪
    "\u2208": "属于",          # ∈
    "\u2209": "不属于",        # ∉
    "\u2286": "包含于",        # ⊆
    "\u2205": "空集",          # ∅
    "\u221e": "无穷大",        # ∞
    "\u2211": "求和",          # ∑
    "\u222b": "积分",          # ∫
    # 希腊字母与常数
    "\u03c0": "圆周率",        # π
    "\u03b1": "阿尔法",        # α
    "\u03b2": "贝塔",          # β
    "\u03b3": "伽马",          # γ
    "\u03b4": "德尔塔",        # δ
    "\u03b8": "西塔",          # θ
    "\u03bb": "兰姆达",        # λ
    "\u03bc": "缪",            # μ
    "\u03c3": "西格玛",        # σ
    "\u03c9": "欧米伽",        # ω
}

# 全角 → 半角（只处理数学相关字符，避免破坏中文标点）
_WIDTH_MAP = {
    "\uff08": "(", "\uff09": ")", "\uff0b": "+", "\uff0d": "-",
    "\uff1d": "=", "\uff1c": "<", "\uff1e": ">", "\uff5c": "|",
    "\uff0f": "/", "\uff0a": "*", "\uff3b": "[", "\uff3d": "]",
    "\u3000": " ",
    # 各种减号统一成 ASCII 连字符
    "\u2212": "-", "\u2013": "-", "\ufe63": "-",
    # 中文破折号当停顿，不读成「减」
    "\u2014": "\uff0c",
}

_SUPERSCRIPT_DIGITS = {
    "\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3", "\u2074": "4",
    "\u2075": "5", "\u2076": "6", "\u2077": "7", "\u2078": "8", "\u2079": "9",
    "\u207b": "-",
}
_SUBSCRIPT_DIGITS = {
    "\u2080": "0", "\u2081": "1", "\u2082": "2", "\u2083": "3", "\u2084": "4",
    "\u2085": "5", "\u2086": "6", "\u2087": "7", "\u2088": "8", "\u2089": "9",
}
_SUP_CLASS = "".join(_SUPERSCRIPT_DIGITS)
_SUB_CLASS = "".join(_SUBSCRIPT_DIGITS)

_CJK = "\u4e00-\u9fff"
_CJK_PUNCT = "\uff0c\u3002\u3001\uff1b\uff1a\uff01\uff1f"
# 判定「括号里是数学」允许出现的字符
_MATH_CHARS = re.compile(r"^[\s0-9A-Za-z\u03b1-\u03c9+\-*/^=<>()\[\]{}|.,!?:%]+$")

_PH_RE = re.compile("\ue000(\\d+)\ue001")
_HTML_RE = re.compile(r"</?[A-Za-z][^<>]*>")
_DATE_RE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}")


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------
class _Guard:
    """把 HTML 标签、日期这类不该被符号规则误伤的片段先换成占位符。"""

    def __init__(self):
        self.items = []

    def protect(self, text, pattern):
        def _keep(m):
            self.items.append(m.group(0))
            return "\ue000%d\ue001" % (len(self.items) - 1)

        return pattern.sub(_keep, text)

    def restore(self, text):
        if not self.items:
            return text

        def _back(m):
            idx = int(m.group(1))
            return self.items[idx] if 0 <= idx < len(self.items) else ""

        return _PH_RE.sub(_back, text)


def _normalize_width(text):
    for src, dst in _WIDTH_MAP.items():
        if src in text:
            text = text.replace(src, dst)
    return text


def _sub_sqrt(text):
    """√(x-2) -> 根号下 x-2；√x -> 根号下 x。"""
    text = re.sub(r"\u221a\s*\(([^()]*)\)", lambda m: " \u6839\u53f7\u4e0b %s " % m.group(1), text)
    return re.sub(r"\u221a\s*", " \u6839\u53f7\u4e0b ", text)


def _sub_fraction(text):
    """a/b、1/(x-5) -> 分母 分之 分子；4 位以上数字不当作分数（避免误伤年份）。"""

    def _rep(m):
        num = m.group(1)
        den = m.group(3) if m.group(2).startswith("(") else m.group(2)
        if len(num) >= 4:
            return m.group(0)
        return " %s \u5206\u4e4b %s " % (den.strip(), num)

    return re.sub(r"(\d+|[A-Za-z\u03b1-\u03c9]+)\s*/\s*(\(([^()]*)\)|[A-Za-z0-9\u03b1-\u03c9]+)", _rep, text)


def _sub_abs(text):
    """|x| -> x 的绝对值。"""
    return re.sub(r"\|([^|]+)\|", lambda m: " %s \u7684\u7edd\u5bf9\u503c " % m.group(1).strip(), text)


def _sup_phrase(raw):
    digits = "".join(_SUPERSCRIPT_DIGITS.get(ch, ch) for ch in raw)
    if digits == "2":
        return "\u7684\u5e73\u65b9"
    if digits == "3":
        return "\u7684\u7acb\u65b9"
    return "\u7684 %s \u6b21\u65b9" % digits


def _sub_power(text):
    """x² / x^2 -> x 的平方；x³ / x^3 -> x 的立方；x^n -> x 的 n 次方。"""
    text = re.sub(
        r"([A-Za-z0-9\)\]])\s*([%s]+)" % _SUP_CLASS,
        lambda m: "%s %s" % (m.group(1), _sup_phrase(m.group(2))),
        text,
    )
    text = re.sub(
        r"([A-Za-z0-9\)\]])\s*\^\s*\{?\s*([%s]+)\s*\}?" % _SUP_CLASS,
        lambda m: "%s %s" % (m.group(1), _sup_phrase(m.group(2))),
        text,
    )
    text = re.sub(
        r"([A-Za-z0-9\)\]])\s*\^\s*\(?(-?\d+)\)?",
        lambda m: "%s %s" % (m.group(1), _sup_phrase(m.group(2))),
        text,
    )
    return re.sub(
        r"([A-Za-z0-9\)\]])\s*\^\s*([A-Za-z])",
        lambda m: "%s \u7684 %s \u6b21\u65b9" % (m.group(1), m.group(2)),
        text,
    )


def _sub_subscript(text):
    """a₁b₂ -> a 下标 1 b 下标 2。"""

    def _rep(m):
        digits = "".join(_SUBSCRIPT_DIGITS.get(ch, "") for ch in m.group(2))
        return "%s \u4e0b\u6807 %s" % (m.group(1), digits)

    return re.sub(r"([A-Za-z])\s*([%s]+)" % _SUB_CLASS, _rep, text)


def _sub_percent(text):
    return re.sub(r"(\d+(?:\.\d+)?)\s*%", lambda m: "\u767e\u5206\u4e4b%s" % m.group(1), text)


def _is_signed_number(content):
    return re.fullmatch(r"-\s*\d+(?:\.\d+)?", content.strip()) is not None


def _sub_parens(text):
    """括号朗读规则：

    - 括号内是数学且只是一个带符号数（如 (-7)）→ 去掉括号，读成「负7」；
    - 括号内是数学表达式 → 读成「括号 … 括号」；
    - 括号内是中文说明文字 → 去掉括号保留文字（朗读时括号无意义）。
    """
    stack = []
    match = {}
    for i, ch in enumerate(text):
        if ch == "(":
            stack.append(i)
        elif ch == ")" and stack:
            j = stack.pop()
            match[j] = i
            match[i] = j

    math_groups = set()
    ordinal_groups = set()
    for open_at, close_at in ((j, i) for j, i in match.items() if j < i):
        content = text[open_at + 1:close_at]
        if re.fullmatch(r"\s*\d+\s*", content):
            # 纯数字括号：位于句首/句末标点后视为列表序号，其余直接去掉括号
            before = text[:open_at].rstrip()
            if not before or before[-1] in "\uff0c\u3002\uff1b\uff1a\uff01\uff1f\u3001":
                ordinal_groups.add(open_at)
            continue
        if _MATH_CHARS.match(content) and content.strip():
            math_groups.add(open_at)

    out = []
    for i, ch in enumerate(text):
        if ch == "(":
            if i in ordinal_groups:
                out.append(" \u7b2c ")
            elif i in math_groups and not _is_signed_number(text[i + 1:match[i]]):
                out.append(" \u62ec\u53f7 ")
        elif ch == ")":
            opener = match.get(i)
            if opener in ordinal_groups:
                out.append("\uff0c")
            elif opener in math_groups and not _is_signed_number(text[opener + 1:i]):
                out.append(" \u62ec\u53f7 ")
        else:
            out.append(ch)
    return "".join(out)


def _sub_symbols(text):
    for sym in sorted(SYMBOL_PHRASES, key=len, reverse=True):
        if sym in text:
            text = text.replace(sym, " %s " % SYMBOL_PHRASES[sym])
    return text


def _sub_ranges(text):
    """中文语境里的数字区间（1-3 句）读成「到」，避免读成「减」。"""
    return re.sub(r"(?<=\d)\s*-\s*(?=\d[^\d]{0,2}?[%s])" % _CJK, " \u5230 ", text)


_SIGN_LEAD = "".join([
    "\\s", "(", "[", "=", ",", ";", "+", "*", "/", "，", "：",
    "。", "、", "；", "（", "「", "【", "」", "】", "\uff08",
])


def _sub_prefix_signs(text):
    """前缀正负号：-(-3) → 负括号负3括号，+50 → 正50，-a → 负a。

    必须在逐字符运算符替换之前做，否则 -(-3) 会被读成「减 负3」。
    """
    lead = _SIGN_LEAD
    # 负号后紧跟括号：-(-3) / -(x+1)
    text = re.sub(
        r"(^|[%s])\s*-\s*(?=\()" % lead,
        lambda m: "%s\u8d1f" % m.group(1),
        text,
    )
    # 括号内紧跟负号：(-3) 的 -3 已在 _sub_negative 处理；
    # 但 -(-3) 里内层负号前面是左括号，需要单独兜住
    text = re.sub(
        r"(\()\s*-\s*(?=\d|[A-Za-z\u03b1-\u03c9])",
        lambda m: "%s\u8d1f" % m.group(1),
        text,
    )
    text = re.sub(
        r"(\()\s*-\s*(?=\()",
        lambda m: "%s\u8d1f" % m.group(1),
        text,
    )
    # 负号后紧跟字母：-a、-x
    text = re.sub(
        r"(^|[%s])\s*-\s*(?=[A-Za-z\u03b1-\u03c9])" % lead,
        lambda m: "%s\u8d1f" % m.group(1),
        text,
    )
    # 正号后紧跟数字或字母：+50、+a
    text = re.sub(
        r"(^|[%s])\s*\+\s*(?=[\dA-Za-z\u03b1-\u03c9(])" % lead,
        lambda m: "%s\u6b63" % m.group(1),
        text,
    )
    return text


_QUOTE_PAIRS = [
    ("\u300c", "\u300d"), ("\u300e", "\u300f"), ("\u3010", "\u3011"),
    ("\u201c", "\u201d"), ("\u2018", "\u2019"), ('"', '"'), ("'", "'"),
]


def _sub_symbol_words(text):
    """中文里单独引用符号本身时，读「正号 / 负号」而不是「加 / 减」。

    例：「+」「-」号 → 正号和负号；带「-」号的数 → 带负号的数。
    """
    # 引号里只有一个 + 或 -，且后面跟「号」：整体换成「正号/负号」
    for left, right in _QUOTE_PAIRS:
        l, r = re.escape(left), re.escape(right)
        text = re.sub(l + r"\s*\+\s*" + r + r"\s*号?", "正号", text)
        text = re.sub(l + r"\s*-\s*" + r + r"\s*号?", "负号", text)
    # 形如「+」「-」号 连用
    text = re.sub(r"正号负号", "正号和负号", text)
    text = re.sub(r"带\s*[-+]\s*号的数", "带负号的数", text)
    text = re.sub(r"(\u6b63\u53f7|\u8d1f\u53f7)\s*[\u3001\u548c]\s*(\u6b63\u53f7|\u8d1f\u53f7)", r"\1和\2", text)
    return text


def _sub_negative(text):
    """数值前的减号读成「负」：(-7)、-3、= -4、计算：-7 等。"""
    lead = _SIGN_LEAD
    return re.sub(
        r"(^|[%s])\s*-\s*(\d)" % lead,
        lambda m: "%s\u8d1f%s" % (m.group(1), m.group(2)),
        text,
    )


def _sub_operators(text):
    text = re.sub(r"\+", " \u52a0 ", text)
    text = re.sub(r"-", " \u51cf ", text)
    text = re.sub(r"\*", " \u4e58 ", text)
    text = re.sub(r"/", " \u9664\u4ee5 ", text)
    text = re.sub(r"=", " \u7b49\u4e8e ", text)
    text = re.sub(r"<", " \u5c0f\u4e8e ", text)
    text = re.sub(r">", " \u5927\u4e8e ", text)
    return text


_TRAILING_OPS = (
    "\u7b49\u4e8e", "\u52a0", "\u51cf", "\u4e58", "\u9664\u4ee5", "\u4e58\u4ee5",
    "\u5927\u4e8e", "\u5927\u4e8e\u7b49\u4e8e", "\u5c0f\u4e8e", "\u5c0f\u4e8e\u7b49\u4e8e",
    "\u4e0d\u7b49\u4e8e", "\u7ea6\u7b49\u4e8e", "\u62ec\u53f7", "\u5206\u4e4b", "\u6839\u53f7\u4e0b",
)


def _strip_trailing_ops(text):
    """去掉句子末尾悬空的运算符读音：题干「(-7)+3 = （ ）」不该读成「…等于」。"""
    text = text.rstrip()
    changed = True
    while changed and text:
        changed = False
        for op in _TRAILING_OPS:
            if text.endswith(op):
                text = text[: -len(op)].rstrip()
                changed = True
    return text


def _tidy(text):
    text = text.replace("|", " \u7ad6\u7ebf ")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    # 中文标点前后不留空格，中文括号后不留空格
    text = re.sub(r"\s+([%s\uff09\u3011\u300d])" % _CJK_PUNCT, r"\1", text)
    text = re.sub(r"([\uff08\u3010\u300c\uff0c\uff1a\uff1b\u3001])\s+", r"\1", text)
    # 汉字之间不需要空格
    text = re.sub(r"(?<=[%s])\s+(?=[%s])" % (_CJK, _CJK), "", text)
    text = re.sub(r"\uff0c{2,}", "\uff0c", text)
    text = _strip_trailing_ops(text)
    return text.strip().strip("\uff0c\u3001 ")


# ---------------------------------------------------------------------------
# 公开接口
# ---------------------------------------------------------------------------
def to_speakable(text):
    """把一段数学文本转成适合中文朗读的文本。空值返回空串。"""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    # 保留换行（前端 pre-wrap 分段显示）；朗读时按行自然停顿
    src = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not src:
        return ""
    guard = _Guard()
    body = guard.protect(src, _HTML_RE)
    body = guard.protect(body, _DATE_RE)
    body = _normalize_width(body)
    body = _sub_sqrt(body)
    body = _sub_fraction(body)
    body = _sub_abs(body)
    body = _sub_power(body)
    body = _sub_subscript(body)
    body = _sub_percent(body)
    body = _sub_symbol_words(body)
    # 前缀号必须在括号改写之前处理：-(-3)、-(x+1) 的符号要贴在左括号上
    body = _sub_prefix_signs(body)
    body = _sub_parens(body)
    body = _sub_symbols(body)
    body = _sub_ranges(body)
    body = _sub_negative(body)
    body = _sub_operators(body)
    body = _tidy(body)
    return guard.restore(body)


def to_speakable_steps(steps):
    """把解析步骤列表逐条语音化；允许传入单个字符串。"""
    if steps is None:
        return []
    if isinstance(steps, str):
        one = to_speakable(steps)
        return [one] if one else []
    try:
        iterator = list(steps)
    except TypeError:
        one = to_speakable(steps)
        return [one] if one else []
    out = []
    for item in iterator:
        spoken = to_speakable(item)
        if spoken:
            out.append(spoken)
    return out


if __name__ == "__main__":  # 手工检查：python core/speakable.py
    samples = [
        "\u221a(x-2)", "x \u2260 0", "a \u2265 b", "x\u00b2 + y\u00b3", "1/(x-5)",
        "2\u00d73 \u00f7 4 \u00b1 1 \u2248 2", "\u2234 a \u2225 b \u22a5 c",
        "\u2220A = 60\u00b0", "|x| \u2264 3", "\u03c0 \u2248 3.14\uff0c\u03b1 \u03b2",
        "(-7)+3 = -4", "3\u00d7(2+1) = 9", "1-3 \u53e5\u9002\u5408\u6717\u8bfb",
        "\u221a(x-2) \u2260 0",
    ]
    for s in samples:
        print("%-26s -> %s" % (s, to_speakable(s)))
