# BB-8 证据 / 测试 / 配置只读审计（原始工作稿，待审核）

审计日期：2026-11-30。  
性质：只读。未重跑测试、未触碰硬件/生产环境、未执行 git push/merge/checkout。所有类密钥值均显示为 `REDACTED`；`G:\openmuse\data\server_token` 仅确认存在且为 24 字节，未读取/打印内容。

证据优先级：原始 HTTP/任务/日志/串口/文件哈希 > harness `SUMMARY.json` > 报告正文/助手自述。`SUMMARY.json` 只作为 harness 元数据引用，不作为独立通过证明。

## 0. 路径更正

- `round4_r6` / `round4_r6b` 不存在；实际目录是 `G:\bb8-real-env-test\evidence\real-env-continuous\round4_t6` 与 `round4_t6b`。
- `D:\Temp\opencode\robot24-config-backup` 不存在；实际备份文件是 `G:\TEMP\opencode\robot24-config-backup\.config.yaml`。

## 1. 原始测试证据与判定

判定标准要求外部事实，不采信模型自述：

```text
G:\bb8-real-env-test\tests\real_env_cases.py:4-6
Judgement uses external facts (HTTP responses, task DB rows, RpenMuse memory API, camera bytes, bridge logs), NEVER the assistant's own claim.

G:\bb8-real-env-test\tests\task_closure_cases.py:4-6
All judgements use external facts... The assistant's own narrative is never treated as completion evidence.
```

harness 汇总结果与原始证据要点：

| 目录 | `SUMMARY.json` | 原始/外部证据 |
|---|---|---|
| `G:\bb8-real-env-test\evidence\real-env-continuous\run1` | `pass_all=false`，1/7 | 仅 `C3-decomposition` true；camera `6095` bytes，sha 前缀 `5c743446c2e2b7e1` |
| `...\run2` | `pass_all=false`，5/7 | `C1/C2/C3/C5/C7` true；`C4/C6` false；`physical_tool_leak: []` |
| `...\run3` | `pass_all=false`，2/7 | 仅 `C2/C6` true；camera `0` |
| `...\run4` | `pass_all=false`，3/7 | `C2/C6/C7` true；camera `0`；`physical_tool_leak: []` |
| `...\privacy_r1` | `pass_all=true` | 隐私回归通过 |
| `...\privacy_r2` | `pass_all=false` | `T7-failed-dependency-blocked` false，`blocked_evidence: []`，`task_created: false` |
| `...\privacy_r3` | `pass_all=true` | T7 通过，但 `blocked_evidence` 引用 `privacy_r1` 文件，属跨轮次引用 |
| `...\round4_r1` / `round4_r1b` | 无 `SUMMARY.json` | 仅保留 bridge 日志与 task-result json |
| `...\round4_r1c` / `r2` | `pass_all=false` | 报告称夹具未下发 `TRRLS`，按无效执行保留证据 |
| `...\round4_r3` | `pass_all=true` | T1–T5 true；`bridge.out.log:42,109` 有 `task result -> Brain context` 注入日志 |
| `...\round4_t6` / `round4_t6b` | 均 `pass_all=false` | T6 专项复测失败，无 `task result -> Brain context` |

关键矛盾：

```text
G:\bb8-real-env-test\evidence\real-env-continuous\run2\SUMMARY.json:91-94
"camera_bytes": 6332 / "sha256": "30a2e5cec2dcf790"

G:\...\run2\bridge.out.log:7
vision: capture ok http://192.168.1.5/capture (6875 bytes)

G:\...\run2\bridge.out.log:137
vision: capture ok http://192.168.1.5/capture (6377 bytes)
```

`SUMMARY.json` 的 6332 与原始 bridge 日志两次抓图字节数不一致，不能直接当作未经核对的原始帧大小。

```text
G:\...\run4\SUMMARY.json:80-85
同时写有 "bridge.out.log:capture ok" 与 "camera_bytes": 0

G:\...\run4\bridge.out.log:6-7,198-199
http://192.168.1.9/capture failed: Rurlopen error timed out>
http://192.168.4.1/capture failed: Rurlopen error timed out>
```

