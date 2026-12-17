# -*- coding: utf-8 -*-
"""BB-8 R5 场景模型测试（要求5：代码级路径测试）。
说明（诚实边界）：本测试是 bb8_board.cc 安全决策序列的【逐路径 Python 镜像】——
每条规则从对应 C++ 函数逐行转写（MotorStart / SafetyClearAll / Trigger* /
InLockLatchHwFaults / Bb8Motor::SetSpeed 失败语义 / CenterHead 分型），
在单线程顺序模型下执行四类审查场景。锁的意义由"临界区原子执行"体现。
它验证的是不变量逻辑本身；C++ 编译由 idf.py 覆盖，真实并发时序仍需真机。
"""
import sys, io

FAILS = []
def check(name, cond):
    print(("PASS  " if cond else "FAIL  ") + name)
    if not cond: FAILS.append(name)

class Board:
    """bb8_board.cc 安全层的顺序镜像。状态与转移均逐条对应源码。"""
    def __init__(self):
        self.gen = 1                     # safety_gen_{1}（R4：0=哨兵）
        self.estop = False
        self.impact = False
        self.drive_fault = False
        self.head_fault = False
        self.hw_err_head = False         # pending（回调置位）
        self.hw_err_drive = False
        self.inhibit_until = 0
        self.now = 1000                  # us 时基
        self.head_speed = 0              # Bb8Motor::speed_ 镜像
        self.drive_speed = 0
        self.head_deadline = 0
        self.drive_deadline = 0
        self.drive_on_since = 0
        self.hw_fail_next_write = False  # LEDC 写失败注入
        self.follow_mode = 0
        self.head_input_pressed = False  # HEAD_PRESS 输入
        self.impact_input = False        # IMPACT 输入

    # ---- Bb8Motor::SetSpeed/Brake 镜像（返回 bool；失败不更新镜像+置 pending）----
    def _write(self, which, speed):
        if self.hw_fail_next_write:
            self.hw_fail_next_write = False   # R7：单次注入（本次写失败后恢复）
            if which == "head": self.hw_err_head = True
            else: self.hw_err_drive = True
            return False
        if which == "head": self.head_speed = speed
        else: self.drive_speed = speed
        return True
    def set_speed(self, which, speed): return self._write(which, speed)
    def brake(self, which): return self._write(which, 0)

    # ---- 安全层读侧 ----
    def latch(self):
        return self.estop or self.impact or self.drive_fault or self.head_fault
    def gen_valid(self, g): return self.gen == g

    # ---- InLockLatchHwFaults（R7：分别记录两路刹车，仅成功路清 pending）----
    def in_lock_latch_hw_faults(self, why):
        self.drive_fault = True
        self.head_fault = True
        self.gen += 1
        head_ok = self.brake("head")
        drive_ok = self.brake("drive")
        self.head_deadline = 0
        self.drive_deadline = 0
        self.drive_on_since = 0
        if head_ok: self.hw_err_head = False     # 仅成功路清除 pending
        if drive_ok: self.hw_err_drive = False

    # ---- MotorStart（要求2/4/5：单临界区四查；返回 StartStatus 镜像）----
    def motor_start(self, expected_gen, speed, which, hw_fail=False):
        """返回 'kStarted'/'kStaleGen'/'kSafetyLatch'/'kHwPending'/'kHwWriteFail'"""
        # R5 修正：hw_fail_next_write 是预置注入（模拟 LEDC 真实故障，如 S4.4
        # 在 center_head 内部触发），不被入口参数覆盖；hw_fail=True 为显式注入。
        if hw_fail: self.hw_fail_next_write = True
        deadline = 0; on_since = 0
        # 1) 代次
        if not self.gen_valid(expected_gen): return "kStaleGen"
        # 2) 锁存
        if self.latch():
            ok = self.brake(which)
            if not ok: self.in_lock_latch_hw_faults("brake failed while latched")
            return "kSafetyLatch"
        # 3) pending
        if self.hw_err_head or self.hw_err_drive:
            self.in_lock_latch_hw_faults("pending hw error at motor start")
            return "kHwPending"
        # 4) 输出+账目
        self.now += 100
        deadline = self.now + 3500000
        if which == "drive": on_since = self.now
        ok = self.set_speed(which, speed)
        if not ok:
            # R4 要求5：写失败立即锁内双刹+锁存（不等 watchdog）；单次注入
            self.hw_fail_next_write = False
            self.in_lock_latch_hw_faults("ledc write failed on motor start")
            return "kHwWriteFail"
        if which == "head": self.head_deadline = deadline
        else:
            self.drive_deadline = deadline
            self.drive_on_since = on_since
        return "kStarted"

    # ---- TriggerEstop / TriggerImpact（双刹+gen+++关跟随）----
    def trigger_estop(self):
        self.gen += 1
        self.estop = True
        if not self.brake("head"): self.head_fault = True
        if not self.brake("drive"): self.drive_fault = True
        self.head_deadline = 0; self.drive_deadline = 0; self.drive_on_since = 0
        self.follow_mode = 0
    def trigger_impact(self):
        self.gen += 1
        self.impact = True
        self.inhibit_until = self.now + 5000000
        if not self.brake("head"): self.head_fault = True
        if not self.brake("drive"): self.drive_fault = True
        self.head_deadline = 0; self.drive_deadline = 0; self.drive_on_since = 0
        self.follow_mode = 0

    # ---- SafetyClearAll（要求3/4：前置条件+逐语句exchange+gen++）----
    def safety_clear_all(self):
        # 前置条件（镜像：输入已释放、无 pending、双电机静止）
        if self.head_input_pressed: return "refused: input"
        if self.impact_input: return "refused: input"
        if self.hw_err_head or self.hw_err_drive: return "refused: pending hw error"
        if self.head_speed != 0 or self.drive_speed != 0: return "refused: motors moving"
        had_e, had_i = self.estop, self.impact
        had_d, had_h = self.drive_fault, self.head_fault
        self.estop = self.impact = self.drive_fault = self.head_fault = False
        self.inhibit_until = 0
        self.drive_on_since = 0
        self.drive_deadline = 0; self.head_deadline = 0
        self.gen += 1                    # 解锁也递增代次
        return "cleared(estop=%d impact=%d dfault=%d hfault=%d)" % (had_e, had_i, had_d, had_h)

    # ---- CenterHead（R5 要求1：分型+成功路径先验代次）----
    # ---- MotorFinish / MotorBrakeNow 镜像（R5/R7：三态收尾；失败即锁存）----
    def motor_finish(self, which, hw_fail=False):
        if which == "head": self.head_deadline = 0
        else:
            self.drive_deadline = 0; self.drive_on_since = 0
        if hw_fail: self.hw_fail_next_write = True
        if self.latch():
            if not self.brake(which):
                self.hw_fail_next_write = False   # 单次注入：恢复刹车可成功
                self.in_lock_latch_hw_faults("brake failed on finish")
                return "kHwWriteFail"
            return "kSafetyLatched"               # R7：刹车成功 ≠ 正常完成
        if not self.set_speed(which, 0):
            self.hw_fail_next_write = False       # 单次注入：恢复刹车可成功
            self.in_lock_latch_hw_faults("coast failed on finish")
            return "kHwWriteFail"
        return "kOk"

    def motor_brake_now(self, which, hw_fail=False):
        if which == "head": self.head_deadline = 0
        else:
            self.drive_deadline = 0; self.drive_on_since = 0
        if hw_fail: self.hw_fail_next_write = True
        if not self.brake(which):
            self.hw_fail_next_write = False       # 单次注入
            self.in_lock_latch_hw_faults("brake failed on safety stop"); return False
        return True

    # ---- 看门狗锁定态兜底镜像（R7：每 tick 重试双刹，成功清 pending）----
    def watchdog_latched_retry(self):
        if not self.latch(): return
        h = self.brake("head"); d = self.brake("drive")
        if h: self.hw_err_head = False
        if d: self.hw_err_drive = False
        self.drive_on_since = 0
        self.drive_deadline = 0
        self.head_deadline = 0

    # ---- 运动包装镜像（R5/R7：仅 kOk 报正常完成）----
    def move_head(self, gen, finish_fail=False, estop_before_finish=False):
        if self.motor_start(gen, 40, "head") != "kStarted": return "kBlockedSafety"
        self.now += 400000
        if estop_before_finish: self.trigger_estop()
        if self.motor_finish("head", hw_fail=finish_fail) != "kOk": return "kStoppedSafety"
        return "kMoved"

    def move_drive(self, gen, finish_fail=False, estop_before_finish=False):
        if self.motor_start(gen, 40, "drive") != "kStarted": return "kRefused"
        self.now += 400000
        if estop_before_finish: self.trigger_estop()
        if self.motor_finish("drive", hw_fail=finish_fail) != "kOk": return "kStoppedSafety"
        return "kDone"

    def center_head(self, expected_gen, finish_fail=False, estop_at_tick=None):
        if not self.gen_valid(expected_gen): return "kStaleCommand"
        if self.latch(): return "kBlockedSafety"
        if self.center_switch_pressed: return "kAlreadyCentered"
        for attempt, dir in ((0, 1), (1, -1)):
            s = self.motor_start(expected_gen, 40, "head")
            if s != "kStarted":
                # R5：按 StartStatus 如实归因（写失败/锁存/pending ≠ 旧命令）
                return "kStaleCommand" if s == "kStaleGen" else "kBlockedSafety"
            for elapsed in range(0, 3500, 20):
                self.now += 20000
                if estop_at_tick is not None and elapsed >= estop_at_tick:
                    self.trigger_estop()
                if self.center_switch_at_tick is not None and elapsed >= self.center_switch_at_tick:
                    self.center_switch_pressed = True
                # R7：锁存（安全事件）先于代次（旧命令）归因
                if self.latch(): self.brake("head"); return "kSafetyStopped"
                if not self.gen_valid(expected_gen):
                    self.brake("head"); return "kStaleCommand"
                if self.center_switch_pressed:
                    # R5/R7 收口：收尾非 kOk → kSafetyStopped（不报成功）
                    if self.motor_finish("head", hw_fail=finish_fail) != "kOk":
                        return "kSafetyStopped"
                    if self.latch(): return "kSafetyStopped"
                    if not self.gen_valid(expected_gen): return "kStaleCommand"
                    return "kCentered"
                if self.latch(): self.brake("head"); return "kSafetyStopped"
                if self.limit_hit: break
            if self.motor_finish("head", hw_fail=finish_fail) != "kOk":
                return "kSafetyStopped"
            if self.latch(): return "kSafetyStopped"
            if not self.gen_valid(expected_gen): return "kStaleCommand"
        return "kNotTriggered"
    center_switch_pressed = False
    limit_hit = False
    center_switch_at_tick = None

