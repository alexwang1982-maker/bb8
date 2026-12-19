# -*- coding: utf-8 -*-
r"""P1 共享最新帧离线测试（不连摄像头、不启动生产服务）。

覆盖：格式往返、覆盖不排队、半写入防护/并发读写、过期帧、生产者退出、
异常数据、读取超时、发布者生命周期与单槽覆盖。
"""
from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.dirname(HERE)
if PKG_ROOT not in sys.path:
    sys.path.insert(0, PKG_ROOT)

from observer import latest_frame_io as lf  # noqa: E402
from observer import observer as ob  # noqa: E402
from observer.config import Config  # noqa: E402
from observer.frames import Frame  # noqa: E402
from observer.observer import Observer  # noqa: E402


def jpeg_bytes(tag: int, size: int = 64) -> bytes:
    return b"\xff\xd8" + bytes([tag % 256]) * size + b"\xff\xd9"


class LatestFrameTests(unittest.TestCase):
    def setUp(self):
        base = r"D:\Temp\opencode"
        os.makedirs(base, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="bb8_lf_test_", dir=base)
        self.path = os.path.join(self.tmp, "latest_frame.bin")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, seq, tag=None, tick_ms=None, jpeg=None, **kw):
        lf.write_latest_frame(
            self.path, seq=seq, jpeg=jpeg if jpeg is not None else jpeg_bytes(tag or seq),
            ts_wall=1700000000.0 + seq, width=320, height=240,
            tick_ms=tick_ms, **kw)

    def test_01_pack_unpack_roundtrip(self):
        data = jpeg_bytes(7, 100)
        raw = lf.pack_frame(seq=9, jpeg=data, ts_wall=1700000001.25, width=640,
                            height=480, tick_ms=12345, boot_id=999,
                            pid=4321, start_filetime=555, session_id=1)
        fr = lf.unpack_frame(raw)
        self.assertEqual(fr.seq, 9)
        self.assertEqual(fr.tick_ms, 12345)
        self.assertEqual(fr.width, 640)
        self.assertEqual(fr.height, 480)
        self.assertEqual(fr.format, "jpeg")
        self.assertEqual(fr.jpeg, data)
        self.assertEqual(fr.publisher_pid, 4321)
        self.assertEqual(fr.publisher_start_filetime, 555)
        self.assertEqual(fr.session_id, 1)
        self.assertEqual(fr.sha256, __import__("hashlib").sha256(data).hexdigest())

    def test_02_overwrite_only_latest_no_queue(self):
        self._write(1)
        self._write(2)
        self._write(3)
        fr = lf.read_latest_frame(self.path, max_age_ms=10000, require_alive=False)
        self.assertEqual(fr.seq, 3)
        files = sorted(f for f in os.listdir(self.tmp) if not f.endswith(".tmp"))
        self.assertEqual(files, ["latest_frame.bin", "latest_frame.bin.lock"])

    def test_03_stale_frame_rejected(self):
        self._write(1, tick_ms=1000, boot_id=500)
        with self.assertRaises(lf.FrameUnavailable) as cm:
            lf.read_latest_frame(self.path, max_age_ms=100, require_alive=False,
                                 now_tick=1200, now_boot_id=500)
        self.assertEqual(cm.exception.reason, "stale")
        with self.assertRaises(lf.FrameUnavailable) as cm2:
            lf.read_latest_frame(self.path, max_age_ms=100000, require_alive=False,
                                 now_tick=1000, now_boot_id=900000)
        self.assertEqual(cm2.exception.reason, "stale")

    def test_04_producer_exit_rejected(self):
        child = (
            "import sys,time\n"
            "sys.path.insert(0, r'%s')\n"
            "from observer.latest_frame_io import write_latest_frame\n"
            "write_latest_frame(sys.argv[1], seq=77, jpeg=b'\\xff\\xd8' + b'x'*80 + b'\\xff\\xd9',"
            " ts_wall=time.time(), width=32, height=24)\n"
        ) % PKG_ROOT
        proc = subprocess.run([sys.executable, "-B", "-c", child, self.path],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(self.path))
        # 文件仍在且新鲜，但生产者已退出 → 必须拒绝
        with self.assertRaises(lf.FrameUnavailable) as cm:
            lf.read_latest_frame(self.path, max_age_ms=100000, require_alive=True)
        self.assertEqual(cm.exception.reason, "producer_dead")
        # require_alive=False 时可读出，证明拒绝来自存活校验
        fr = lf.read_latest_frame(self.path, max_age_ms=100000, require_alive=False)
        self.assertEqual(fr.seq, 77)

    def test_05_malformed_data_rejected(self):
        self._write(1)
        with open(self.path, "rb") as fh:
            good = fh.read()
        cases = {
            "too_short": good[:20],
            "bad_magic": b"BADMAGIC" + good[8:],
            "bad_sha": good[:-1] + bytes([good[-1] ^ 0xFF]),
            "truncated": good[:-5],
        }
        for name, raw in cases.items():
            with open(self.path, "wb") as fh:
                fh.write(raw)
            with self.assertRaises(lf.FrameUnavailable, msg=name) as cm:
                lf.read_latest_frame(self.path, max_age_ms=100000, require_alive=False)
            self.assertEqual(cm.exception.reason, "malformed", name)

    def test_06_read_timeout(self):
        t0 = time.monotonic()
        with self.assertRaises(lf.FrameUnavailable) as cm:
            lf.read_latest_frame(self.path, max_age_ms=1000, timeout_ms=120,
                                 require_alive=False)
        elapsed = time.monotonic() - t0
        self.assertEqual(cm.exception.reason, "timeout")
        self.assertGreaterEqual(elapsed, 0.08)
        self.assertLess(elapsed, 2.0)

    def test_07_publisher_single_slot_overwrite(self):
        started = threading.Event()
        release = threading.Event()
        written = []

        def fake_write(path, **kw):
            written.append(kw["seq"])
            started.set()
            release.wait(2.0)

        original = lf.write_latest_frame
        lf.write_latest_frame = fake_write
        pub = lf.LatestFramePublisher(self.path)
        try:
            pub.start()
            pub.publish(seq=1, jpeg=jpeg_bytes(1), ts_wall=time.time(), width=8, height=8)
            self.assertTrue(started.wait(2.0))
            for s in range(2, 51):
                pub.publish(seq=s, jpeg=jpeg_bytes(s), ts_wall=time.time(), width=8, height=8)
            release.set()
            deadline = time.time() + 2.0
            while len(written) < 2 and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(written[0], 1)
            self.assertEqual(written[-1], 50, "单槽只保留最新帧，不排队")
            self.assertLessEqual(len(written), 3)
        finally:
            release.set()
            pub.close(1.0)
            lf.write_latest_frame = original

    def test_08_publisher_lifecycle_removes_file(self):
        pub = lf.LatestFramePublisher(self.path)
        pub.start()
        pub.publish(seq=1, jpeg=jpeg_bytes(1), ts_wall=time.time(), width=16, height=12)
        deadline = time.time() + 2.0
        while not os.path.exists(self.path) and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(os.path.exists(self.path))
        fr = lf.read_latest_frame(self.path, max_age_ms=10000, require_alive=True)
        self.assertEqual(fr.seq, 1)
        self.assertEqual(fr.width, 16)
        self.assertEqual(fr.height, 12)
        self.assertTrue(pub.close(1.0))
        self.assertFalse(pub.thread_alive)
        self.assertTrue(pub.close_complete)
        self.assertFalse(pub.close_timed_out)
        self.assertFalse(os.path.exists(self.path), "P1 生命周期结束时共享帧应失效/移除")

    def test_09_concurrent_write_read_no_partial(self):
        errors = []
        stop = threading.Event()

        def writer():
            try:
                for s in range(1, 151):
                    self._write(s)
                    time.sleep(0.0005)
            except Exception as exc:  # pragma: no cover
                errors.append("writer:%r" % exc)

        def reader():
            last_seq = 0
            while not stop.is_set():
                try:
                    fr = lf.read_latest_frame(self.path, max_age_ms=10000,
                                              require_alive=False)
                    if fr.seq < last_seq:
                        errors.append("seq_regressed:%d<%d" % (fr.seq, last_seq))
                    last_seq = fr.seq
                    if fr.width != 320 or fr.height != 240:
                        errors.append("bad_dims")
                except lf.FrameUnavailable as exc:
                    if exc.reason != "missing":
                        errors.append("read:%s" % exc.reason)
                except Exception as exc:  # pragma: no cover
                    errors.append("reader:%r" % exc)

        wt = threading.Thread(target=writer)
        rts = [threading.Thread(target=reader) for _ in range(3)]
        wt.start()
        for t in rts:
            t.start()
        wt.join()
        time.sleep(0.1)
        stop.set()
        for t in rts:
            t.join(3)
        self.assertEqual(errors, [])
        final = lf.read_latest_frame(self.path, max_age_ms=10000, require_alive=False)
        self.assertEqual(final.seq, 150)

    def test_10_config_share_default_and_parse(self):
        cfg = Config.from_dict({})
        self.assertFalse(cfg.share.enabled)
        self.assertTrue(cfg.share.file.endswith("latest_frame.bin"))
        cfg2 = Config.from_dict({"share": {"enabled": True, "file": "G:/x/latest_frame.bin"}})
        self.assertTrue(cfg2.share.enabled)
        self.assertEqual(cfg2.share.file, "G:/x/latest_frame.bin")

    def _make_observer(self):
        cfg = Config.from_dict({"detector": {"enabled": False}})
        obs = Observer(cfg, logging.getLogger("bb8vision.test.latest_frame"))
        obs._last_status_mono = time.monotonic()
        obs._started_mono = time.monotonic()
        obs._started_wall = time.time()
        return obs

    def test_11_observer_handle_frame_publishes_dims_and_seq(self):
        class Gray:
            shape = (240, 320)

        class FakePub:
            def __init__(self):
                self.items = []

            def publish(self, **kw):
                self.items.append(kw)
                return True

        orig_decode, orig_grid = ob.decode_gray, ob.to_grid
        ob.decode_gray = lambda jpeg: Gray()
        ob.to_grid = lambda gray, gw, gh: object()
        try:
            obs = self._make_observer()
            pub = FakePub()
            obs._publisher = pub
            jpeg = jpeg_bytes(5, 90)
            frame = Frame(seq=5, jpeg=jpeg, ts_mono=time.monotonic(),
                          ts_wall=1700000000.5, source="stream")
            obs._handle_frame(frame)
            self.assertEqual(len(pub.items), 1)
            item = pub.items[0]
            self.assertEqual(item["seq"], 5)
            self.assertEqual(item["width"], 320)
            self.assertEqual(item["height"], 240)
            self.assertEqual(item["jpeg"], jpeg)
            self.assertEqual(item["ts_wall"], 1700000000.5)
            self.assertEqual(obs.buffer.latest().seq, 5)
        finally:
            ob.decode_gray, ob.to_grid = orig_decode, orig_grid

    def test_12_publish_exception_does_not_block_capture(self):
        class Gray:
            shape = (240, 320)

        class BadPub:
            def publish(self, **kw):
                raise RuntimeError("publisher busy")

        orig_decode, orig_grid = ob.decode_gray, ob.to_grid
        ob.decode_gray = lambda jpeg: Gray()
        ob.to_grid = lambda gray, gw, gh: object()
        try:
            obs = self._make_observer()
            obs._publisher = BadPub()
            frame = Frame(seq=6, jpeg=jpeg_bytes(6, 90), ts_mono=time.monotonic(),
                          ts_wall=time.time(), source="stream")
            obs._handle_frame(frame)  # 不应抛出
            self.assertEqual(obs.buffer.latest().seq, 6)
        finally:
            ob.decode_gray, ob.to_grid = orig_decode, orig_grid

    def test_13_publish_close_race_and_timeout_observable(self):
        started = threading.Event()
        release = threading.Event()

        def fake_write(path, **kw):
            started.set()
            release.wait(5.0)

        original = lf.write_latest_frame
        lf.write_latest_frame = fake_write
        pub = lf.LatestFramePublisher(self.path)
        try:
            pub.start()
            self.assertTrue(pub.publish(seq=1, jpeg=jpeg_bytes(1),
                                        ts_wall=time.time(), width=8, height=8))
            self.assertTrue(started.wait(2.0))
            # close 在写线程阻塞时超时：必须可观察，不能报告正常关闭
            self.assertFalse(pub.close(timeout=0.15))
            self.assertTrue(pub.close_timed_out)
            self.assertIs(pub.close_complete, False)
            self.assertTrue(pub.thread_alive)
            # close 已开始（_closed=True）后 publish 不得再成功
            self.assertFalse(pub.publish(seq=2, jpeg=jpeg_bytes(2),
                                         ts_wall=time.time(), width=8, height=8))
            results = []

            def try_pub(i):
                results.append(pub.publish(seq=100 + i, jpeg=jpeg_bytes(3),
                                           ts_wall=time.time(), width=8, height=8))

            threads = [threading.Thread(target=try_pub, args=(i,)) for i in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(2)
            self.assertTrue(results)
            self.assertFalse(any(results))
            release.set()
            deadline = time.time() + 2.0
            while pub.thread_alive and time.time() < deadline:
                time.sleep(0.01)
            self.assertFalse(pub.thread_alive)
            self.assertTrue(pub.close(timeout=1.0))
            self.assertIs(pub.close_complete, True)
            self.assertFalse(pub.close_timed_out)
        finally:
            release.set()
            lf.write_latest_frame = original

    def test_14_io_lock_access_denied_fails_immediately(self):
        class FakeK32:
            def __init__(self):
                self.calls = 0

            def CreateFileW(self, *args):
                self.calls += 1
                ctypes.set_last_error(5)  # ERROR_ACCESS_DENIED
                return None

        fake = FakeK32()
        original = lf._kernel32
        lf._kernel32 = lambda: fake
        try:
            t0 = time.monotonic()
            with self.assertRaises(OSError) as cm:
                lf._acquire_io_lock(self.path, 1000)
            elapsed = time.monotonic() - t0
            self.assertEqual(cm.exception.errno, 5)
            self.assertEqual(fake.calls, 1, "ACCESS_DENIED 不得重试")
            self.assertLess(elapsed, 0.3, "ACCESS_DENIED 必须立即失败")
        finally:
            lf._kernel32 = original

    def test_15_io_lock_contention_timeout_and_closehandle_release(self):
        # 成功获取
        h1 = lf._acquire_io_lock(self.path, 500)
        self.assertTrue(h1)
        try:
            # 锁竞争：超时后按约定返回 None
            t0 = time.monotonic()
            h2 = lf._acquire_io_lock(self.path, 120)
            elapsed = time.monotonic() - t0
            self.assertIsNone(h2)
            self.assertGreaterEqual(elapsed, 0.08)
            self.assertLess(elapsed, 2.0)
        finally:
            lf._release_io_lock(h1)  # CloseHandle 释放独占锁
        # 释放后可重新获取
        h3 = lf._acquire_io_lock(self.path, 500)
        self.assertTrue(h3)
        lf._release_io_lock(h3)

    def test_16_io_lock_error_33_fails_immediately(self):
        class FakeK32:
            def __init__(self):
                self.calls = 0

            def CreateFileW(self, *args):
                self.calls += 1
                ctypes.set_last_error(33)  # ERROR_LOCK_VIOLATION
                return None

        fake = FakeK32()
        original = lf._kernel32
        lf._kernel32 = lambda: fake
        try:
            t0 = time.monotonic()
            with self.assertRaises(OSError) as cm:
                lf._acquire_io_lock(self.path, 1000)
            elapsed = time.monotonic() - t0
            self.assertEqual(cm.exception.errno, 33)
            self.assertEqual(fake.calls, 1, "错误码 33 不得重试")
            self.assertLess(elapsed, 0.3, "错误码 33 必须立即失败")
        finally:
            lf._kernel32 = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
