# -*- coding: utf-8 -*-
r"""真正 Windows 跨进程并发读写测试（不 mock，使用实际 latest_frame_io 实现）。

独立 writer 进程持续写入；至少两个独立 reader 进程持续读取。
检查：无半帧、无 SHA256 错误、无非预期 io_error、序号不倒退；
writer 退出后 reader 必须拒绝旧帧（producer_dead）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.dirname(HERE)
PYTHON = sys.executable

WRITER_CODE = r'''
import os, sys, time
sys.path.insert(0, sys.argv[3])
from observer.latest_frame_io import write_latest_frame
path, go = sys.argv[1], sys.argv[2]
while not os.path.exists(go):
    time.sleep(0.005)
for s in range(1, 121):
    tag = s % 256
    jpeg = b"\xff\xd8" + bytes([tag]) * (64 + (s % 32)) + b"\xff\xd9"
    write_latest_frame(path, seq=s, jpeg=jpeg, ts_wall=time.time(), width=320, height=240)
    time.sleep(0.004)
'''

READER_CODE = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[5])
from observer.latest_frame_io import read_latest_frame, FrameUnavailable
path, go, done, out = sys.argv[1:5]
while not os.path.exists(go):
    time.sleep(0.005)
count = 0
last = 0
errors = []
while not os.path.exists(done):
    try:
        fr = read_latest_frame(path, max_age_ms=10000, require_alive=True)
        count += 1
        if fr.seq < last:
            errors.append("seq_regressed:%d<%d" % (fr.seq, last))
        last = fr.seq
        if fr.width != 320 or fr.height != 240:
            errors.append("bad_dims")
        if fr.jpeg[2] != (fr.seq % 256):
            errors.append("payload_mismatch:%d" % fr.seq)
    except FrameUnavailable as exc:
        if exc.reason == "producer_dead":
            break
        if exc.reason != "missing":
            errors.append("read:%s" % exc.reason)
        time.sleep(0.001)
    except Exception as exc:
        errors.append("exc:%r" % exc)
time.sleep(0.1)
final_reason = None
try:
    fr = read_latest_frame(path, max_age_ms=100000, require_alive=True)
    final_reason = "accepted:%d" % fr.seq
except FrameUnavailable as exc:
    final_reason = exc.reason
except Exception as exc:
    final_reason = "exc:%r" % exc
with open(out, "w", encoding="utf-8") as fh:
    json.dump({"count": count, "last": last, "errors": errors, "final": final_reason}, fh)
'''


class CrossProcessLatestFrameTests(unittest.TestCase):
    def setUp(self):
        base = r"D:\Temp\opencode"
        os.makedirs(base, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="bb8_lf_xproc_", dir=base)
        self.path = os.path.join(self.tmp, "latest_frame.bin")
        self.go = os.path.join(self.tmp, "go")
        self.done = os.path.join(self.tmp, "done")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                try:
                    p.kill()
                    p.wait(timeout=5)
                except Exception:
                    pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cross_process_writer_two_readers(self):
        writer = subprocess.Popen(
            [PYTHON, "-B", "-c", WRITER_CODE, self.path, self.go, PKG_ROOT],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(writer)
        readers = []
        outs = []
        for i in range(2):
            out = os.path.join(self.tmp, "reader_%d.json" % i)
            outs.append(out)
            r = subprocess.Popen(
                [PYTHON, "-B", "-c", READER_CODE, self.path, self.go, self.done,
                 out, PKG_ROOT],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            readers.append(r)
            self.procs.append(r)
        time.sleep(0.1)
        with open(self.go, "w", encoding="utf-8") as fh:
            fh.write("go")
        wout, werr = writer.communicate(timeout=120)
        self.assertEqual(writer.returncode, 0, "writer failed: %s %s" % (wout, werr))
        with open(self.done, "w", encoding="utf-8") as fh:
            fh.write("done")
        for i, r in enumerate(readers):
            rout, rerr = r.communicate(timeout=120)
            self.assertEqual(r.returncode, 0, "reader%d failed: %s %s" % (i, rout, rerr))
            with open(outs[i], encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertGreater(data["count"], 0, "reader%d 未读到任何帧" % i)
            self.assertEqual(data["errors"], [], "reader%d 错误：%s" % (i, data["errors"]))
            self.assertEqual(data["final"], "producer_dead",
                             "writer 退出后 reader%d 必须拒绝旧帧，实际=%s" % (i, data["final"]))
            self.assertGreater(data["last"], 0)
        leftovers = [f for f in os.listdir(self.tmp) if ".tmp." in f]
        self.assertEqual(leftovers, [], "不应残留半写入临时文件")


if __name__ == "__main__":
    unittest.main(verbosity=2)
