# -*- coding: utf-8 -*-
r"""BB-8 P2 离线测试：模拟 MJPEG 流 + 真实 Windows 互斥体多线程/多进程，不连真机、不启动 P1。

运行：
  C:\Users\[REDACTED_USER]\AppData\Local\Programs\Python\Python312\python.exe -B -m unittest discover -s G:\BB8\vision_p2\tests -v
  G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe -B -m unittest discover -s G:\BB8\vision_p2\tests -v
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import p2_frame_source as srcmod  # noqa: E402
import p2_vision  # noqa: E402
from p2_frame_source import MutexBusy, MutexError, MutexOwnerError, _Mutex  # noqa: E402

BRIDGE = r"G:\openmuse\xiaozhi-server\bridge\bridge.py"
CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mutex_probe_child.py")


def make_jpeg(seed=0):
    """结构合法的小 JPEG（不解码，只测分帧/时间戳）。"""
    def seg(m, p):
        return bytes([0xFF, m]) + (len(p) + 2).to_bytes(2, "big") + p
    parts = [
        b"\xff\xd8",
        seg(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"),
        seg(0xDB, b"\x00" + bytes([65 + seed]) * 64),
        seg(0xDA, b"\x01\x01\x00\x00\x3f\x00"),
        bytes([80 + seed]) * 180 + b"\xff\x00" + b"\xff\xd0",
        b"\xff\xd9",
    ]
    return b"".join(parts)


class FakeStreamServer:
    """本地 127.0.0.1 假 MJPEG 服务器。

    script 可按连接序号指定行为：
      "header_only" —— 只回 HTTP 200 + multipart 头，永远不发完整 JPEG；
      "frames"      —— 正常循环发送 jpegs。
    """

    def __init__(self, jpegs=None, interval=0.05, no_frames=False, script=None):
        self.jpegs = jpegs or []
        self.interval = interval
        self.no_frames = no_frames
        self.script = script
        self.conn_idx = 0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.stop_evt = threading.Event()
        self.connections = 0
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _mode(self):
        if self.script:
            return self.script[min(self.conn_idx, len(self.script) - 1)]
        return "header_only" if self.no_frames else "frames"

    def _serve_conn(self, conn, mode):
        try:
            conn.settimeout(0.5)
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
            conn.sendall(b"HTTP/1.1 200 OK\r\n"
                         b"Content-Type: multipart/x-mixed-replace; boundary=x\r\n\r\n")
            if mode == "header_only":
                while not self.stop_evt.is_set():
                    time.sleep(0.2)
                return
            for j in self.jpegs:
                if self.stop_evt.is_set():
                    break
                conn.sendall(b"--x\r\nContent-Type: image/jpeg\r\n\r\n" + j + b"\r\n")
                time.sleep(self.interval)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _run(self):
        self.sock.settimeout(0.2)
        while not self.stop_evt.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            mode = self._mode()
            self.conn_idx += 1
            self.connections += 1
            # 每个连接独立线程：重连必须能被 accept，否则测不到真实重连行为
            threading.Thread(target=self._serve_conn, args=(conn, mode),
                             daemon=True).start()

    def close(self):
        self.stop_evt.set()
        try:
            self.sock.close()
        except OSError:
            pass
        self.thread.join(timeout=2)


def fresh_config(srv, **kw):
    name = "Local\\BB8P2Test_" + uuid.uuid4().hex
    d = dict(host="127.0.0.1", port=srv.port, path="/stream",
             connect_timeout=0.5, read_timeout=0.4, stall_timeout=1.0,
             max_frame_bytes=262144, max_age_ms=1000, max_attempts=2,
             backoff_s=0.05, mutex_name=name)
    d.update(kw)
    return srcmod.SourceConfig(**d)


def handle_count():
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetProcessHandleCount.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k32.GetProcessHandleCount.restype = wintypes.BOOL
    n = wintypes.DWORD(0)
    k32.GetProcessHandleCount(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(n))
    return int(n.value)


class TestFrameParsing(unittest.TestCase):
    def test_scan_thumbnail_like_ffd9_not_truncated(self):
        j = make_jpeg()
        inner = b"\xff\xd8" + b"\xff\xdb" + (4).to_bytes(2, "big") + b"\x00\x01" + b"\xff\xd9"
        payload = b"Exif\x00\x00" + inner
        framed = (b"\xff\xd8" + b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
                  + j[2:-2] + b"\xff\xd9")
        self.assertLess(framed.find(b"\xff\xd9") + 2, len(framed), "首个 FFD9 只是缩略图尾")
        self.assertEqual(srcmod.scan_jpeg_end(framed, 0), len(framed))

    def test_scan_incomplete_returns_none(self):
        j = make_jpeg()
        self.assertIsNone(srcmod.scan_jpeg_end(j[:-2], 0))


class TestFrameStore(unittest.TestCase):
    def test_latest_and_stale_rejection(self):
        st = srcmod.FrameStore()
        self.assertIsNone(st.get(1000))
        st.put(make_jpeg())
        self.assertIsNotNone(st.get(1000))
        time.sleep(0.12)
        self.assertIsNone(st.get(20), "超过 max_age_ms 的帧必须拒绝")
        self.assertIsNotNone(st.get(1000))
        self.assertEqual(st.stats()["seq"], 1)


class TestWindowsMutexOwnership(unittest.TestCase):
    """真实 Windows 命名互斥体：同一线程取得/释放，跨线程拒绝，跨进程验证。"""

    def test_same_thread_ownership_and_cross_thread_release_refused(self):
        name = "Local\\BB8P2Owner_" + uuid.uuid4().hex
        m = _Mutex(name)
        box = {}

        def holder():
            box["state"] = m.acquire_in_current_thread(0)
            time.sleep(0.45)
            box["released"] = m.release_owned()

        t = threading.Thread(target=holder, daemon=True)
        t.start()
        t0 = time.monotonic()
        while "state" not in box and time.monotonic() - t0 < 3:
            time.sleep(0.01)
        self.assertEqual(box.get("state"), "acquired")

        # 另一线程不能误释放（Windows 要求释放线程=取得线程）
        with self.assertRaises(MutexOwnerError):
            m.release_owned()

        result = {}

        def other():
            m2 = _Mutex(name)
            try:
                st = m2.acquire_in_current_thread(0)
                m2.release_owned()
                result["v"] = "acquired:" + st
            except MutexBusy:
                result["v"] = "busy"

        t2 = threading.Thread(target=other, daemon=True)
        t2.start()
        t2.join(timeout=3)
        self.assertEqual(result.get("v"), "busy", "持锁期间另一线程不得取得")

        t.join(timeout=3)
        self.assertIn("released", box, "取得线程必须能成功释放")
        t3 = threading.Thread(target=other, daemon=True)
        t3.start()
        t3.join(timeout=3)
        self.assertTrue(result.get("v", "").startswith("acquired"),
                        "释放后另一线程必须能正常取得")

    def test_release_mutex_failure_is_not_ignored(self):
        name = "Local\\BB8P2RelFail_" + uuid.uuid4().hex
        m = _Mutex(name)

        class FakeCtypes:
            @staticmethod
            def get_last_error():
                return 5

        class FakeK32:
            @staticmethod
            def CreateMutexW(a, b, c):
                return 12345

            @staticmethod
            def WaitForSingleObject(a, b):
                return srcmod.WAIT_OBJECT_0

            @staticmethod
            def ReleaseMutex(a):
                return False

            @staticmethod
            def CloseHandle(a):
                return True

        m._k32 = lambda: (FakeCtypes, FakeK32)
        self.assertEqual(m.acquire_in_current_thread(0), "acquired")
        with self.assertRaises(MutexError) as ctx:
            m.release_owned()
        self.assertIn("ReleaseMutex 失败", str(ctx.exception))
        self.assertIsNone(m._handle, "失败后也必须关闭句柄")

    def test_no_handle_leak_over_30_acquire_release_cycles(self):
        if os.name != "nt":
            self.skipTest("仅 Windows 有效")
        name = "Local\\BB8P2Leak_" + uuid.uuid4().hex
        before = handle_count()
        for _ in range(30):
            m = _Mutex(name)
            m.acquire_in_current_thread(0)
            m.release_owned()
        after = handle_count()
        print("MEASURE mutex_handle_delta=%d (before=%d after=%d)" %
              (after - before, before, after))
        self.assertLessEqual(after - before, 2, "30 次真实互斥体循环不得泄漏句柄")

    def test_cross_process_busy_then_ok(self):
        if os.name != "nt":
            self.skipTest("仅 Windows 有效")
        name = "Local\\BB8P2Proc_" + uuid.uuid4().hex
        m = _Mutex(name)
        m.acquire_in_current_thread(0)
        child_env = dict(os.environ)
        child_env["PYTHONIOENCODING"] = "utf-8"
        try:
            r1 = subprocess.run([sys.executable, "-B", CHILD, name],
                                capture_output=True, text=True, timeout=10,
                                encoding="utf-8", errors="replace", env=child_env)
            self.assertTrue((r1.stdout or "").strip().startswith("BUSY"),
                            "持锁期间另一进程必须拿不到：%r" % r1.stdout)
        finally:
            m.release_owned()
        r2 = subprocess.run([sys.executable, "-B", CHILD, name],
                            capture_output=True, text=True, timeout=10,
                            encoding="utf-8", errors="replace", env=child_env)
        self.assertTrue((r2.stdout or "").strip().startswith("OK"),
                        "释放后另一进程必须能取得：%r" % r2.stdout)
        print("MEASURE cross_process busy=%r ok=%r" %
              (r1.stdout.strip()[:40], r2.stdout.strip()[:40]))


class TestLiveFrameSource(unittest.TestCase):
    def test_latest_frame_with_monotonic_age(self):
        jpegs = [make_jpeg(i) for i in range(6)]
        srv = FakeStreamServer(jpegs, interval=0.04)
        fs = srcmod.FrameSource(fresh_config(srv))
        try:
            got = None
            t0 = time.monotonic()
            while time.monotonic() - t0 < 3.0:
                got = fs.get(1000)
                if got is not None:
                    break
                time.sleep(0.02)
            self.assertIsNotNone(got, "必须从模拟流拿到帧")
            self.assertIn(got[0], jpegs)
            self.assertGreaterEqual(got[1], 0.0)
            self.assertLess(got[1], 1000.0)
            st = fs.stats()
            self.assertEqual(st["attempts"], 0, "有效帧后失败计数必须为 0")
            self.assertEqual(st["failures"]["valid_frames"], fs.frames_total)
            print("MEASURE frame_get_ms=%.1f frame_age_ms=%.1f seq=%d" %
                  ((time.monotonic() - t0) * 1000.0, got[1], got[2]))
        finally:
            fs.stop()
            srv.close()

    def test_handshake_only_server_hits_retry_bound(self):
        """每次 HTTP 200 + multipart 握手成功但永无完整帧：必须在上限内 failed。"""
        srv = FakeStreamServer(no_frames=True)
        cfg = fresh_config(srv, stall_timeout=0.35, read_timeout=0.3,
                           max_attempts=3, backoff_s=0.03)
        fs = srcmod.FrameSource(cfg)
        try:
            fs.get(1000)
            t0 = time.monotonic()
            while time.monotonic() - t0 < 8.0 and fs.stats()["status"] != "failed":
                time.sleep(0.05)
            st = fs.stats()
            self.assertEqual(st["status"], "failed", "握手成功不能当作恢复，必须进入 failed")
            self.assertLessEqual(st["attempts"], cfg.max_attempts)
            self.assertGreaterEqual(st["failures"]["no_frame"], cfg.max_attempts)
            self.assertEqual(st["failures"]["valid_frames"], 0)
            self.assertIsNone(fs.get(1000))
            print("MEASURE handshake_only_exit_ms=%.0f attempts=%d no_frame=%d connections=%d" %
                  ((time.monotonic() - t0) * 1000.0, st["attempts"],
                   st["failures"]["no_frame"], srv.connections))
        finally:
            fs.stop()
            srv.close()

    def test_valid_frame_resets_failure_counter(self):
        srv = FakeStreamServer([make_jpeg()], interval=0.03,
                               script=["header_only", "frames"])
        cfg = fresh_config(srv, stall_timeout=0.35, read_timeout=0.3,
                           max_attempts=4, backoff_s=0.03)
        fs = srcmod.FrameSource(cfg)
        try:
            fs.get(1000)
            t0 = time.monotonic()
            while time.monotonic() - t0 < 8.0:
                st = fs.stats()
                if st["failures"]["valid_frames"] >= 1 and st["attempts"] == 0:
                    break
                time.sleep(0.05)
            st = fs.stats()
            self.assertGreaterEqual(st["failures"]["no_frame"], 1,
                                    "前一次连接必须因无帧失败")
            self.assertEqual(st["attempts"], 0, "有效帧必须清零失败计数")
            self.assertGreaterEqual(st["failures"]["valid_frames"], 1)
            self.assertEqual(st["status"], "streaming")
            print("MEASURE recover_ms=%.0f no_frame=%d attempts=%d frames=%d" %
                  ((time.monotonic() - t0) * 1000.0, st["failures"]["no_frame"],
                   st["attempts"], st["failures"]["valid_frames"]))
        finally:
            fs.stop()
            srv.close()

    def test_mutex_conflict_never_opens_second_connection(self):
        srv = FakeStreamServer([make_jpeg()], interval=0.05)
        cfg = fresh_config(srv)
        holder = _Mutex(cfg.mutex_name)
        holder.acquire_in_current_thread(0)
        fs = srcmod.FrameSource(cfg)
        try:
            fs.get(1000)
            t0 = time.monotonic()
            while time.monotonic() - t0 < 3 and fs.stats()["status"] == "starting":
                time.sleep(0.02)
            self.assertEqual(fs.stats()["status"], "mutex_busy")
            self.assertEqual(srv.connections, 0, "互斥体被占时不允许建立第二条视频连接")
            self.assertIsNone(fs.get(1000))
        finally:
            fs.stop()
            holder.release_owned()
            srv.close()
        fs2 = srcmod.FrameSource(cfg)
        self.assertTrue(fs2.ensure_started())
        fs2.stop()

    def test_concurrent_getters_are_thread_safe(self):
        jpegs = [make_jpeg(i) for i in range(8)]
        srv = FakeStreamServer(jpegs, interval=0.03)
        fs = srcmod.FrameSource(fresh_config(srv))
        results, errors = [], []

        def worker():
            try:
                for _ in range(60):
                    f = fs.get(1000)
                    if f is not None:
                        results.append(f)
                    time.sleep(0.01)
            except Exception as exc:
                errors.append(exc)

        try:
            threads = [threading.Thread(target=worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5)
            self.assertFalse(errors, "并发读取不得抛异常：%r" % errors[:2])
            self.assertTrue(results)
            self.assertTrue(all(r[0] in jpegs for r in results))
        finally:
            fs.stop()
            srv.close()


class TestVisionCall(unittest.TestCase):
    def test_payload_matches_existing_vision_look_and_is_non_stream(self):
        j = make_jpeg()
        payload = p2_vision.build_payload("你看到了什么", j, "Qwen/Qwen3-VL-8B-Instruct")
        self.assertNotIn("stream", payload, "源码确认 VL 非流式，不得假设支持流式输出")
        self.assertEqual(payload["max_tokens"], 300)
        self.assertEqual(payload["model"], "Qwen/Qwen3-VL-8B-Instruct")
        user = payload["messages"][1]["content"]
        self.assertTrue(user[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(user[1]["text"], "你看到了什么")
        self.assertIn("根据图片", payload["messages"][0]["content"])

        captured = {}

        class Resp:
            def __init__(self, data):
                self.data = data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return self.data

        def fake_opener(req, timeout):
            captured["timeout"] = timeout
            captured["headers"] = req.headers
            return Resp(json.dumps({"choices": [{"message": {"content": "看到了一个人"}}],
                                    "usage": {"prompt_tokens": 116, "completion_tokens": 8}}).encode())

        out = p2_vision.answer("你看到了什么", j, "Qwen/Qwen3-VL-8B-Instruct",
                               "test-key", "https://example.invalid/v1", 6.0,
                               opener=fake_opener)
        self.assertEqual(out["reply"], "看到了一个人")
        self.assertEqual(out["usage"]["prompt_tokens"], 116)
        self.assertFalse(out["stream"])
        self.assertEqual(captured["timeout"], 6.0)
        self.assertEqual(captured["headers"]["Authorization"], "Bearer test-key")
        print("MEASURE mock_vl_ms=%.1f" % out["ms"])

    def test_no_control_tool_imports(self):
        with open(os.path.join(ROOT, "p2_vision.py"), encoding="utf-8") as f:
            code = f.read()
        for forbidden in ("motor", "servo", "head_move", "move_head", "self.camera.move"):
            self.assertNotIn(forbidden, code.lower(), "P2 只读画面，不得引用控制工具")


class TestBridgeIntegration(unittest.TestCase):
    def test_default_off_and_fallback_preserved(self):
        if not os.path.exists(BRIDGE):
            self.skipTest("生产 bridge.py 不在本机")
        with open(BRIDGE, encoding="utf-8") as f:
            code = f.read()
        self.assertIn('os.environ.get("BB8_P2_LATEST_FRAME", "0")', code,
                      "P2 必须默认关闭")
        self.assertIn("if P2_LATEST_FRAME:", code)
        self.assertIn("img = capture_image()", code, "原抓图回退路径必须保留")
        self.assertIn("def vision_look(question, recent_user_texts=None):", code)
        p2pos = code.find("if P2_LATEST_FRAME:")
        cappos = code.find("img = capture_image()")
        self.assertGreater(cappos, p2pos)


if __name__ == "__main__":
    unittest.main(verbosity=2)