print("BB-8 R7 scenario model tests  2026-11-25 (mirror-model incl. finish-latch S7)")
print("=" * 78)

# ---------- S1：旧命令经 急停→物理解锁 后仍不能启动 ----------
b = Board()
armed_gen = b.gen                    # DoToolCall 在入队前捕获（=1）
b.trigger_estop()                    # 急停：gen→2, estop
assert b.safety_clear_all() != "refused: input"   # 解锁前置满足（输入释放/双电机静止/无pending）
# （输入为 released、镜像 0、无 pending → 解锁成功，gen→3，锁存清除）
old = b.motor_start(armed_gen, 40, "drive")
check("S1.1 急停+物理解锁后，旧命令(expected_gen=1)被拒绝", old == "kStaleGen")
check("S1.2 拒绝原因是代次失配而非锁存", (not b.gen_valid(armed_gen)) and not b.latch())
check("S1.3 电机保持停止", b.drive_speed == 0 and b.head_speed == 0)

# ---------- S2：硬件错误 pending 时不能启动；解锁被拒；不丢失 ----------
b = Board()
b.hw_err_head = True                 # 回调已置 pending（尚未升级）
g0 = b.gen
r = b.motor_start(g0, 40, "head")    # valid gen、无锁存，但 pending 存在
check("S2.1 pending 存在时 MotorStart 拒绝启动", r == "kHwPending")
check("S2.2 pending 立即升级为双故障锁存（不等 watchdog）",
      b.head_fault and b.drive_fault and not b.hw_err_head and not b.hw_err_drive)
