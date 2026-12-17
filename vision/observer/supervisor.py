# -*- coding: utf-8 -*-
"""重连策略与运行计数。

原则：**不无限重连**。
- 最多 reconnect.max_attempts 次（默认 20）
- 指数退避 1s → 2s → 4s … 封顶 backoff_max_s（默认 30s），带 ±jitter
- 连续 stall（连上了但没帧）超过 max_consecutive_stalls 次 → 直接判失败退出

这样摄像头真挂了，进程会在有限时间内退出并留下明确原因，不会在后台空转一辈子。
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ReconnectPolicy:
    max_attempts: int = 20
    backoff_initial_s: float = 1.0
    backoff_max_s: float = 30.0
    backoff_jitter: float = 0.2
    max_consecutive_stalls: int = 5

    def delay(self, attempt: int) -> Optional[float]:
        """第 attempt 次（1 起）重连前的等待秒数；attempt 超限返回 None。"""
        if attempt < 1:
            attempt = 1
        if attempt > self.max_attempts:
            return None
        raw = self.backoff_initial_s * (2 ** (attempt - 1))
        raw = min(raw, self.backoff_max_s)
        if self.backoff_jitter > 0:
            raw *= 1.0 + random.uniform(-self.backoff_jitter, self.backoff_jitter)
        return max(0.05, raw)


@dataclass
class SupervisorState:
    reconnects: int = 0
    reconnect_attempts: int = 0
    stalls: int = 0
    consecutive_stalls: int = 0
    frames_total: int = 0
    frames_corrupt: int = 0
    decode_errors: int = 0
    processed: int = 0
    last_error: str = ""
    last_error_at: float = 0.0
    last_connect_at: float = 0.0
    last_frame_at: float = 0.0
    exit_reason: str = ""
    events_seen: int = 0
    frame_intervals: list = field(default_factory=list)

    def mark_frame(self, now_mono: float) -> None:
        self.frames_total += 1
        self.last_frame_at = now_mono
        self.consecutive_stalls = 0

    def mark_reconnect(self, now_mono: float, error: str) -> None:
        self.reconnects += 1
        self.reconnect_attempts += 1
        self.last_error = error
        self.last_error_at = now_mono

    def mark_connected(self, now_mono: float) -> None:
        self.last_connect_at = now_mono

    def mark_stall(self) -> None:
        self.stalls += 1
        self.consecutive_stalls += 1
