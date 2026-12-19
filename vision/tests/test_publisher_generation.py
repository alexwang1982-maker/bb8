# -*- coding: utf-8 -*-
"""LatestFramePublisher 代次/所有权测试（离线，不连摄像头）。"""
import builtins
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from observer import latest_frame_io as lf


def jpeg(tag=1):
    return b"\xff\xd8" + bytes([tag % 256]) * 64 + b"\xff\xd9"


class PublisherGenerationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bb8_pub_gen_test_", dir=r"D:\Temp\opencode")
        self.path = os.path.join(self.tmp, "latest_frame.bin")
        lf._ACTIVE_OWNERS.clear()

    def tearDown(self):
        lf._ACTIVE_OWNERS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_same_process_second_publisher_refused(self):
        p1 = lf.LatestFramePublisher(self.path)
        p1.start()
        try:
            p2 = lf.LatestFramePublisher(self.path)
            with self.assertRaises(RuntimeError):
                p2.start()
        finally:
            self.assertTrue(p1.close(1.0))

    def test_02_close_success_removes_frame_and_owner(self):
        p = lf.LatestFramePublisher(self.path)
        p.start()
        p.publish(seq=1, jpeg=jpeg(1), ts_wall=time.time(), width=8, height=8)
        deadline = time.time() + 2
        while not os.path.exists(self.path) and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(os.path.exists(self.path))
        self.assertTrue(os.path.exists(lf._owner_path(self.path)))
        self.assertTrue(p.close(1.0))
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(os.path.exists(lf._owner_path(self.path)))

    def test_03_stale_owner_process_takeover(self):
        p1 = lf.LatestFramePublisher(self.path)
        p1.start()
        token1 = p1._token
        self.assertTrue(token1)
        # 模拟旧进程已退出：清掉本进程登记并让 owner 指向死亡 pid
        lf._ACTIVE_OWNERS.clear()
        with mock.patch.object(lf, "_pid_state", return_value=lf.PROC_DEAD):
            p2 = lf.LatestFramePublisher(self.path)
            p2.start()
        self.assertNotEqual(p2._token, token1)
        try:
            self.assertTrue(p2.publish(seq=2, jpeg=jpeg(2), ts_wall=time.time(),
                                       width=8, height=8))
            deadline = time.time() + 2
            while time.time() < deadline:
                fr = None
                try:
                    fr = lf.read_latest_frame(self.path, max_age_ms=10000,
                                              require_alive=False)
                except lf.FrameUnavailable:
                    pass
                if fr and fr.seq == 2:
                    break
                time.sleep(0.01)
            self.assertIsNotNone(fr)
            self.assertEqual(fr.seq, 2)
        finally:
            self.assertTrue(p2.close(1.0))
            # 旧 publisher 的 token 已失效，不得删除新帧
            p1._token = token1
            self.assertFalse(p1._owns_path())
            with open(self.path, "wb") as fh:
                fh.write(b"keep")
            if p1._thread is not None and p1._thread.is_alive():
                p1._stop = True
                p1._thread.join(1.0)
            self.assertTrue(os.path.exists(self.path))
            os.unlink(self.path)

    def test_04_close_timeout_then_old_thread_cannot_delete_new_frame(self):
        started = threading.Event()
        release = threading.Event()

        def fake_write(path, **kw):
            started.set()
            release.wait(5.0)

        original = lf.write_latest_frame
        lf.write_latest_frame = fake_write
        p1 = lf.LatestFramePublisher(self.path)
        try:
            p1.start()
            p1.publish(seq=1, jpeg=jpeg(1), ts_wall=time.time(), width=8, height=8)
            self.assertTrue(started.wait(2.0))
            self.assertFalse(p1.close(0.15))
            self.assertTrue(p1.close_timed_out)
            self.assertFalse(p1.close_complete)
            # 旧 publisher 仍登记，禁止同进程新 publisher 接管
            with self.assertRaises(RuntimeError):
                lf.LatestFramePublisher(self.path).start()
            # 释放旧线程；它不得删除帧（本测试未写帧， owner 仍属旧代次但 close 超时）
            release.set()
            deadline = time.time() + 2
            while p1.thread_alive and time.time() < deadline:
                time.sleep(0.01)
            self.assertFalse(p1.thread_alive)
            self.assertFalse(p1._owns_path())
        finally:
            release.set()
            lf.write_latest_frame = original
            lf._ACTIVE_OWNERS.clear()


    def test_05_two_processes_claim_same_path(self):
        pkg_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(self.tmp, "race_frame.bin")
        ready1 = os.path.join(self.tmp, "ready1")
        ready2 = os.path.join(self.tmp, "ready2")
        go = os.path.join(self.tmp, "go")
        child = (
            "import os,sys,time\n"
            "sys.path.insert(0, r'%s')\n"
            "from observer.latest_frame_io import LatestFramePublisher\n"
            "path, ready, go = sys.argv[1], sys.argv[2], sys.argv[3]\n"
            "open(ready,'w').close()\n"
            "while not os.path.exists(go): time.sleep(0.005)\n"
            "p = LatestFramePublisher(path)\n"
            "try:\n"
            "    p.start()\n"
            "    p.publish(seq=1, jpeg=b'\\xff\\xd8'+b'x'*64+b'\\xff\\xd9', ts_wall=time.time(), width=8, height=8)\n"
            "    print('OK')\n"
            "    time.sleep(3)\n"
            "except Exception as exc:\n"
            "    print('REFUSED')\n"
        ) % pkg_root
        procs = [subprocess.Popen([sys.executable, "-c", child, path, ready1, go],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True),
                 subprocess.Popen([sys.executable, "-c", child, path, ready2, go],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)]
        try:
            deadline = time.time() + 10
            while (not os.path.exists(ready1) or not os.path.exists(ready2)) and \
                    time.time() < deadline:
                time.sleep(0.01)
            self.assertTrue(os.path.exists(ready1) and os.path.exists(ready2))
            open(go, "w").close()
            outs = [p.communicate(timeout=20) for p in procs]
            results = [o[0].strip() for o in outs]
            self.assertEqual(results.count("OK"), 1, results)
            self.assertEqual(results.count("REFUSED"), 1, results)
        finally:
            for p in procs:
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        p.kill()


    def test_06_owner_unreadable_state_and_start_refusal(self):
        owner = lf._owner_path(self.path)
        ft, _sid = lf.get_process_identity(os.getpid())
        with open(owner, "w", encoding="utf-8") as fh:
            json.dump({"token": "t" * 32, "pid": os.getpid(), "start_filetime": ft}, fh)
        real_open = builtins.open

        def fake_open(file, *args, **kwargs):
            if os.path.abspath(str(file)) == os.path.abspath(owner):
                raise PermissionError(13, "access denied")
            return real_open(file, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=fake_open):
            state, data = lf._read_owner_state(self.path)
        self.assertEqual(state, "UNREADABLE")
        self.assertIsNone(data)
        with mock.patch("builtins.open", side_effect=fake_open):
            with self.assertRaises(RuntimeError):
                lf.LatestFramePublisher(self.path).start()

    def test_07_owner_states_without_exists_precheck(self):
        owner = lf._owner_path(self.path)
        self.assertEqual(lf._read_owner_state(self.path)[0], "MISSING")
        with open(owner, "w", encoding="utf-8") as fh:
            fh.write("{bad json")
        self.assertEqual(lf._read_owner_state(self.path)[0], "CORRUPT")
        with open(owner, "w", encoding="utf-8") as fh:
            json.dump({"token": "t", "pid": "123", "start_filetime": 1}, fh)
        self.assertEqual(lf._read_owner_state(self.path)[0], "CORRUPT")
        ft, _sid = lf.get_process_identity(os.getpid())
        with open(owner, "w", encoding="utf-8") as fh:
            json.dump({"token": "t" * 32, "pid": os.getpid(), "start_filetime": ft}, fh)
        self.assertEqual(lf._read_owner_state(self.path)[0], "OK")


if __name__ == "__main__":
    unittest.main()
