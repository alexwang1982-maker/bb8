"""
OpenMuse 记忆后端（真源 = G:\\openmuse 的 /api/memory，不另建本地库）

设计要点：
1. 按需检索：query_memory() 按当前表达从既有 OpenMuse /api/memory 取回少量
   相关条目，交给 xiaozhi-server 原生的 <memory> 注入通道
   （agent-base-prompt.txt:82）。不依赖模型主动调用工具，也不全量灌入。
2. 分层与过滤：临时对话、digest、过期任务状态、敏感信息、无关条目一律不注入；
   冲突且不可判定时不注入并要求澄清。
3. 写入克制：只有在用户明确说“记住 / 以后叫我…”时才回写，写入前做隐私门禁
   和内容分类，避免把“前进十秒”之类的指令或密钥写进记忆库。
"""

import asyncio
import json
import os
import sys
import urllib.request
from pathlib import Path

def _load_bb8_memory():
    """仓库与生产目录层级不同：向上查找共享策略模块，不依赖固定层级。"""
    for parent in Path(__file__).resolve().parents:
        if (parent / "bb8_memory.py").is_file():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            break
    import bb8_memory as module
    return module


bb8_memory = _load_bb8_memory()

from ..base import MemoryProviderBase, logger

TAG = __name__

API_BASE = os.environ.get("OPENMUSE_API_BASE", "http://127.0.0.1:8890").rstrip("/")
TOKEN_FILE = os.environ.get(
    "OPENMUSE_TOKEN_FILE", r"G:\openmuse\data\server_token"
)

WRITE_TRIGGERS = ("记住", "以后叫我", "以后喊我", "以后称呼我", "以后就叫我")
WRITE_NEGATIVE = ("不记住", "没记住", "别记住", "不用记住")


def _token() -> str:
    try:
        with open(TOKEN_FILE, encoding="utf-8") as fh:
            return fh.read().strip()
    except Exception:
        return ""


def _req(method: str, path: str, body=None, timeout: float = 5.0):
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(API_BASE + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + _token())
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw) if raw else None


def _text_of(msg):
    """兼容 dict / Message 两种形态。"""
    content = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", None)
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
            else:
                parts.append(str(item))
        return " ".join(p for p in parts if p).strip()
    return str(content or "").strip()


def _role_of(msg):
    return msg.get("role") if isinstance(msg, dict) else getattr(msg, "role", None)


class MemoryProvider(MemoryProviderBase):
    def __init__(self, config, summary_memory=None):
        super().__init__(config)
        self.max_items = int((config or {}).get("max_items", 30))
        excluded = (config or {}).get("exclude_categories", ["digest"])
        self.exclude = {str(x).lower() for x in (excluded or [])}

    async def save_memory(self, msgs, session_id=None):
        try:
            last_user = ""
            for msg in msgs or []:
                if _role_of(msg) == "user":
                    last_user = _text_of(msg)
            if not last_user:
                return None
            if any(neg in last_user for neg in WRITE_NEGATIVE):
                return None
            if not any(word in last_user for word in WRITE_TRIGGERS):
                return None
            content = bb8_memory.sanitize_for_storage(last_user)
            if not content or bb8_memory.contains_sensitive(content):
                return None
            category = bb8_memory.classify_write(content)
            await asyncio.to_thread(
                _req,
                "POST",
                "/api/memory",
                {"content": content, "category": category},
            )
            logger.bind(tag=TAG).info("openmuse 记忆已写入: %s" % last_user[:40])
        except Exception as exc:
            logger.bind(tag=TAG).warning("openmuse save_memory 失败: %s" % exc)
        return None

    async def query_memory(self, query: str) -> str:
        """按当前表达筛选少量相关记忆；失败/无关时返回空串。"""
        try:
            data = await asyncio.to_thread(_req, "GET", "/api/memory")
            selection = bb8_memory.retrieve(
                data, query, max_items=self.max_items,
                max_chars=bb8_memory.DEFAULT_CONTEXT_LIMIT,
            )
            context = bb8_memory.format_context(selection)
            if not context:
                return ""
            logger.bind(tag=TAG).debug("openmuse 注入相关记忆 %d 条 / 冲突 %d 组" %
                                       (len(selection.items), len(selection.conflicts)))
            return context
        except Exception as exc:
            logger.bind(tag=TAG).warning("openmuse query_memory 失败: %s" % exc)
            return ""
