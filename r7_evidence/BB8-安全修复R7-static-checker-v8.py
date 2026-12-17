# -*- coding: utf-8 -*-
"""BB-8 R5 修正 - 静态安全不变量验证 v6（解析式）。
在 v5（R4 六项）基础上新增 C1 系列：CenterHead 结果分型与成功路径代次验证。
另含场景模型测试见 scenario_model_test_v6.py（C++ 决策序列的逐路径镜像）。
"""
import re, sys, io

SRC = r"D:\Temp\opencode\xiaozhi-src\xiaozhi-esp32-2.6.0\main\boards\bb8\bb8_board.cc"
MH  = r"D:\Temp\opencode\xiaozhi-src\xiaozhi-esp32-2.6.0\main\boards\bb8\bb8_motor.h"
CFG = r"D:\Temp\opencode\xiaozhi-src\xiaozhi-esp32-2.6.0\main\boards\bb8\config.h"
MSH = r"D:\Temp\opencode\xiaozhi-src\xiaozhi-esp32-2.6.0\main\mcp_server.h"
MSC = r"D:\Temp\opencode\xiaozhi-src\xiaozhi-esp32-2.6.0\main\mcp_server.cc"

board = io.open(SRC, encoding="utf-8").read()
motor = io.open(MH,  encoding="utf-8").read()
cfg   = io.open(CFG, encoding="utf-8").read()
msh   = io.open(MSH, encoding="utf-8").read()
msc   = io.open(MSC, encoding="utf-8").read()
lines = board.split("\n")

def line_of_pos(text, pos): return text[:pos].count("\n") + 1

def extract_fn(text, sig_regex):
    m = re.search(sig_regex, text, re.M)
    if not m: return None
    start = m.end() - 1
    depth, i, in_str = 0, start, False
    while i < len(text):
        c = text[i]
        if c == '"': in_str = not in_str
        elif not in_str:
            if c == '{': depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    return (text[start+1:i], line_of_pos(text, m.start()), line_of_pos(text, i))
        i += 1
    return None

results = []
def check(name, cond, detail=""):
    results.append(("PASS" if cond else "FAIL", name, detail))

FN = {}
SIGS = {
    "SafeSetSpeed":      r"bool SafeSetSpeed\(Bb8Motor& m, int speed\) \{",
    "MotorStart":        r"StartStatus MotorStart\(Bb8Motor& m, int speed, int run_ms, uint32_t expected_gen,",
    "MotorFinish":       r"FinishStatus MotorFinish\(Bb8Motor& m,",
    "MotorBrakeNow":     r"bool MotorBrakeNow\(Bb8Motor& m,",
    "InLockLatchHwFaults": r"void InLockLatchHwFaults\(const char\* why\) \{",
    "TriggerEstop":      r"void TriggerEstop\(const char\* why\) \{",
    "TriggerImpact":     r"void TriggerImpact\(\) \{",
    "TriggerDriveFault": r"void TriggerDriveFault\(const char\* why\) \{",
    "TriggerHeadFault":  r"void TriggerHeadFault\(const char\* why\) \{",
    "SafetyClearAll":    r"void SafetyClearAll\(\) \{",
    "WatchdogTask":      r"void WatchdogTask\(\) \{",
    "MoveHeadBlocking":  r"HeadMoveResult MoveHeadBlocking\(int dir, int speed, int ms, uint32_t expected_gen,",
    "MoveDriveBlocking": r"DriveResult MoveDriveBlocking\(int speed, int ms, uint32_t expected_gen\) \{",
    "CenterHead":        r"CenterResult CenterHead\(uint32_t expected_gen\) \{",
    "BehaviorTask":      r"void BehaviorTask\(\) \{",
    "StopHeadIfIdle":    r"void StopHeadIfIdle\(\) \{",
    "StatusJson":        r"std::string StatusJson\(\) \{",
}
for name, sig in SIGS.items():
    FN[name] = extract_fn(board, sig, name) if False else extract_fn(board, sig)
    check("P.%s 解析成功" % name, FN[name] is not None)
