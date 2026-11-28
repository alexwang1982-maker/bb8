# -*- coding: utf-8 -*-
"""Real /api/memory check: one explicit (voice-style) request -> one record.

Uses the LIVE OpenMuse API. The request text is the ASR wording observed in the
previous real acoustic+WebSocket run ("...请记住"), so this verifies the exact
payload shape that previously produced two records. No mock API and no robot
hardware action. Raw output is captured by shell redirection.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bridge"))
sys.path.insert(0, str(ROOT / "server"))

import bridge as bridge_module  # noqa: E402
import bb8_memory  # noqa: E402
from core.providers.memory.openmuse import openmuse as openmuse_module  # noqa: E402

lines: list[str] = []


def log(msg=""):
    text = str(msg)
    print(text, flush=True)
    lines.append(text)


def api_get():
    return bridge_module._req("GET", "/api/memory", timeout=10)


def tagged(payload, tag):
    return [x for x in payload if tag in str(x.get("content") or "")]


def main():
    tag = "BB8ONCE" + uuid.uuid4().hex[:6]
    asr_text = "%s 蓝色机器人喜欢喝牛奶请记住" % tag
    log("REAL SINGLE-WRITE MEMORY API VERIFICATION")
    log("time=%s api_base=%s" % (datetime.now().isoformat(), bridge_module.BASE))
    log("tag=%s" % tag)
    log("voice_asr_text=%s" % asr_text)

    baseline = api_get()
    log("baseline_count=%d tagged_before=%d" % (len(baseline), len(tagged(baseline, tag))))
    assert not tagged(baseline, tag), "tag collision in live memory store"

    created_id = None
    try:
        # 1) 统一提取：触发词整体消费，不残留“请/记住”。
        content = bridge_module.memory_write_request(asr_text)
        log("extracted_content=%s" % json.dumps(content, ensure_ascii=False))
        assert content == "%s 蓝色机器人喜欢喝牛奶" % tag, "wrong extracted content"
        assert "请" not in content and "记住" not in content, "trigger residue in content"

        # 2) 唯一写入口：bridge 发一次 POST。
        assert bridge_module.memory_add(content), "bridge write failed"
        after_bridge = api_get()
        entries = tagged(after_bridge, tag)
        log("after_bridge_count=%d tagged=%d" % (len(after_bridge), len(entries)))
        assert len(entries) == 1, "bridge did not write exactly one record"
        created_id = entries[0]["id"]
        log("PERSISTED id=%s category=%s created_at=%s content=%s" %
            (created_id, entries[0].get("category"), entries[0].get("created_at"),
             entries[0].get("content")))
        assert entries[0]["content"] == content, "persisted content differs"
        assert "请" not in entries[0]["content"] and "记住" not in entries[0]["content"]

        # 3) xiaozhi provider 在连接关闭时被调用，但不得二次写入。
        provider = openmuse_module.MemoryProvider({})
        msgs = [{"role": "user", "content": asr_text},
                {"role": "assistant", "content": "好，记住了。"}]
        before_provider = len(api_get())
        self_check = asyncio.run(provider.save_memory(msgs, "single-write-session"))
        after_provider = api_get()
        tagged_after = tagged(after_provider, tag)
        log("provider_save_memory_return=%s" % json.dumps(self_check, ensure_ascii=False))
        log("after_provider_count=%d tagged=%d" % (len(after_provider), len(tagged_after)))
        assert self_check is None, "provider.save_memory should be a no-op"
        assert len(after_provider) == before_provider, "provider wrote another record"
        assert len(tagged_after) == 1, "single request produced more than one record"
        log("RESULT single_request_one_record=PASS")

        # 4) 跨轮检索仍正常（真实 API 回读 + 共享检索策略）。
        query = "%s 蓝色机器人喜欢喝什么" % tag
        selection = bb8_memory.retrieve(after_provider, query, now=time.time())
        log("cross_turn_query=%s" % query)
        log("cross_turn_texts=%s" % json.dumps(selection.texts, ensure_ascii=False))
        assert content in selection.texts, "cross-turn retrieval lost the record"
        log("cross_turn_context=%s" % bb8_memory.format_context(selection).strip())
        provider_context = asyncio.run(provider.query_memory(query))
        log("provider_context=%s" % provider_context.strip().replace("\n", " | "))
        assert content in provider_context, "provider query did not inject the record"
        log("RESULT cross_turn_retrieval=PASS")
    finally:
        if created_id:
            result = bridge_module._req("DELETE", "/api/memory/" + created_id, timeout=10)
            log("CLEANUP deleted id=%s -> %s" %
                (created_id, json.dumps(result, ensure_ascii=False)))
        left = tagged(api_get(), tag)
        log("cleanup_remaining=%d leaked=%d" % (len(left), len(left)))
        assert not left, "single-write test memory leaked"
        log("RESULT cleanup=PASS")


if __name__ == "__main__":
    main()
