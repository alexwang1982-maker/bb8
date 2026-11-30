# BB-8 原始证据索引（待审核）

生成时间：2026-11-30  
用途：为 `01-FEATURE-INVENTORY.md`、`02-CANDIDATE-VERSIONS.md`、`03-BUILD-RESULTS.md`、`04-VERSION-MANIFEST.csv`、`05-DEPLOY-PLAN.md` 提供原始路径索引。

证据优先级：

1. 原始 HTTP/task JSON、串口日志、构建/刷写日志、文件哈希、git 原始输出
2. harness `SUMMARY.json`
3. 报告正文 / 助手自述

所有密钥、token、API key 均不在本索引中展开；以 `<REDACTED>` 表示。

---

## 1. Git 与版本候选原始入口

| 路径 | 内容 |
|---|---|
| `G:\bb8-real-env-test\.git` | 主仓库元数据 |
| `G:\bb8-autonomous-planning\.git` | worktree 指针：`gitdir: G:/bb8-real-env-test/.git/worktrees/bb8-autonomous-planning` |
| `D:\Temp\opencode\xiaozhi_dialogue_review\.git` | 对话审核 worktree |
| `G:\bb8-real-env-test\README.md` | 当前接口材料说明；ZIP SHA 声明（与实测不符） |
| `G:\bb8-autonomous-planning\PRODUCTION_BRIDGE_SHA256.csv` | 旧生产 bridge 哈希清单 |
| `G:\bb8-autonomous-planning\PRODUCTION_SERVER_SHA256.csv` | 旧生产 server 哈希清单 |
| `G:\bb8-autonomous-planning\WORKCOPY_SHA256.csv` | 旧工作副本哈希清单；当前仅 71/286 匹配 |
| `G:\bb8-autonomous-planning\evidence\WORKCOPY_AFTER_SHA256.csv` | 后续工作副本哈希 |
| `G:\bb8-autonomous-planning\evidence\MEMORY_RETRIEVAL_SHA256.csv` | 记忆阶段 bridge 哈希 |
| `G:\bb8-autonomous-planning\evidence\SEMANTIC_ROUTE_SHA256.csv` | 语义路由阶段 bridge 哈希 |

原始 git 命令已执行（只读）：`branch -a -vv --no-abbrev`、`worktree list`、`stash list`、`status --porcelain`、`log --all --graph --decorate --oneline --date-order`、`log --all --date=iso --pretty=...`、`for-each-ref --contains`。无写入。

---

## 2. 服务端 / Bridge / 规划源码

| 路径 | 内容 |
|---|---|
| `G:\openmuse\xiaozhi-server\bridge\bridge.py` | 当前部署 bridge |
| `G:\openmuse\xiaozhi-server\bridge\task_engine.py` | 当前部署任务引擎 |
| `G:\openmuse\xiaozhi-server\bridge\planner.py` | 当前部署规划层 |
| `G:\openmuse\xiaozhi-server\bridge\semantic_router.py` | 当前部署语义路由（EOL 差异） |
| `G:\openmuse\xiaozhi-server\bridge\fs_audit.py` | R19 文件系统审计 |
| `G:\openmuse\xiaozhi-server\bridge\hermes_direct.py` | Hermes 子进程辅助 |
| `G:\openmuse\xiaozhi-server\bridge\no_write_isolation.py` | R19 no-write 隔离确认 |
| `G:\openmuse\xiaozhi-server\bridge\no_write_launcher.py` | R19 no-write 启动器 |
| `G:\bb8-autonomous-planning\bridge\*.py` | 未提交工作树候选，含 4 项已跟踪修改 |
| `G:\bb8-real-env-test\bridge\bridge.py` | real-env 旧 bridge |
| `G:\bb8-real-env-test\bridge\task_engine.py` | real-env 旧任务引擎 |
| `G:\bb8-autonomous-planning\bb8_memory.py` | 长期记忆策略：相关性、冲突、过期、写入触发 |
| `G:\bb8-autonomous-planning\tests\planning_loop_cases.py` | 规划循环测试（2253 行，只读审阅） |
| `G:\bb8-real-env-test\tests\real_env_cases.py` | 真实环境用例；外部事实判定原则 |
| `G:\bb8-real-env-test\tests\task_closure_cases.py` | 任务闭环用例；模型自述不作为证据 |

