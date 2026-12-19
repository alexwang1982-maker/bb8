# -*- coding: utf-8 -*-
"""观察器主循环。

只做四件事：拉帧 → 入环形缓冲 → 变化检测 → 写事件。
不做：抓 /capture、调视觉模型、语音、舵机/电机、改 bridge、写设备。

退出码：
  0  正常停止（信号 / 到达 max_seconds / 回放结束）
  2  配置错误
  3  摄像头不可用（重连次数或连续 stall 超限）
  4  内部错误（解码器缺失、写盘失败等不可恢复）
  5  已有实例在跑（单实例锁被占）
"""
from __future__ import annotations

import json
import logging
import os
import signal
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, Optional

from . import OBSERVER_VERSION
from .config import Config
from .detector import ChangeDetector
from .events import EventRecorder
from .frames import Frame, RingBuffer
from .imaging import ImagingError, backend, decode_gray, to_grid
from .instance import InstanceBusy, InstanceLock
from .mjpeg import (ConnectFailed, FrameTooLarge, HeaderFailed, MjpegClient,
                    ProtocolError, StreamError, StreamStalled)
from .replay import ReplaySource
from .supervisor import ReconnectPolicy, SupervisorState
from .camera_gate import CLEAR, GateDenied, GateError, get_camera_gate
from .latest_frame_io import LatestFramePublisher

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_CAMERA = 3
EXIT_INTERNAL = 4
EXIT_LOCKED = 5

_FPS_WINDOW = 20