def B(n): return FN[n][0] if FN[n] else ""
def span(n): return FN[n][1:3] if FN[n] else (10**9, 10**9)

def tool_body(text, tool_name):
    i = text.find(tool_name)
    if i < 0: return ("", "")
    j2 = text.find("ToolResult {", i)
    if j2 < 0: return ("", "")
    k = text.find("\n            });", j2)
    return (text[i:k] if k > 0 else text[i:i+3000], text[j2:k])

# ================= C1：CenterHead 分型（R5 要求1）=================
ch = B("CenterHead")
check("C1.1 CenterHead 返回 CenterResult（不再返回 bool）",
      "CenterResult CenterHead(uint32_t expected_gen)" in board)
g1 = ch.find("!GenValid(expected_gen)")
l1 = ch.find("SafetyLatchActive()")
ac = ch.find("ReadSwitchStable(LIMIT_CENTER_GPIO)")
check("C1.2 代次校验是第一个判定（先于锁存与已在中位）", 0 <= g1 < l1 and 0 <= g1 < ac)
check("C1.3 kAlreadyCentered 在代次校验之后返回（成功路径先验代次）",
      ch.find("return CenterResult::kAlreadyCentered;") > g1)
# 中位触发成功路径：MotorFinish 后必须先验代次与锁存，再返回 kCentered
seg = ch[ch.find("if (ReadSwitchStable(LIMIT_CENTER_GPIO)) {", ac):]
seg = seg[:seg.find("return CenterResult::kCentered;") + 40]
check("C1.4 中位触发成功路径：MotorFinish 后先验代次+锁存再返回成功",
      "MotorFinish" in seg and "!GenValid(expected_gen)" in seg and "SafetyLatchActive()" in seg)
check("C1.5 六个结果全部出现，无 bool 泄漏",
      all(ch.count("CenterResult::%s" % v) >= 1 for v in
          ("kCentered", "kAlreadyCentered", "kBlockedSafety", "kStaleCommand", "kSafetyStopped", "kNotTriggered"))
      and "return true;" not in ch and "return false;" not in ch)
check("C1.6 MotorStart 拒绝按 StartStatus 如实归因（非 gen 现值猜测）",
      "s == StartStatus::kStaleGen" in ch and "CenterResult::kStaleCommand" in ch
      and "CenterResult::kBlockedSafety" in ch)
hc_sig, hc_body = tool_body(board, '"self.head.center"')
check("C1.7 head.center 按 CenterResult 分型上报（6 个 case）",
      hc_sig and all("CenterResult::%s" % v in hc_sig for v in
          ("kCentered", "kAlreadyCentered", "kBlockedSafety", "kStaleCommand", "kSafetyStopped", "kNotTriggered")))
check("C1.8 旧命令不得报成功（kStaleCommand → refused 文本）",
      "refused: stale command" in hc_sig)

# ================= W1-W7 回归（v5 全量）=================
ctx = extract_fn(msh, r"struct McpRequestContext \{")
check("W1.1 McpRequestContext 含 safety_gen 字段", ctx is not None and "uint32_t safety_gen = 0;" in ctx[0])
cap = re.search(r"context\.safety_gen = safety_gen_source_\s*\?\s*safety_gen_source_\(\)\s*:\s*0;", msc)
sched = re.search(r"Application::GetInstance\(\)\.Schedule\(\[this, context = std::move\(context\)", msc)
check("W1.2 DoToolCall 在 Schedule 之前捕获代次",
      cap is not None and sched is not None and cap.start() < sched.start(),
      "capture=%s schedule=%s" % (line_of_pos(msc, cap.start()) if cap else -1,
                                  line_of_pos(msc, sched.start()) if sched else -1))
