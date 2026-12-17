# -*- coding: utf-8 -*-
"""帧模型与有界环形缓冲。

上限是硬约束：
- 帧数上限 buffer.max_frames（默认 8）
- 字节上限 buffer.max_bytes（默认 4 MiB）
- 单帧超过 camera.max_frame_bytes 直接丢弃并计数，不进入缓冲
任何情况下内存里的帧总量都不会超过 max_bytes。
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional


@dataclass(frozen=True)
class Frame:
    seq: int                 # 全局递增序号（从 1 开始）
    jpeg: bytes              # 原始 JPEG 字节（不重编码，保证就是摄像头给的那一帧）
    ts_mono: float           # 到达时的单调时钟
    ts_wall: float           # 到达时的墙钟（写事件用）
    source: str              # "stream" / "replay"

    @property
    def size(self) -> int:
        return len(self.jpeg)

    def age_ms(self, now_mono: Optional[float] = None) -> float:
        now = time.monotonic() if now_mono is None else now_mono
        return (now - self.ts_mono) * 1000.0


class RingBuffer:
    """定长 + 定字节的环形缓冲。满了就丢最老的，不扩容。"""

    def __init__(self, max_frames: int, max_bytes: int) -> None:
        if max_frames < 1:
            raise ValueError("max_frames 必须 >= 1")
        if max_bytes < 1:
            raise ValueError("max_bytes 必须 >= 1")
        self.max_frames = int(max_frames)
        self.max_bytes = int(max_bytes)
        self._q: Deque[Frame] = deque()
        self._bytes = 0
        self.frames_in = 0
        self.evicted = 0
        self.rejected_oversize = 0
        self.max_seen_bytes = 0

    # ---- 写入 ----
    def push(self, frame: Frame) -> int:
        """放入一帧，返回被挤出的帧数。单帧超上限则拒收。"""
        if frame.size > self.max_bytes:
            self.rejected_oversize += 1
            return 0
        self._q.append(frame)
        self._bytes += frame.size
        self.frames_in += 1
        self.max_seen_bytes = max(self.max_seen_bytes, self._bytes)
        evicted = 0
        while len(self._q) > self.max_frames or self._bytes > self.max_bytes:
            old = self._q.popleft()
            self._bytes -= old.size
            evicted += 1
            self.evicted += 1
        return evicted

    # ---- 读取 ----
    def latest(self) -> Optional[Frame]:
        return self._q[-1] if self._q else None

    def snapshot(self) -> List[Frame]:
        return list(self._q)

    def __len__(self) -> int:
        return len(self._q)

    @property
    def bytes(self) -> int:
        return self._bytes

    def stats(self) -> Dict[str, int]:
        return {
            "frames_in": self.frames_in,
            "frames_held": len(self._q),
            "bytes_held": self._bytes,
            "max_seen_bytes": self.max_seen_bytes,
            "evicted": self.evicted,
            "rejected_oversize": self.rejected_oversize,
            "max_frames": self.max_frames,
            "max_bytes": self.max_bytes,
        }

    def clear(self) -> None:
        self._q.clear()
        self._bytes = 0
