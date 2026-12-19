# -*- coding: utf-8 -*-
"""Stage 1 CameraGate 测试（Windows 内核对象；不连接摄像头、不碰生产标记路径）。

覆盖：同线程释放、跨线程释放拒绝、WAIT_TIMEOUT 语义、UNKNOWN fail-closed、
ABANDONED 持久化、CloseHandle 不等于 ReleaseMutex、ReleaseMutex 失败、
阻塞 I/O 期间等待者超时不代表持锁者释放。
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

VISION_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if VISION_ROOT not in sys.path:
    sys.path.insert(0, VISION_ROOT)

from observer import camera_gate as cg  # noqa: E402


def _raw_try_wait(name: str, ms: int) -> int:
    """不经过 CameraGate 的原生等待，用于独立验证 mutex 是否仍被持有。

    句柄获取与实现保持一致：OpenMutexW 可能因 DACL 返回 ACCESS_DENIED，
    此时由 CreateMutexW 回退（与 camera_gate._acquire_handle 相同）。
    """
    k32 = cg._kernel32()
    handle = cg._acquire_handle(name)
    if not handle:
        return -1
    try:
        return int(k32.WaitForSingleObject(handle, ms))
    finally:
        # 若拿到所有权则归还；否则 CloseHandle 只是关闭本进程句柄副本。
        if k32.WaitForSingleObject(handle, 0) == cg.WAIT_OBJECT_0:
            k32.ReleaseMutex(handle)
        k32.CloseHandle(handle)


class CameraGateTests(unittest.TestCase):
    def setUp(self):
        base = r"D:\Temp\opencode"
        os.makedirs(base, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="bb8_gate_test_", dir=base)
        self.name = "Local\\BB8CameraGate_TEST_" + uuid.uuid4().hex
        self.gate = cg.CameraGate(name=self.name, marker_dir=self.tmp, timeout_ms=300)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_same_thread_acquire_release(self):
        lease = self.gate.acquire("test")
        self.assertEqual(lease.fault_state, cg.CLEAR)
        self.assertTrue(lease.release())
        self.assertTrue(lease.released)
        g2 = cg.CameraGate(name=self.name, marker_dir=self.tmp, timeout_ms=300)
        l2 = g2.acquire("verify")
        self.assertTrue(l2.release())

    def test_02_cross_thread_release_rejected(self):
        lease = self.gate.acquire("test")
        errors = []

        def bad():
            try:
                lease.release()
            except cg.MutexOwnerError as exc:
                errors.append(str(exc))

        t = threading.Thread(target=bad)
        t.start()
        t.join(2)
        self.assertEqual(len(errors), 1)
        self.assertFalse(lease.released)
        self.assertTrue(lease.release())

    def test_03_wait_timeout_does_not_mean_released(self):
        holder = self.gate.acquire("holder")
        result = {}

        def waiter():
            other = cg.CameraGate(name=self.name, marker_dir=self.tmp, timeout_ms=80)
            try:
                other.acquire("waiter")
                result["state"] = "acquired"
            except cg.GateDenied as exc:
                result["state"] = "denied"
                result["msg"] = str(exc)

        t = threading.Thread(target=waiter)
        t.start()
        t.join(3)
        self.assertEqual(result.get("state"), "denied")
        self.assertIn("WAIT_TIMEOUT", result.get("msg", ""))
        self.assertFalse(holder.released, "WAIT_TIMEOUT 不代表持锁者已释放")
        self.assertTrue(holder.release())

    def test_04_unknown_fail_closed_and_mutex_released(self):
        bad_dir = os.path.join(self.tmp, "not_a_directory")
        with open(bad_dir, "w", encoding="utf-8") as fh:
            fh.write("x")
        gate = cg.CameraGate(name=self.name, marker_dir=bad_dir, timeout_ms=300)
        with self.assertRaises(cg.GateDenied) as cm:
            gate.acquire("unknown")
        self.assertIn("UNKNOWN", str(cm.exception))
        self.assertTrue(gate.terminal, "UNKNOWN 只触发 fail-closed + terminal")
        # 锁已由取得它的同一线程释放：用相同 mutex 名、不同 gate 对象验证。
        g2 = cg.CameraGate(name=self.name, marker_dir=self.tmp, timeout_ms=300)
        l2 = g2.acquire("verify")
        self.assertTrue(l2.release())

    def test_05_abandoned_persists_fault(self):
        child = (
            "import ctypes,sys\n"
            "from ctypes import wintypes\n"
            "k=ctypes.WinDLL('kernel32',use_last_error=True)\n"
            "k.CreateMutexW.restype=wintypes.HANDLE\n"
            "k.CreateMutexW.argtypes=(wintypes.LPVOID,wintypes.BOOL,wintypes.LPCWSTR)\n"
            "k.WaitForSingleObject.restype=wintypes.DWORD\n"
            "k.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD)\n"
            "h=k.CreateMutexW(None,False,sys.argv[1])\n"
            "r=k.WaitForSingleObject(h,2000)\n"
            "sys.stderr.write('child_wait=%d\\n'%r)\n"
            "sys.stderr.flush()\n"
            "# 故意不 ReleaseMutex，进程退出触发 abandoned\n"
        )
        # 父进程保持一个句柄，确保子进程退出后 mutex 对象仍存在，
        # 否则最后一个句柄关闭会销毁对象，新 CreateMutex 拿不到 abandoned 状态。
        k32 = cg._kernel32()
        keepalive = k32.CreateMutexW(None, False, self.name)
        self.assertTrue(keepalive)
        try:
            proc = subprocess.run([sys.executable, "-c", child, self.name],
                                  capture_output=True, text=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with self.assertRaises(cg.GateDenied) as cm:
                self.gate.acquire("after_abandoned")
            self.assertIn("WAIT_ABANDONED", str(cm.exception))
            marker = os.path.join(self.tmp, "CAMERA_FAULT")
            self.assertTrue(os.path.exists(marker), "ABANDONED 必须持久化 CAMERA_FAULT")
            with open(marker, "r", encoding="utf-8") as fh:
                diag = json.load(fh)
            self.assertEqual(diag.get("detected_by"), "p1_gate")
            self.assertEqual(cg.read_fault_state(self.tmp), cg.FAULT)
            # 取得者失败后仍在 finally 释放：原生等待可拿到所有权。
            self.assertEqual(_raw_try_wait(self.name, 100), cg.WAIT_OBJECT_0)
        finally:
            k32.CloseHandle(keepalive)

    def test_06_closehandle_is_not_release(self):
        name = self.name + "_closehandle"
        box = {}
        # 父线程保持句柄，保证持有者线程退出后对象仍存活、可观察 abandoned。
        k32 = cg._kernel32()
        keepalive = k32.CreateMutexW(None, False, name)
        self.assertTrue(keepalive)
        try:
            def holder_thread():
                k32t = cg._kernel32()
                h = k32t.CreateMutexW(None, False, name)
                r = k32t.WaitForSingleObject(h, 2000)
                box["wait"] = int(r)
                k32t.CloseHandle(h)  # 只关句柄，不 ReleaseMutex；线程随后退出
                box["closed"] = True

            t = threading.Thread(target=holder_thread)
            t.start()
            t.join(3)
            self.assertEqual(box.get("wait"), cg.WAIT_OBJECT_0)
            self.assertTrue(box.get("closed"))
            r = k32.WaitForSingleObject(keepalive, 200)
            self.assertEqual(int(r), cg.WAIT_ABANDONED,
                             "CloseHandle 不释放所有权；线程退出后才 abandoned")
            k32.ReleaseMutex(keepalive)
        finally:
            k32.CloseHandle(keepalive)

    def test_07_release_mutex_failure_from_non_owner(self):
        lease = self.gate.acquire("owner")
        box = {}

        def bad():
            k32 = cg._kernel32()
            ok = k32.ReleaseMutex(lease._handle)
            box["ok"] = bool(ok)
            box["err"] = ctypes.get_last_error()

        t = threading.Thread(target=bad)
        t.start()
        t.join(2)
        self.assertFalse(box.get("ok"), "非所有者 ReleaseMutex 必须失败")
        self.assertFalse(lease.released)
        # 所有者线程仍可正常释放。
        self.assertTrue(lease.release())
        self.assertTrue(lease.release_ok)

    def test_08_slow_io_waiter_timeout_not_recovery(self):
        original = cg.read_fault_state

        def slow(_marker_dir):
            time.sleep(0.35)
            return cg.CLEAR

        cg.read_fault_state = slow
        result = {}

        def holder():
            lease = self.gate.acquire("slow_holder")
            result["held"] = True
            time.sleep(0.7)
            lease.release()
            result["holder_released"] = True

        t = threading.Thread(target=holder)
        t.start()
        time.sleep(0.05)
        other = cg.CameraGate(name=self.name, marker_dir=self.tmp, timeout_ms=60)
        try:
            other.acquire("slow_waiter")
            result["waiter"] = "acquired"
        except cg.GateDenied as exc:
            result["waiter"] = "denied"
            result["msg"] = str(exc)
        t.join(4)
        cg.read_fault_state = original
        self.assertTrue(result.get("held"))
        self.assertEqual(result.get("waiter"), "denied")
        self.assertIn("WAIT_TIMEOUT", result.get("msg", ""))
        self.assertTrue(result.get("holder_released"))


    def test_09_gatelease_release_mutex_failure_terminal(self):
        """GateLease.release() 内部 ReleaseMutex 失败：返回 False + terminal。"""
        real = cg._kernel32()

        class FailingReleaseK32:
            def __init__(self, inner):
                self._inner = inner

            def __getattr__(self, name):
                return getattr(self._inner, name)

            def ReleaseMutex(self, handle):
                return False

            def CloseHandle(self, handle):
                return True  # 不真正关闭，测试后由 real 清理句柄

        gate = cg.CameraGate(name=self.name, marker_dir=self.tmp, timeout_ms=300)
        handle = None
        cg._K32 = FailingReleaseK32(real)
        try:
            lease = gate.acquire("release_failure")
            handle = lease._handle
            self.assertIs(lease.release(), False)
            self.assertIs(lease.release_ok, False)
            self.assertTrue(gate.terminal)
        finally:
            cg._K32 = real
            if handle is not None:
                try:
                    real.ReleaseMutex(handle)  # 测试未真正释放，这里归还所有权
                    real.CloseHandle(handle)
                except Exception:
                    pass

    def test_10_observer_connect_fails_closed_on_release_failure(self):
        """ReleaseMutex 失败时 P1 不继续连接，已建立客户端被关闭，且不误报成功。"""
        from types import SimpleNamespace
        from observer import observer as ob

        opened, closed = [], []

        class FakeLease:
            fault_state = cg.CLEAR

            def release(self):
                return False

        class FakeGate:
            def acquire(self, lease_type=None):
                return FakeLease()

        class FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            def open(self):
                opened.append(True)

            def close(self):
                closed.append(True)

        original_gate, original_client = ob.get_camera_gate, ob.MjpegClient
        ob.get_camera_gate = lambda: FakeGate()
        ob.MjpegClient = FakeClient
        try:
            obs = ob.Observer.__new__(ob.Observer)
            obs.cfg = SimpleNamespace(camera=SimpleNamespace(
                host="127.0.0.1", port=81, path="/stream",
                connect_timeout_s=1, read_timeout_s=1,
                max_frame_bytes=1000, stall_timeout_s=1,
                min_frame_bytes=0, url="http://127.0.0.1:81/stream"))
            obs.log = logging.getLogger("bb8vision.test")
            obs.stats = SimpleNamespace(mark_connected=lambda _t: None)
            obs._client = None
            with self.assertRaises(ob.StreamError) as cm:
                obs._connect()
            self.assertIn("ReleaseMutex", str(cm.exception))
            self.assertIsNone(obs._client, "不得把本次连接交给 Observer")
            self.assertEqual(opened, [True])
            self.assertEqual(closed, [True], "已建立连接必须关闭")
        finally:
            ob.get_camera_gate = original_gate
            ob.MjpegClient = original_client


if __name__ == "__main__":
    unittest.main(verbosity=2)
