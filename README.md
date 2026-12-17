# BB-8 R7 安全不变量退化修复 — 独立审查交付包

日期：2026-12-17　通道：OpenCode
基线：`G:\chatgpt\xiaozhi-esp32-src` 当前工作树（未 reset / checkout / 回滚 / 重套 R7 补丁）
本包目的：供 ChatGPT 独立复核本次修复，**不含**上游历史与工作树中无关的 audio/mcp_server/CMake 改动。

## 1. 修复的 5 项退化（当前树为单 motor_mutex_ + 域P/域R 两层，非 R7 双 mutex；A=头部旋转，B=独轮驱动）

1. **收尾竞态**：新增 `FinishStatus` 三态 + `MotorFinish()`，在同一 `motor_mutex_` 临界区内完成安全复核(`Blocked()`)+代次复核(`cmd_gen != safety_gen_`)+刹车结果判断，全通过才 `kOk`。接入 `DoDrive`/`MoveHead` 收尾。
2. **回中归因**：`DoHeadCenter` 先传播 `stopped:`/`failed:`/`blocked:`，再判 `CenterActive()`，不再用中心覆盖已发生的安全停止。
3. **刹车失败**：所有 `Brake()` 调用点改走 `RecordBrakeResult()`，失败或 `motor.hw_fault()` 进持久 fault+pending；`bb8_motor.cc` 写入成功清 `hw_fault_`，板级用 `motor.hw_fault()` 识别。
4. **解锁闸门**：`SafetyReset` 必须先两路刹车成功且 `hw_fault` 解除才清域 P，否则 `return` 拒绝解锁。
5. **看门狗重试**：`RetryBrakesWhileLatched()` 每 100ms 在锁定态重试两路刹车，仅成功路清 pending，失败路保留；不碰 estop/持久锁存。

## 2. 目录结构

- `source/boards/bb8/`：改后源文件 `bb8_board.cc`、`bb8_motor.cc`、`bb8_motor.h`(未改)、`tests/test_r7_invariants.py`；改前基线 `*.before`。
- `diffs/`：完整 diff（00 基线→改后，逐行 `git diff --no-index -U3` 原文）。
- `test_output/`：Python 3.12 与 Python 3.11 两套 unittest 原始输出（均为 `Ran 20 tests / OK`）。
- `build/idf_build.log`：完整 `idf.py build` 日志（`BUILD_EXIT=0`）。
- `SHA256SUMS.txt`：全部文件哈希。

## 3. 关键证据

- 测试：20/20 通过（双解释器）。其中决策模型 11 项（s1–s11）+ 源码结构断言 9 项（a01–a09）。
- 构建：`BUILD_EXIT=0`，`xiaozhi.bin` = 2,127,856 B (0x2077f0)。
- 新固件 SHA256：`6D22E556E11B57FCE69744C80BBA5EDA24285B3D9E71FE08E683DC7DA1103C91`
- 构建时间 2026-12-17 21:57:40 > 源码 mtime 21:56:13。
- 注意：此固件 **不等于** R7 目标 `35303B6A...`（原 R7 固件文件从未找回），是本工作树源码的构建产物。

## 4. 边界声明（供审查重点参考）

- 测试为**源码静态解析 + 决策序列模型**，验证结构与归因顺序；**未跑真实 C++ 二进制**，不替代真机并发/故障注入。审查第 5 点（测试是否只匹配源码结构）请据此评判。
- 未刷机、未上电、未连接或驱动电机。
- `bb8_motor.h` 无改动。
