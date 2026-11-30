# BB-8 构建 / 刷写 / 测试结果汇总（只读证据，待审核）

生成时间：2026-11-30  
说明：本文件只整理**已有原始证据**。本次盘点未重新构建固件、未刷写、未运行硬件测试、未重启生产服务。密钥均已脱敏。

## 0. 本机工具链发现（只读检查）

```text
python: 不在默认 PATH
实际 Python: G:\python3.12\python.exe  → Python 3.12.0
cmake: 不在默认 PATH
idf.py: 不在默认 PATH
ESP-IDF export: G:\esp-idf\export.ps1
esptool: G:\espressif\python_env\idf6.1_py3.12_env\Scripts\esptool.exe
G 盘可用空间: 约 126 GB（检查时）
```

结论：本机有可用 Python/IDF/esptool，但本次未运行任何构建或烧写。

---

## 1. 固件源码状态

- 完整恢复源码：`D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0\main`
- 关键文件：`boards\bb8\bb8_board.cc`、`boards\bb8\config.h`、`boards\bb8\bb8_motor.h`、`application.cc`、`audio\audio_service.cc`、`mcp_server.cc/.h`、`protocols\protocol.h`、`protocols\websocket_protocol.cc`
- 较早部分恢复：`D:\Temp\opencode\r7-remote-trace-20261126\r7-recovery-work\r7\bb8_board.cc`
- `G:\chatgpt\esp32-小机器人` **没有 BB8 应用源码树**，只有日志、报告、patch/diff、二进制、串口与证据。
- 历史结论 `BB8-架构事实核验-2026-11-25\05-源码恢复现状报告.md` 中“源码未恢复”已被上述恢复树取代。

---

## 2. 固件构建结果

### 2.1 G2v3 / G2v3b / G2v3c

```text
G:\chatgpt\esp32-小机器人\BB8-G2v3-build.log:2468
Project build complete. To flash, run:

G:\chatgpt\esp32-小机器人\BB8-G2v3b-build.log:2468
Project build complete. To flash, run:

G:\chatgpt\esp32-小机器人\BB8-G2v3c-build.log:2468
Project build complete. To flash, run:
```

冻结版：

```text
G:\chatgpt\esp32-小机器人\g2v3c-refreeze-build.log:2496
Successfully created ESP32-S3 image.

:2500
xiaozhi.bin binary size 0x2057b0

:2507
Project build complete.
```

早期一次环境失败：

```text
G:\chatgpt\esp32-小机器人\g2v3c-refreeze-build.log:1254
OSError: ESP_ROM_ELF_DIR environment variable is not defined. Please try to run IDF "install" and "export" scripts.
```

冻结固件：

```text
G:\chatgpt\esp32-小机器人\g2v3c-freeze-20261124\xiaozhi.bin
SHA-256 = A19BDDD6AC2F193D454A75656CE417DEB434581425DAAA4CE856E51D3F193321
readback-xiaozhi.bin 同哈希

G:\chatgpt\esp32-小机器人\g2v3c-freeze-20261124\FIRMWARE-MANIFEST.md:27
5/5 ... Hash of data verified. ... EXIT=0

同文件 :46
未执行任何网络/功能测试
```

结论：构建/刷写证据成立；功能验收未做；已被后续 R7/18717 取代。

### 2.2 R1–R7 安全修复轮

构建日志均存在：

```text
BB8-安全修复R1-build-2026-11-24.log:133   Project build complete.
BB8-安全修复R2-build-2026-11-24.log:132   Project build complete.
BB8-安全修复R3-build-2026-11-24.log:132   Project build complete.
BB8-安全修复R4-build-2026-11-24.log:137   Project build complete.
BB8-安全修复R5-build-2026-11-25.log:55    Project build complete.
BB8-安全修复R6-build-2026-11-25.log:132   Project build complete.
BB8-安全修复R7-build-2026-11-25.log:55    Project build complete.
```

结论：这些是历史证据；原始源码树现已不在 G 盘，R7 原目标 `35303B6A...AB96E59` 未在现有二进制中核验到。

### 2.3 R7 隔离重建