Xiaozhi 服务端运行时源码根：`G:\openmuse\xiaozhi-server\src\xiaozhi-esp32-server-main\main\xiaozhi-server\`

| 路径 | 内容 |
|---|---|
| `data\.config.yaml` | VAD/ASR/LLM/VLLM/TTS/Memory/Intent、voiceprint、barge_in、端口 |
| `config.yaml` | 基础默认：TTS timeout、tool timeout、Opus、close window |
| `core\connection.py` | 对话缓存、超时、STREAM stop、队列清理 |
| `core\handle\textHandler\listenMessageHandler.py` | listen start/stop/detect |
| `core\handle\abortHandle.py` | abort → tts stop → queue clear |
| `core\handle\receiveAudioHandle.py` | barge window/bytes |
| `core\providers\memory\openmuse\openmuse.py` | OpenMuse 查询；save_memory no-op |
| `core\providers\tools\device_mcp\mcp_client.py` | JSON-RPC id=3 修复 |
| `core\providers\tools\device_mcp\mcp_handler.py` | tools/list、tools/call 构建 |
| `core\providers\vllm\*` | VLLM provider |
| `agent-base-prompt.txt` | `<memory>` 注入位置 `82-83` |

Hermes：

| 路径 | 内容 |
|---|---|
| `G:\Hermes\home\hermes-agent\hermes_cli\_parser.py` | CLI 参数定义 `-q/-s/--continue/--create-if-missing/--max-turns/--safe-mode` |
| `G:\Hermes\home\hermes-agent\skills\document-to-action-items` | 真实技能目录 |
| `G:\Hermes\home\hermes-agent\skills\meeting-action-items` | 真实技能目录 |
| `G:\Hermes\home\hermes-agent\skills\weekly-review-planning` | 真实技能目录 |
| `G:\Hermes\home\hermes-agent\skills\obsidian` | 真实技能目录 |

---

## 3. 固件源码

源码根：`D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0\main\`

| 路径 | 内容 |
|---|---|
| `boards\bb8\config.h` | 引脚/时序配置 |
| `boards\bb8\bb8_board.cc` | 板级：摄像头、按钮、MCP 工具、电机、安全联锁 |
| `boards\bb8\bb8_motor.h` | TB6612/LEDC 电机包装 |
| `application.cc` | 状态机、唤醒、TTS、abort、IMPACT 反应 |
| `audio\audio_service.cc` | I2S、Opus、WakeNet |
| `mcp_server.cc` / `mcp_server.h` | MCP 工具注册、safety_gen |
| `protocols\protocol.h` / `protocol.cc` | listen/abort/audio channel |
| `protocols\websocket_protocol.cc` | WebSocket 音频通道 |
| `boards\common\board.cc` | 通用 `GetBatteryLevel()` 返回 false |
| `boards\common\wifi_board.cc` | 通用 `SetPowerSaveLevel()` |
| `assets\lang_config.h` | 通用电池/充电语言字符串 |

较早部分恢复：`D:\Temp\opencode\r7-remote-trace-20261126\r7-recovery-work\r7\bb8_board.cc`

---

## 4. 固件构建 / 刷写 / 串口证据

| 路径 | 内容 |
|---|---|
| `G:\chatgpt\esp32-小机器人\BB8-G2v3-build.log` | G2v3 构建 |
| `G:\chatgpt\esp32-小机器人\BB8-G2v3b-build.log` | G2v3b 构建 |
| `G:\chatgpt\esp32-小机器人\BB8-G2v3c-build.log` | G2v3c 构建 |
| `G:\chatgpt\esp32-小机器人\g2v3c-refreeze-build.log` | 冻结版重建；含一次 ESP_ROM_ELF_DIR 错误与后续成功 |
| `G:\chatgpt\esp32-小机器人\g2v3c-freeze-20261124\FIRMWARE-MANIFEST.md` | 冻结版刷写 5/5、哈希回读；注明未做网络/功能测试 |
| `G:\chatgpt\esp32-小机器人\BB8-安全修复R1-build-2026-11-24.log` 至 `R7` | R1–R7 构建日志 |
| `G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\02-build-first-attempt-FAILED.log` | EyeLed override 构建失败 |
| `G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\03-build-second-attempt-SUCCESS.log` | 二次构建成功 |
| `G:\chatgpt\esp32-小机器人\BB8-安全修复R7-隔离构建证据-2026-11-26\CONFIG_VERIFICATION.md` | `CONFIG_WAKE_WORD_DISABLED=y` |
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\RESULT.md` | 唤醒词配置根因与修复 |
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\06-build-wakeword.log` | 唤醒词修复构建 |
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\07-flash-wakeword-fixed-COM4.log` | 首次修复版刷写 |
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\08-com4-startup-wakeword-decoded-2026-11-26.txt` | WiFi/WakeNet/唤醒词串口证据 |
| `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\WAKEWORD_TEST_RESULT.md` | 启动 PASS；用户唤醒 5/5；明确未做电机测试 |
| `G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\02-flash-18717-COM4.log` | 18717 第一次刷写，`FLASH_EXIT=0` |
| `G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\04-flash-second-COM4.log` | 18717 第二次刷写，`FLASH_EXIT=0` |
| `G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\03-startup-decoded.txt` | 乱码，不可作为正常启动证明 |
| `G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\05-startup-decoded.txt` | WiFi/WakeNet 行，无唤醒词检测 |
| `G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\06-final-report-20261127.md` | 当前部署指纹与最终检查 PASS |

补丁/差异目录：`G:\chatgpt\esp32-小机器人\` 下 41 个 `.diff` / `.patch`，包括 `BB8-安全修复R1..R7-diff-*.patch`、`BB8-G2v3*.diff`、`BB8-TaskEngine-*.diff`、`BB8-R7-唤醒词配置修复-2026-11-26\*.patch`。

---

## 5. 真实环境 run / privacy / round4 原始证据

根：`G:\bb8-real-env-test\evidence\real-env-continuous\`

| 路径 | 内容 |
|---|---|
| `run1\SUMMARY.json`、`run1\bridge.out.log` | run1 1/7；严格外部证据 0/7 |
| `run2\SUMMARY.json`、`run2\bridge.out.log` | run2 5/7；camera_bytes 与原始日志矛盾 |
| `run3\SUMMARY.json`、`run3\task-result-001.json`、`run3\c3-task-list.raw.json` | run3 2/7；`note-taking` Unknown skill |
| `run4\SUMMARY.json`、`run4\bridge.out.log` | run4 3/7；三个摄像头地址超时；camera 0 |
| `run4\c2-context-memory.raw.json` | OpenMuse marker `BLUE-LANTERN-77` 注入 |
| `run4\c7-idempotency.raw.json` | 幂等证据 |
| `privacy_r1\agnes-request-020.json` | 依赖失败阻断工具返回 |
| `privacy_r2\SUMMARY.json` | T7 false；blocked_evidence 空 |
| `privacy_r3\SUMMARY.json` | T7 true；跨轮次引用 privacy_r1 dump |
| `round4_r1\bridge.err.log`、`bridge.out.log` | r1 原始日志，无 SUMMARY |
| `round4_r1b\task-result-001.json`、`task-result-002.json` | r1b 原始任务结果 |
| `round4_r1c\SUMMARY.json`、`round4_r2\SUMMARY.json` | pass_all=false；夹具无效执行 |
| `round4_r3\SUMMARY.json`、`round4_r3\bridge.out.log` | T1–T5 true；`task result -> Brain context` 注入日志 `:42,:109` |
| `round4_t6\SUMMARY.json`、`bridge.out.log` | 第一次 T6 专项失败 |
| `round4_t6b\SUMMARY.json`、`bridge.out.log` | 第二次 T6 专项失败；按规则停止 |

报告：

| 路径 | 内容 |
|---|---|
| `G:\bb8-real-env-test\evidence\FINAL_REPORT.md` | 四轮连续任务最终报告；未修复断点 |
| `G:\bb8-real-env-test\evidence\ROUND4_FINAL_REPORT.md` | round4 专项与停止规则记录 |
| `G:\bb8-real-env-test\evidence\VISION-BRAIN-CONTEXT-REPORT.md` | 视觉上下文注入报告 |
| `G:\bb8-real-env-test\evidence\vision-brain-context-tests.raw.txt` | stub 视觉测试原始输出 `ALL_TESTS_PASS` |
| `G:\bb8-real-env-test\evidence\PRIVACY_TASK_CLOSURE_FINAL_REPORT.md` | 隐私闭环通过声明；旧失败证据保留 |
| `G:\bb8-real-env-test\evidence\PRIVACY_REMOTE_REFS_CLEANUP_REPORT.md` | BLOCKED；main 仍有命中 |
| `G:\bb8-real-env-test\evidence\BB8_PRIVACY_RISK_CLASSIFICATION.md` | BLOCKED；真实个人隐私风险分类 |
| `G:\bb8-real-env-test\evidence\BB8_PRIVACY_RISK_CLASSIFICATION.md` | 未跟踪文件，必须纳入候选 |

---

## 6. R16/R17/R18/R19 规划验收证据

根：`G:\bb8-autonomous-planning\evidence\`

| 路径 | 内容 |
|---|---|
| `PRODUCTION_DEPLOYMENT_20261129_001023\DEPLOY_LOG.md` | 2026-11-29 生产部署；首次 no such column: step_id，后修复 |
| `PRODUCTION_DEPLOYMENT_20261129_001023\prod_live_raw_output.txt` | 当时 6/6 原始输出 |
| `PRODUCTION_DEPLOYMENT_20261129_001023\bridge_prod.log` | `task result -> Brain context` |
| `autonomous-acceptance-accept_prod_r16\FAILURE_NOTE.md` | R16 5/6；L6 失败；停止规则；未 commit/push/merge |
| `R16_REVIEW_PACKAGE_20261129.zip` | R16 原始包 |
| `autonomous-acceptance-accept_r17_l6\VALIDATION_REPORT.md` | R17 通过；25/25；L6 1/1 |
| `autonomous-acceptance-accept_r17_l6\LIVE_OUTPUT.txt` | R17 live 1/1 |
| `autonomous-acceptance-accept_r17_l6\DEPLOYMENT_HASHES.csv` | R17 哈希，当前已过期 |
| `R17_REVIEW_PACKAGE_20261129.zip` | R17 原始包 |
| `autonomous-acceptance-accept_r18_l6\VALIDATION_REPORT.md` | R18 all_checks_passed=true |
| `autonomous-acceptance-accept_r18_l6\TARGETED_UNIT_TEST_FAILURE_LARGE_STDOUT.txt` | R18 保留失败单测 |
| `autonomous-acceptance-accept_r18_l6\TARGETED_UNIT_TEST_FAILURE_EXCERPT_HASH.txt` | R18 保留失败单测 |
| `autonomous-acceptance-accept_r18_l6\DEPLOY_OUTPUT*.txt` | R18 多轮不同哈希 |
| `R18_REVIEW_PACKAGE_20261129.zip` | R18 原始包 |
| `REPORT.json` | R19 总体 `pass=false`；隔离/audit 子项 PASS |
| `LIVE_R19_AFTER_FIX_RAW.txt` | R19 live `passed: 0` |
| `LIVE_R19_NONCE_FIX_RAW.txt` | 修复后 live 仍 `passed: 0` |
| `R19-ISOLATION-PROBE-FAILED.json` | 隔离写入策略证据 |
| `UNIT_TESTS_FINAL.txt` | R19 42/42 |
| `PY_COMPILE_EXIT.txt` | py_compile exit 0 |
| `DEPLOY_RESTART_NONCE_FIX.txt` | R19 nonce-fix 后本地/生产哈希相等 |
| `R1_DEPLOYMENT_ROLLBACK_PLAN.md` | 密钥/实例 BLOCKED；回滚计划 |
| `R1_KEY_INJECTION_AUDIT.md` | 密钥注入不明；部署门禁 BLOCKED |
| `R1_DELIVERY_REPORT.md` | R1 部署仍 BLOCKED |

---

## 7. 配置 / 启动 / 守护脚本

| 路径 | 内容 |
|---|---|
| `G:\openmuse\config\config.toml` | OpenMuse 8890；模型、tool_mode、sentinel、server token `<REDACTED>` |
| `G:\openmuse\config\robot.toml` | robot brain 8891；模型、token `<REDACTED>` |
| `G:\openmuse\start_openmuse.ps1` | 启动 OpenMuse；含硬编码密钥字面量 `<REDACTED>` |
| `G:\openmuse\start_robot_brain.ps1` | 启动 8891 独立实例 |
| `G:\openmuse\start_bridge.ps1` | 不在根目录，见部署目录下同名脚本 |
| `G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1` | bridge 8900；OpenMuse 8890；DeepSeek/AGNES 开关；硬编码密钥 `<REDACTED>` |
| `G:\openmuse\xiaozhi-server\bridge\restart_bridge.ps1` | bridge 重启脚本 |
| `G:\openmuse\xiaozhi-server\src\...\main\xiaozhi-server\data\.config.yaml` | 当前服务端运行配置 |
| `G:\chatgpt\esp32-小机器人\配置副本\.config.yaml` | 固件侧配置副本；key `<REDACTED>` |
| `G:\TEMP\opencode\robot24-config-backup\.config.yaml` | robot24 配置备份；key `<REDACTED>` |
| `G:\robot24\boot.ps1` | 热点/OpenMuse/bridge/xiaozhi 启动编排 |
| `G:\robot24\guard\guard-robot24.ps1` | 8000/8003 看门狗、冷却、熔断 |
| `G:\robot24\guard\state.json` | 最近重启时间 |
| `G:\robot24\logs\guard.log` | `OK: ports 8000/8003 listening` 原始日志 |
| `G:\openmuse\PATCHES.md` | 补丁/部署说明 |

---

## 8. 接口提取 ZIP 与解压材料

| 路径 | 内容 |
|---|---|
| `G:\bb8-real-env-test\BB8-interface-extraction-2026-11-27-redacted.zip` | 实际 ZIP；SHA 与 README 不一致 |
| `D:\Temp\opencode\bb8_zip_extract\00-MANIFEST.txt` | 14 项清单；3 项哈希不匹配 |
| `D:\Temp\opencode\bb8_zip_extract\00-INTERFACE-SUMMARY.md` | 接口汇总 |
| `D:\Temp\opencode\bb8_zip_extract\00-BRAIN-ABSENCE.txt` | 本地 brain.py / brain\__init__.py = 0 |
| `D:\Temp\opencode\bb8_zip_extract\00-CAMERA-EVIDENCE.txt` | 摄像头接口证据 |
| `D:\Temp\opencode\bb8_zip_extract\bridge\bridge.py` | 脱敏 bridge 副本；哈希与清单不匹配 |
| `D:\Temp\opencode\bb8_zip_extract\bridge\forward_target.txt` | 清单不匹配 |
| `D:\Temp\opencode\bb8_zip_extract\bridge\opencode_forward.py` | 清单不匹配 |
| `G:\chatgpt\esp32-小机器人\BB8-大脑接入接口提取-2026-11-27.zip` | 另一份接口 ZIP |

---

## 9. 备份与候选目录

根：`G:\openmuse\`

```text
BB8_MEMORY_BACKUP_20261128_214826
BB8_MEMORY_BACKUP_20261128_222642
BB8_PLANNING_BACKUP_20261128_225400
BB8_PLANNING_BACKUP_20261129_110014
BB8_PLANNING_PRE_ACCEPT_PROD_R3_20261129_113052
BB8_PLANNING_R17_PRE_DEPLOY_20261129_155112
BB8_PLANNING_R18_PRE_DEPLOY_20261129_173642
BB8_PLANNING_R18_PRE_DEPLOY_20261129_180457
BB8_PLANNING_R19_PRE_DEPLOY_20261129_205838
BB8_PLANNING_R19_PRE_DEPLOY_20261129_210549
BB8_PLANNING_R19_PRE_DEPLOY_20261129_213830
BB8_PLANNING_R19_PRE_DEPLOY_20261130_082058
```

固件历史/候选目录根：`G:\chatgpt\esp32-小机器人\`

```text
BB8-18717-重新刷写-2026-11-27
BB8-R7-唤醒词配置修复-2026-11-26
BB8-安全锁排查-2026-11-27
BB8-安全修复R7-隔离构建证据-2026-11-26
BB8-功能1-Brain核心入口实施准备-2026-11-25
BB8-架构事实核验-2026-11-25
g2v3c-freeze-20261124
```

---

## 10. 证据索引使用规则

1. 报告正文与原始日志冲突时，以原始日志为准。
2. `SUMMARY.json` 的 pass/fail 只作为 harness 元数据；必须回看引用的原始 dump。
3. 跨轮次引用必须标明来源，例如 `privacy_r3` 引用 `privacy_r1` dump。
4. stub 测试通过不等于真实硬件通过。
5. 单测通过不等于 live 验收通过；R19 是明确反例。
6. 哈希清单是“当时状态”，不是当前文件状态的绝对证明。
7. 任何密钥/token/API key 不得写入审核报告明文。