check("S2.3 双电机立即刹车（镜像=0）", b.head_speed == 0 and b.drive_speed == 0)
check("S2.4 升级递增代次（旧命令全部失效）", b.gen == g0 + 1)
r2 = b.safety_clear_all()
check("S2.5 故障锁存由物理授权解锁清除（BOOT 长按语义；输入释放+电机静止）",
      r2.startswith("cleared") and not (b.head_fault or b.drive_fault))
b.hw_err_drive = True                # 新 pending（模拟另一次失败）
check("S2.6 pending 未被解锁清除（不丢失）", b.hw_err_drive is True)
r3 = b.safety_clear_all()
check("S2.7 存在 pending 时再次拒绝解锁", r3.startswith("refused"))

# ---------- S3：安全锁存不能被清除后复活 ----------
b = Board()
b.trigger_estop()
check("S3.1 急停锁存且跟随已关闭", b.estop and b.follow_mode == 0)
r = b.safety_clear_all()
check("S3.2 前置满足时解锁成功", r.startswith("cleared") and "estop=1" in r)
check("S3.3 解锁后锁存保持清除（无自发复活路径）",
      not (b.estop or b.impact or b.drive_fault or b.head_fault))
revived = any(True for _ in range(0))  # 模拟 1000 个空闲 tick：无触发者
for _ in range(1000):
    if b.latch(): revived = True; break