```text
G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\02-build-first-attempt-FAILED.log:2534
error: 'void EyeLed::SetThinking(bool)' marked 'override', but does not override

同文件 :2546
ninja: build stopped.

G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\03-build-second-attempt-SUCCESS.log:162
Generated D:/Temp/opencode/r7-isolated/xiaozhi-esp32-2.6.0/build/xiaozhi.bin

同文件 :164
xiaozhi.bin binary size 0x208460 bytes... 0x1e7ba0 bytes (48%) free.

同文件 :171
Project build complete. To flash, run:
```

产物：

```text
xiaozhi.rebuilt.bin
SHA-256 = 5148A00735B687D3EF965859AE74D5BDD60231E92EA0AC98F7A4831696F7B228
大小 = 2131040 bytes

generated-assets.rebuilt.bin
SHA-256 = 7034FC1A926EC88297CBA70F58397FADC40F103E083EDA92D7C7050F55938112
大小 = 269890 bytes
```

结论：二次构建成功，但 `CONFIG_VERIFICATION.md:20` 显示 `CONFIG_WAKE_WORD_DISABLED=y`，未作为最终部署候选。

### 2.4 唤醒词修复构建

```text
G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\06-build-wakeword.log:2395
Successfully created ESP32-S3 image.

:2399
xiaozhi.bin binary size 0x207050

:2406
Project build complete. To flash, run:
```

配置修复条目（`RESULT.md:5-21`）：

```text
CONFIG_USE_AFE_WAKE_WORD=y
CONFIG_SEND_WAKE_WORD_DATA=y
CONFIG_SR_WN_WN9_NIHAOXIAOZHI_TTS=y
CONFIG_LANGUAGE_ZH_CN=y
CONFIG_WAKE_WORD_DETECTION_IN_LISTENING=n
```

核心产物：

```text
G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\flash-staging\xiaozhi.bin
大小 = 2125904 bytes
SHA-256 = 18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79

generated_assets.bin
大小 = 561011 bytes
SHA-256 = E84FD68B57E769F34226917E5F6372D520AFABB7C23174F9010A1450A5B02A16

bootloader.bin
大小 = 15344 bytes
SHA-256 = 2ECD673701E261CAD7F714B917CD9EC4CAC7482C8319C6C2DBFC758A70DEBA52
```

---

## 3. 固件刷写结果

### 3.1 唤醒词修复版首次刷写

```text
G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\07-flash-wakeword-fixed-COM4.log:1
2026-11-26 11:45 ...

:6
ERROR: COM1 failed to connect

:172
退出码: 0
```

同目录 `xiaozhi.wakeword-fixed.bin` SHA-256 与 `18717...` 相同。

### 3.2 18717 当前部署固件：第一次刷写

```text
G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\02-flash-18717-COM4.log:1-7
FLASH_START=2026-11-27T09:39:14.6826781+08:00
TARGET_PORT=COM4
BIN_SHA256_EXPECTED=18717...
NOTE=no erase; no auto retry; no motor command

同文件 :163-170
Wrote 2125904 bytes ... at 0x00020000
Hash of data verified.
Hard resetting via RTS pin...
FLASH_END=...09:40:03...
FLASH_EXIT=0
```

### 3.3 18717 当前部署固件：第二次刷写

```text
G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\04-flash-second-COM4.log:1-2
REASON=first flash succeeded but startup capture was garbled because COM4 stayed at 460800 after esptool; same firmware/config reflashed to obtain valid startup evidence

同文件 :164-171
Wrote 2125904 bytes
Hash of data verified.
Hard resetting via RTS pin...
FLASH_EXIT=0
```

### 3.4 部署指纹

```text
G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\06-final-report-20261127.md:221-229

BIN SHA256  = 18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79
App version = 2.6.0
Compile time= Nov 26 2026 11:30:39
ELF SHA256  = DE235A43E5E5F71FEA44D2686B1D010BEF8A9452732918A48478595187CE9636
Partition   = ota_0
MAC         = <REDACTED_MAC>
ClientID    = <REDACTED_CLIENT_ID>
```

启动/唤醒证据：

