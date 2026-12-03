# -*- coding: utf-8 -*-
"""大模型接入（可选增强层，仅标准库）。

设计原则
--------
- **可选**：未配置 API Key 时全部降级为 None，调用方继续用规则引擎，功能不中断。
- **零依赖**：只用 urllib 调 OpenAI 兼容接口（DeepSeek / 通义 / Kimi / 本地 Ollama 均可）。
- **安全**：API Key 只存本机（settings 表），绝不返回给前端明文。
- **离线优先**：网络失败自动降级，不阻塞学生。

支持的 provider（都是 OpenAI 兼容协议）：
    deepseek   https://api.deepseek.com/v1/chat/completions
    qwen       https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions
    kimi       https://api.moonshot.cn/v1/chat/completions
    openai     https://api.openai.com/v1/chat/completions
    ollama     http://127.0.0.1:11434/v1/chat/completions   （本地，免联网）
    custom     自定义 base_url

对外接口：
    available() -> bool
    chat(messages, temperature=0.7, max_tokens=800) -> str | None
    reply(system_prompt, user_text, context=None) -> str | None
    list_providers() -> list[dict]
    current_config() -> dict      （给设置面板用，不含明文 Key）
"""

import json
import os
import threading
import urllib.error
import urllib.request

# ---- Provider 预设 ----
PROVIDERS = {
    "deepseek": {
        "label": "DeepSeek（深度求索）",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "hint": "性价比高，中文数学推理强",
    },
    "qwen": {
        "label": "通义千问（阿里）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "hint": "阿里云，需 DashScope Key",
    },
    "kimi": {
        "label": "Kimi（月之暗面）",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "hint": "长文本友好",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "hint": "需国际网络",
    },
    "ollama": {
        "label": "本地模型（Ollama）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "hint": "完全离线，需本机装 Ollama",
    },
    "custom": {
        "label": "自定义（OpenAI 兼容）",
        "base_url": "",
        "model": "",
        "hint": "填写自己的 base_url 和模型名",
    },
}

# ---- 配置存储（由 app.py 注入 provider/base_url/model/api_key）----
_CONFIG = {
    "provider": "",
    "base_url": "",
    "model": "",
    "api_key": "",
}
_LOCK = threading.Lock()
_TIMEOUT = 40.0
_LAST_ERROR = {"msg": ""}


def configure(provider="", base_url="", model="", api_key=""):
    """配置 LLM 接入（app.py 在保存设置后调用）。"""
    with _LOCK:
        _CONFIG["provider"] = (provider or "").strip()
        _CONFIG["base_url"] = (base_url or "").strip()
        _CONFIG["model"] = (model or "").strip()
        _CONFIG["api_key"] = (api_key or "").strip()


def clear():
    """清除配置（关闭 LLM 增强）。"""
    configure("", "", "", "")


def _error(msg):
    _LAST_ERROR["msg"] = str(msg)


def last_error():
    return _LAST_ERROR.get("msg", "")


def available():
    """是否已配置且可用。"""
    with _LOCK:
        cfg = dict(_CONFIG)
    if not cfg.get("api_key"):
        return False
    if not cfg.get("base_url"):
        return False
    if not cfg.get("model"):
        return False
    return True


def current_config():
    """给设置面板用：只返回脱敏信息，不含明文 Key。"""
    with _LOCK:
        cfg = dict(_CONFIG)
    key = cfg.get("api_key") or ""
    masked = ""
    if key:
        masked = key[:6] + "..." + key[-4:] if len(key) > 12 else "***"
    return {
        "provider": cfg.get("provider", ""),
        "base_url": cfg.get("base_url", ""),
        "model": cfg.get("model", ""),
        "has_key": bool(key),
        "masked_key": masked,
        "available": available(),
        "last_error": last_error(),
    }


def list_providers():
    return [{"id": k, **v} for k, v in PROVIDERS.items()]


def _endpoint(base_url):
    base = (base_url or "").rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def chat(messages, temperature=0.7, max_tokens=800):
    """调用 OpenAI 兼容 chat 接口，返回文本；失败返回 None。"""
    if not available():
        return None
    with _LOCK:
        cfg = dict(_CONFIG)
    url = _endpoint(cfg["base_url"])
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + cfg["api_key"],
    }
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", "replace")
        obj = json.loads(raw)
        choices = obj.get("choices") or []
        if not choices:
            _error("返回内容为空")
            return None
        msg = choices[0].get("message") or {}
        text = (msg.get("content") or "").strip()
        if not text:
            _error("模型返回空内容")
            return None
        _error("")
        return text
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:200]
        except Exception:
            pass
        _error("HTTP %s %s" % (e.code, detail))
        return None
    except urllib.error.URLError as e:
        _error("网络错误：%s" % (e.reason,))
        return None
    except Exception as e:
        _error(str(e)[:160])
        return None


def reply(system_prompt, user_text, context=None):
    """便捷入口：system + user(+context) → 回复文本；失败返回 None。"""
    msgs = [{"role": "system", "content": system_prompt}]
    if context:
        msgs.append({"role": "system", "content": str(context)})
    msgs.append({"role": "user", "content": str(user_text or "")})
    return chat(msgs)