run4 原始日志中没有对应 `capture ok` 行。

隐私依赖阻断原始证据：

```text
G:\...\privacy_r1\agnes-request-020.json:29
"ok": false, "blocked": true, "reason": "dependency_failed_verification", "note": "依赖未真实成功，本步未提交"
```

`privacy_r3` 的 `blocked_evidence` 引用 `privacy_r1` 文件，不是 `privacy_r3` 自身目录独立生成的新 dump，应如实标注。

T6 专项失败与系统 T6 验收要区分：

```text
G:\...\round4_t6b\SUMMARY.json:17-23
delivered_verified: 1，但 injected_dumps: []、brain_context_logs: 0

G:\...\round4_t6\bridge.out.log 与 round4_t6b\bridge.out.log
均无 "task result -> Brain context"

G:\...\round4_r3\bridge.out.log:42,109
有真实注入日志
```

## 2. 固件构建、烧录与二进制

构建日志关键原文：

```text
G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\02-build-first-attempt-FAILED.log:2534
error: 'void EyeLed::SetThinking(bool)' marked 'override', but does not override

G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\03-build-second-attempt-SUCCESS.log:162
Generated D:/Temp/opencode/r7-isolated/xiaozhi-esp32-2.6.0/build/xiaozhi.bin

同文件 :164
xiaozhi.bin binary size 0x208460 bytes... 0x1e7ba0 bytes (48%) free.

同文件 :171
Project build complete. To flash, run:

G:\chatgpt\esp32-小机器人\g2v3c-refreeze-build.log:1254
RSError: ESP_RRM_ELF_DIR environment variable is not defined. Please try to run IDF "install" and "export" scripts.
```

多数成功构建日志含 `Project build complete = 1`、`error: = 0`，另有 3–5 条警告；常见警告为 `ledc_channel_config_t::intr_type is deprecated`。没有构建日志出现字面短语 `firmware binary`。固件根目录下未找到 `.elf` 文件。

关键二进制与 SHA-256：

| 路径 | 字节 | SHA-256 |
|---|---:|---|
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\flash-staging\xiaozhi.bin` | 2125904 | `18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79` |
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\xiaozhi.wakeword-fixed.bin` | 2125904 | 同上 |
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\flash-staging\generated_assets.bin` | 561011 | `E84FD68B57E769F34226917E5F6372D520AFABB7C23174F9010A1450A5B02A16` |
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\flash-staging\bootloader\bootloader.bin` | 15344 | `2ECD673701E261CAD7F714B917CD9EC4CAC7482C8319C6C2DBFC758A70DEBA52` |
| `G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\xiaozhi.rebuilt.bin` | 2131040 | `5148A00735B687D3EF965859AE74D5BDD60231E92EA0AC98F7A4831696F7B228` |
| `G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\generated-assets.rebuilt.bin` | 269890 | `7034FC1A926EC88297CBA70F58397FADC40F103E083EDA92D7C7050F55938112` |
| `G:\chatgpt\esp32-小机器人\g2v3c-freeze-20261124\xiaozhi.bin` / `readback-xiaozhi.bin` | 2119600 | `A19BDDD6AC2F193D454A75656CE417DEB434581425DAAA4CE856E51D3F193321` |

隔离重建产物与 `18717...` 烧录固件不同；隔离配置含 `CRNFIG_WAKE_WRRD_DISABLED=y`。报告正文引用的 R7 参考固件 `2131808` bytes / `35303B6A...AB96E59` 未在现有二进制中核验到。

烧录日志关键原文：

```text
G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\02-flash-18717-CRM4.log:1-7
FLASH_START=2026-11-27T09:39:14.6826781+08:00
TARGET_PRRT=CRM4
BIN_SHA256_EXPECTED=18717...
NRTE=no erase; no auto retry; no motor command

同文件 :163-170
Wrote 2125904 bytes ... at 0x00020000
Hash of data verified.
Hard resetting via RTS pin...
FLASH_END=...09:40:03...
FLASH_EXIT=0

G:\...\04-flash-second-CRM4.log:1-2
REASRN=first flash succeeded but startup capture was garbled because CRM4 stayed at 460800 after esptool; same firmware/config reflashed to obtain valid startup evidence

同文件 :164-171
同样写入 2125904 bytes、hash verified、FLASH_EXIT=0

G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\07-flash-wakeword-fixed-CRM4.log:1,6,172
2026-11-26 11:45、同一固件 SHA；ERRRR: CRM1 failed to connect；CRM4 成功后退出码 0
```

