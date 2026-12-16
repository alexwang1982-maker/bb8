# -*- coding: utf-8 -*-
"""BB-8 P2 用最新视频帧调用现有 Qwen3-VL 接口（纯标准库）。

接口与生产 bridge.vision_look 保持一致：
  POST https://api.siliconflow.cn/v1/chat/completions
  model = Qwen/Qwen3-VL-8B-Instruct（由调用方传入）
  messages = [system, user(image_url + text)]
  max_tokens = 300，一次性非流式（源码确认 VL 调用没有 stream=True）

本模块**只读画面**：不导入、不调用任何电机/头部/运动/设备控制工具。
"""
import base64
import json
import time
import urllib.request

PROMPT_FIND = (
    "你是 BB-8 机器人的眼睛。根据图片找用户说的东西。"
    "如果看到，用一句完整的话说明大概位置，例如“看到了，大概在画面中间”；"
    "如果没看到，就说“没看到”，不要猜，不要编。用中文简短回答。"
)
PROMPT_DEFAULT = "你是 BB-8 机器人的眼睛。根据图片，用中文简短回答用户的问题。"


def _question_text(question):
    q = str(question or "")
    if q.strip().startswith("{"):
        try:
            obj = json.loads(q)
            if isinstance(obj, dict) and "content" in obj:
                q = str(obj.get("content") or "")
        except Exception:
            pass
    return q


def build_payload(question, jpeg, model):
    q = _question_text(question)
    is_find = any(mark in q for mark in ("找", "在哪", "有没有看到"))
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": PROMPT_FIND if is_find else PROMPT_DEFAULT},
            {"role": "user", "content": [
                {"type": "image_url",
                 "image_url": {"url": "data:image/jpeg;base64," +
                               base64.b64encode(bytes(jpeg)).decode()}},
                {"type": "text", "text": str(question or "")},
            ]},
        ],
        "max_tokens": 300,
    }


def answer(question, jpeg, model, key, endpoint, timeout, opener=None):
    """返回 {reply, ms, usage, stream:False, model}。网络/解析异常 reply=""。

    opener 仅用于离线测试注入；生产不传，使用 urllib.request.urlopen。
    """
    t0 = time.monotonic()
    out = {"reply": "", "ms": 0.0, "usage": None, "stream": False, "model": model}
    try:
        body = build_payload(question, jpeg, model)
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": "Bearer " + str(key),
                     "Content-Type": "application/json"})
        fn = opener or urllib.request.urlopen
        with fn(req, timeout=float(timeout)) as resp:
            raw = resp.read().decode("utf-8", "replace")
        j = json.loads(raw)
        out["reply"] = str((j["choices"][0]["message"]["content"] or "")).strip()
        out["usage"] = j.get("usage")
        out["ms"] = (time.monotonic() - t0) * 1000.0
        return out
    except Exception as exc:
        out["ms"] = (time.monotonic() - t0) * 1000.0
        out["error"] = str(exc)
        return out