check("W1.3 包装器/selftest/CenterHead 内无重新捕获",
      all("GenSnapshot(" not in B(n) for n in ("MoveHeadBlocking", "MoveDriveBlocking", "CenterHead")))
check("W1.4 GenSnapshot 恰 3 处（定义/跟随tick/来源注册）", len(re.findall(r"GenSnapshot\(\)", board)) == 3)
check("W1.5 代次初值 1（0=哨兵）", "std::atomic<uint32_t> safety_gen_{1};" in board)

msb = B("MotorStart")
lock_off = msb.find("std::lock_guard<std::mutex>")
gchk = msb.find("!GenValid(expected_gen)")
lchk = msb.find("SafetyLatchActive()")
pchk = msb.find("hw_err_head_.load() || hw_err_drive_.load()")
wr = msb.find("m.SetSpeed(speed)")
check("W2.2 MotorStart 单临界区顺序：锁→代次→锁存→pending→输出",
      0 <= lock_off < gchk < lchk < pchk < wr,
      "lock=%d gen=%d latch=%d pending=%d write=%d" % (lock_off, gchk, lchk, pchk, wr))
check("W2.5 输出写失败立即锁内锁存", 'InLockLatchHwFaults("ledc write failed on motor start")' in msb)

st, _ = tool_body(board, '"self.selftest.motor"')
check("W3.1 selftest 代次来自 context（无 GenSnapshot）",
      "uint32_t gen = context.safety_gen;" in st and "GenSnapshot(" not in st)
check("W3.2 四步透传同一 gen",
      all(x in st for x in ("MoveHeadBlocking(1, kSpeed, kMs, gen)", "MoveHeadBlocking(-1, kSpeed, kMs, gen)",
                            "MoveDriveBlocking(kSpeed, kMs, gen)", "MoveDriveBlocking(-kSpeed, kMs, gen)")))
check("W3.6 步骤间代次校验 3 处", st.count("if (!GenValid(gen) || SafetyLatchActive())") == 3)
check("W3.7 selftest 全程 head_mutex_", "std::lock_guard<std::mutex> lk(head_mutex_);" in st)

clr = B("SafetyClearAll")
check("W4.1 解锁拒绝 pending hw error", "hw_err_head_.load() || hw_err_drive_.load()" in clr and
      "pending hardware error" in clr)
check("W4.2 pending 拒绝先于任何 exchange",
      clr.find("pending hardware error") < clr.find("exchange(false)"))
check("W4.4 SafetyClearAll 无 hw_err 写操作", not re.search(r"hw_err_\w+\.(store|exchange)", clr))

check("W5.1 SetSpeed/Brake 返回 bool", "bool SetSpeed(int speed)" in motor and "bool Brake()" in motor)
check("W5.2 失败路径回调+return false", motor.count("if (on_hw_error_) on_hw_error_();") == 2 and motor.count("return false;") == 2)
check("W5.3 镜像仅成功路径更新", motor.count("speed_.store(") == 2)
check("W5.4 四原语即时 InLockLatchHwFaults",
      'InLockLatchHwFaults("ledc write failed on motor start")' in msb and
      'InLockLatchHwFaults("brake failed on finish")' in B("MotorFinish") and
      'InLockLatchHwFaults("coast failed on finish")' in B("MotorFinish") and
      'InLockLatchHwFaults("brake failed on safety stop")' in B("MotorBrakeNow") and
      'InLockLatchHwFaults("ledc write failed (SafeSetSpeed)")' in B("SafeSetSpeed"))
check("W5.5 InLockLatchHwFaults 双刹+双故障+gen+++清账+清pending",
      B("InLockLatchHwFaults").count(".Brake();") == 2 and
      "safety_gen_.fetch_add" in B("InLockLatchHwFaults") and
      "hw_err_head_.store(false);" in B("InLockLatchHwFaults") and
      "hw_err_drive_.store(false);" in B("InLockLatchHwFaults"))
