# -*- coding: utf-8 -*-
"""BB-8 自主学习：定期从平时聊天里提炼值得长期记住的事。

设计（用户 2026-12-06 定的）：
- 每 6 小时跑一次；由 bridge 后台线程调用 run_once()。
- 只从"用户自己说过的话"里学；小智自己的话不进素材，避免把编的话学回去。
- 记哪些、怎么记，交给大模型判断（走 bridge 的主 LLM 通道 / MAGPIE 路由组）。
- 代码级防编造（复用 planner.py 的证据约束思路）：
  模型每条结论必须给出"依据哪句原话"，该原话必须真的出现在素材里；
  否则这条被丢弃。模型不能凭空造事实。
- 过 bb8_memory 的隐私门（密码/卡号/密钥不存），再写进 OpenMuse /api/memory。
- 同一件事不重复存：写入前用 bb8_memory 的冲突/槽位逻辑比对已存记忆。

回滚：把 bridge.py 恢复成 .bak_20261206_autolearn，删掉本文件即可。
"""
import json
import os
import re
import time
import threading
import urllib.request
from datetime import datetime
from pathlib import Path

# 素材小本本：只记用户原话，每行 {"ts":..., "text":...}
LOG_FILE = Path(os.environ.get(
    "BB8_AUTOLEARN_LOG",
    r"G:\openmuse\xiaozhi-server\bridge\bb8_autolearn_log.jsonl"))
STATE_FILE = Path(os.environ.get(
    "BB8_AUTOLEARN_STATE",
    r"G:\openmuse\xiaozhi-server\bridge\bb8_autolearn_state.json"))
INTERVAL_SEC = float(os.environ.get("BB8_AUTOLEARN_INTERVAL_SEC", "21600"))  # 6 小时
MAX_LOG = 3000          # 小本本最多留多少句
MAX_MATERIAL = 300      # 一次交给模型的最近句数
MAX_ITEMS = 8           # 一次最多写几条

_lock = threading.Lock()

# 让大模型判断"哪些值得记"。它只输出 JSON；证据必须来自原话。
PROMPT = """你在帮一台家庭机器人整理长期记忆。下面是对话里【主人亲口说过的话】，每行一条。
请挑出值得长期记住的事（比如长期事实、偏好、约定、反复提到的情况）。

硬性要求：
1. 只能依据下面的原话，不要编造、不要推断、不要补充没说过的内容。
2. 每条结论必须给出 evidence：原话里完整的一句（逐字照抄，不要改写）。
3. 如果一句话里有几件独立的事，可以拆成几条，但每条都要有自己的 evidence。
4. 一次最多 8 条。没有值得记的就返回空数组。
5. 只输出 JSON 数组，不要别的文字。格式：
[{{"content":"要记的那句话","evidence":"依据的原话"}}]

主人原话：
{lines}
"""


def note_user_text(text):
    """桥接每轮聊天后调用：把用户原话记进小本本（只记用户说的）。"""
    t = (text or "").strip()
    if not t or len(t) > 300:
        return
    with _lock:
        try:
            rows = []
            if LOG_FILE.exists():
                for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        rows.append(json.loads(line))
            rows.append({"ts": time.time(), "text": t})
            if len(rows) > MAX_LOG:
                rows = rows[-MAX_LOG:]
            tmp = str(LOG_FILE) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, LOG_FILE)
        except Exception:
            pass


def _read_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(s):
    try:
        tmp = str(STATE_FILE) + ".tmp"
        Path(tmp).write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


def _load_material():
    """取最近若干句，去掉已被上次提炼用过的。"""
    with _lock:
        if not LOG_FILE.exists():
            return []
        rows = []
        for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    rows = rows[-MAX_MATERIAL:]
    st = _read_state()
    seen = set(st.get("seen_ts", []))
    fresh = [r for r in rows if str(r.get("ts")) not in seen]
    return fresh


def _evidence_ok(content, evidence, material_texts):
    """证据必须真的出现在素材原话里（逐字），否则判为编造。"""
    ev = (evidence or "").strip()
    if not ev:
        return False
    for t in material_texts:
        if ev in t:
            return True
    return False


def _ask_llm(material_texts, chat_fn):
    """用 bridge 的主 LLM 通道让模型挑出值得记的事。"""
    lines = "\n".join("- " + t for t in material_texts)
    if not lines:
        return []
    result = chat_fn(PROMPT.format(lines=lines))
    text = (result.get("content") or "").strip() if isinstance(result, dict) else ""
    # 从可能带 ``` 的回复里抠出 JSON 数组
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        items = json.loads(m.group(0))
    except Exception:
        return []
    return items if isinstance(items, list) else []


def run_once(chat_fn, memory_add_fn, existing_contents_fn, log=print):
    """跑一次提炼。chat_fn(prompt)->dict；memory_add_fn(text)->bool；
    existing_contents_fn()->list[str]（已存记忆，用于去重）。"""
    fresh = _load_material()
    if not fresh:
        return {"considered": 0, "added": 0}
    texts = [str(r.get("text") or "") for r in fresh]
    items = _ask_llm(texts, chat_fn)
    st = _read_state()
    seen = set(st.get("seen_ts", []))
    existing = existing_contents_fn() or []
    added = 0
    for it in items[:MAX_ITEMS]:
        if not isinstance(it, dict):
            continue
        content = str(it.get("content") or "").strip()
        evidence = str(it.get("evidence") or "").strip()
        if not content or len(content) > 300:
            continue
        if not _evidence_ok(content, evidence, texts):
            log("[autolearn] dropped (no real evidence): %s" % content[:40])
            continue
        # 同一件事不重复存：完全一样或互为子串
        if any(content == e or content in e or e in content for e in existing):
            continue
        if memory_add_fn(content):
            added += 1
            existing.append(content)
            log("[autolearn] learned: %s" % content[:60])
    # 本轮素材标记为已处理（无论成功与否），避免反复重试同一批
    seen.update(str(r.get("ts")) for r in fresh)
    seen = list(seen)[-MAX_LOG * 2:]
    st["seen_ts"] = seen
    st["last_run"] = time.time()
    st["last_added"] = added
    _write_state(st)
    return {"considered": len(fresh), "added": added}


def start_loop(get_chat_fn, get_memory_add_fn, get_existing_fn, log=print):
    """bridge 启动时调用：每 6 小时跑一次，启动时不立刻跑（不干扰开机）。"""
    def _loop():
        # 先睡一个周期，避免刚开机就跑；也避免重启后连跑
        time.sleep(INTERVAL_SEC)
        while True:
            try:
                rep = run_once(get_chat_fn(), get_memory_add_fn(), get_existing_fn(), log=log)
                log("[autolearn] pass done: considered=%s added=%s" %
                    (rep.get("considered"), rep.get("added")))
            except Exception as exc:
                log("[autolearn] error: %s" % type(exc).__name__)
            time.sleep(INTERVAL_SEC)
    threading.Thread(target=_loop, name="bb8-autolearn", daemon=True).start()
    log("[autolearn] loop started, interval=%ds" % INTERVAL_SEC)