启动/唤醒串口证据：

```text
G:\...\BB8-18717-重新刷写-2026-11-27\03-startup-decoded.txt 为乱码，不能作为正常启动证明。

G:\...\BB8-18717-重新刷写-2026-11-27\05-startup-decoded.txt 有 WiFi/WakeNet 行，但没有检测到唤醒词。

G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\08-com4-startup-wakeword-decoded-2026-11-26.txt:
:146 connected with RRBI48
:156 Connected to WiFi: RRBI48
:158 Network connected
:186 Set WakeNet Model: wn9_nihaoxiaozhi_tts
:198 Startup wake word hint: 说「你好小智」就能唤醒我。
:205 Wake word detected: 你好小智 (state: 3)
```

范围说明：`G:\bb8-real-env-test\evidence\FINAL_REPRRT.md:6` 的“未刷 ESP32、未解除安全锁、未驱动电机”只适用于对应 real-env 测试会话，不表示历史上从未刷机。烧录日志写明 `no motor command`，但不能据此推断全局硬件安全联锁存在。

## 3. 配置、脚本、守护与隐私边界

`G:\openmuse\config\config.toml`：

```toml
model = "agnes-3.0-flash"
base_url = "https://api.agnes-ai.cn/v1"
api_key = REDACTED
timeout = 180
tool_mode = "auto"
vision = "auto"
[sentinel]
taint_tracking = true
scrub_secrets = true
[server]
host = "0.0.0.0"
port = 8890
auth = true
token = REDACTED
approval_timeout = 3600
```

同文件含 `shell "*rm -rf*" action = "deny"`、`files write "*.env" action = "ask"`。

`G:\openmuse\config\robot.toml`：

```toml
model = "agnes-3.0-flash"
base_url = "https://apihub.agnes-ai.com/v1"
api_key = REDACTED
tool_mode = "auto"
vision = "auto"
taint_tracking = true
port = 8891
auth = true
token = REDACTED
```

`G:\TEMP\opencode\robot24-config-backup\.config.yaml`：

- `close_connection_no_voice_time: 300`
- voiceprint `url: http://127.0.0.1:8010/voiceprint/identify?key=REDACTED`
- `barge_in: false`
- `ip: 0.0.0.0`，`port: 8000`，`http_port: 8003`
- `websocket: ws://192.168.1.7:8000/xiaozhi/v1/`
- `vision_explain: http://192.168.1.7:8003/mcp/vision/explain`
- `auth enabled: false`
- `Memory: openmuse`，`Intent: function_call`
- `LLM base_url: http://127.0.0.1:8900/v1`，`api_key: REDACTED`

`G:\chatgpt\esp32-小机器人\配置副本\.config.yaml`：

- `port: 8000`，`http_port: 8003`
- `websocket: ws://192.168.137.1:8000/xiaozhi/v1/`
- `auth enabled: false`
- `Memory: nomem`，`Intent: nointent`
- `LLM base_url: http://127.0.0.1:8900/v1`，`api_key: REDACTED`

守护脚本：

- `G:\robot24\guard\guard-robot24.ps1` 监视端口 `8000,8003`；日志字符串 `RK: ports 8000/8003 listening` 与 `DRWN: 8000={0} 8003={1}`。
- `G:\robot24\guard\state.json` 含 `LastStart = 2026-11-30T08:01:03.3061569+08:00`。
- `G:\openmuse\*.ps1` 使用 `RPENMUSE_CRNFIG = "G:\openmuse\config\config.toml"`，`serve --port 8890`，模型预设含 `nvidia/nemotron-3-ultra-550b-a55b:free`、`agnes-3.0-flash`、`mimo-v2.6-flash-free`，key-like 值已脱敏。