class Observer:
    def __init__(self, cfg: Config, logger: logging.Logger,
                 replay: Optional[ReplaySource] = None) -> None:
        self.cfg = cfg
        self.log = logger
        self.replay = replay
        self.data_dir = cfg.events.dir
        self.lock_path = os.path.join(self.data_dir, "observer.lock")
        self.status_path = cfg.runtime.status_file
        self.stop_path = cfg.runtime.stop_file
        self._lock: Optional[InstanceLock] = None
        self._client: Optional[MjpegClient] = None
        self._stop = threading.Event()
        self._started_mono = 0.0
        self._started_wall = 0.0
        self._last_status_mono = 0.0
        self._last_status: Dict[str, Any] = {}
        self._frame_times: Deque[float] = deque(maxlen=_FPS_WINDOW)
        self._seq = 0
        self._fatal_reason = ""
        self._publisher: Optional[LatestFramePublisher] = None

        self.buffer = RingBuffer(cfg.buffer.max_frames, cfg.buffer.max_bytes)
        d = cfg.detector
        self.detector = ChangeDetector(
            grid_w=d.grid_w, grid_h=d.grid_h,
            pixel_diff_threshold=d.pixel_diff_threshold,
            frame_change_ratio=d.frame_change_ratio,
            min_consecutive=d.min_consecutive, quiet_frames=d.quiet_frames,
            reference_decay=d.reference_decay, warmup_frames=d.warmup_frames,
            max_above_frames=d.max_above_frames, rebase_decay=d.rebase_decay,
        )
        self.recorder = EventRecorder(cfg.events, logger)
        self.policy = ReconnectPolicy(
            max_attempts=cfg.reconnect.max_attempts,
            backoff_initial_s=cfg.reconnect.backoff_initial_s,
            backoff_max_s=cfg.reconnect.backoff_max_s,
            backoff_jitter=cfg.reconnect.backoff_jitter,
            max_consecutive_stalls=cfg.reconnect.max_consecutive_stalls,
        )
        self.stats = SupervisorState()

    # ---------------------------------------------------------------- 生命周期
    def setup(self) -> None:
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(os.path.dirname(self.status_path), exist_ok=True)
        try:
            if os.path.exists(self.stop_path):
                os.remove(self.stop_path)
        except OSError as exc:
            self.log.warning("清理旧 stop 标记失败：%s", exc)
        try:
            backend_name = backend()
        except ImagingError as exc:
            self._fatal_reason = str(exc)
            raise
        self._lock = InstanceLock(self.lock_path)
        try:
            self._lock.acquire({"version": OBSERVER_VERSION, "mode": "replay" if self.replay else "stream"})
        except InstanceBusy:
            raise
        self._started_mono = time.monotonic()
        self._started_wall = time.time()
        self.log.info("观察器启动 mode=%s pid=%d decoder=%s stream=%s",
                      "replay" if self.replay else "stream", os.getpid(), backend_name,
                      "-" if self.replay else self.cfg.camera.url)
        self.log.info("上限：buffer=%d帧/%d字节 events=%d条 证据=%d文件/%dMB 重连=%d次",
                      self.cfg.buffer.max_frames, self.cfg.buffer.max_bytes,
                      self.cfg.events.max_total, self.cfg.events.evidence_max_files,
                      self.cfg.events.evidence_max_mb, self.cfg.reconnect.max_attempts)
        if self.cfg.share.enabled and self.replay is None:
            try:
                self._publisher = LatestFramePublisher(self.cfg.share.file, logger=self.log)
                self._publisher.start()
                self.log.info("共享帧发布已启动：%s", self.cfg.share.file)
            except Exception as exc:
                self._publisher = None
                self.log.warning("共享帧发布启动失败（采集继续）：%s", exc)

    def stop(self, reason: str = "signal") -> None:
        if not self._stop.is_set():
            self._fatal_reason = self._fatal_reason or reason
            self._stop.set()

    def close(self) -> None:
        if self._publisher is not None:
            pub = self._publisher
            try:
                clean = pub.close()
                if not clean:
                    self.log.warning("共享帧发布线程超时未退出；关闭未完成")
            except Exception as exc:
                self.log.warning("共享帧发布关闭异常：%s", exc)
                clean = False
            if clean:
                self._publisher = None
        self._disconnect("shutdown")
        try:
            self._write_status(state="stopped")
        except Exception:
            pass
        if self._lock is not None:
            self._lock.release()
            self._lock = None
        self.buffer.clear()

    # ---------------------------------------------------------------- 主循环
    def run(self) -> int:
        if self.replay is not None:
            return self._run_replay()
        return self._run_stream()

    def _run_replay(self) -> int:
        assert self.replay is not None
        self.log.warning("OFFLINE REPLAY：帧来自磁盘样本，不是真实摄像头测试")
        total = len(self.replay)
        i = 0
        while not self._stop.is_set():
            if self._stop_flag():
                self.log.info("检测到停止标记，回放提前结束")
                break
            frame = self.replay.next_frame()
            if frame is None:
                self.log.info("回放结束，共 %d 帧", total)
                self._write_status(state="replay_done")
                return EXIT_OK
            i += 1
            self.stats.mark_frame(time.monotonic())
            self._handle_frame(frame)
            if self.replay.interval_s > 0 and self._sleep(self.replay.interval_s):
                break
            if self.cfg.runtime.max_seconds and (time.monotonic() - self._started_mono) >= self.cfg.runtime.max_seconds:
                break
        self._write_status(state="stopped")
        return EXIT_OK

    def _run_stream(self) -> int:
        # attempt 只在"成功收到一帧"后清零，因此任何形式的连续失败（连不上、
        # 连上即断、读到脏数据）都会累计，并在 max_attempts 次后退出。
        attempt = 0
        consecutive_corrupt = 0
        while not self._stop.is_set():
            if self._stop_flag():
                self.log.info("检测到停止标记 %s，正常退出", self.stop_path)
                break
            if self.cfg.runtime.max_seconds and \
                    (time.monotonic() - self._started_mono) >= self.cfg.runtime.max_seconds:
                self.log.info("到达 max_seconds=%s，正常退出", self.cfg.runtime.max_seconds)
                return EXIT_OK

            if self._client is None:
                try:
                    self._connect()
                except StreamError as exc:
                    attempt += 1
                    self.stats.mark_reconnect(time.monotonic(), str(exc))
                    delay = self.policy.delay(attempt)
                    if delay is None:
                        self._fatal_reason = "重连达到上限 %d 次：%s" % (self.policy.max_attempts, exc)
                        self.log.error(self._fatal_reason)
                        return EXIT_CAMERA
                    self.log.warning("连接失败（第 %d/%d 次）：%s；%.1fs 后重试",
                                     attempt, self.policy.max_attempts, exc, delay)
                    if self._sleep(delay):
                        break
                    continue

            try:
                jpeg = self._client.read_frame()  # type: ignore[union-attr]
            except FrameTooLarge as exc:
                self.stats.frames_corrupt += 1
                consecutive_corrupt += 1
                self.log.warning("丢掉一个超大/脏帧（连续 %d）：%s", consecutive_corrupt, exc)
                if consecutive_corrupt >= 10:
                    self._fatal_reason = "连续 %d 个脏帧，流内容不可信" % consecutive_corrupt
                    self.log.error(self._fatal_reason)
                    return EXIT_CAMERA
                continue
            except StreamStalled as exc:
                self.stats.mark_stall()
                self.log.warning("看门狗：%s", exc)
                self._disconnect("stall")
                if self.stats.consecutive_stalls >= self.policy.max_consecutive_stalls:
                    self._fatal_reason = "连续 stall %d 次，判定摄像头不可用" % self.stats.consecutive_stalls
                    self.log.error(self._fatal_reason)
                    return EXIT_CAMERA
                continue
            except (ProtocolError, ConnectFailed, HeaderFailed) as exc:
                attempt += 1
                self.stats.mark_reconnect(time.monotonic(), str(exc))
                self._disconnect("error")
                delay = self.policy.delay(attempt)
                if delay is None:
                    self._fatal_reason = "流反复中断，达到重连上限 %d 次：%s" % (self.policy.max_attempts, exc)
                    self.log.error(self._fatal_reason)
                    return EXIT_CAMERA
                self.log.warning("流断开（第 %d/%d 次）：%s；%.1fs 后重连",
                                 attempt, self.policy.max_attempts, exc, delay)
                if self._sleep(delay):
                    break
                continue

            now = time.monotonic()
            self.stats.mark_frame(now)
            if attempt or consecutive_corrupt:
                self.log.info("流已恢复（累计重连 %d 次，累计脏帧 %d）",
                              self.stats.reconnects, self.stats.frames_corrupt)
                attempt = 0
                consecutive_corrupt = 0
            self._seq += 1
            self._handle_frame(Frame(seq=self._seq, jpeg=jpeg, ts_mono=now,
                                     ts_wall=time.time(), source="stream"))
        return EXIT_OK

    # ---------------------------------------------------------------- 单帧流水线
    def _handle_frame(self, frame: Frame) -> None:
        d = self.cfg.detector
        t0 = time.perf_counter()
        try:
            gray = decode_gray(frame.jpeg)
            grid = to_grid(gray, d.grid_w, d.grid_h)
        except ImagingError as exc:
            self.stats.decode_errors += 1
            self.log.error("解码失败（seq=%d,%dB）：%s", frame.seq, frame.size, exc)
            if self.stats.decode_errors >= 20:
                self._fatal_reason = "解码连续失败，疑似流内容不是 JPEG"
                self._stop.set()
            return
        decode_ms = (time.perf_counter() - t0) * 1000.0

        if self._publisher is not None:
            try:
                self._publisher.publish(
                    seq=frame.seq, jpeg=frame.jpeg, ts_wall=frame.ts_wall,
                    width=int(gray.shape[1]), height=int(gray.shape[0]))
            except Exception as exc:
                self.log.warning("共享帧发布入队失败（seq=%d）：%s", frame.seq, exc)

        self.buffer.push(frame)
        self._frame_times.append(frame.ts_mono)
        fps = self._fps()
        self.stats.processed += 1

        if not d.enabled:
            self.log.debug("frame seq=%d %dB decode=%.2fms（检测已关闭）",
                           frame.seq, frame.size, decode_ms)
            self._maybe_write_status()
            return

        det = self.detector.update(grid)
        age_ms = frame.age_ms()
        event = self.recorder.maybe_record(frame, det, {
            "age_ms": age_ms, "fps": fps,
            "grid_w": d.grid_w, "grid_h": d.grid_h,
        })
        if event:
            self.stats.events_seen += 1
            self.log.info("事件 %s seq=%d age=%.0fms ratio=%.3f bbox=%s 证据=%s",
                          event["event_id"], event["seq"], event["age_ms"],
                          event["ratio"], event["bbox"], event.get("evidence"))

        self.log.debug("frame seq=%d %dB decode=%.2fms ratio=%.3f over=%s fps=%.2f",
                       frame.seq, frame.size, decode_ms, det.ratio, det.over_threshold, fps)

        self._maybe_write_status()

    def _maybe_write_status(self) -> None:
        now = time.monotonic()
        if (now - self._last_status_mono) >= self.cfg.runtime.status_interval_s:
            self._write_status(state="running")

    # ---------------------------------------------------------------- 连接
    def _connect(self) -> None:
        """L1 连接租约：只在建连握手期间持 Gate，拉流期间不持锁。

        门禁失败统一转成 StreamError，由 _run_stream 的重连策略处理；
        正常路径在 finally 中由本线程释放。ReleaseMutex 返回 False 时
        GateLease.release() 只表示“已尝试释放并关闭句柄”，不代表锁已释放；
        本次连接不得交给 Observer，必须立即关闭并 fail-closed。
        """
        c = self.cfg.camera
        gate = get_camera_gate()
        try:
            lease = gate.acquire(lease_type="L1-connect")
        except (GateDenied, GateError) as exc:
            raise StreamError("camera gate 拒绝连接：%s" % exc) from exc
        client = None
        try:
            if lease.fault_state != CLEAR:  # 防御性复核，理论 acquire 已保证
                raise StreamError("camera gate fault_state=%s" % lease.fault_state)
            client = MjpegClient(c.host, c.port, c.path,
                                 connect_timeout_s=c.connect_timeout_s,
                                 read_timeout_s=c.read_timeout_s,
                                 max_frame_bytes=c.max_frame_bytes,
                                 stall_timeout_s=c.stall_timeout_s,
                                 min_frame_bytes=c.min_frame_bytes)
            client.open()
        finally:
            released = lease.release()
        if not released:
            # CloseHandle 不等于 ReleaseMutex；release() 返回 False 表示所有权
            # 未能归还，不得把本次连接交给 Observer，也不得继续拉流。
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
            raise StreamError("camera gate ReleaseMutex 失败；fail-closed，不使用本次连接")
        self._client = client
        self.stats.mark_connected(time.monotonic())
        self.log.info("已连上 %s（Content-Type=%s）", c.url,
                      client.headers.get("content-type", "?"))

    def _disconnect(self, reason: str) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        client.close()
        self.log.info("断开流（%s）", reason)

    # ---------------------------------------------------------------- 状态
    def _fps(self) -> float:
        if len(self._frame_times) < 2:
            return 0.0
        span = self._frame_times[-1] - self._frame_times[0]
        return 0.0 if span <= 0 else (len(self._frame_times) - 1) / span

    def _write_status(self, state: str) -> None:
        now = time.monotonic()
        self._last_status_mono = now
        last = self.buffer.latest()
        status: Dict[str, Any] = {
            "state": state,
            "version": OBSERVER_VERSION,
            "pid": os.getpid(),
            "mode": "replay" if self.replay else "stream",
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self._started_wall or time.time())),
            "uptime_s": round(now - self._started_mono, 1) if self._started_mono else 0.0,
            "stream": None if self.replay else {
                "host": self.cfg.camera.host, "port": self.cfg.camera.port,
                "path": self.cfg.camera.path, "connected": self._client is not None,
            },
            "frames": {
                "total": self.stats.frames_total,
                "processed": self.stats.processed,
                "corrupt": self.stats.frames_corrupt,
                "decode_errors": self.stats.decode_errors,
                # 回放是瞬间读完的，算 fps 没有意义，必须是 null 而不是编一个数
                "fps_recent": None if self.replay else round(self._fps(), 2),
                "last_age_ms": round(last.age_ms(now), 1) if last else None,
            },
            "buffer": self.buffer.stats(),
            "detector": {
                "grid": [self.cfg.detector.grid_w, self.cfg.detector.grid_h],
                "frames_total": self.detector.frames_total,
                "confirmed_total": self.detector.confirmed_total,
                "scene_rebase_total": self.detector.scene_rebase_total,
                "rebasing": self.detector.rebasing,
                "has_reference": self.detector.has_reference,
            },
            "events": self.recorder.stats(),
            "reconnect": {
                "reconnects": self.stats.reconnects,
                "stalls": self.stats.stalls,
                "last_error": self.stats.last_error,
            },
            "resource": self._resource_stats(),
        }
        self._last_status = status
        tmp = self.status_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(status, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.status_path)
        except OSError as exc:
            self.log.warning("状态文件写入失败：%s", exc)
        self.log.info("状态：frames=%d fps=%s events=%d/%d buf=%dB 重连=%d 停流=%d",
                      status["frames"]["total"],
                      "n/a" if status["frames"]["fps_recent"] is None else "%.2f" % status["frames"]["fps_recent"],
                      status["events"]["events_written"], self.cfg.events.max_total,
                      status["buffer"]["bytes_held"], status["reconnect"]["reconnects"],
                      status["reconnect"]["stalls"])

    def _resource_stats(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        try:
            import psutil  # type: ignore
            p = psutil.Process(os.getpid())
            out["cpu_pct"] = p.cpu_percent(interval=None)
            out["rss_mb"] = round(p.memory_info().rss / 1024 / 1024, 1)
        except Exception:
            out["cpu_pct"] = None
            out["rss_mb"] = None
        return out

    def status(self) -> Dict[str, Any]:
        return self._last_status

    # ---------------------------------------------------------------- 工具
    def _sleep(self, seconds: float) -> bool:
        """可被 stop / 停止标记打断的 sleep；返回 True 表示该停了。"""
        end = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < end:
            if self._stop_flag():
                return True
            if self._stop.wait(min(0.2, max(0.0, end - time.monotonic()))):
                return True
        return self._stop.is_set() or self._stop_flag()

    def _stop_flag(self) -> bool:
        if self._stop.is_set():
            return True
        try:
            return os.path.exists(self.stop_path)
        except OSError:
            return False

    @property
    def fatal_reason(self) -> str:
        return self._fatal_reason


def install_signal_handlers(observer: Observer, logger: logging.Logger) -> None:
    def _handler(signum, _frame):
        try:
            name = signal.Signals(signum).name
        except Exception:
            name = str(signum)
        logger.info("收到信号 %s，准备停止", name)
        observer.stop("signal:%s" % name)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handler)
        except (OSError, ValueError):
            continue
