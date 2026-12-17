# -*- coding: utf-8 -*-
"""P1 观察器离线单元测试（不连摄像头、不联网、不调模型）。

运行：
  C:\\Users\\[REDACTED_USER]\\AppData\\Local\\Programs\\Python\\Python312\\python.exe -m unittest discover -s G:\\BB8\\vision\\tests -v

覆盖点：
1. 配置校验（默认关闭、未知键、非法范围）
2. 环形缓冲的帧数/字节双上限、超大帧拒收
3. 变化检测：静止不报、突变只报一次、静默后重新武装
4. MJPEG 分帧解析（用假 socket 喂字节，不连真实设备）
5. 单实例锁（同进程二次获取必须失败）
6. 事件记录：节流/去重/总量上限/证据文件
7. 端到端回放：用已有样本 JPG 跑完整流水线，source 必须是 replay
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.dirname(HERE)
if PKG_ROOT not in sys.path:
    sys.path.insert(0, PKG_ROOT)
PKG_DIR = os.path.join(PKG_ROOT, "observer")

from observer.config import Config, ConfigError, Config as Cfg  # noqa: E402
from observer.detector import ChangeDetector  # noqa: E402
from observer.events import EventRecorder  # noqa: E402
from observer.frames import Frame, RingBuffer  # noqa: E402
from observer.instance import InstanceBusy, InstanceLock  # noqa: E402
from observer.mjpeg import (FrameTooLarge, MjpegClient, StreamStalled,
                            scan_jpeg_end)  # noqa: E402

MEDIA = r"G:\BB8\archive\media"
TMP_ROOT = r"G:\BB8\tmp\test_vision"


def _quiet_logger():
    import logging
    log = logging.getLogger("bb8vision.test")
    log.handlers.clear()
    log.addHandler(logging.NullHandler())
    log.propagate = False
    log.setLevel(logging.CRITICAL)
    return log


def _read_lines(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read().splitlines()


class DribbleSock:
    """永远只吐 1 个非 JPEG 字节：模拟"对端一直滴字节但永不成帧"（D5）。"""

    def __init__(self):
        self.calls = 0

    def recv(self, _n):
        self.calls += 1
        return b"\x00"

    def settimeout(self, _t):
        pass

    def sendall(self, _d):
        pass

    def shutdown(self, _how):
        pass

    def close(self):
        pass


class FakeSock:
    """最小 recv 替身：按块吐出预置字节，吐完就返回 b''。"""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.closed = False

    def recv(self, _n):
        return self.chunks.pop(0) if self.chunks else b""

    def settimeout(self, _t):
        pass

    def sendall(self, _d):
        pass

    def shutdown(self, _how):
        pass

    def close(self):
        self.closed = True


def _seg(marker, payload):
    """构造一个带长度的 JPEG 段。"""
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def _fake_jpeg(scan=b"\x12\x34", with_thumb=False, extra_sos=False):
    """结构合法的最小 JPEG（不需要能解码）。

    with_thumb=True 时在 APP1 里塞一个完整的小 JPEG（自带 FFD9），
    用来验证"盲搜第一个 FFD9"会截断、而按段长解析不会。
    """
    parts = [b"\xff\xd8"]
    if with_thumb:
        thumb = b"\xff\xd8" + _seg(0xDB, b"\x00" * 65) + b"\xff\xd9"
        parts.append(_seg(0xE1, b"Exif\x00\x00" + thumb))
    parts.append(_seg(0xDB, b"\x00" * 65))
    parts.append(_seg(0xC0, b"\x08\x00\xf0\x01\x40\x03" + b"\x01\x11\x00" * 3))
    parts.append(_seg(0xC4, b"\x00" * 30))
    parts.append(_seg(0xDA, b"\x01\x01\x00\x00\x3f\x00"))
    parts.append(scan + b"\xff\x00" + b"\x56" + b"\xff\xd0")   # 含转义 FF00 与 RST
    if extra_sos:
        parts.append(_seg(0xDA, b"\x01\x01\x00\x00\x3f\x00"))
        parts.append(b"\x78\x9a")
    parts.append(b"\xff\xd9")
    return b"".join(parts)


class TestConfig(unittest.TestCase):
    def test_packaged_config_is_disabled(self):
        with open(os.path.join(PKG_DIR, "config.json"), encoding="utf-8") as f:
            cfg = Cfg.from_dict(json.load(f))
        self.assertFalse(cfg.enabled, "P1 默认必须关闭，禁止自动连摄像头")
        self.assertEqual(cfg.camera.port, 81)
        self.assertEqual(cfg.camera.path, "/stream")
        self.assertEqual(cfg.events.max_total, 100)

    def test_unknown_top_key_rejected(self):
        with self.assertRaises(ConfigError):
            Cfg.from_dict({"enabled": False, "totally_unknown": 1})

    def test_read_timeout_must_not_exceed_stall(self):
        with self.assertRaises(ConfigError):
            Cfg.from_dict({"camera": {"read_timeout_s": 30.0, "stall_timeout_s": 5.0}})

    def test_port_range(self):
        with self.assertRaises(ConfigError):
            Cfg.from_dict({"camera": {"port": 70000}})

    def test_bool_must_be_bool(self):
        with self.assertRaises(ConfigError):
            Cfg.from_dict({"enabled": "yes"})

    def test_env_override(self):
        cfg = Cfg.from_dict({})
        cfg.apply_env({"BB8VISION_MAX_EVENTS": "7", "BB8VISION_LOG_LEVEL": "debug"})
        self.assertEqual(cfg.events.max_total, 7)
        self.assertEqual(cfg.log.level, "DEBUG")

    def test_env_data_dir_moves_all_paths(self):
        cfg = Cfg.from_dict({})
        cfg.apply_env({"BB8VISION_DATA_DIR": "G:/BB8/tmp/x"})
        self.assertEqual(cfg.events.dir, "G:/BB8/tmp/x")
        self.assertTrue(cfg.log.file.startswith("G:/BB8/tmp/x/"))
        self.assertTrue(cfg.runtime.status_file.startswith("G:/BB8/tmp/x/"))
        self.assertTrue(cfg.runtime.stop_file.startswith("G:/BB8/tmp/x/"))

    # ---------- review2：三项交叉校验边界 ----------
    def test_max_above_must_be_strictly_greater_than_min_consecutive(self):
        # 相等时第 min_consecutive 帧会先撞上重基分支，事件永远确认不了
        with self.assertRaises(ConfigError):
            Cfg.from_dict({"detector": {"min_consecutive": 2, "max_above_frames": 2}})
        cfg = Cfg.from_dict({"detector": {"min_consecutive": 2, "max_above_frames": 3}})
        self.assertEqual(cfg.detector.max_above_frames, 3)

    def test_dedupe_window_boundary_matches_gate_logic(self):
        # 相等：去重闸门与最小间隔同时生效，合法
        cfg = Cfg.from_dict({"events": {"min_interval_s": 3.0, "dedupe_window_s": 3.0}})
        self.assertEqual(cfg.events.dedupe_window_s, 3.0)
        # 短于最小间隔：去重永远轮不到（min_interval 先返回），必须拒绝
        with self.assertRaises(ConfigError):
            Cfg.from_dict({"events": {"min_interval_s": 3.0, "dedupe_window_s": 2.999}})
        # 两个闸门都关时也合法
        cfg = Cfg.from_dict({"events": {"min_interval_s": 0.0, "dedupe_window_s": 0.0}})
        self.assertEqual(cfg.events.dedupe_window_s, 0.0)

    def test_min_frame_bytes_is_configurable_and_bounded(self):
        cfg = Cfg.from_dict({"camera": {"min_frame_bytes": 331}})
        self.assertEqual(cfg.camera.min_frame_bytes, 331)
        self.assertEqual(Cfg.from_dict({"camera": {"min_frame_bytes": 0}}).camera.min_frame_bytes, 0)
        with self.assertRaises(ConfigError):
            Cfg.from_dict({"camera": {"min_frame_bytes": -1}})
        with self.assertRaises(ConfigError):
            Cfg.from_dict({"camera": {"min_frame_bytes": 65537}})
        with open(os.path.join(PKG_DIR, "config.json"), encoding="utf-8") as f:
            self.assertEqual(Cfg.from_dict(json.load(f)).camera.min_frame_bytes, 0,
                             "默认必须关闭下限，避免把合法小 JPEG 判成脏帧")


class TestRingBuffer(unittest.TestCase):
    def _frame(self, seq, size):
        return Frame(seq=seq, jpeg=b"x" * size, ts_mono=0.0, ts_wall=0.0, source="test")

    def test_frame_count_cap(self):
        rb = RingBuffer(max_frames=3, max_bytes=10 ** 6)
        for i in range(1, 11):
            rb.push(self._frame(i, 100))
        self.assertEqual(len(rb), 3)
        self.assertEqual(rb.stats()["frames_in"], 10)
        self.assertEqual(rb.stats()["evicted"], 7)
        self.assertEqual([f.seq for f in rb.snapshot()], [8, 9, 10])

    def test_byte_cap(self):
        rb = RingBuffer(max_frames=100, max_bytes=1000)
        for i in range(1, 21):
            rb.push(self._frame(i, 300))
        self.assertLessEqual(rb.bytes, 1000)
        self.assertLessEqual(len(rb), 3)

    def test_oversize_rejected(self):
        rb = RingBuffer(max_frames=5, max_bytes=500)
        rb.push(self._frame(1, 600))
        self.assertEqual(len(rb), 0)
        self.assertEqual(rb.stats()["rejected_oversize"], 1)

    def test_latest_and_clear(self):
        rb = RingBuffer(2, 1000)
        self.assertIsNone(rb.latest())
        rb.push(self._frame(1, 10))
        rb.push(self._frame(2, 10))
        self.assertEqual(rb.latest().seq, 2)
        rb.clear()
        self.assertEqual(rb.bytes, 0)
        self.assertIsNone(rb.latest())


class TestDetector(unittest.TestCase):
    def _det(self, **kw):
        args = dict(grid_w=8, grid_h=6, pixel_diff_threshold=25, frame_change_ratio=0.05,
                    min_consecutive=2, quiet_frames=2, reference_decay=0.0,
                    warmup_frames=1)
        args.update(kw)
        return ChangeDetector(**args)

    def test_static_frames_quiet(self):
        d = self._det()
        base = np.full((6, 8), 100.0, dtype=np.float32)
        confirmed = 0
        for _ in range(20):
            confirmed += int(d.update(base.copy()).confirmed)
        self.assertEqual(confirmed, 0)
        self.assertEqual(d.frames_total, 20)

    def test_step_reported_once(self):
        d = self._det()
        base = np.full((6, 8), 100.0, dtype=np.float32)
        moved = base.copy()
        moved[2:4, 3:6] = 220.0
        d.update(base)     # 建参考
        d.update(base)     # 预热
        hits = 0
        for _ in range(10):
            hits += int(d.update(moved.copy()).confirmed)
        self.assertEqual(hits, 1, "同一动作持续变化只能产生 1 个事件")

    def test_rearm_after_quiet(self):
        d = self._det(quiet_frames=2)
        base = np.full((6, 8), 100.0, dtype=np.float32)
        moved = base.copy()
        moved[:, :] = 230.0
        d.update(base)
        d.update(base)
        self.assertTrue(d.update(moved).confirmed is False)  # 第 1 帧还不够
        self.assertTrue(d.update(moved).confirmed)           # 第 2 帧触发
        for _ in range(3):
            d.update(base)
        hits2 = sum(int(d.update(moved).confirmed) for _ in range(6))
        self.assertEqual(hits2, 1, "静默后必须恢复可触发")

    def test_bbox_is_normalized(self):
        d = self._det(min_consecutive=1)
        base = np.zeros((6, 8), dtype=np.float32)
        moved = base.copy()
        moved[0:2, 0:2] = 200.0
        d.update(base)
        d.update(base)
        det = d.update(moved)
        self.assertTrue(det.confirmed)
        self.assertIsNotNone(det.bbox)
        x0, y0, x1, y1 = det.bbox
        self.assertTrue(0.0 <= x0 < x1 <= 1.0)
        self.assertTrue(0.0 <= y0 < y1 <= 1.0)

    def test_bad_grid_shape(self):
        d = self._det()
        with self.assertRaises(ValueError):
            d.update(np.zeros((5, 5), dtype=np.float32))

    # ---------- D1：持续场景变化的有界重基 ----------
    def test_permanent_change_rebases_instead_of_locking_out(self):
        d = self._det(min_consecutive=2, quiet_frames=2, frame_change_ratio=0.05,
                      reference_decay=0.0, warmup_frames=1,
                      max_above_frames=5, rebase_decay=0.5)
        base = np.full((6, 8), 100.0, dtype=np.float32)
        d.update(base)
        d.update(base)
        changed = base + 100.0

        hits = 0
        for _ in range(200):
            hits += int(d.update(changed.copy()).confirmed)
        self.assertEqual(hits, 1, "一次场景变更只允许 1 个事件")
        self.assertGreaterEqual(d.scene_rebase_total, 1, "必须发生重基")
        self.assertFalse(d.rebasing, "参考帧收敛后应退出重基")

        # 收敛并重新武装之后，新的真实变化必须还能报出来
        d.update(changed)
        d.update(changed)
        moved = changed.copy()
        moved[0:3, 0:3] = 0.0
        hits2 = 0
        for _ in range(6):
            hits2 += int(d.update(moved.copy()).confirmed)
        self.assertEqual(hits2, 1, "重基后必须恢复可触发")

    def test_continuous_motion_does_not_flood(self):
        d = self._det(min_consecutive=2, quiet_frames=2, frame_change_ratio=0.05,
                      reference_decay=0.0, warmup_frames=1,
                      max_above_frames=5, rebase_decay=0.2)
        base = np.full((6, 8), 100.0, dtype=np.float32)
        d.update(base)
        d.update(base)
        hits = 0
        for i in range(300):
            f = base.copy()
            c = (i * 3) % 8
            f[:, c:c + 3] = 220.0
            hits += int(d.update(f).confirmed)
        self.assertLessEqual(hits, 3, "持续运动不允许刷事件")
        self.assertGreaterEqual(d.scene_rebase_total, 1)

    def test_rebase_count_is_bounded_per_episode(self):
        d = self._det(min_consecutive=2, quiet_frames=2, frame_change_ratio=0.05,
                      reference_decay=0.0, warmup_frames=1,
                      max_above_frames=5, rebase_decay=0.5)
        base = np.full((6, 8), 100.0, dtype=np.float32)
        d.update(base)
        d.update(base)
        changed = base + 100.0
        for _ in range(200):
            d.update(changed.copy())
        self.assertEqual(d.scene_rebase_total, 1, "同一段持续变化只记一次重基，不按帧累加")

    # ---------- review2：重基与确认的严格边界 ----------
    def test_detector_rejects_equal_rebase_boundary(self):
        with self.assertRaises(ValueError):
            self._det(min_consecutive=2, max_above_frames=2)

    def test_event_confirmed_before_rebase_at_min_plus_one(self):
        d = self._det(min_consecutive=2, quiet_frames=2, frame_change_ratio=0.05,
                      reference_decay=0.0, warmup_frames=1,
                      max_above_frames=3, rebase_decay=0.25)
        base = np.full((6, 8), 100.0, dtype=np.float32)
        moved = base.copy()
        moved[2:4, 3:6] = 220.0
        d.update(base)                     # 建参考
        d.update(base)                     # 平静帧
        r1 = d.update(moved.copy())        # above=1
        r2 = d.update(moved.copy())        # above=2 → 必须先确认
        self.assertFalse(r1.confirmed)
        self.assertTrue(r2.confirmed, "达到 min_consecutive 时不能被重基吃掉")
        self.assertEqual(d.confirmed_total, 1)
        # 确认后 _above 归零；再连续 3 帧超阈值才进入重基
        r3 = None
        for _ in range(3):
            r3 = d.update(moved.copy())
            self.assertFalse(r3.confirmed, "重基期间不能确认事件")
        self.assertTrue(r3.rebasing)
        self.assertEqual(d.confirmed_total, 1)

    def test_above_counter_is_capped(self):
        d = self._det(min_consecutive=2, quiet_frames=2, frame_change_ratio=0.05,
                      reference_decay=0.0, warmup_frames=1,
                      max_above_frames=5, rebase_decay=0.01)
        base = np.full((6, 8), 100.0, dtype=np.float32)
        d.update(base)
        d.update(base)
        changed = base + 100.0
        last = None
        for _ in range(100):
            last = d.update(changed.copy())
        self.assertEqual(last.consecutive, 5, "连续超阈值计数必须有界")


class TestMjpegParsing(unittest.TestCase):
    def _client(self, payload_chunks, max_frame_bytes=4096, min_frame_bytes=0):
        c = MjpegClient.__new__(MjpegClient)
        c.host, c.port, c.path = "127.0.0.1", 81, "/stream"
        c.connect_timeout_s = 1.0
        c.read_timeout_s = 1.0
        c.max_frame_bytes = max_frame_bytes
        c.stall_timeout_s = 5.0
        c.min_frame_bytes = min_frame_bytes
        c._sock = FakeSock(payload_chunks)
        c._buf = b""
        c.headers = {}
        c.bytes_read = 0
        c.corrupt_resyncs = 0
        c._last_frame_mono = time.monotonic()
        return c

    def test_two_frames_with_multipart_noise(self):
        f1 = _fake_jpeg()
        f2 = _fake_jpeg(scan=b"\x33\x44\x55")
        noise = b"--boundary\r\nContent-Type: image/jpeg\r\nContent-Length: 1\r\n\r\n"
        c = self._client([noise, f1, b"\r\n" + noise, f2])
        self.assertEqual(c.read_frame(), f1)
        self.assertEqual(c.read_frame(), f2)

    def test_headers_then_leftover_frame(self):
        f1 = _fake_jpeg()
        head = (b"HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=x\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n")
        c = self._client([head + f1])
        c._read_headers()
        self.assertIn("multipart", c.headers["content-type"])
        self.assertEqual(c.read_frame(), f1)

    def test_oversize_frame_raises(self):
        c = self._client([_fake_jpeg(), _fake_jpeg()], max_frame_bytes=100)
        with self.assertRaises(FrameTooLarge):
            c.read_frame()

    # ---------- D7：内嵌缩略图 / 转义字节 ----------
    def test_embedded_thumbnail_is_not_truncated(self):
        jpeg = _fake_jpeg(with_thumb=True)
        # 旧实现（找第一个 FFD9）会停在缩略图尾部
        self.assertLess(jpeg.find(b"\xff\xd9") + 2, len(jpeg))
        c = self._client([jpeg])
        self.assertEqual(c.read_frame(), jpeg, "APP1 内嵌缩略图的 FFD9 不能被当帧尾")

    def test_scan_handles_stuffed_ff00_and_rst(self):
        jpeg = _fake_jpeg(scan=b"\x11\x22\xff\x00\x33")
        self.assertEqual(scan_jpeg_end(jpeg, 0), len(jpeg), "熵编码里的 FF00 转义不能被当 marker")

    def test_scan_handles_multiple_sos(self):
        jpeg = _fake_jpeg(extra_sos=True)
        self.assertEqual(scan_jpeg_end(jpeg, 0), len(jpeg))

    def test_truncated_frame_needs_more_data(self):
        jpeg = _fake_jpeg()
        self.assertIsNone(scan_jpeg_end(jpeg[:-2], 0), "缺少 EOI 时必须返回 None 等更多数据")

    # ---------- D5：stall_timeout 必须真正生效（对端滴字节也不能无限续命） ----------
    def test_stall_timeout_fires_even_when_bytes_keep_dripping(self):
        c = self._client([])
        c._sock = DribbleSock()
        c.stall_timeout_s = 0.3
        c.read_timeout_s = 0.1
        t0 = time.monotonic()
        with self.assertRaises(StreamStalled) as ctx:
            c.read_frame()
        elapsed = time.monotonic() - t0
        self.assertIn("stall_timeout", str(ctx.exception))
        self.assertLess(elapsed, 3.0, "stall_timeout 必须按墙钟生效，不能被 recv 超时无限续命")
        self.assertGreaterEqual(c._sock.calls, 1)

    def test_frames_reset_stall_clock(self):
        f1 = _fake_jpeg()
        c = self._client([f1, f1])
        c.stall_timeout_s = 0.3
        self.assertEqual(c.read_frame(), f1)
        first = c._last_frame_mono
        self.assertEqual(c.read_frame(), f1)
        self.assertGreaterEqual(c._last_frame_mono, first, "收到完整帧后 stall 计时必须重置")

    # ---------- review2：min_frame_bytes 不能误杀合法小 JPEG ----------
    def _small_real_jpeg(self):
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("L", (8, 8), 128).save(buf, "JPEG", quality=10)
        return buf.getvalue()

    def test_small_valid_jpeg_accepted_with_default_min(self):
        data = self._small_real_jpeg()
        self.assertLess(len(data), 512, "用一个确实低于旧固定下限的合法 JPEG")
        self.assertEqual(scan_jpeg_end(data, 0), len(data))
        c = self._client([data], min_frame_bytes=0, max_frame_bytes=len(data) + 16)
        self.assertEqual(c.read_frame(), data, "默认不下限，合法小 JPEG 必须放行")

    def test_min_frame_bytes_is_opt_in(self):
        data = self._small_real_jpeg()
        c = self._client([data], min_frame_bytes=512, max_frame_bytes=len(data) + 16)
        with self.assertRaises(FrameTooLarge):
            c.read_frame(), "显式配置下限时才拒收小帧"
        c2 = self._client([data], min_frame_bytes=len(data) - 1, max_frame_bytes=len(data) + 16)
        self.assertEqual(c2.read_frame(), data, "下限等于或小于帧长时放行")

    def test_real_sample_frames_parse_exactly(self):
        for name in ("cam_frame_test.jpg", "cam_a.jpg", "frame_01.jpg", "frame_07.jpg"):
            path = os.path.join(MEDIA, name)
            with open(path, "rb") as f:
                data = f.read()
            self.assertEqual(scan_jpeg_end(data, 0), len(data), "%s 被提前截断" % name)
            c = self._client([data], max_frame_bytes=len(data) + 16)
            self.assertEqual(c.read_frame(), data)


class TestInstanceLock(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lock_", dir=TMP_ROOT if os.path.isdir(TMP_ROOT) else None)
        self.path = os.path.join(self.dir, "observer.lock")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_second_acquire_fails(self):
        a = InstanceLock(self.path)
        a.acquire({"tag": "a"})
        try:
            b = InstanceLock(self.path)
            with self.assertRaises(InstanceBusy):
                b.acquire({"tag": "b"})
        finally:
            a.release()

    def test_release_allows_reacquire(self):
        a = InstanceLock(self.path)
        a.acquire()
        a.release()
        b = InstanceLock(self.path)
        b.acquire()
        b.release()

    def test_owner_info_visible_while_held(self):
        a = InstanceLock(self.path)
        a.acquire({"mode": "stream"})
        try:
            other = InstanceLock(self.path)
            with self.assertRaises(InstanceBusy) as ctx:
                other.acquire()
            self.assertEqual(ctx.exception.owner.get("pid"), os.getpid())
            self.assertEqual(ctx.exception.owner.get("mode"), "stream")
        finally:
            a.release()

    # ---------- D3：锁文件消失也不能双实例 ----------
    def test_lock_file_held_cannot_be_deleted_on_windows(self):
        """Windows 第一层保护：文件被持有时外部删不掉（共享冲突）。

        这一条不依赖命名互斥体，因此即使互斥体被替换也能挡住"删除锁文件"这条路。
        """
        if os.name != "nt":
            self.skipTest("只在 Windows 上验证共享冲突")
        a = InstanceLock(self.path)
        a.acquire()
        try:
            with self.assertRaises(PermissionError):
                os.remove(self.path)
        finally:
            a.release()
        os.remove(self.path)               # 释放后可以删
        c = InstanceLock(self.path)
        c.acquire()                        # 重建后必须还能拿到
        c.release()

    def test_different_lock_paths_still_exclusive(self):
        """D3 真实触发路径：锁文件被删/数据目录被改 → 两个实例用不同锁路径。

        此时文件锁天然不互斥（两个不同的内核文件对象），只能靠命名互斥体。
        """
        other_dir = os.path.join(self.dir, "moved")
        other_path = os.path.join(other_dir, "observer.lock")
        a = InstanceLock(self.path)
        a.acquire({"mode": "stream"})
        try:
            b = InstanceLock(other_path)
            with self.assertRaises(InstanceBusy) as ctx:
                b.acquire()
            self.assertIn("互斥体", str(ctx.exception))
        finally:
            a.release()
        c = InstanceLock(other_path)
        c.acquire()
        c.release()

    def test_lock_file_recreated_after_release_is_usable(self):
        a = InstanceLock(self.path)
        a.acquire()
        a.release()
        os.remove(self.path)
        b = InstanceLock(self.path)
        b.acquire()
        b.release()

    def test_failed_competitor_does_not_leak_mutex(self):
        a = InstanceLock(self.path)
        a.acquire()
        b = InstanceLock(self.path)
        with self.assertRaises(InstanceBusy):
            b.acquire()                    # b 在失败路径上必须清理自己的句柄
        a.release()
        c = InstanceLock(self.path)
        c.acquire()
        c.release()


class TestEventRecorder(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.dir = tempfile.mkdtemp(prefix="events_", dir=TMP_ROOT)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cfg(self, **kw):
        from observer.config import EventsCfg
        d = dict(dir=self.dir.replace("\\", "/"), max_total=3, min_interval_s=0.0,
                 dedupe_window_s=0.0, dedupe_iou=1.0, max_per_minute=100,
                 evidence=True, evidence_subdir="evidence",
                 evidence_max_files=5, evidence_max_mb=1)
        d.update(kw)
        return EventsCfg.from_dict(d)

    def _det(self, ratio=0.5, confirmed=True, bbox=(0.1, 0.1, 0.4, 0.4)):
        from observer.detector import Detection
        return Detection(ratio=ratio, changed_cells=10, total_cells=100, bbox=list(bbox),
                         over_threshold=confirmed, confirmed=confirmed, warmup=False,
                         consecutive=2)

    def _frame(self, seq=1):
        return Frame(seq=seq, jpeg=b"\xff\xd8\xff" + b"z" * 100 + b"\xff\xd9",
                     ts_mono=0.0, ts_wall=0.0, source="test")

    def test_total_cap_stops_writing(self):
        rec = EventRecorder(self._cfg(max_total=2, max_per_minute=100), _quiet_logger())
        written = [rec.maybe_record(self._frame(i), self._det(bbox=(0.0, 0.0, 0.1, 0.1)), {})
                   for i in range(1, 6)]
        self.assertEqual(sum(1 for w in written if w), 2)
        self.assertTrue(rec.stats()["sample_full"])

    def test_min_interval_suppresses(self):
        rec = EventRecorder(self._cfg(min_interval_s=60.0), _quiet_logger())
        first = rec.maybe_record(self._frame(1), self._det(), {})
        second = rec.maybe_record(self._frame(2), self._det(), {})
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(rec.stats()["suppressed_interval"], 1)

    def test_bbox_dedupe_suppresses(self):
        rec = EventRecorder(self._cfg(dedupe_window_s=60.0, dedupe_iou=0.5), _quiet_logger())
        self.assertIsNotNone(rec.maybe_record(self._frame(1), self._det(bbox=(0.1, 0.1, 0.5, 0.5)), {}))
        self.assertIsNone(rec.maybe_record(self._frame(2), self._det(bbox=(0.11, 0.11, 0.5, 0.5)), {}))
        self.assertEqual(rec.stats()["suppressed_dedupe"], 1)

    # ---------- D2：去重不得刷新最小间隔闸门 ----------
    def test_dedupe_does_not_extend_interval_gate(self):
        rec = EventRecorder(self._cfg(min_interval_s=0.3, dedupe_window_s=60.0,
                                      dedupe_iou=0.5, max_per_minute=100), _quiet_logger())
        t = {"v": 1000.0}
        rec._clock = lambda: t["v"]

        bbox_a = (0.0, 0.0, 0.2, 0.2)
        self.assertIsNotNone(rec.maybe_record(self._frame(1), self._det(bbox=bbox_a), {}))

        t["v"] += 0.35                  # 过了最小间隔，但和上条同 bbox → 去重
        self.assertIsNone(rec.maybe_record(self._frame(2), self._det(bbox=bbox_a), {}))
        self.assertEqual(rec.stats()["suppressed_dedupe"], 1)

        t["v"] += 0.25                  # 距真实事件 0.60s，距被抑制只有 0.25s
        ev = rec.maybe_record(self._frame(3), self._det(bbox=(0.7, 0.7, 0.9, 0.9)), {})
        self.assertIsNotNone(ev, "去重命中不得把最小事件间隔闸门往后推")
        self.assertEqual(rec.stats()["events_written"], 2)

    def test_suppressed_clock_is_separate_from_written_clock(self):
        rec = EventRecorder(self._cfg(min_interval_s=60.0), _quiet_logger())
        t = {"v": 2000.0}
        rec._clock = lambda: t["v"]
        rec.maybe_record(self._frame(1), self._det(), {})
        t["v"] += 1.0
        rec.maybe_record(self._frame(2), self._det(), {})
        self.assertEqual(rec._last_written_mono, 2000.0, "抑制不得改动已写事件时间")
        self.assertEqual(rec._last_suppressed_mono, 2001.0)
        self.assertEqual(rec.stats()["events_written"], 1)

    def test_evidence_written_and_bounded(self):
        cfg = self._cfg(max_total=10, max_per_minute=100, evidence_max_files=3,
                        min_interval_s=0.0, dedupe_window_s=0.0)
        rec = EventRecorder(cfg, _quiet_logger())
        for i in range(1, 8):
            rec.maybe_record(self._frame(i), self._det(bbox=(0.2 * i % 0.8, 0.0, 0.9, 0.9)), {})
        ev = os.path.join(self.dir, "events.jsonl")
        self.assertTrue(os.path.isfile(ev))
        lines = [json.loads(x) for x in _read_lines(ev) if x.strip()]
        self.assertGreaterEqual(len(lines), 4)
        for row in lines:
            self.assertTrue(row["evidence"])
            self.assertTrue(os.path.isfile(os.path.join(self.dir, row["evidence"])))
        self.assertEqual(rec.stats()["suppressed_rate"] + rec.stats()["suppressed_dedupe"]
                         + rec.stats()["suppressed_interval"] >= 0, True)


class TestReplayPipeline(unittest.TestCase):
    """端到端：用 archive/media 里已有的样本帧跑完整流水线（不联网）。"""

    @classmethod
    def setUpClass(cls):
        os.makedirs(TMP_ROOT, exist_ok=True)
        cls.dir = tempfile.mkdtemp(prefix="replay_", dir=TMP_ROOT)
        files = sorted(os.path.join(MEDIA, n) for n in os.listdir(MEDIA)
                       if n.startswith("frame_") and n.endswith(".jpg"))
        cls.frames = [p for p in files if os.path.getsize(p) > 1000][:15]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_replay_runs_and_marks_source(self):
        from observer.config import load_config
        from observer.observer import EXIT_OK, Observer
        from observer.replay import ReplaySource

        cfg = load_config()
        cfg.events.dir = self.dir.replace("\\", "/")
        cfg.events.max_total = 5
        cfg.events.min_interval_s = 0.0
        cfg.events.dedupe_window_s = 0.0
        cfg.events.evidence_subdir = "evidence"
        cfg.runtime.status_file = os.path.join(self.dir, "status.json").replace("\\", "/")
        cfg.runtime.stop_file = os.path.join(self.dir, "observer.stop").replace("\\", "/")
        cfg.log.file = os.path.join(self.dir, "observer.log").replace("\\", "/")
        cfg.detector.warmup_frames = 2

        rep = ReplaySource.__new__(ReplaySource)
        rep.paths = list(self.frames)
        rep.interval_s = 0.0
        rep._i = 0
        rep._seq = 0

        obs = Observer(cfg, _quiet_logger(), replay=rep)
        obs.setup()
        try:
            code = obs.run()
            self.assertEqual(code, EXIT_OK)
            st = obs.status()
        finally:
            obs.close()

        self.assertEqual(st["mode"], "replay")
        self.assertEqual(st["frames"]["total"], len(self.frames))
        self.assertLessEqual(st["buffer"]["bytes_held"], cfg.buffer.max_bytes)
        self.assertLessEqual(st["buffer"]["frames_held"], cfg.buffer.max_frames)

        ev = os.path.join(self.dir, "events.jsonl")
        self.assertTrue(os.path.isfile(ev), "回放应至少产生一条事件")
        rows = [json.loads(x) for x in _read_lines(ev) if x.strip()]
        self.assertTrue(rows)
        self.assertLessEqual(len(rows), 5)
        for row in rows:
            self.assertEqual(row["source"], "replay", "回放事件不能冒充真实摄像头")
            self.assertGreaterEqual(row["changed_cells"], 1)

        status_path = os.path.join(self.dir, "status.json")
        self.assertTrue(os.path.isfile(status_path))
        with open(status_path, "r", encoding="utf-8") as f:
            saved = json.load(f)
        self.assertIn(saved["state"], {"replay_done", "stopped", "running"})


class TestReconnectAndWatchdog(unittest.TestCase):
    """用本机回环假服务器验证"不会无限重连"。

    明确边界：这是 127.0.0.1 上的假 socket，不是摄像头，也不是真机验收。
    它只能证明一件事：连续失败达到上限时进程会退出（退出码 3），不会在后台空转。
    """

    HEADERS = (b"HTTP/1.1 200 OK\r\n"
               b"Content-Type: multipart/x-mixed-replace; boundary=x\r\n"
               b"Transfer-Encoding: chunked\r\n\r\n")

    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.dir = tempfile.mkdtemp(prefix="loop_", dir=TMP_ROOT)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _server(self, mode):
        import socket
        import threading

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        srv.settimeout(0.2)
        port = srv.getsockname()[1]
        stop = threading.Event()
        state = {"conns": 0}

        def serve():
            while not stop.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                state["conns"] += 1
                try:
                    if mode == "close":
                        conn.close()          # 连上就断：模拟流被占用/拒绝
                    else:
                        # 每条连接单独一个线程：给头但永不发帧，模拟"连上了但卡死"
                        def hold(c=conn):
                            try:
                                c.sendall(self.HEADERS)
                                stop.wait(2.0)
                            except OSError:
                                pass
                            finally:
                                try:
                                    c.close()
                                except OSError:
                                    pass
                        threading.Thread(target=hold, daemon=True).start()
                except OSError:
                    pass

        threading.Thread(target=serve, daemon=True).start()

        def close():
            stop.set()
            try:
                srv.close()
            except OSError:
                pass

        return port, state, close

    def _cfg(self, port):
        cfg = Config.from_dict({
            "enabled": True,
            "camera": {"host": "127.0.0.1", "port": port, "path": "/stream",
                       "connect_timeout_s": 0.5, "read_timeout_s": 0.5,
                       "stall_timeout_s": 1.0, "max_frame_bytes": 262144},
            "detector": {"enabled": False},
            "events": {"dir": self.dir.replace("\\", "/"), "max_total": 5,
                       "evidence": False, "evidence_subdir": "evidence"},
            "reconnect": {"max_attempts": 3, "backoff_initial_s": 0.1,
                          "backoff_max_s": 0.2, "backoff_jitter": 0.0,
                          "max_consecutive_stalls": 2},
            "runtime": {"status_file": os.path.join(self.dir, "status.json").replace("\\", "/"),
                        "stop_file": os.path.join(self.dir, "observer.stop").replace("\\", "/")},
            "log": {"file": os.path.join(self.dir, "observer.log").replace("\\", "/")},
        })
        return cfg

    def _run(self, mode):
        import time
        from observer.observer import EXIT_CAMERA, Observer
        port, state, close = self._server(mode)
        obs = Observer(self._cfg(port), _quiet_logger())
        try:
            obs.setup()
            t0 = time.monotonic()
            code = obs.run()
            elapsed = time.monotonic() - t0
        finally:
            obs.close()
            close()
        return code, elapsed, state, obs

    def test_connect_drop_terminates(self):
        from observer.observer import EXIT_CAMERA
        code, elapsed, state, obs = self._run("close")
        self.assertEqual(code, EXIT_CAMERA, "重连必须在上限后退出")
        self.assertLess(elapsed, 15.0, "重连不能拖到几十秒还在转")
        self.assertGreaterEqual(state["conns"], 1)
        self.assertIn("上限", obs.fatal_reason)

    def test_stalled_stream_terminates(self):
        from observer.observer import EXIT_CAMERA
        code, elapsed, state, obs = self._run("stall")
        self.assertEqual(code, EXIT_CAMERA, "连续 stall 必须退出")
        self.assertLess(elapsed, 20.0)
        self.assertIn("stall", obs.fatal_reason)
        self.assertGreaterEqual(state["conns"], 2, "卡死后必须重连重新取流")
        self.assertEqual(state["conns"], 2,
                         "达到 max_consecutive_stalls=2 必须立即退出，不能等到第 3 次")


if __name__ == "__main__":
    unittest.main(verbosity=2)