check("W5.7 回调无锁（仅原子 store）",
      re.search(r"SetHwErrorCallback\(\[this\] \{ hw_err_\w+\.store\(true\); \}\);", board) is not None)

check("W6.1 BootSelfTestTask 已删除", "static void BootSelfTestTask" not in board and
      "==== BOOT SELFTEST" not in board and "xTaskCreate(&Bb8Board::BootSelfTestTask" not in board)
check("W6.2 PromoteHwFaults 已删除", "PromoteHwFaults" not in board)
set_calls = re.findall(r"[^\w](\w+)\.SetSpeed\(", board)
ALLOWED_SET = {"SafeSetSpeed", "MotorStart", "MotorFinish"}
ALLOWED_BRK = {"SafeSetSpeed", "MotorStart", "MotorFinish", "MotorBrakeNow",
               "InLockLatchHwFaults", "TriggerEstop", "TriggerImpact",
               "TriggerDriveFault", "TriggerHeadFault", "WatchdogTask"}
def enclosing(ln):
    for name in FN:
        if not FN[name]: continue
        s, e = span(name)
        if s <= ln <= e: return name
    return "<none>"
bad_set = [(line_of_pos(board, m.start()), enclosing(line_of_pos(board, m.start())))
           for m in re.finditer(r"\.SetSpeed\(", board)
           if enclosing(line_of_pos(board, m.start())) not in ALLOWED_SET]
bad_brk = [(i, enclosing(i)) for i, l in enumerate(lines, 1) if ".Brake(" in l
           and enclosing(i) not in ALLOWED_BRK]
check("W6.3 SetSpeed 调用仅在锁内白名单原语", set(set_calls) == {"m"} and not bad_set,
      "calls=%s bad=%s" % (set_calls, bad_set))
check("W6.4 Brake 调用仅在锁内白名单原语/触发器", not bad_brk, "bad=%s" % bad_brk)
check("W6.5 bb8_board.cc 无 LEDC/电机 GPIO 写", "ledc_" not in board and
      len(re.findall(r"gpio_set_level\((MOTOR|GPIO_NUM_4[012]|GPIO_NUM_2[01]|GPIO_NUM_3[89])", board)) == 0)
check("W6.6 bb8_motor.h 为唯一驱动写入点", motor.count("gpio_set_level(") == 10 and motor.count("ledc_set_duty(") == 2)

check("W7.1 ContextToolCallback 为 std::function",
      "using ContextToolCallback = std::function<ToolResult(const PropertyList&, const McpRequestContext&)>;" in msh)
check("W7.2 McpServer 提供 SetSafetyGenSource", "SetSafetyGenSource" in msh and "safety_gen_source_" in msh)
check("W7.3 板级构造注册来源", "McpServer::GetInstance().SetSafetyGenSource([this] { return GenSnapshot(); });" in board)
for tool in ("self.motor.drive", "self.head.turn", "self.head.center", "self.selftest.motor"):
    sig, body = tool_body(board, '"%s"' % tool)
    check("W7.4 %s 为 context 回调并读取代次" % tool,
          "const McpRequestContext& context" in sig and "context.safety_gen" in body)

# ================= 回归 =================
bt = B("BehaviorTask")
check("R.1 跟随 tick 使用当前代次", "MoveHeadBlocking(dir, 45, 250, GenSnapshot(), &stopped_at)" in bt)
check("R.2 跟随默认关闭", "std::atomic<int> follow_mode_{0};" in board and "follow_mode_.store(2)" not in board)
check("R.3 触发器关跟随+双刹（R7 成功清 pending/失败置故障）+清账",
      all("follow_mode_.store(0);" in B(n) and
          "if (head_motor_.Brake()) hw_err_head_.store(false); else head_fault_.store(true);" in B(n) and
          "if (drive_motor_.Brake()) hw_err_drive_.store(false); else drive_fault_.store(true);" in B(n) and
          "drive_on_since_us_.store(0);" in B(n)
          for n in ("TriggerEstop", "TriggerImpact")))
