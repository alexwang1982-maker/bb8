# -*- coding: utf-8 -*-
r"""BB-8 R7 安全不变量退化修复 —— 可重复离线测试（不连硬件、不构建、不刷机）。

两部分：
 A. 源码结构断言：静态解析 bb8_board.cc / bb8_motor.cc，证明
    - 所有 Brake() 调用点都经过失败处理（无裸调用）；
    - 收尾三态归因、安全/代次复核、看门狗按路重试、SafetyReset 闸门存在。
 B. 决策模型：用 Python 逐路径镜像 5 类场景的归因逻辑（收尾竞态、回中归因、
    刹车写失败、解锁时刹车失败、看门狗重试），验证不变量成立。

说明：这是解析 + 决策序列模型测试（与 R7 历史方法一致），证明源码结构与
归因顺序；不替代真机并发/硬件故障注入证据。
"""
from __future__ import annotations

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BOARD_DIR = os.path.dirname(HERE)
BOARD_CC = os.path.join(BOARD_DIR, "bb8_board.cc")
MOTOR_CC = os.path.join(BOARD_DIR, "bb8_motor.cc")

with open(BOARD_CC, encoding="utf-8") as fh:
    BOARD = fh.read()
with open(MOTOR_CC, encoding="utf-8") as fh:
    MOTOR = fh.read()


# ---------------- B. 决策模型（逐路径） ----------------
class Finish:
    OK = "kOk"
    LATCH = "kSafetyLatched"
    HWFAIL = "kHwWriteFail"


def model_motor_finish(blocked, gen_ok, brake_ok):
    """MotorFinish: 安全复核+代次复核+刹车结果判断，全通过才 kOk。"""
    if not brake_ok:
        return Finish.HWFAIL          # 刹车写失败优先于其他归因，进入持久故障
    if blocked or not gen_ok:
        return Finish.LATCH
    return Finish.OK


def model_do_head_center(move_results, center_active):
    """DoHeadCenter: 先传播安全停止，再判 CenterActive（不得用中心覆盖安全停止）。"""
    for r in move_results:
        if r.startswith(("stopped:", "failed:", "blocked:")):
            return r                   # 安全停止/失败优先，忽略 center_active
        if center_active:
            return "ok: centered"
    return "blocked: center switch not triggered (C SW 2 wires not connected)"


def model_record_brake(brake_ok, motor_hw_fault, fault, pending):
    """RecordBrakeResult: 失败或 hw_fault 都进持久故障+pending。返回 (新fault,新pending,本次ok)。"""
    hw_bad = (not brake_ok) or motor_hw_fault
    if hw_bad:
        fault = True
        pending = True
    return fault, pending, (not hw_bad)


def model_safety_reset(head_brake_ok, drive_brake_ok, head_hw, drive_hw,
                       latched_states):
    """SafetyReset: 两路刹车成功且硬件故障解除才清锁存，否则拒绝。返回 (是否解锁,新锁存)。"""
    hw_clear = (not head_hw) and (not drive_hw)
    if not (head_brake_ok and drive_brake_ok and hw_clear):
        return False, dict(latched_states)             # 拒绝：锁存保持
    return True, {k: False for k in latched_states}    # 放行：清域 P/R


def model_watchdog_retry(head_pending, drive_pending, head_brake_ok, drive_brake_ok,
                         head_hw, drive_hw):
    """看门狗: 仅成功路清 pending，失败路保留。"""
    if head_pending and head_brake_ok and not head_hw:
        head_pending = False
    if drive_pending and drive_brake_ok and not drive_hw:
        drive_pending = False
    return head_pending, drive_pending


