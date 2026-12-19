# -*- coding: utf-8 -*-
"""首轮实机测试后两项缺陷的离线回归测试（不连摄像头、不启动 P1/P2）。

1. event_id 跨进程唯一：同一 events.jsonl 重启后从已有最大序号继续，兼容坏行，不改历史。
2. stop_observer.ps1 竞态：观察器在停止标记后立即正常退出时脚本返回 0；
   身份不符 / 仍存活的无关进程仍 REFUSED 且不被终止。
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
if PKG_ROOT not in sys.path:
    sys.path.insert(0, PKG_ROOT)
PKG_DIR = os.path.join(PKG_ROOT, "observer")

from observer.config import EventsCfg  # noqa: E402
from observer.detector import Detection  # noqa: E402
from observer.events import EventRecorder  # noqa: E402
from observer.frames import Frame  # noqa: E402

TMP_ROOT = r"G:\BB8\tmp\test_vision"
STOP_SCRIPT = os.path.join(PKG_ROOT, "stop_observer.ps1")
EXPECTED_PYTHON = r"C:\Users\王坚\AppData\Local\Programs\Python\Python312\python.exe"
# 模拟真实观察器时，命令行必须带正式代码目录完整路径（stop 脚本收紧后的身份要求）。
OFFICIAL_ROOT_ARG = "G:\\BB8\\vision_p2\\vision\\"


def _quiet_logger():
    import logging
    log = logging.getLogger("bb8vision.test_hwtest_fixes")
    log.handlers.clear()
    log.addHandler(logging.NullHandler())
    log.propagate = False
    log.setLevel(logging.CRITICAL)
    return log


class TestEventIdAcrossRestart(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.dir = tempfile.mkdtemp(prefix="evid_", dir=TMP_ROOT)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cfg(self, **kw):
        d = dict(dir=self.dir.replace("\\", "/"), max_total=10, min_interval_s=0.0,
                 dedupe_window_s=0.0, dedupe_iou=1.0, max_per_minute=100,
                 evidence=True, evidence_subdir="evidence",
                 evidence_max_files=20, evidence_max_mb=1)
        d.update(kw)
        return EventsCfg.from_dict(d)

    def _det(self):
        return Detection(ratio=0.5, changed_cells=10, total_cells=100,
                         bbox=[0.1, 0.1, 0.4, 0.4], over_threshold=True,
                         confirmed=True, warmup=False, consecutive=2)

    def _frame(self, seq=1):
        return Frame(seq=seq, jpeg=b"\xff\xd8\xff" + b"z" * 100 + b"\xff\xd9",
                     ts_mono=0.0, ts_wall=0.0, source="test")

    def _events_path(self):
        return os.path.join(self.dir, "events.jsonl")

    def test_existing_duplicate_ids_continue_with_unique_next(self):
        """复现首轮事件文件（ev0001 多组重复）：新进程必须从最大序号+1 继续，旧内容原样保留。"""
        old_rows = [
            {"event_id": "ev0001", "ts": "2026-12-17T11:27:00.727", "seq": 7},
            {"event_id": "ev0002", "ts": "2026-12-17T11:27:15.528", "seq": 84},
            {"event_id": "ev0003", "ts": "2026-12-17T11:27:36.220", "seq": 181},
            {"event_id": "ev0004", "ts": "2026-12-17T11:27:55.250", "seq": 275},
            {"event_id": "ev0001", "ts": "2026-12-17T11:29:06.514", "seq": 7},
            {"event_id": "ev0002", "ts": "2026-12-17T11:29:31.703", "seq": 137},
            {"event_id": "ev0003", "ts": "2026-12-17T11:30:09.044", "seq": 359},
            {"event_id": "ev0004", "ts": "2026-12-17T11:30:25.223", "seq": 457},
            {"event_id": "ev0005", "ts": "2026-12-17T11:30:49.696", "seq": 601},
            {"event_id": "ev0006", "ts": "2026-12-17T11:30:59.699", "seq": 662},
        ]
        old_bytes = ("\n".join(json.dumps(r, ensure_ascii=False) for r in old_rows) + "\n").encode("utf-8")
        with open(self._events_path(), "wb") as f:
            f.write(old_bytes)

        rec = EventRecorder(self._cfg(), _quiet_logger())
        new1 = rec.maybe_record(self._frame(1), self._det(), {})
        new2 = rec.maybe_record(self._frame(2), self._det(), {})
        self.assertIsNotNone(new1)
        self.assertIsNotNone(new2)
        self.assertEqual([new1["event_id"], new2["event_id"]], ["ev0007", "ev0008"])

        with open(self._events_path(), "rb") as f:
            current = f.read()
        self.assertTrue(current.startswith(old_bytes), "不得覆盖、清空或改写已有事件内容")
        rows = [json.loads(x) for x in current.decode("utf-8").splitlines() if x.strip()]
        self.assertEqual(len(rows), len(old_rows) + 2)
        new_ids = [r["event_id"] for r in rows[len(old_rows):]]
        self.assertEqual(new_ids, ["ev0007", "ev0008"])
        existing_ids = {r["event_id"] for r in old_rows}
        self.assertTrue(set(new_ids).isdisjoint(existing_ids))
        for row in rows[len(old_rows):]:
            self.assertTrue(row.get("evidence"), "新事件应写证据字段")
            self.assertTrue(os.path.isfile(os.path.join(self.dir, row["evidence"])),
                            "证据文件应与事件 ID 对应并写入")
            self.assertTrue(os.path.basename(row["evidence"]).startswith(row["event_id"] + "_"))

    def test_second_restart_does_not_restart_numbering(self):
        rec1 = EventRecorder(self._cfg(evidence=False), _quiet_logger())
        e1 = rec1.maybe_record(self._frame(1), self._det(), {})
        e2 = rec1.maybe_record(self._frame(2), self._det(), {})
        rec2 = EventRecorder(self._cfg(evidence=False), _quiet_logger())
        e3 = rec2.maybe_record(self._frame(3), self._det(), {})
        rec3 = EventRecorder(self._cfg(evidence=False), _quiet_logger())
        e4 = rec3.maybe_record(self._frame(4), self._det(), {})
        ids = [e["event_id"] for e in (e1, e2, e3, e4)]
        self.assertEqual(ids, ["ev0001", "ev0002", "ev0003", "ev0004"])
        with open(self._events_path(), "r", encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.strip()]
        self.assertEqual([r["event_id"] for r in rows], ids)
        self.assertEqual(len(ids), len(set(ids)))

    def test_missing_events_file_starts_at_ev0001(self):
        self.assertFalse(os.path.exists(self._events_path()))
        rec = EventRecorder(self._cfg(evidence=False), _quiet_logger())
        ev = rec.maybe_record(self._frame(1), self._det(), {})
        self.assertEqual(ev["event_id"], "ev0001", "只有明确确认文件不存在才能从 ev0001 开始")

    def test_unreadable_existing_events_file_fails_closed(self):
        # 路径存在但不是可读文件（Windows 上 open 抛 PermissionError，属于 OSError）。
        # 此时无法恢复历史序号，必须失败关闭，不能回落 ev0001 生成可能重复的 ID。
        os.mkdir(self._events_path())
        with self.assertRaises(OSError):
            EventRecorder(self._cfg(evidence=False), _quiet_logger())
        self.assertTrue(os.path.isdir(self._events_path()), "失败关闭不得删除或改写历史路径")

    def test_legacy_bad_lines_and_nonstandard_ids_are_skipped(self):
        raw = (
            b"\n"
            b"{not json}\n"
            b"[1,2,3]\n"
            b'{"event_id": 123}\n'
            b'{"event_id": "custom-id"}\n'
            b'{"event_id": "ev0009"}\n'
            b'{"event_id": "ev0012"}\n'
            b'{"event_id": "ev\xc2\xb2"}\n'
            b'\xff\xfe invalid bytes\n'
        )
        with open(self._events_path(), "wb") as f:
            f.write(raw)
        rec = EventRecorder(self._cfg(evidence=False), _quiet_logger())
        ev = rec.maybe_record(self._frame(1), self._det(), {})
        self.assertEqual(ev["event_id"], "ev0013", "必须按已有合法数字序号最大值继续")
        with open(self._events_path(), "rb") as f:
            current = f.read()
        self.assertTrue(current.startswith(raw), "坏行/旧记录也必须原样保留")


FAKE_OBSERVER_SCRIPT = r'''
import json
import os
import sys
import time

stop_file, status_file = sys.argv[1], sys.argv[2]
deadline = time.time() + 30
while time.time() < deadline and not os.path.exists(stop_file):
    time.sleep(0.005)
try:
    with open(status_file, "r", encoding="utf-8") as f:
        st = json.load(f)
except Exception:
    st = {}
st["state"] = "stopped"
st["uptime_s"] = 0.1
tmp = status_file + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(st, f)
os.replace(tmp, status_file)
sys.exit(0)
'''


@unittest.skipUnless(os.name == "nt", "stop_observer.ps1 是 Windows PowerShell 脚本")
class TestStopObserverRace(unittest.TestCase):
    def setUp(self):
        if not os.path.isfile(EXPECTED_PYTHON):
            self.skipTest("本机没有测试期望的 Python312 路径")
        if not os.path.isfile(STOP_SCRIPT):
            self.skipTest("没有 stop_observer.ps1")
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.dir = tempfile.mkdtemp(prefix="stopfix_", dir=TMP_ROOT)
        self.stop_file = os.path.join(self.dir, "observer.stop")
        self.status_file = os.path.join(self.dir, "status.json")
        self.cfg_file = os.path.join(self.dir, "config.json")
        with open(os.path.join(PKG_DIR, "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        cfg.setdefault("runtime", {})
        cfg["runtime"]["stop_file"] = self.stop_file.replace("\\", "/")
        cfg["runtime"]["status_file"] = self.status_file.replace("\\", "/")
        with open(self.cfg_file, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        self.procs = []
        self.fake_script = os.path.join(self.dir, "fake_observer.py")
        with open(self.fake_script, "w", encoding="utf-8") as f:
            f.write(FAKE_OBSERVER_SCRIPT)

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                try:
                    p.kill()
                    p.wait(timeout=5)
                except Exception:
                    pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def _write_status(self, pid, state="running"):
        payload = {"state": state, "version": "0.1.1-p1",
                   "mode": "stream", "started_at": "2026-12-17T11:29:04",
                   "uptime_s": 0.0}
        if pid is not None:
            payload["pid"] = pid
        with open(self.status_file, "w", encoding="utf-8") as f:
            json.dump(payload, f)

    def _spawn_fake_observer(self):
        # 命令行带 observer.run_observer，进程路径/名称与真实观察器一致；只是假进程，不联网。
        p = subprocess.Popen([EXPECTED_PYTHON, self.fake_script,
                              self.stop_file, self.status_file, "observer.run_observer",
                              OFFICIAL_ROOT_ARG])
        self.procs.append(p)
        self._write_status(p.pid, "running")
        time.sleep(0.05)
        return p

    def _spawn_stubborn_observer(self):
        # 命令行同样是观察器，但忽略停止标记并保持运行；用于验证不会仅凭旧状态报成功或杀进程。
        p = subprocess.Popen([EXPECTED_PYTHON, "-c", "import time; time.sleep(30)",
                              "observer.run_observer", OFFICIAL_ROOT_ARG])
        self.procs.append(p)
        time.sleep(0.05)
        return p

    def _spawn_foreign_python(self):
        p = subprocess.Popen([EXPECTED_PYTHON, "-c", "import time; time.sleep(30)"])
        self.procs.append(p)
        time.sleep(0.05)
        return p

    def _run_stop(self):
        env = dict(os.environ)
        env["BB8VISION_CONFIG"] = self.cfg_file
        return subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", STOP_SCRIPT],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=40)

    def test_observer_exiting_immediately_after_stop_marker_returns_success(self):
        p = self._spawn_fake_observer()
        r = self._run_stop()
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, "收到停止标记后正常退出必须返回 0；输出：\n%s" % out)
        self.assertNotIn("REFUSED", out)
        self.assertTrue(os.path.isfile(self.stop_file), "应已写停止标记")
        self.assertEqual(p.wait(timeout=5), 0)
        with open(self.status_file, encoding="utf-8") as f:
            self.assertEqual(json.load(f).get("state"), "stopped")

    def test_foreign_live_process_is_refused_and_not_killed(self):
        p = self._spawn_foreign_python()
        self._write_status(p.pid, "running")
        r = self._run_stop()
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 1, "身份不符必须 REFUSED 返回 1；输出：\n%s" % out)
        self.assertIn("REFUSED", out)
        self.assertIsNone(p.poll(), "无关进程绝不能被终止")

    def test_stopped_status_with_live_foreign_pid_still_refused(self):
        p = self._spawn_foreign_python()
        self._write_status(p.pid, "stopped")
        r = self._run_stop()
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 1, "进程仍存活时不能只凭 stale status=stopped 判成功；输出：\n%s" % out)
        self.assertIn("REFUSED", out)
        self.assertIsNone(p.poll(), "无关进程绝不能被终止")

    def test_no_pid_with_live_observer_is_refused_and_not_killed(self):
        p = self._spawn_stubborn_observer()
        self._write_status(None, "stopped")
        r = self._run_stop()
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 1,
                         "status.json 无 pid 但新观察器进程在运行时不能返回成功；输出：\n%s" % out)
        self.assertIn("REFUSED", out)
        self.assertIsNone(p.poll(), "无法核验的新观察器进程不能被终止")

    def test_no_pid_and_no_observer_returns_success(self):
        self._write_status(None, "stopped")
        r = self._run_stop()
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0,
                         "无 pid 且确认无观察器进程在跑时应返回成功；输出：\n%s" % out)
        self.assertNotIn("REFUSED", out)

    def test_stale_stopped_status_with_new_observer_is_refused(self):
        dead = subprocess.Popen([EXPECTED_PYTHON, "-c", "pass"])
        dead.wait(timeout=10)
        p = self._spawn_stubborn_observer()
        self._write_status(dead.pid, "stopped")
        r = self._run_stop()
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 1,
                         "旧 stopped 状态 + 新观察器进程并存时不能凭旧状态返回成功；输出：\n%s" % out)
        self.assertIn("REFUSED", out)
        self.assertIsNone(p.poll(), "新观察器进程不能被终止")

    def test_already_stopped_with_no_process_returns_success(self):
        p = subprocess.Popen([EXPECTED_PYTHON, "-c", "pass"])
        p.wait(timeout=10)
        self._write_status(p.pid, "stopped")
        r = self._run_stop()
        out = r.stdout.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, "已正常停止且进程不存在应返回 0；输出：\n%s" % out)
        self.assertNotIn("REFUSED", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