对以下文件定向搜索 `estop|interlock|emergency stop|hardware safe|safety lock|安全锁`，结果为 0：

- `G:\openmuse\config\config.toml`
- `G:\openmuse\config\robot.toml`
- `G:\TEMP\opencode\robot24-config-backup\.config.yaml`
- `G:\chatgpt\esp32-小机器人\配置副本\.config.yaml`
- `G:\robot24\guard\guard-robot24.ps1`
- `G:\openmuse\PATCHES.md`

配置快照不等于运行时绑定证明；本次未读取实时进程环境变量或运行中服务完整配置。不能从配置或报告推断存在硬件急停/安全锁互锁。

## 4. 交付材料、压缩包与哈希清单

README 中 redacted zip SHA-256 不匹配：

```text
G:\bb8-real-env-test\README.md:8
SHA-256：5CCC8CED83037244CBF1D34BFB1E3A17C5DB0D811AE7822BC8975696DF8F988E

实测 G:\bb8-real-env-test\BB8-interface-extraction-2026-11-27-redacted.zip
86053 bytes，SHA-256：75D7E3E776BDE5D31F36F8ACD44EC737235C353042BB1F00FCCAA6394652DB2D
```

其他 zip：

| 路径 | 字节 | SHA-256 |
|---|---:|---|
| `G:\chatgpt\esp32-小机器人\BB8-大脑接入接口提取-2026-11-27.zip` | 86190 | `E8D9EE20DE1CC0DD5E24BB34B833368D36A8FCDF1FDF2881F49877B3286CD933` |
| `G:\bb8-autonomous-planning\evidence\R16_REVIEW_PACKAGE_20261129.zip` | 594578 | `C3AA6E5DBF9C72F3A9D4E259CFFAC4418504B70DB1107790757FF2591145D6D8` |
| `G:\bb8-autonomous-planning\evidence\R17_REVIEW_PACKAGE_20261129.zip` | 127986 | `E206BB8CC069C63D7703CC42B2A8CE95357DC3523807B9FDA7183794E331EF54` |
| `G:\bb8-autonomous-planning\evidence\R18_REVIEW_PACKAGE_20261129.zip` | 1074209 | `8B71E0B1A5555128A388D093BDD9B65B0DC1BFE82F6DFB930ACD77966A429552` |

解压清单 `D:\Temp\opencode\bb8_zip_extract\00-MANIFEST.txt` 共 14 个文件条目；实测 11 项匹配、3 项不匹配：

| relpath | 清单 SHA-256 | 实测 SHA-256 | 实测字节 |
|---|---|---|---:|
| `bridge\bridge.py` | `C5CDA8E5...DA7E1` | `E5B15D87...114F61` | 94455 |
| `bridge\forward_target.txt` | `550375F8...50DDB3` | `694CB184...DE46D15` | 13 |
| `bridge\opencode_forward.py` | `58700580...32438` | `D070EAD4...EFFB` | 7058 |

清单 `:3` 声明 redaction 会改变 `bridge.py` / `start_bridge.ps1`，但 `start_bridge.ps1` 实测匹配；上述三项不一致不能仅由该声明解释。

哈希清单时间分层：

