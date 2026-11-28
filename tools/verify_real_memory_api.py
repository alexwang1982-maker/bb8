# -*- coding: utf-8 -*-
"""Real OpenMuse /api/memory verification (no mocks, no device actions).

Writes tagged entries to the LIVE API, reads them back, exercises the real
bridge retrieval/handler chain, then deletes every entry it created.
"""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bridge"))

import bridge as bridge_module  # noqa: E402
import bb8_memory  # noqa: E402

lines = []


def log(msg=""):
    text = str(msg)
    print(text, flush=True)
    lines.append(text)


def main():
    tag = "BB8REAL" + uuid.uuid4().hex[:8]
    created = []
    log("REAL OPENMUSE MEMORY API VERIFICATION")
    log("time=%s api_base=%s" % (datetime.now().isoformat(), bridge_module.BASE))
    log("tag=%s" % tag)
    baseline = bridge_module._req("GET", "/api/memory", timeout=10)
    log("baseline_count=%d" % len(baseline))
    try:
        # 1) real write + persistence
        entries = [
            ("记忆验证%s：阿尔法387 的老婆叫佩姐" % tag, bb8_memory.CATEGORY_STABLE),
            ("记忆验证%s：蓝月亮喜欢喝茶" % tag, bb8_memory.CATEGORY_PREFERENCE),
        ]
        for content, category in entries:
            result = bridge_module._req(
                "POST", "/api/memory", {"content": content, "category": category}, timeout=10)
            log("POST %s -> %s" % (content, json.dumps(result, ensure_ascii=False)))
        # Undecidable conflict: two opposing writes in the same second so the
        # API returns identical timestamps and neither can be called newer.
        conflict = [
            "冲突验证%s：我喜欢喝咖啡" % tag,
            "冲突验证%s：我不喜欢喝咖啡" % tag,
        ]
        for content in conflict:
            result = bridge_module._req(
                "POST", "/api/memory",
                {"content": content, "category": bb8_memory.CATEGORY_PREFERENCE}, timeout=10)
            log("POST %s -> %s" % (content, json.dumps(result, ensure_ascii=False)))

        time.sleep(0.5)  # persistence visibility, not a mock
        after = bridge_module._req("GET", "/api/memory", timeout=10)
        log("after_write_count=%d" % len(after))
        by_content = {str(x.get("content") or ""): x for x in after}
        for content, _ in entries + [(c, "") for c in conflict]:
            item = by_content.get(content)
            assert item and item.get("id"), "not persisted: %s" % content
            created.append(item["id"])
            log("PERSISTED id=%s category=%s created_at=%s content=%s" %
                (item["id"], item.get("category"), item.get("created_at"), content))

        # 2) relevant injection / irrelevant filtering through the real API
        context = bridge_module.openmuse_memory_block("阿尔法387 的老婆叫什么")
        log("--- relevant query context ---")
        log(context)
        assert entries[0][0] in context, "relevant memory missing"
        assert entries[1][0] not in context, "irrelevant memory injected"
        log("RESULT relevant=PASS irrelevant_filter=PASS")

        # 3) undecidable conflict reaches the user through the real handler
        handler = object.__new__(bridge_module.Handler)
        handler._stream_started = False
        handler.sent = []
        handler._send_json = lambda obj, code=200: handler.sent.append(obj)
        handler._handle_chat({"messages": [{"role": "user", "content": "我喜欢喝咖啡吗"}],
                              "stream": False})
        answer = handler.sent[-1]["choices"][0]["message"]["content"]
        log("--- conflict clarification from real API ---")
        log(answer)
        assert "你想按哪一条" in answer, "conflict did not reach the user"
        assert "我喜欢喝咖啡" in answer and "我不喜欢喝咖啡" in answer
        log("RESULT conflict_clarification=PASS")

        # 4) cross-turn: a later unrelated query must not pull the earlier fact
        unrelated = bridge_module.openmuse_memory_block("今天天气怎么样")
        log("--- unrelated query context ---")
        log(reunrelated := unrelated if unrelated else "(empty)")
        assert entries[0][0] not in reunrelated, "cross-turn irrelevant injection"
        log("RESULT cross_turn_filter=PASS")
    finally:
        for mid in created:
            try:
                bridge_module._req("DELETE", "/api/memory/" + mid, timeout=10)
                log("CLEANUP deleted id=%s" % mid)
            except Exception as exc:
                log("CLEANUP FAILED id=%s err=%s" % (mid, exc))
        remaining = bridge_module._req("GET", "/api/memory", timeout=10)
        leaked = [x for x in remaining if tag in str(x.get("content") or "")]
        log("cleanup_remaining=%d leaked=%d" % (len(remaining), len(leaked)))
        assert not leaked, "test entries leaked into live memory store"


if __name__ == "__main__":
    main()
