# -*- coding: utf-8 -*-
"""语音合成（tts）：优先用 neural TTS，退化到系统语音。

为什么需要这一层
----------------
浏览器自带的 speechSynthesis 在 Windows 上通常只有 SAPI5 的拼接音（如
「Microsoft Huihui Desktop」），读中文非常生硬，数学符号更是逐字蹦。
这里改为**服务端合成 + 前端播音频**：

    文本 → 数学符号语音化(speakable) → 神经语音合成 → mp3 → 缓存 → 前端 <audio>

神经语音用 edge-tts（微软 Edge 朗读同款），中文自然度远高于 SAPI5。
它是**可选依赖**：没装 / 断网时自动退化为 None，前端会回落到浏览器 Web Speech，
功能不中断。

对外接口：
    available() -> bool
    synthesize(text, voice=None, rate=None, pitch=None) -> bytes | None
    cache_key(text, voice, rate, pitch) -> str
    list_voices() -> list[dict]
"""

import asyncio
import hashlib
import json
import os
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(ROOT, "runtime", "tts_cache")

# 默认音色：晓晓（新闻/小说，中文最自然的一档）
DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"
# 讲数学题用稍慢一点的语速，便于听清步骤
DEFAULT_RATE = "-8%"
DEFAULT_PITCH = "+0Hz"

# 候选中性/教学音色（前端可切换）
VOICES = [
    {"id": "zh-CN-XiaoxiaoNeural", "name": "晓晓（女声·自然）", "gender": "Female",
     "desc": "默认，语气亲和，适合讲题"},
    {"id": "zh-CN-YunxiNeural", "name": "云希（男声·沉稳）", "gender": "Male",
     "desc": "适合长时间讲解"},
    {"id": "zh-CN-YunyangNeural", "name": "云扬（男声·播报）", "gender": "Male",
     "desc": "吐字清晰，适合念题干"},
    {"id": "zh-CN-XiaoyiNeural", "name": "晓伊（女声·活泼）", "gender": "Female",
     "desc": "语气轻快，适合低年级"},
    {"id": "zh-CN-YunjianNeural", "name": "云健（男声·有力）", "gender": "Male",
     "desc": "声音厚实"},
]

_LOCK = threading.Lock()
_AVAILABLE = None          # 三态：None 未检测 / True 可用 / False 不可用
_ENGINE = None             # edge_tts 模块引用


def _load_engine():
    """惰性导入 edge_tts；不可用时返回 None 并记住结论。"""
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE
    try:
        import edge_tts  # noqa: F401  （可选依赖）
        _ENGINE = edge_tts
    except Exception:
        _ENGINE = False
    return _ENGINE


def available() -> bool:
    """神经语音是否可用（装了 edge-tts 且能导入）。"""
    global _AVAILABLE
    if _AVAILABLE is None:
        _AVAILABLE = bool(_load_engine())
    return bool(_AVAILABLE)


def list_voices():
    return [dict(v) for v in VOICES]


def cache_key(text, voice=None, rate=None, pitch=None) -> str:
    raw = "|".join([
        str(text or ""), str(voice or DEFAULT_VOICE),
        str(rate or DEFAULT_RATE), str(pitch or DEFAULT_PITCH),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def clean_text(text) -> str:
    """把适合「看」的文本整理成适合「听」的文本。

    - 去掉【】「」这类视觉强调括号（朗读时只会变成怪停顿）
    - 把「——」「---」换成逗号停顿
    - 折叠多余空白
    """
    import re as _re
    s = str(text or "")
    s = _re.sub(r"[【】\[\]「」『』《》]", "", s)
    s = _re.sub(r"[—–-]{2,}", "，", s)
    s = _re.sub(r"\s+", " ", s)
    s = _re.sub(r"，{2,}", "，", s)
    return s.strip("， ")


def _cache_path(key) -> str:
    return os.path.join(CACHE_DIR, key + ".mp3")


def cached(key) -> bool:
    """该 key 是否已有可用缓存。"""
    path = _cache_path(key)
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 512
    except OSError:
        return False


def _read_cache(key):
    path = _cache_path(key)
    try:
        if os.path.isfile(path) and os.path.getsize(path) > 512:
            with open(path, "rb") as f:
                return f.read()
    except OSError:
        return None
    return None


def _write_cache(key, data):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = _cache_path(key) + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, _cache_path(key))
    except OSError:
        pass


async def _synth_async(text, voice, rate, pitch):
    engine = _load_engine()
    if not engine:
        return None
    comm = engine.Communicate(text, voice, rate=rate, pitch=pitch)
    chunks = []
    async for chunk in comm.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            chunks.append(chunk["data"])
    return b"".join(chunks) if chunks else None


def synthesize(text, voice=None, rate=None, pitch=None, timeout=25.0):
    """把文本合成为 mp3 字节；不可用或失败返回 None（调用方回落到浏览器语音）。"""
    text = clean_text(text)
    if not text:
        return None
    if not available():
        return None
    voice = voice or DEFAULT_VOICE
    rate = rate or DEFAULT_RATE
    pitch = pitch or DEFAULT_PITCH

    key = cache_key(text, voice, rate, pitch)
    cached = _read_cache(key)
    if cached:
        return cached

    # 同一段文本并发请求时串行合成，避免重复调用与缓存写坏
    with _LOCK:
        cached = _read_cache(key)
        if cached:
            return cached
        try:
            data = asyncio.run(asyncio.wait_for(_synth_async(text, voice, rate, pitch), timeout))
        except Exception:
            return None
        if not data:
            return None
        _write_cache(key, data)
        return data


def stats() -> dict:
    """缓存统计，供 /api/tts/status 展示。"""
    count, size = 0, 0
    try:
        if os.path.isdir(CACHE_DIR):
            for name in os.listdir(CACHE_DIR):
                if name.endswith(".mp3"):
                    count += 1
                    size += os.path.getsize(os.path.join(CACHE_DIR, name))
    except OSError:
        pass
    return {
        "engine": "edge-tts" if available() else "browser-fallback",
        "available": available(),
        "default_voice": DEFAULT_VOICE,
        "default_rate": DEFAULT_RATE,
        "cache_files": count,
        "cache_bytes": size,
        "voices": list_voices(),
    }


def clear_cache() -> int:
    """清空语音缓存，返回删除文件数。"""
    removed = 0
    try:
        if os.path.isdir(CACHE_DIR):
            for name in os.listdir(CACHE_DIR):
                try:
                    os.remove(os.path.join(CACHE_DIR, name))
                    removed += 1
                except OSError:
                    pass
    except OSError:
        pass
    return removed


if __name__ == "__main__":  # 手工检查
    print(json.dumps(stats(), ensure_ascii=False, indent=2))
    data = synthesize("计算负七加三的结果是多少。")
    print("合成结果：", len(data) if data else None, "字节")