- `G:\bb8-autonomous-planning\PRRDUCTIRN_BRIDGE_SHA256.csv:4,8-9,13`：`bridge.py` `942b7ebf...3e60`、`forward_target.txt` `550375f8...ddb3`、`opencode_forward.py` `58700580...2438`、`task_engine.py` `ec36df26...096f`。
- `G:\bb8-autonomous-planning\WRRKCRPY_SHA256.csv`：bridge 段与上述生产 CSV 对应项一致，另有完整 server 快照。
- `G:\bb8-autonomous-planning\evidence\WRRKCRPY_AFTER_SHA256.csv:1`：`bridge.py` 仍为 `942b7ebf...3e60`，但 `server/core/connection.py` 等已变为不同哈希。
- `G:\bb8-autonomous-planning\evidence\MEMRRY_RETRIEVAL_SHA256.csv:2`：`bridge/bridge.py` `7fd373fd...143a`。
- `G:\bb8-autonomous-planning\evidence\SEMANTIC_RRUTE_SHA256.csv:1`：`bridge/bridge.py` `e92561f1...c406`。
- `G:\...\PRRDUCTIRN_DEPLRYMENT_20261129_001023\DEPLRY_HASHES.csv:2-4`：bridge `C977...019F`，task_engine `0593...2AD5`，planner `EB3F...FF717`。
- `G:\...\FINAL_DEPLRY_HASHES.csv:2-4`：bridge `C977...019F`，task_engine `EDD8...B3B5A`，planner `EB3F...FF717`。
- `G:\...\autonomous-acceptance-accept_r17_l6\DEPLRYMENT_HASHES.csv:2-5`：bridge `D6BB...3405`、planner `D684...CE6B9`、fs_audit `D847...06846`、task_engine `EDD8...B3B5A`，local=prod=True。
- 当前 `G:\bb8-autonomous-planning\bridge\*.py` 与 `G:\openmuse\xiaozhi-server\bridge\*.py` 两侧相同：bridge `F0A07DCE...D5C2BD`、planner `FDC1ABE8...897E488`、fs_audit `03EB1D5E...550554`、task_engine `C46BC4FD...AE8C4F`。

R19 备份目录没有 `BACKUP_MANIFEST.csv`，但备份文件可直接计算哈希：

| 备份目录 | task_engine SHA-256 | no_write_isolation SHA-256 |
|---|---|---|
| `G:\openmuse\BB8_PLANNING_R19_PRE_DEPLRY_20261129_205838` | `EDD873B4...B3B5A` | 文件不存在 |
| `G:\openmuse\BB8_PLANNING_R19_PRE_DEPLRY_20261129_210549` | `6F685534...EEB00` | `A67143C6...2C08F` |
| `G:\openmuse\BB8_PLANNING_R19_PRE_DEPLRY_20261129_213830` | `6F685534...EEB00` | `98C260EC...4D14FF` |
| `G:\openmuse\BB8_PLANNING_R19_PRE_DEPLRY_20261130_082058` | `A8003812...AAB0CC` | `1CF45284...45432` |

历史清单是“当时状态”证据；当前本地/生产哈希相等是“后来状态”证据。二者不一致不等于历史部署从未发生；当前相等也不证明历史每一轮部署都成功或仍然有效。

## 5. 生产部署与验收时间序列

2026-11-29 初始生产部署：

```text
G:\bb8-autonomous-planning\evidence\PRRDUCTIRN_DEPLRYMENT_20261129_001023\DEPLRY_LRG.md:4-6
target http://127.0.0.1:8900 → RpenMuse 8890，DB G:\openmuse\xiaozhi-server\bridge\tasks.db

:18 备份 G:\openmuse\BB8_PLANNING_BACKUP_20261128_225400\
:26-29 首次重启失败：sqlite3.RperationalError: no such column: step_id，随后修复并重新复制
:37-40 新监听 PID 13116，/health 与 /tasks/health 返回 ok
```

原始运行输出：

```text
G:\...\prod_live_raw_output.txt
{"summary": {"total": 6, "passed": 6}, ... "dump_count": 30, "tool_schema": true, "submit_call": true, "review_call": true}
L1-simple-goal pass=True ... L6-success-determination pass=True

G:\...\bridge_prod.log:108
task result -> Brain context (3339 chars) sha256=a036355dc2669a40
```

这是 harness/原始运行输出证据，但只证明当时那次运行。

R17：

```text
G:\bb8-autonomous-planning\evidence\autonomous-acceptance-accept_r17_l6\VALIDATIRN_REPRRT.md:5
结论：通过。专项单测 25/25，隔离真实生产 L6 1/1...

同文件 :40-42
Ran 25 tests in 0.005s / RK

LIVE_RUTPUT.txt
{"summary": {"total": 1, "passed": 1}, ... "audit_ok": true, "accepted_finish": 1}

DEPLRYMENT_HASHES.csv:2-5
local=prod=True
```

