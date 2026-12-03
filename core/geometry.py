# -*- coding: utf-8 -*-
"""几何图形自动生成（从题干文字解析 → SVG 示意图，仅标准库）。

目标：学生看几何题时，如果题干提到三角形/线段/角等，
自动画一张示意图，直观理解题意。

不追求精确还原（题干通常不给全尺寸），只画**拓扑正确**的示意图：
- 识别三角形（ABC、△ABC）
- 识别线段长度（AB=5 / DC 等于 3）
- 识别平行/垂直（AB∥CD / AB⊥CD）
- 识别角度（∠A=60°）
- 识别中点、角平分线等

对外接口：
    build_svg(stem, explanation=None) -> str | None
    has_geometry(stem) -> bool
"""

import math
import re

# 中文数字 → 阿拉伯
_CN_NUM = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _num(s):
    s = str(s).strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    if s in _CN_NUM:
        return float(_CN_NUM[s])
    return None


def has_geometry(stem):
    """题干是否包含几何元素。"""
    if not stem:
        return False
    pats = [
        r"[△▲]",                      # 三角形符号
        r"三角形\s*[A-Z]{2,3}",
        r"\b[A-Z]{1,2}\s*[=＝]\s*\d",   # AB=5
        r"[∥/／]|[⊥]",                # 平行/垂直
        r"∠|角度|夹角",
        r"中点|垂直平分|角平分",
        r"(正方形|长方形|矩形|平行四边形|梯形|菱形|圆|半径|直径|弧)",
    ]
    return any(re.search(p, stem) for p in pats)


def _extract_triangles(stem):
    """提取三角形顶点名，如 ABC / △ABC / 三角形ABC。"""
    found = []
    for m in re.finditer(r"[△▲]\s*([A-Z]{3})|三角形\s*([A-Z]{3})", stem):
        name = m.group(1) or m.group(2)
        if name and name not in found:
            found.append(name)
    return found


def _extract_lengths(stem):
    """提取线段长度：AB=5 / DC 等于 3 / |AB|=5。"""
    out = {}
    pats = [
        r"([A-Z]{2})\s*[=＝]\s*(\d+(?:\.\d+)?)",
        r"([A-Z]{2})\s*(?:的长度|长)?\s*(?:等于|是|为)\s*(\d+(?:\.\d+)?)",
    ]
    for p in pats:
        for m in re.finditer(p, stem):
            seg, val = m.group(1), _num(m.group(2))
            if val is not None and seg not in out:
                out[seg] = val
    return out


def _extract_angles(stem):
    """提取角度：∠A=60° / ∠ABC=90°."""
    out = {}
    for m in re.finditer(r"∠\s*([A-Z]{1,3})\s*[=＝]\s*(\d+(?:\.\d+)?)\s*[°度]?", stem):
        name, val = m.group(1), _num(m.group(2))
        if val is not None:
            out[name] = val
    return out


def _extract_parallel(stem):
    """提取平行/垂直关系。"""
    par, perp = [], []
    for m in re.finditer(r"([A-Z]{2})\s*[∥/／]\s*([A-Z]{2})", stem):
        par.append((m.group(1), m.group(2)))
    for m in re.finditer(r"([A-Z]{2})\s*[⊥]\s*([A-Z]{2})", stem):
        perp.append((m.group(1), m.group(2)))
    return par, perp


# ---------------------------------------------------------------------------
# SVG 绘制
# ---------------------------------------------------------------------------
_SVG_HEAD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 300" '
             'class="geo-svg" style="width:100%;max-width:420px;height:auto">')
_SVG_FOOT = '</svg>'


def _lab(x, y, text, color="#8fb6ff", size=13):
    return ('<text x="%.1f" y="%.1f" fill="%s" font-size="%d" '
            'font-family="sans-serif">%s</text>' % (x, y, color, size, text))


def _line(x1, y1, x2, y2, color="#5f8fd8", w=1.6, dash=None):
    d = (' stroke-dasharray="%s"' % dash) if dash else ""
    return ('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" '
            'stroke-width="%.1f"%s/>' % (x1, y1, x2, y2, color, w, d))