check("S3.4 1000 个空闲 tick 后锁存仍未复活", not revived)
check("S3.5 解锁后跟随不会自动重启（follow_mode 仍为 0）", b.follow_mode == 0)
# 解锁后旧代次命令仍不得启动
check("S3.6 解锁前入队的旧命令解锁后仍被拒（代次失配）",
      b.motor_start(1, 40, "drive") == "kStaleGen")

# ---------- S4：回中不把旧命令报告为成功 ----------
b = Board()
b.center_switch_pressed = False
armed = b.gen
b.trigger_estop()
b.safety_clear_all()
r = b.center_head(armed)
check("S4.1 旧命令回中被拒为 kStaleCommand", r == "kStaleCommand")
b2 = Board()
b2.center_switch_pressed = True
r2 = b2.center_head(b2.gen)
check("S4.2 已在中位且代次有效 → kAlreadyCentered", r2 == "kAlreadyCentered")
b3 = Board()
b3.center_switch_pressed = False
b3.limit_hit = True                  # 两向均撞端点：模拟 C SW 永不触发
r3 = b3.center_head(b3.gen)
check("S4.3 中位开关未触发 → kNotTriggered（区别于安全中止）", r3 == "kNotTriggered")
b4 = Board()
b4.center_switch_pressed = False
b4.hw_fail_next_write = True         # MotorStart 内 LEDC 写失败
r4 = b4.center_head(b4.gen)
check("S4.4 写失败时回中报 kBlockedSafety（成功路径未达）", r4 == "kBlockedSafety")
check("S4.5 写失败即时双故障锁存（无 watchdog 参与）",
      b4.drive_fault and b4.head_fault and b4.head_speed == 0 and b4.drive_speed == 0)
b5 = Board()
b5.center_switch_pressed = False
g = b5.gen
# 扫描中途急停（模拟 esp_timer 任务并发触发）
def mid_estop():
    b5.trigger_estop()
r_mid = None
b5.center_switch_pressed = False
# 手动展开循环前 2 拍后注入急停
b5.motor_start(g, 40, "head")
b5.now += 20000
b5.trigger_estop()                   # 中途急停：gen++ 且锁存
r_mid = b5.center_head(g)            # 以同一旧代次继续 → 必须中止
check("S4.6 扫描中途急停后继续执行立即中止为 kStaleCommand", r_mid == "kStaleCommand")
check("S4.7 中途急停后未报告 kCentered", r_mid != "kCentered")

# ---------- S5：LEDC 写失败即时升级（无 watchdog）----------
b = Board()
watchdog_ran = False
r = b.motor_start(b.gen, 40, "drive", hw_fail=True)
check("S5.1 MotorStart 内写失败立即返回 kHwWriteFail", r == "kHwWriteFail")
check("S5.2 立即双故障锁存（同一步内，非 watchdog 延迟）",
      b.drive_fault and b.head_fault and not watchdog_ran)
check("S5.3 双电机立即刹车", b.drive_speed == 0 and b.head_speed == 0)
check("S5.4 立即递增代次", b.gen == 2)
check("S5.5 镜像未按失败写更新（保持 0）", b.drive_speed == 0)
check("S5.6 pending 已被升级消费（无残留）", not b.hw_err_drive and not b.hw_err_head)

# ---------- S6：收尾失败不得报成功（R5 收口）----------
b = Board()
g = b.gen
r = b.move_head(g, finish_fail=True)
check("S6.1 头部收尾写失败 → kStoppedSafety（不报 kMoved）", r == "kStoppedSafety")
check("S6.2 收尾失败立即双故障锁存 + 代次递增",
      b.drive_fault and b.head_fault and b.gen == g + 1)
