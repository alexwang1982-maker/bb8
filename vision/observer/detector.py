# -*- coding: utf-8 -*-
"""画面变化检测。

做法：JPEG → 灰度 → 缩到 32×24 块均值 → 与参考帧逐块求绝对差。
优点：每帧成本 ~0.1ms 级；不需要模型；对 320×240/4fps 这种流足够。
缺点：分不清"是什么"，只知道"哪里变了"——这正是 P1 的边界，理解留给 P2。

事件触发是"边沿触发 + 静默重臂"：
- 连续 min_consecutive 帧超过阈值 → 触发一次事件
- 触发后必须连续 quiet_frames 帧低于阈值，才会重新允许触发
这样一个人走过镜头只报一次，不会每帧都报。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np


@dataclass
class Detection:
    ratio: float                      # 变化块占比 0-1
    changed_cells: int
    total_cells: int
    bbox: Optional[Tuple[float, float, float, float]]   # 归一化 x0,y0,x1,y1
    over_threshold: bool
    confirmed: bool                   # 本次是否"产生一个事件候选"
    warmup: bool
    consecutive: int
    rebasing: bool = False            # 本次是否处于"场景变更重基"状态


class ChangeDetector:
    def __init__(self, grid_w: int, grid_h: int, pixel_diff_threshold: int,
                 frame_change_ratio: float,
                 min_consecutive: int, quiet_frames: int,
                 reference_decay: float, warmup_frames: int,
                 max_above_frames: int = 30, rebase_decay: float = 0.25) -> None:
        self.grid_w = int(grid_w)
        self.grid_h = int(grid_h)
        self.pixel_diff_threshold = float(pixel_diff_threshold)
        self.frame_change_ratio = float(frame_change_ratio)
        self.min_consecutive = int(min_consecutive)
        self.quiet_frames = int(quiet_frames)
        self.reference_decay = float(reference_decay)
        self.warmup_frames = int(warmup_frames)
        self.max_above_frames = int(max_above_frames)
        self.rebase_decay = float(rebase_decay)
        if self.max_above_frames <= self.min_consecutive:
            # 重基分支在进入确认分支之前执行；相等会在第 min_consecutive 帧
            # 先进入重基并把事件吃掉。构造时直接拒绝，不依赖配置文件校验。
            raise ValueError("max_above_frames 必须大于 min_consecutive，"
                             "否则事件永远无法确认")

        self._ref: Optional[np.ndarray] = None
        self.frames_total = 0
        self._above = 0
        self._below = 0
        self._armed = True
        self._rebasing = False
        self.confirmed_total = 0
        self.scene_rebase_total = 0

    # ---------- 生命周期 ----------
    def reset(self) -> None:
        self._ref = None
        self.frames_total = 0
        self._above = 0
        self._below = 0
        self._armed = True
        self._rebasing = False

    @property
    def has_reference(self) -> bool:
        return self._ref is not None

    @property
    def rebasing(self) -> bool:
        return self._rebasing

    # ---------- 主入口 ----------
    def update(self, grid: np.ndarray) -> Detection:
        if grid.shape != (self.grid_h, self.grid_w):
            raise ValueError("grid 形状 %r 与配置 %dx%d 不符"
                             % (grid.shape, self.grid_w, self.grid_h))
        self.frames_total += 1

        # 预热期：直接用当前帧建立参考，不报事件
        if self._ref is None:
            self._ref = grid.astype(np.float32, copy=True)
            return Detection(0.0, 0, self._total_cells(), None, False, False,
                             True, 0)
        if self.frames_total <= self.warmup_frames:
            self._ref = (1.0 - self.reference_decay) * self._ref + self.reference_decay * grid
            return Detection(0.0, 0, self._total_cells(), None, False, False,
                             True, 0)

        diff = np.abs(grid - self._ref)
        mask = diff > self.pixel_diff_threshold
        changed = int(mask.sum())
        total = self._total_cells()
        ratio = changed / float(total) if total else 0.0
        over = ratio >= self.frame_change_ratio
        bbox = self._bbox(mask) if changed else None

        confirmed = False
        if over:
            self._above += 1
            self._below = 0
            if self._above >= self.max_above_frames:
                # 持续变化（开灯、镜头被挪、长时间有人走动）：
                # 判为场景变更，进入重基。重基期间既不确认事件，也不允许重新武装，
                # 参考帧按 rebase_decay 向当前画面收敛；收敛到阈值以下后，
                # 由下面的 else 分支正常计数并重新武装。
                # 这样既不会永久锁死，也不会对"同一场持续变化"反复造事件。
                if not self._rebasing:
                    self._rebasing = True
                    self.scene_rebase_total += 1
                self._armed = False
                self._ref = (1.0 - self.rebase_decay) * self._ref + self.rebase_decay * grid
                self._above = self.max_above_frames   # 有界，不无限增长
                return Detection(ratio=round(ratio, 4), changed_cells=changed, total_cells=total,
                                 bbox=bbox, over_threshold=True, confirmed=False,
                                 warmup=False, consecutive=self._above, rebasing=True)
            if self._above >= self.min_consecutive and self._armed:
                confirmed = True
                self._armed = False
                self._above = 0
                self.confirmed_total += 1
        else:
            self._rebasing = False
            self._below += 1
            self._above = 0
            if not self._armed and self._below >= self.quiet_frames:
                self._armed = True
            # 平静时缓慢吸收环境光变化；变化中不更新参考，避免把动作"学"进去
            self._ref = (1.0 - self.reference_decay) * self._ref + self.reference_decay * grid

        return Detection(ratio=round(ratio, 4), changed_cells=changed, total_cells=total,
                         bbox=bbox, over_threshold=over, confirmed=confirmed,
                         warmup=False, consecutive=self._above, rebasing=self._rebasing)

    # ---------- 工具 ----------
    def _total_cells(self) -> int:
        return self.grid_w * self.grid_h

    def _bbox(self, mask: np.ndarray) -> Optional[Tuple[float, float, float, float]]:
        rows = np.where(mask.any(axis=1))[0]
        cols = np.where(mask.any(axis=0))[0]
        if rows.size == 0 or cols.size == 0:
            return None
        x0 = float(cols[0]) / self.grid_w
        x1 = float(cols[-1] + 1) / self.grid_w
        y0 = float(rows[0]) / self.grid_h
        y1 = float(rows[-1] + 1) / self.grid_h
        return (round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3))