```text
G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\08-com4-startup-wakeword-decoded-2026-11-26.txt:146
connected with <REDACTED_WIFI_SSID>

:156 Connected to WiFi: <REDACTED_WIFI_SSID>
:158 Network connected
:186 Set WakeNet Model: wn9_nihaoxiaozhi_tts
:198 Startup wake word hint: 说「你好小智」就能唤醒我。
:205 Wake word detected: 你好小智 (state: 3)
```

重要限制：`03-startup-decoded.txt` 为乱码，不能作为正常启动证明；`05-startup-decoded.txt` 有 WiFi/WakeNet 行但无唤醒词检测。

---

## 4. 服务端构建 / 编译 / 单测结果

Python 服务端没有传统“固件构建”，以下为编译检查、单测和部署后原始验证。

### 4.1 R17

```text
G:\bb8-autonomous-planning\evidence\autonomous-acceptance-accept_r17_l6\VALIDATION_REPORT.md:5
结论：通过。专项单测 25/25，隔离真实生产 L6 1/1，文件系统审计 clean，review 接受完成，证据脱敏无违规。

同文件 :40-42
Ran 25 tests in 0.005s
OK

LIVE_OUTPUT.txt
{"summary": {"total": 1, "passed": 1}, ... "audit_ok": true, "accepted_finish": 1}

DEPLOYMENT_HASHES.csv:2-5
local=prod=True
```

### 4.2 R18

```text
VALIDATION_REPORT.md
**all_checks_passed=true**
live {"total": 1, "passed": 1}
audit clean / clean
```

但保留失败证据：

```text
TARGETED_UNIT_TEST_FAILURE_LARGE_STDOUT.txt:84-91,126
FAIL: test_large_upstream_stdout_is_verbatim_tail_and_bounded
AssertionError: 'EARLY-INVENTED-CONTENT' unexpectedly found ...
FAILED (failures=1)

TARGETED_UNIT_TEST_FAILURE_EXCERPT_HASH.txt:54-60
hashlib.sha256(excerpt...) 期望值未出现在生成的 stage-two query 中
FAILED (failures=1)
```

结论：R18 通过结论与失败证据并存，不能删除失败证据。

### 4.3 R19

```text
G:\bb8-autonomous-planning\evidence\UNIT_TESTS_FINAL.txt:97-99
Ran 42 tests in 0.091s
OK

PY_COMPILE_EXIT.txt
0
```

隔离与文件系统：

```text
R19-ISOLATION-PROBE-FAILED.json:7-15
"ok": false
create: ALLOWED
delete: ALLOWED
modify: ALLOWED
outside_read: DENIED
subprocess: DENIED

REPORT.json:1680-1699
isolation=windows_appcontainer
profile=BB8R19NoWrite
all_write_paths_denied=true
write_policy=explicit_deny_write_delete_write_dac_write_owner

REPORT.json:1640-1663
status=clean
file count 8→8
```

部署哈希一致性：

```text
DEPLOY_RESTART_NONCE_FIX.txt:5-10
bridge        F0A07DCE8A7D259AF4B3CCC16D09CF0D3FF72B321F1F0A02153B1702BFD5C2BD
planner       FDC1ABE8FF3224B27ED48B9758EB4204C61E9CCEBA12A647519A014A0897E488
fs_audit      03EB1D5EDFD00DB45FEB85BD95B9D9B29C03DE4648D5927076A88109E4350554
task_engine   C46BC4FD6ABE41050162A7F156B46E839596E0AEC01B3DBF4AD8F4A0A7AE8C4F
local=prod=True
```

真实生产验证失败：

```text
LIVE_R19_AFTER_FIX_RAW.txt
{"summary": {"total": 1, "passed": 0}, ... "material": false, "task_isolation": false, "stage_passing": false, "accepted_finish": 0}
R19-real-production-verification pass=False

LIVE_R19_NONCE_FIX_RAW.txt
同样 passed: 0、material: false、task_isolation: false、stage_passing: false、accepted_finish: 0、pass=False

REPORT.json:1747
pass=false

REPORT.json:1752
"passed": 0
```

结论：**编译/单测/隔离 PASS，不代表验收通过；最新 R19 live 明确失败。**

---

## 5. 真实环境连续任务测试结果

判定标准原文：

