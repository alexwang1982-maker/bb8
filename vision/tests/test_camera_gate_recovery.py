# -*- coding: utf-8 -*-
"""CameraGate 受控恢复与三态核验测试（离线，不连摄像头）。"""
import os
import shutil
import tempfile
import threading
import unittest
import uuid
from unittest import mock

from observer import camera_gate as cg


class CameraGateRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bb8_gate_rec_test_", dir=r"D:\Temp\opencode")
        self.name = "Local\\BB8GateTest_%s" % uuid.uuid4().hex
        self.p1_pid = 123456
        self.p1_ft = 123456789
        self.session = 7

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fault(self, detail="test"):
        self.assertTrue(cg.persist_fault(self.tmp, self.name, detail))

    def _begin(self, gate=None):
        with mock.patch.object(cg, "_session_of_pid", return_value=self.session):
            return cg.begin_recovery(self.tmp, gate or self.name,
                                     p1_pid=self.p1_pid,
                                     p1_start_filetime=self.p1_ft)

    def _recover(self, gate=None, session=None, p1_pid=None, p1_ft=None, timeout_ms=0):
        with mock.patch.object(cg, "_session_of_pid", return_value=self.session):
            return cg.recover_camera_fault(
                self.tmp, gate or self.name,
                self.session if session is None else session,
                self.p1_pid if p1_pid is None else p1_pid,
                self.p1_ft if p1_ft is None else p1_ft,
                timeout_ms)

    def test_01_persist_failure_terminal_and_deny(self):
        bad_dir = os.path.join(self.tmp, "not_a_dir")
        with open(bad_dir, "wb") as fh:
            fh.write(b"x")
        self.assertFalse(cg.persist_fault(bad_dir, self.name, "fail"))
        self.assertEqual(cg.read_fault_state(bad_dir), cg.UNKNOWN)
        gate = cg.CameraGate(name=self.name, marker_dir=bad_dir, timeout_ms=100)
        with self.assertRaises(cg.GateDenied):
            gate.acquire()
        self.assertTrue(gate.terminal)

    def test_02_begin_recovery_requires_fault_and_identity(self):
        self.assertFalse(self._begin())
        self._fault()
        self.assertTrue(self._begin())
        self.assertFalse(self._begin())
        self.assertEqual(cg.read_fault_state(self.tmp), cg.PENDING)
        self.assertFalse(cg.begin_recovery(self.tmp, self.name,
                                           p1_pid=self.p1_pid, p1_start_filetime=0))

    def test_03_pending_write_failure_keeps_fault(self):
        self._fault()
        with mock.patch.object(cg, "_session_of_pid", return_value=self.session), \
                mock.patch.object(cg, "_atomic_write_text", side_effect=OSError("boom")):
            self.assertFalse(cg.begin_recovery(self.tmp, self.name,
                                               p1_pid=self.p1_pid,
                                               p1_start_filetime=self.p1_ft))
        self.assertEqual(cg.read_fault_state(self.tmp), cg.FAULT)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "CAMERA_FAULT")))

    def test_04_recover_refuses_alive_unknown_and_session_mismatch(self):
        self._fault()
        self.assertTrue(self._begin())
        with mock.patch.object(cg, "_process_state", return_value=cg.PROC_ALIVE):
            self.assertFalse(self._recover())
        with mock.patch.object(cg, "_process_state", return_value=cg.PROC_UNKNOWN):
            self.assertFalse(self._recover())
        with mock.patch.object(cg, "_process_state", return_value=cg.PROC_DEAD):
            self.assertFalse(self._recover(session=self.session + 1))
        self.assertEqual(cg.read_fault_state(self.tmp), cg.PENDING)

    def test_05_gate_name_mismatch(self):
        self._fault()
        self.assertTrue(self._begin())
        with mock.patch.object(cg, "_process_state", return_value=cg.PROC_DEAD):
            self.assertFalse(self._recover(gate=self.name + "_other"))

    def test_06_wait_failed_and_wait_abandoned_release(self):
        self._fault()
        self.assertTrue(self._begin())
        with mock.patch.object(cg, "_process_state", return_value=cg.PROC_DEAD), \
                mock.patch.object(cg, "_raw_acquire", return_value=(None, cg.WAIT_FAILED)):
            self.assertFalse(self._recover())
        released = []
        with mock.patch.object(cg, "_process_state", return_value=cg.PROC_DEAD), \
                mock.patch.object(cg, "_raw_acquire",
                                  return_value=(object(), cg.WAIT_ABANDONED)), \
                mock.patch.object(cg, "_raw_release", side_effect=lambda h: released.append(h)):
            self.assertFalse(self._recover())
        self.assertEqual(len(released), 1, "WAIT_ABANDONED 必须释放所有权后再拒绝")

    def test_07_recover_refuses_when_gate_held(self):
        self._fault()
        self.assertTrue(self._begin())
        ready = threading.Event()
        stop = threading.Event()

        def holder():
            h, _wait = cg._raw_acquire(self.name, 0)
            ready.set()
            stop.wait(5.0)
            cg._raw_release(h)

        t = threading.Thread(target=holder, daemon=True)
        t.start()
        self.assertTrue(ready.wait(2.0))
        try:
            with mock.patch.object(cg, "_process_state", return_value=cg.PROC_DEAD):
                self.assertFalse(self._recover())
        finally:
            stop.set()
            t.join(2.0)
        self.assertEqual(cg.read_fault_state(self.tmp), cg.PENDING)

    def test_08_recover_succeeds_only_with_all_conditions(self):
        self._fault()
        self.assertTrue(self._begin())
        with mock.patch.object(cg, "_process_state", return_value=cg.PROC_DEAD):
            self.assertTrue(self._recover())
        self.assertEqual(cg.read_fault_state(self.tmp), cg.CLEAR)

    def test_09_no_auto_clear_on_acquire(self):
        self._fault("abandoned")
        gate = cg.CameraGate(name=self.name, marker_dir=self.tmp, timeout_ms=100)
        for _ in range(3):
            with self.assertRaises(cg.GateDenied):
                gate.acquire()
        self.assertEqual(cg.read_fault_state(self.tmp), cg.FAULT)


if __name__ == "__main__":
    unittest.main()