class DecisionModelTests(unittest.TestCase):
    # 场景1：收尾竞态 —— 收尾时恰好发生安全锁存
    def test_s1_finish_latch_not_ok(self):
        self.assertEqual(model_motor_finish(True, True, True), Finish.LATCH)
        self.assertEqual(model_motor_finish(False, False, True), Finish.LATCH)  # 代次失效
        self.assertEqual(model_motor_finish(True, False, True), Finish.LATCH)

    def test_s2_finish_all_pass_ok(self):
        self.assertEqual(model_motor_finish(False, True, True), Finish.OK)

    # 场景2：回中归因 —— 安全停止不能被 CenterActive 覆盖
    def test_s3_center_cannot_override_safety_stop(self):
        out = model_do_head_center(["stopped: safety stop during head move"], center_active=True)
        self.assertTrue(out.startswith("stopped:"), out)
        out2 = model_do_head_center(["failed: brake write error on head finish"], center_active=True)
        self.assertTrue(out2.startswith("failed:"), out2)

    def test_s4_center_ok_when_no_safety(self):
        self.assertEqual(model_do_head_center(["ok: center reached"], True), "ok: centered")

    # 场景3：刹车写失败 —— 进持久故障 + pending，且优先归因 HWFAIL
    def test_s5_brake_fail_latches_fault_and_pending(self):
        fault, pending, ok = model_record_brake(False, False, False, False)
        self.assertTrue(fault); self.assertTrue(pending); self.assertFalse(ok)
        f2, p2, ok2 = model_record_brake(True, True, False, False)
        self.assertTrue(f2); self.assertTrue(p2); self.assertFalse(ok2)  # motor 自报 hw_fault
        f3, p3, ok3 = model_record_brake(True, False, False, False)
        self.assertFalse(f3); self.assertFalse(p3); self.assertTrue(ok3)

    def test_s6_hwfail_priority_over_latch(self):
        self.assertEqual(model_motor_finish(True, False, False), Finish.HWFAIL)

    # 场景4：解锁时刹车失败 —— 拒绝解锁
    def test_s7_safety_reset_refuses_on_brake_fail(self):
        st = {"estop": True, "drive_fault": True}
        unlocked, newst = model_safety_reset(True, False, False, False, st)
        self.assertFalse(unlocked)
        self.assertTrue(all(newst.values()))  # 锁存保持

    def test_s8_safety_reset_refuses_on_hw_fault(self):
        st = {"estop": True}
        unlocked, _ = model_safety_reset(True, True, True, False, st)
        self.assertFalse(unlocked)

    def test_s9_safety_reset_unlocks_when_all_ok(self):
        st = {"estop": True, "drive_fault": True, "head_fault": False}
        unlocked, newst = model_safety_reset(True, True, False, False, st)
        self.assertTrue(unlocked)
        self.assertFalse(any(newst.values()))

    # 场景5：看门狗重试 —— 仅成功路清 pending
    def test_s10_watchdog_only_success_side_clears(self):
        h, d = model_watchdog_retry(True, True, True, False, False, True)
        self.assertFalse(h)  # head 成功 → 清
        self.assertTrue(d)   # drive 失败 → 保留

    def test_s11_watchdog_hw_fault_keeps_pending(self):
        h, d = model_watchdog_retry(True, True, True, True, True, False)
        self.assertTrue(h)   # head 虽 brake_ok 但 hw_fault → 保留
        self.assertFalse(d)