check("R.4 解锁逐语句 exchange（无短路）",
      len(re.findall(r"exchange\(false\)\s*\|\|", clr)) == 0 and
      len(re.findall(r"bool\s+had_\w+\s*=\s*\w+\.exchange\(false\);", clr)) == 4)
check("R.5 解锁递增代次", "safety_gen_.fetch_add" in clr)
check("R.6 Watchdog 故障锁内直接置位", "drive_fault_.store(true);" in B("WatchdogTask") and
      "TriggerDriveFault(" not in B("WatchdogTask"))
check("R.7 StatusJson 暴露 safety_gen", "safety_gen" in B("StatusJson") and "(unsigned)safety_gen_.load()" in B("StatusJson"))
check("R.8 无 self.safety.reset 工具", '"self.safety.reset"' not in board)
check("R.9 三采样多数表决统一判定", "low >= 2" in board and "ReadSwitchStable(LIMIT_LEFT_GPIO)" in B("StatusJson"))
check("R.10 speed_ 为 atomic", "std::atomic<int> speed_{0};" in motor)
check("R.11 锁序 head_mutex_ → safety_mutex_ 无逆序",
      not [n for n in FN if FN[n] and (lambda t: t.find("head_mutex_") != -1 and t.find("safety_mutex_") != -1 and t.find("head_mutex_") > t.find("safety_mutex_"))(FN[n][0])])
check("R.12 驱动轮命令钳制", "ms = BB8_DRIVE_CMD_MAX_MS;" in B("MoveDriveBlocking"))

# ================= F：收尾失败映射（R5 收口）=================
mf = B("MotorFinish"); mbn = B("MotorBrakeNow")
check("F1.1 MotorFinish 返回 FinishStatus 三态（kOk/kSafetyLatched/kHwWriteFail）",
      "FinishStatus MotorFinish(" in board and "return FinishStatus::kOk;" in mf
      and "return FinishStatus::kSafetyLatched;" in mf
      and mf.count("return FinishStatus::kHwWriteFail;") == 2 and "return true;" not in mf)
check("F1.2 锁存检查/刹车/归因在同一临界区内（锁在判定之前）",
      mf.find("std::lock_guard<std::mutex>") < mf.find("SafetyLatchActive()")
      and mf.find("SafetyLatchActive()") < mf.find("return FinishStatus::kSafetyLatched;"))
check("F1.3 MotorBrakeNow 返回 bool 且失败路径 return false",
      "bool MotorBrakeNow(" in board and 'InLockLatchHwFaults("brake failed on safety stop"); return false;' in mbn)
mhb = B("MoveHeadBlocking"); mdb = B("MoveDriveBlocking")
check("F2.1 MoveHeadBlocking 仅 kOk 报 kMoved（锁存/写失败→kStoppedSafety）",
      "fs != FinishStatus::kOk" in mhb and
      mhb.find("fs != FinishStatus::kOk") < mhb.rfind("return HeadMoveResult::kMoved;"))
check("F2.2 MoveDriveBlocking 仅 kOk 报 kDone（锁存/写失败→kStoppedSafety）",
      "fs != FinishStatus::kOk" in mdb and
      mdb.find("fs != FinishStatus::kOk") < mdb.rfind("return DriveResult::kDone;"))
check("F2.3 无无条件收尾后报成功（旧模式消除）",
      "if (!MotorFinish(" not in mhb and "if (!MotorFinish(" not in mdb and
      not re.search(r"MotorFinish\([^;]+\);\s*\n\s*return HeadMoveResult::kMoved;", mhb) and
      not re.search(r"MotorFinish\([^;]+\);\s*\n\s*return DriveResult::kDone;", mdb))