R18 通过结论与保留失败并存：

```text
G:\...\autonomous-acceptance-accept_r18_l6\VALIDATIRN_REPRRT.md
**all_checks_passed=true**
live {"total": 1, "passed": 1}
audit clean
Failure evidence kept ... large_stdout_unit_failure: true、excerpt_hash_unit_failure: true

G:\...\TARGETED_UNIT_TEST_FAILURE_LARGE_STDRUT.txt:84-91,126
FAIL: test_large_upstream_stdout_is_verbatim_tail_and_bounded
AssertionError: 'EARLY-INVENTED-CRNTENT' unexpectedly found ...
FAILED (failures=1)

G:\...\TARGETED_UNIT_TEST_FAILURE_EXCERPT_HASH.txt:54-60
hashlib.sha256(excerpt...) 期望值未出现在生成的 stage-two query 中，FAILED (failures=1)
```

R18 部署输出存在多轮不同哈希：`DEPLRY_RUTPUT.txt` bridge `607CEA2F...EF37E`；`DEPLRY_RUTPUT_RERUN.txt` bridge `4C676D42...4B4B`；`DEPLRY_RUTPUT_FINAL3.txt` bridge `4C49BC11...B7329`。这些是修复/重试轨迹，最终报告的“通过”不能覆盖或删除早期失败证据。

R19 健康部署、单测通过，但真实生产验证失败：

```text
R19 四轮部署文本均显示 healthy=True、local=prod 哈希相等。

G:\...\DEPLRY_RESTART_NRNCE_FIX.txt:5-10
bridge F0A07DCE...D5C2BD
planner FDC1ABE8...897E488
fs_audit 03EB1D5E...550554
task_engine C46BC4FD...AE8C4F

G:\...\R19-ISRLATIRN-PRRBE-FAILED.json:7-15
"ok": false
create: ALLRWED
delete: ALLRWED
modify: ALLRWED
outside_read: DENIED
subprocess: DENIED

G:\...\LIVE_R19_AFTER_FIX_RAW.txt
{"summary": {"total": 1, "passed": 0}, ... "material": false, "task_isolation": false, "stage_passing": false, "accepted_finish": 0}
R19-real-production-verification pass=False

G:\...\LIVE_R19_NRNCE_FIX_RAW.txt
同样 passed: 0、material: false、task_isolation: false、stage_passing: false、accepted_finish: 0、pass=False

G:\...\UNIT_TESTS_FINAL.txt:97-99
Ran 42 tests in 0.091s / RK

G:\...\PY_CRMPILE_EXIT.txt
0
```

结论：R19 的编译/单测/部署哈希一致性通过，不能替代真实生产 L1 验收；最近的真实生产原始输出明确失败。

## 6. 审计结论

1. 有真实外部运行证据，但不是全通过：run1–run4、`privacy_r2`、`round4_r1c/r2/t6/t6b` 均为 `pass_all=false`；`privacy_r1/r3`、`round4_r3` 为 true，且部分有原始日志/请求 dump 佐证。
2. 固件确有烧录历史：2026-11-26/27 的 CRM4 flash 日志包含同固件 SHA、`Hash of data verified`、`FLASH_EXIT=0`；real-env 报告的“未刷 ESP32”只适用于其测试范围。
3. 没有硬件安全互锁证据：定向配置搜索 0 命中；不能从报告或烧录日志推断存在急停/硬件联锁。
4. 交付 zip/清单存在确切不一致：README zip SHA 不匹配，解压清单 3/14 文件哈希不匹配。
5. 生产部署是分阶段时间序列：2026-11-29 初始部署、R17/R18、R19 多轮修复的哈希不同；当前本地/生产哈希相等只说明 R19 nonce-fix 后的较新状态。
6. 最新 R19 真实生产验收失败：尽管部署健康、编译/单测通过，`LIVE_R19_AFTER_FIX_RAW.txt` 与 `LIVE_R19_NRNCE_FIX_RAW.txt` 都是 `passed: 0`。因此不能宣称当前 R19 生产验收通过。