def _tri_svg(tri_name, lengths, angles, par, perp):
    """画三角形示意图。"""
    a, b, c = tri_name[0], tri_name[1], tri_name[2]
    # 三点坐标（近似：让 AB 水平，C 在上方，按角度微调）
    A = (60.0, 240.0)
    B = (340.0, 240.0)
    # 用 AB 的实际长度比例 + ∠A 决定 C
    ab = lengths.get(a + b) or lengths.get(b + a) or 100.0
    ac = lengths.get(a + c) or lengths.get(c + a) or ab * 0.8
    ang_a = angles.get(a) or angles.get(a + b + c) or 60.0
    rad = math.radians(min(max(ang_a, 10.0), 170.0))
    # 归一化长度到画布
    scale = 280.0 / max(ab, 1.0)
    ac_px = min(max(ac * scale, 60.0), 300.0)
    C = (A[0] + ac_px * math.cos(rad), A[1] - ac_px * math.sin(rad))
    # 防出界
    C = (min(max(C[0], 40.0), 380.0), min(max(C[1], 30.0), 230.0))

    parts = [_SVG_HEAD]
    # 三角形三边
    parts.append(_line(A[0], A[1], B[0], B[1]))
    parts.append(_line(B[0], B[1], C[0], C[1]))
    parts.append(_line(C[0], C[1], A[0], A[1]))
    # 顶点标签
    parts.append(_lab(A[0] - 16, A[1] + 18, a))
    parts.append(_lab(B[0] + 8, B[1] + 18, b))
    parts.append(_lab(C[0], C[1] - 10, c))
    # 已知边长标注
    def mid_label(p1, p2, text):
        return _lab((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2 - 4, text, "#35c98a", 12)

    if lengths.get(a + b):
        parts.append(mid_label(A, B, "%s%s=%g" % (a, b, lengths[a + b])))
    if lengths.get(b + c):
        parts.append(mid_label(B, C, "%s%s=%g" % (b, c, lengths[b + c])))
    if lengths.get(a + c):
        parts.append(mid_label(A, C, "%s%s=%g" % (a, c, lengths[a + c])))
    # 角度标注
    if angles.get(a):
        parts.append(_lab(A[0] + 14, A[1] - 8, "%g°" % angles[a], "#f2a65a", 12))
    if angles.get(b):
        parts.append(_lab(B[0] - 34, B[1] - 8, "%g°" % angles[b], "#f2a65a", 12))
    if angles.get(c):
        parts.append(_lab(C[0] + 8, C[1] + 16, "%g°" % angles[c], "#f2a65a", 12))
    # 垂直标记
    for s1, s2 in perp:
        if set(s1 + s2) <= set(tri_name):
            parts.append(_lab(210, 268, "%s ⊥ %s" % (s1, s2), "#f2607a", 12))
    parts.append(_SVG_FOOT)
    return "".join(parts)


def _generic_svg(stem, lengths, angles, par, perp):
    """非三角形：画已知线段 + 关系示意图。"""
    parts = [_SVG_HEAD]
    y = 80.0
    segs = list(lengths.items())[:4]
    if segs:
        n = len(segs)
        step = 380.0 / max(n, 1)
        for i, (seg, val) in enumerate(segs):
            x1 = 30.0 + i * step
            seglen = min((val / max(v for _, v in segs)) * step * 0.8, step * 0.8)
            x2 = x1 + max(seglen, 40.0)
            parts.append(_line(x1, y, x2, y, "#5f8fd8", 2.2))
            parts.append(_lab(x1 - 4, y - 10, seg[0], "#8fb6ff", 13))
            parts.append(_lab(x2 - 6, y - 10, seg[1], "#8fb6ff", 13))
            parts.append(_lab((x1 + x2) / 2 - 14, y + 26, "= %g" % val, "#35c98a", 12))
            y += 62
    # 平行/垂直关系
    yy = y + 10
    for s1, s2 in par[:2]:
        parts.append(_lab(30, yy, "%s ∥ %s" % (s1, s2), "#35c98a", 12))
        yy += 20
    for s1, s2 in perp[:2]:
        parts.append(_lab(30, yy, "%s ⊥ %s" % (s1, s2), "#f2607a", 12))
        yy += 20
    for name, val in list(angles.items())[:3]:
        parts.append(_lab(30, yy, "∠%s = %g°" % (name, val), "#f2a65a", 12))
        yy += 20
    if len(parts) <= 1:
        return None
    parts.append(_SVG_FOOT)
    return "".join(parts)


def build_svg(stem, explanation=None):
    """根据题干生成示意图 SVG；非几何题返回 None。"""
    if not has_geometry(stem):
        return None
    text = str(stem or "")
    tris = _extract_triangles(text)
    lengths = _extract_lengths(text)
    angles = _extract_angles(text)
    par, perp = _extract_parallel(text)

    # 如果没有顶点名但提到了三角形，默认 ABC
    if not tris and re.search(r"三角形|[△▲]", text):
        tris = ["ABC"]
    if tris:
        return _tri_svg(tris[0], lengths, angles, par, perp)
    return _generic_svg(text, lengths, angles, par, perp)