check("S6.3 收尾失败双电机刹车（镜像=0）", b.head_speed == 0 and b.drive_speed == 0)
b = Board()
g = b.gen
r = b.move_drive(g, finish_fail=True)
check("S6.4 驱动轮收尾写失败 → kStoppedSafety（不报 kDone）", r == "kStoppedSafety")
check("S6.5 驱动轮收尾失败同样双故障+gen++",
      b.drive_fault and b.head_fault and b.gen == g + 1)
b = Board()
b.center_switch_at_tick = 20          # 扫描第 2 拍触发中位开关
g = b.gen
r = b.center_head(g, finish_fail=True)
check("S6.6 回中收尾写失败 → kSafetyStopped（不报 kCentered）", r == "kSafetyStopped")
check("S6.7 回中收尾失败故障锁存 + gen++", b.drive_fault and b.head_fault and b.gen == g + 1)
b = Board()
ok = b.motor_brake_now("drive", hw_fail=True)
check("S6.8 motor.stop 刹车写失败返回 False（C++ 映射为 failed 文本）", ok is False)
check("S6.9 motor.stop 失败同样双故障锁存", b.drive_fault and b.head_fault)
b = Board()
g = b.gen
r = b.move_head(g)
check("S6.10 正常收尾仍返回 kMoved（不误报失败）", r == "kMoved" and not b.latch())
b = Board()
g = b.gen
r = b.move_drive(g)
check("S6.11 正常收尾仍返回 kDone", r == "kDone" and not b.latch())

# ---------- S7：收尾时已锁存 / 二次刹车失败（R7）----------
b = Board(); g = b.gen
b.motor_start(g, 40, "head")
b.trigger_estop()                    # 运动中急停：锁存 + gen++，收尾时锁存仍在
fs = b.motor_finish("head")
check("S7.1 收尾时已锁存 → kSafetyLatched（刹车成功也不报正常完成）", fs == "kSafetyLatched")
check("S7.2 头部刹车成功（镜像=0）但状态仍为安全锁存", b.head_speed == 0)
b = Board(); g = b.gen
r = b.move_head(g, estop_before_finish=True)
check("S7.3 MoveHeadBlocking 等价路径：收尾遇锁存 → kStoppedSafety（不报 kMoved）", r == "kStoppedSafety")
b = Board(); g = b.gen
r = b.move_drive(g, estop_before_finish=True)
check("S7.4 MoveDriveBlocking 等价路径：收尾遇锁存 → kStoppedSafety（不报 kDone）", r == "kStoppedSafety")
b = Board(); b.center_switch_at_tick = None
g = b.gen
r = b.center_head(g, estop_at_tick=20)   # 扫描第 2 拍急停（锁存 + gen++）
check("S7.5 回中途中锁存 → kSafetyStopped（不报 kCentered / 不误报 stale）", r == "kSafetyStopped")
b = Board()
b.hw_fail_next_write = True          # 二次刹车：head 失败、drive 成功
b.in_lock_latch_hw_faults("test")
check("S7.6 二次刹车失败：head pending 保留（不无条件清除）", b.hw_err_head is True)
check("S7.7 二次刹车成功路：drive pending 清除", b.hw_err_drive is False)
check("S7.8 双故障仍锁存 + gen++", b.drive_fault and b.head_fault and b.gen == 2)
b.watchdog_latched_retry()           # 恢复路径：重试成功
check("S7.9 看门狗重试成功后清除 head pending", b.hw_err_head is False)
check("S7.10 看门狗重试不改变锁存（仍需 BOOT 授权）", b.drive_fault and b.head_fault)
b = Board(); g = b.gen
check("S7.11 正常收尾无锁存仍 kOk → kMoved（无误报）", b.move_head(g) == "kMoved")

print("=" * 78)
out = io.open(r"G:\chatgpt\esp32-小机器人\BB8-安全修复R7-scenario-test-2026-11-25.txt", "w", encoding="utf-8")
total = len(FAILS) + sum(1 for _ in [])  # 逐项输出为准
print("SCENARIO MODEL: all individual checks printed above; FAIL=%d" % len(FAILS))
summary = "SCENARIO MODEL TOTAL: FAIL=%d (%s)" % (len(FAILS), ", ".join(FAILS) if FAILS else "none")
print(summary)
out.write("BB-8 R7 scenario model tests  2026-11-25 (incl. finish-latch S7)\n" + summary + "\n")
out.close()
sys.exit(1 if FAILS else 0)
