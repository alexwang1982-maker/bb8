# -*- coding: utf-8 -*-
"""离线回放源（只用于单元测试 / 验证流水线）。

**不是摄像头测试**：帧来自磁盘上的样本图片，事件里 source 字段固定为 "replay"，
启动日志会打印 OFFLINE REPLAY 横幅。任何把回放结果说成"真机验证"的做法都是错的。
"""
from __future__ import annotations

import os
from typing import List, Optional

from .frames import Frame


class ReplayError(RuntimeError):
    pass


def list_frames(directory: str) -> List[str]:
    if not os.path.isdir(directory):
        raise ReplayError("回放目录不存在：%s" % directory)
    names = [n for n in sorted(os.listdir(directory)) if n.lower().endswith((".jpg", ".jpeg"))]
    if not names:
        raise ReplayError("回放目录里没有 jpg：%s" % directory)
    return [os.path.join(directory, n) for n in names]


class ReplaySource:
    """按名字顺序回放一个目录里的 JPEG。不循环、不联网。"""

    def __init__(self, directory: str, interval_s: float = 0.0) -> None:
        self.paths = list_frames(directory)
        self.interval_s = max(0.0, float(interval_s))
        self._i = 0
        self._seq = 0

    def __len__(self) -> int:
        return len(self.paths)

    def next_frame(self) -> Optional[Frame]:
        if self._i >= len(self.paths):
            return None
        path = self.paths[self._i]
        self._i += 1
        self._seq += 1
        with open(path, "rb") as f:
            data = f.read()
        import time
        now_mono = time.monotonic()
        return Frame(seq=self._seq, jpeg=data, ts_mono=now_mono,
                     ts_wall=time.time(), source="replay")