```text
G:\bb8-real-env-test\tests\real_env_cases.py:4-6
Judgement uses external facts (HTTP responses, task DB rows, OpenMuse memory API, camera bytes, bridge logs), NEVER the assistant's own claim.

G:\bb8-real-env-test\tests\task_closure_cases.py:4-6
All judgements use external facts... The assistant's own narrative is never treated as completion evidence.
```

汇总：

| 目录 | SUMMARY | 原始要点 |
|---|---|---|
| `run1` | `pass_all=false`, 1/7（严格 0/7） | C3 弱判据假阳性；camera 6095 bytes |
| `run2` | `pass_all=false`, 5/7 | C4/C6 false；`--safe-mode` provider=auto 回归 |
| `run3` | `pass_all=false`, 2/7 | `note-taking` 目录误用；camera 0 |
| `run4` | `pass_all=false`, 3/7 | C2/C6/C7 true；camera 0；`physical_tool_leak: []` |
| `privacy_r1` | `pass_all=true` | 隐私回归通过 |
| `privacy_r2` | `pass_all=false` | T7 failed dependency blocked false |
| `privacy_r3` | `pass_all=true` | T7 通过；引用 privacy_r1 跨轮次 dump |
| `round4_r3` | `pass_all=true` | T1–T5 true；有 `task result -> Brain context` 日志 |
| `round4_t6/t6b` | `pass_all=false` | 两次 T6 专项夹具时序失败；按规则停止 |

run4 关键失败：

```text
G:\bb8-real-env-test\evidence\FINAL_REPORT.md:23
| C3 任务拆解 | 失败（连续 2 次，已停止） | ... error.exit_code=-99 ... 任务后来被标记 succeeded 且带 error |

:24
| C4 连续技能调度 | 失败（连续 2 次，已停止） | ... 第二个 BB8-SKILL-TWO 从未出现 ... |

:40-44
## 未修复断点（3 轮修复上限，按规则停止）
2. 任务引擎假成功 ...
3. 多步编排不等待 ...
4. 真实技能写笔记不稳定 ...
```

摄像头矛盾：

```text
run4\SUMMARY.json:80-85 同时写 "bridge.out.log:capture ok" 与 "camera_bytes": 0
run4\bridge.out.log:6-7,198-199 只有：
http://192.168.1.9/capture failed: <urlopen error timed out>
http://192.168.4.1/capture failed: <urlopen error timed out>
```

结论：原始日志优先于 SUMMARY 中未核对字段；run4 真实摄像头帧为 0 字节。

---

## 6. 交付包与清单校验

```text
README.md:8 声称 redacted zip SHA-256 = 5CCC8CED83037244CBF1D34BFB1E3A17C5DB0D811AE7822BC8975696DF8F988E
实测 G:\bb8-real-env-test\BB8-interface-extraction-2026-11-27-redacted.zip
86053 bytes
SHA-256 = 75D7E3E776BDE5D31F36F8ACD44EC737235C353042BB1F00FCCAA6394652DB2D
```

解压清单 `D:\Temp\opencode\bb8_zip_extract\00-MANIFEST.txt` 14 项中 3 项不匹配：

| relpath | 清单 | 实测 |
|---|---|---|
| `bridge\bridge.py` | `C5CDA8E5...DA7E1` | `E5B15D87...114F61` |
| `bridge\forward_target.txt` | `550375F8...50DDB3` | `694CB184...DE46D15` |
| `bridge\opencode_forward.py` | `58700580...32438` | `D070EAD4...EFFB` |

结论：交付 ZIP/清单存在确切不一致，审核前不得作为可信部署源。

---

## 7. 总体构建/验收结论

1. 固件侧当前部署指纹清晰：18717，两次刷写 `FLASH_EXIT=0`，启动/唤醒证据存在。
2. 固件源码真实但 G 盘无应用源码树；恢复树在 `D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0`。
3. 服务端编译/单测可绿，但 R19 最新真实生产 `pass=false`。
4. 视觉 stub 测试通过，真实摄像头失败；不能用 stub 覆盖真实硬件失败。
5. 电机、急停、IMPACT 无物理验收；本次禁止启动运动功能。
6. 交付 ZIP/README/清单有哈希不一致，需审核修复或重新生成。
