# -*- coding: utf-8 -*-
"""事件记录：去重、节流、证据留档、上限。

三条硬上限（禁止无上限缓存/写盘）：
1. events.max_total（默认 100）——写到 100 条就停写，进程继续观察但只计数。
2. events.max_per_minute（默认 12）——频率上限。
3. 证据目录：文件数 + 总字节双上限，超了删最老的。

去重逻辑：
- 时间闸门：两次事件至少隔 min_interval_s
- 区域闸门：与上一条事件的 bbox IoU ≥ dedupe_iou 且发生在 dedupe_window_s 内 → 视为同一个动作的延续，不重复记
被闸门挡下的次数都会计数（suppressed_*），样本完整性和"是不是满屏事件"靠这些计数器判断。
"""
from __future__ import annotations

import json
import os
import time
from collections import deque
from datetime import datetime
from typing import Any, Deque, Dict, Optional, Tuple

from .frames import Frame
from .detector import Detection


def _iou(a: Optional[Tuple[float, float, float, float]],
         b: Optional[Tuple[float, float, float, float]]) -> float:
    if not a or not b:
        return 0.0
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    iw, ih = max(0.0, ix1 - ix0), max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
    area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


class EventRecorder:
    def __init__(self, cfg, logger) -> None:
        self.cfg = cfg
        self.log = logger
        self.base_dir = cfg.dir
        self.events_path = os.path.join(self.base_dir, "events.jsonl")
        self.evidence_dir = os.path.join(self.base_dir, cfg.evidence_subdir)
        os.makedirs(self.base_dir, exist_ok=True)
        if cfg.evidence:
            os.makedirs(self.evidence_dir, exist_ok=True)

        self.total = 0
        self._next_event_seq = self._scan_next_event_seq()
        self.suppressed_interval = 0
        self.suppressed_dedupe = 0
        self.suppressed_rate = 0
        self.full = False
        # D2：两条独立时钟。
        # _last_written_mono —— 最近一次"真正写盘"的事件时间，最小间隔闸门只认它；
        # _last_suppressed_mono —— 最近一次"被抑制"的时间，仅用于诊断，不参与闸门。
        self._clock = time.monotonic
        self._last_written_mono: Optional[float] = None
        self._last_suppressed_mono: Optional[float] = None
        self._last_written_ts: Optional[str] = None
        self._last_suppressed_ts: Optional[str] = None
        self._last_bbox: Optional[Tuple[float, float, float, float]] = None
        self._minute: Deque[float] = deque()
        self._pending_suppressed = 0
        self._last_prune = 0.0
        self.evidence_files = 0
        self.evidence_bytes = 0
        self._scan_evidence()

    # ---------- 对外 ----------
    def maybe_record(self, frame: Frame, det: Detection, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        now = self._clock()
        if not det.confirmed:
            return None
        if self.full:
            return None

        if self._last_written_mono is not None and (now - self._last_written_mono) < self.cfg.min_interval_s:
            self._note_suppressed(now)
            self.suppressed_interval += 1
            self._pending_suppressed += 1
            return None

        if (self._last_written_mono is not None
                and (now - self._last_written_mono) < self.cfg.dedupe_window_s
                and _iou(self._last_bbox, det.bbox) >= self.cfg.dedupe_iou):
            # D2：只记抑制时间，绝不刷新"已写事件"的闸门
            self._note_suppressed(now)
            self.suppressed_dedupe += 1
            self._pending_suppressed += 1
            return None

        while self._minute and (now - self._minute[0]) > 60.0:
            self._minute.popleft()
        if len(self._minute) >= self.cfg.max_per_minute:
            self._note_suppressed(now)
            self.suppressed_rate += 1
            self._pending_suppressed += 1
            return None

        event_id = "ev%04d" % self._next_event_seq
        wall = time.time()
        evidence_rel = None
        if self.cfg.evidence:
            evidence_rel = self._write_evidence(event_id, wall, frame)
            self._prune_evidence(now)

        gap_s = None if self._last_written_mono is None else round(now - self._last_written_mono, 2)
        event = {
            "event_id": event_id,
            "ts": datetime.fromtimestamp(wall).isoformat(timespec="milliseconds"),
            "ts_epoch": round(wall, 3),
            "seq": frame.seq,
            "age_ms": round(float(ctx.get("age_ms", 0.0)), 1),
            "ratio": det.ratio,
            "changed_cells": det.changed_cells,
            "total_cells": det.total_cells,
            "bbox": [round(v, 3) for v in det.bbox] if det.bbox else None,
            "fps": round(float(ctx.get("fps", 0.0)), 2),
            "source": frame.source,
            "bytes": frame.size,
            "evidence": evidence_rel,
            "gap_s": gap_s,
            "suppressed_since_last": self._pending_suppressed,
            "grid": [int(ctx.get("grid_w", 0)), int(ctx.get("grid_h", 0))],
        }
        self._append(event)
        self.total += 1
        self._next_event_seq += 1
        self._minute.append(now)
        self._last_written_mono = now
        self._last_written_ts = event["ts"]
        self._last_bbox = det.bbox
        self._pending_suppressed = 0

        if self.total >= self.cfg.max_total:
            self.full = True
            self.log.warning("事件样本已满 %d 条，停止记录（观察继续，仅计数）", self.cfg.max_total)
        return event

    def stats(self) -> Dict[str, Any]:
        return {
            "events_written": self.total,
            "sample_full": self.full,
            "suppressed_interval": self.suppressed_interval,
            "suppressed_dedupe": self.suppressed_dedupe,
            "suppressed_rate": self.suppressed_rate,
            "last_written_ts": self._last_written_ts,
            "last_suppressed_ts": self._last_suppressed_ts,
            "evidence_files": self.evidence_files,
            "evidence_bytes": self.evidence_bytes,
            "events_path": self.events_path.replace("\\", "/"),
        }

    # ---------- 内部 ----------
    def _note_suppressed(self, now_mono: float) -> None:
        self._last_suppressed_mono = now_mono
        self._last_suppressed_ts = datetime.fromtimestamp(time.time()).isoformat(timespec="milliseconds")

    def _append(self, event: Dict[str, Any]) -> None:
        line = json.dumps(event, ensure_ascii=False)
        with open(self.events_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()

    def _scan_next_event_seq(self) -> int:
        """从已有 events.jsonl 恢复下一个事件序号（不改写/清空历史文件）。

        兼容旧记录与坏行：只解析合法 JSON 里的字符串 event_id（ev<数字>），
        其余行跳过；新 ID 取已有最大序号 + 1，避免进程重启后从 ev0001 重复。
        只有明确确认文件不存在时才从 ev0001 开始；文件存在但读取失败必须
        失败关闭（抛出 OSError），禁止生成可能重复的 event_id。
        """
        max_seq = 0
        try:
            with open(self.events_path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(row, dict):
                        continue
                    eid = row.get("event_id")
                    if (isinstance(eid, str) and eid.startswith("ev")
                            and eid[2:].isascii() and eid[2:].isdigit()):
                        max_seq = max(max_seq, int(eid[2:]))
        except FileNotFoundError:
            return 1
        except OSError as exc:
            self.log.error("读取已有事件文件失败（%s）；无法恢复 event_id，失败关闭", exc)
            raise
        return max_seq + 1

    def _write_evidence(self, event_id: str, wall: float, frame: Frame) -> Optional[str]:
        name = "%s_%s.jpg" % (event_id, time.strftime("%Y%m%d_%H%M%S", time.localtime(wall)))
        path = os.path.join(self.evidence_dir, name)
        tmp = path + ".tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(frame.jpeg)
                f.flush()
            os.replace(tmp, path)
        except OSError as exc:
            self.log.error("证据写入失败 %s：%s", path, exc)
            try:
                os.remove(tmp)
            except OSError:
                pass
            return None
        self.evidence_files += 1
        self.evidence_bytes += frame.size
        return os.path.join(self.cfg.evidence_subdir, name).replace("\\", "/")

    def _scan_evidence(self) -> None:
        if not self.cfg.evidence or not os.path.isdir(self.evidence_dir):
            return
        files = [os.path.join(self.evidence_dir, n) for n in os.listdir(self.evidence_dir)
                 if n.lower().endswith(".jpg")]
        self.evidence_files = len(files)
        self.evidence_bytes = sum(os.path.getsize(p) for p in files if os.path.isfile(p))

    def _prune_evidence(self, now_mono: float) -> None:
        """文件数 / 总字节双上限，删最老的。最多每秒扫一次目录。"""
        if not self.cfg.evidence or (now_mono - self._last_prune) < 1.0:
            return
        self._last_prune = now_mono
        if self.evidence_files <= self.cfg.evidence_max_files and \
                self.evidence_bytes <= self.cfg.evidence_max_mb * 1024 * 1024:
            return
        entries = []
        for name in os.listdir(self.evidence_dir):
            if not name.lower().endswith(".jpg"):
                continue
            p = os.path.join(self.evidence_dir, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            entries.append((st.st_mtime, st.st_size, p))
        entries.sort()
        files = self.evidence_files
        total = self.evidence_bytes
        for _, size, path in entries:
            if files <= self.cfg.evidence_max_files and total <= self.cfg.evidence_max_mb * 1024 * 1024:
                break
            try:
                os.remove(path)
                files -= 1
                total -= size
            except OSError as exc:
                self.log.warning("证据清理失败 %s：%s", path, exc)
        self.evidence_files = max(0, files)
        self.evidence_bytes = max(0, total)