check("F3.1 CenterHead 两处收尾均按 != kOk 检查", ch.count("!= FinishStatus::kOk") == 2)
check("F3.2 收尾非 kOk→kSafetyStopped（先于 kCentered）",
      ch.find("!= FinishStatus::kOk") != -1 and
      ch.find("!= FinishStatus::kOk") < ch.find("return CenterResult::kCentered;"))
stop_tb, _ = tool_body(board, '"self.motor.stop"')
check("F4.1 motor.stop 刹车失败如实返回失败", "failed: brake write failed" in stop_tb)
check("F5.1 A+/A- 使用 else-if 单分支（限位停止不重复记 entry limit）",
      st.count("else if (r == HeadMoveResult::kStoppedLimit)") == 2 and
      st.count('note("A+(limit stop)")') == 1 and st.count('note("A+(entry limit)")') == 1 and
      st.count('note("A-(limit stop)")') == 1 and st.count('note("A-(entry limit)")') == 1)
check("F5.2 旧双记录模式已消除",
      'if (r == HeadMoveResult::kStoppedLimit) note("A+(limit stop)");' not in st)

# ================= G：二次刹车失败与 pending 保留（R7 要求2）=================
il = B("InLockLatchHwFaults")
check("G1.1 InLockLatchHwFaults 分别记录两路刹车结果",
      "bool head_ok = head_motor_.Brake();" in il and "bool drive_ok = drive_motor_.Brake();" in il)
check("G1.2 仅成功路清除对应 pending（无无条件清）",
      "if (head_ok) hw_err_head_.store(false);" in il and
      "if (drive_ok) hw_err_drive_.store(false);" in il and
      not re.search(r"(?<!if \(head_ok\) )hw_err_head_\.store\(false\);", il.replace("if (head_ok) hw_err_head_.store(false);", ""))
      and not re.search(r"(?<!if \(drive_ok\) )hw_err_drive_\.store\(false\);", il.replace("if (drive_ok) hw_err_drive_.store(false);", "")))
check("G1.3 日志按真实结果分型（不再无条件声称双刹成功）",
      "both motors short-braked OK" in il and "brake FAILED head=%s drive=%s" in il)
check("G2.1 四个触发器成功才清 pending、失败置故障",
      all("if (head_motor_.Brake()) hw_err_head_.store(false); else head_fault_.store(true);" in B(n)
          and "if (drive_motor_.Brake()) hw_err_drive_.store(false); else drive_fault_.store(true);" in B(n)
          for n in ("TriggerEstop", "TriggerImpact", "TriggerDriveFault", "TriggerHeadFault")))
wd = B("WatchdogTask")
check("G2.2 看门狗锁定态每 tick 重试双刹并成功清 pending",
      "bool h_ok = head_motor_.Brake();" in wd and "bool d_ok = drive_motor_.Brake();" in wd
      and "if (h_ok) hw_err_head_.store(false);" in wd and "if (d_ok) hw_err_drive_.store(false);" in wd)
check("G2.3 看门狗不调用 InLockLatchHwFaults（避免每 tick gen++ 与日志刷屏）",
      "InLockLatchHwFaults(" not in wd)
check("G2.4 看门狗日志按翻转去抖", "last_brake_fail" in wd)

fails = [r for r in results if r[0] == "FAIL"]
out = io.open(r"G:\chatgpt\esp32-小机器人\BB8-安全修复R7-static-test-2026-11-25.txt", "w", encoding="utf-8")
out.write("BB-8 Safety R7 static invariants  2026-11-25 (checker v8, parse-based; FinishStatus + pending preservation)\n")
print("BB-8 Safety R7 static invariants  2026-11-25 (checker v8, parse-based; FinishStatus + pending preservation)")
for s, n, d in results:
    line = "%s  %-52s %s" % (s, n, d)
    print(line); out.write(line + "\n")
summary = "TOTAL=%d PASS=%d FAIL=%d" % (len(results), len(results)-len(fails), len(fails))
print(summary); out.write(summary + "\n")
out.close()
sys.exit(1 if fails else 0)