# ---------------- A. 源码结构断言 ----------------
class SourceStructureTests(unittest.TestCase):
    def test_a01_all_brake_calls_go_through_failure_handler(self):
        # bb8_board.cc 中除 RecordBrakeResult 内部与看门狗重试(显式判定)外，
        # 不得有 "xxx.Brake();" 这种忽略返回值的裸调用。
        lines = BOARD.splitlines()
        raw = []
        for i, ln in enumerate(lines, 1):
            if ".Brake()" not in ln:
                continue
            s = ln.strip()
            # 允许：RecordBrakeResult 内部的 const bool brake_ret = motor.Brake();
            # 允许：看门狗 const bool ok = head_motor_.Brake()/drive_motor_.Brake();
            if s.startswith("const bool brake_ret =") or s.startswith("const bool ok ="):
                continue
            raw.append((i, s))
        self.assertEqual(raw, [], "发现忽略返回值的裸 Brake() 调用：%r" % raw)

    def test_a02_brake_all_uses_record_result(self):
        m = re.search(r"void BrakeAll\(\)\s*\{(.*?)\n    \}", BOARD, re.S)
        self.assertIsNotNone(m, "BrakeAll 未找到")
        body = m.group(1)
        self.assertIn("RecordBrakeResult(head_motor_, false)", body)
        self.assertIn("RecordBrakeResult(drive_motor_, true)", body)
        self.assertNotIn(".Brake()", body)

    def test_a03_finish_status_tristate(self):
        self.assertIn("enum class FinishStatus", BOARD)
        for k in ("kOk", "kSafetyLatched", "kHwWriteFail"):
            self.assertIn(k, BOARD)

    def test_a04_motor_finish_checks_safety_gen_and_brake(self):
        m = re.search(r"FinishStatus MotorFinish\(.*?\n    \}", BOARD, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn("Blocked()", body)
        self.assertIn("safety_gen_.load()", body)
        self.assertIn("RecordBrakeResult", body)
        self.assertIn("kHwWriteFail", body)
        self.assertIn("kSafetyLatched", body)
        self.assertIn("kOk", body)

    def test_a05_head_center_safety_before_center(self):
        # 每个 MoveHead 调用之后，stopped/failed/blocked 的检查必须出现在 CenterActive 之前
        body = BOARD[BOARD.index("std::string DoHeadCenter"):BOARD.index("std::string DoSelftest")]
        for m in re.finditer(r"std::string r = MoveHead\(", body):
            seg = body[m.end():m.end() + 400]
            pos_stop = seg.find('r.rfind("stopped:", 0)')
            pos_fail = seg.find('r.rfind("failed:", 0)')
            pos_center = seg.find("if (CenterActive())")
            self.assertGreater(pos_stop, -1)
            self.assertGreater(pos_fail, -1)
            self.assertGreater(pos_center, -1)
            self.assertLess(pos_stop, pos_center, "stopped 检查必须在 CenterActive 之前")
            self.assertLess(pos_fail, pos_center, "failed 检查必须在 CenterActive 之前")

    def test_a06_safety_reset_gate(self):
        m = re.search(r"void SafetyReset\(const char\* source\)\s*\{(.*?)\n    \}", BOARD, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("RecordBrakeResult(head_motor_, false)", body)
        self.assertIn("RecordBrakeResult(drive_motor_, true)", body)
        self.assertIn("head_motor_.hw_fault()", body)
        self.assertIn("drive_motor_.hw_fault()", body)
        self.assertIn("return;", body, "刹车失败必须有拒绝解锁的分支")
        # 拒绝分支必须在清 estop 之前
        self.assertLess(body.index("return;"), body.index("estop_.exchange(false)"))

    def test_a07_watchdog_retry_present_and_per_side(self):
        m = re.search(r"void RetryBrakesWhileLatched\(\)\s*\{(.*?)\n    \}", BOARD, re.S)
        self.assertIsNotNone(m, "缺少看门狗锁定态重试函数")
        body = m.group(1)
        self.assertIn("hw_err_head_pending_", body)
        self.assertIn("hw_err_drive_pending_", body)
        self.assertIn("head_motor_.Brake()", body)
        self.assertIn("drive_motor_.Brake()", body)
        self.assertIn("!head_motor_.hw_fault()", body)
        self.assertIn("!drive_motor_.hw_fault()", body)
        # 看门狗不得清持久锁存或 estop
        self.assertNotIn("estop_.store", body)
        self.assertNotIn("head_fault_.store(false)", body)
        self.assertNotIn("drive_fault_.store(false)", body)
        # 必须被调用
        self.assertIn("RetryBrakesWhileLatched()", BOARD[BOARD.index("void WatchdogLoop"):])

    def test_a08_motor_success_clears_hw_fault(self):
        # motor 写成功必须清 hw_fault，否则故障粘滞、SafetyReset 永远无法满足"硬件故障已解除"
        m = re.search(r"bool Bb8Motor::WriteDutyPercent\(.*?\n\}", MOTOR, re.S)
        self.assertIsNotNone(m)
        self.assertIn("hw_fault_.store(false)", m.group(0))

    def test_a09_channel_naming(self):
        # 不允许把 B 通道描述成双底盘驱动电机；A=头部旋转，B=独轮驱动
        self.assertNotIn("双底盘", BOARD)
        self.assertNotIn("dual drive", BOARD.lower())
        self.assertIn("头部旋转", BOARD)
        self.assertIn("独轮驱动", BOARD)


if __name__ == "__main__":
    unittest.main(verbosity=2)
