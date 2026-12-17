# BB8 项目索引

> 生成时间：2026-12-15 16:00

## 目录结构

```
G:\BB8\
├─ repo\      BB8 源码 git 仓库（worktree）
└─ archive\   原 esp32-小机器人 资料归档
   ├─ docs\       文档 .md/.txt/.json/.tsv
   ├─ patches\    补丁 .patch/.diff
   ├─ logs\       日志 .log
   ├─ media\      图片/视频/网页 .jpg/.mp4/.html
   ├─ scripts\    脚本 .py/.ps1/.cmd
   ├─ snapshots\  代码快照 .before/.after/.bak
   ├─ misc\       其他（.zip 等）
   └─ packages\   整包（固件构建 / 证据包）
```

## 源码仓库 repo\

- 分支：`fix/autonomous-planning-acceptance`
- HEAD：`e946cbc`
- 最近提交：feat(planning): add autonomous goal-planning loop over existing Task Engine
- 远程：https://gh-proxy.com/https://github.com/alexwang1982-maker/bb8
- 未提交改动：80 条

## archive\docs\  (文档) — 125 个文件

- `BB8-closecalls-audit-2026-11-24.txt`
- `BB8-G2v3b-verify.txt`
- `BB8-G2v3b-补审报告-2026-11-24.md`
- `BB8-G2v3c-verify.txt`
- `BB8-G2v3c-补审报告-2026-11-24.md`
- `BB8-G2v3-verify.txt`
- `BB8-G2v3-实施报告-2026-11-24.md`
- `BB8-G2v3-最终补充-2026-11-24.md`
- `BB8-G2超时安全方案-2026-11-24.md`
- `BB8-G2方案一-第三轮核查-2026-11-24.md`
- `BB8-git-apply-check-2026-11-24.txt`
- `BB8-IP获取修复-ps-syntax-check-2026-11-25.txt`
- `BB8-IP获取修复-交付报告-2026-11-25.md`
- `BB8-Linux本地大脑现状审查-2026-11-25.md`
- `BB8-R7-真机测试准入检查报告-2026-11-26.md`
- `BB8-R7-真机测试准入检查-原始证据-2026-11-26.txt`
- `BB8-R7-真机前置安全清单-2026-11-26.md`
- `BB8-TaskEngine-Outbox丢响应专项测试-2026-11-25.txt`
- `BB8-TaskEngine-Outbox退避与死信测试-2026-11-25.txt`
- `BB8-TaskEngine-P0P1安全修复-diff-exit.txt`
- `BB8-TaskEngine-P0P1安全修复测试-2026-11-25.before_b4fix_rerun.txt`
- `BB8-TaskEngine-P0P1安全修复测试-2026-11-25.txt`
- `BB8-TaskEngine-P0P1安全修复交付报告-2026-11-25.md`
- `BB8-TaskEngine-P0P1安全修复-首轮失败证据-2026-11-25.txt`
- `BB8-TaskEngine-P0P1-事务与状态说明-2026-11-25.md`
- `BB8-TaskEngine-P0P1-修复交付报告-2026-11-25.md`
- `BB8-TaskEngine-P0P1真实竞争测试-2026-11-25.txt`
- `BB8-TaskEngine-Round2B4-P0P1安全测试输出-2026-11-25.txt`
- `BB8-TaskEngine-Round2B4-P0P1安全测试原始-2026-11-25.txt`
- `BB8-TaskEngine-Round2B4-P0P1安全原始输出-2026-11-25.txt`
- `BB8-TaskEngine-Round2B4-Round2原始输出-2026-11-25.txt`
- `BB8-TaskEngine-Round2B4-测试输出-2026-11-25.txt`
- `BB8-TaskEngine-Round2B4-竞争回归原始输出-2026-11-25.txt`
- `BB8-TaskEngine-Round2审查修复测试-2026-11-25.txt`
- `BB8-TaskEngine-syntax-check-2026-11-25.txt`
- `BB8-TaskEngine-第一阶段交付报告-2026-11-25.md`
- `BB8-TaskEngine-恢复与取消-真实进程测试-2026-11-25.txt`
- `BB8-TaskEngine架构复核-2026-11-25.md`
- `BB8-TaskEngine-取消进程组-真实测试-2026-11-25.txt`
- `BB8-TaskEngine-任务隔离证据-2026-11-25.txt`
- `BB8-TaskEngine-实施文档-2026-11-25.md`
- `BB8-TaskEngine-真实进程测试-2026-11-25.txt`
- `BB8-TaskOrchestrator-技术定案-2026-11-25.md`
- `BB8-WebSocket-源码提取-2026-11-24.md`
- `BB8-安全修复R1-MCP工具注册摘录-2026-11-24.txt`
- `BB8-安全修复R1-static-test-2026-11-24.txt`
- `BB8-安全修复R1-交付报告-2026-11-24.md`
- `BB8-安全修复R1-审查材料索引-2026-11-24.md`
- `BB8-安全修复R2-static-test-2026-11-24.txt`
- `BB8-安全修复R2-交付报告-2026-11-24.md`
- `BB8-安全修复R3-static-test-2026-11-24.txt`
- `BB8-安全修复R3-交付报告-2026-11-24.md`
- `BB8-安全修复R4-static-test-2026-11-24.txt`
- `BB8-安全修复R4-交付报告-2026-11-24.md`
- `BB8-安全修复R5-scenario-test-2026-11-24.txt`
- `BB8-安全修复R5-static-test-2026-11-24.txt`
- `BB8-安全修复R5-交付报告-2026-11-25.md`
- `BB8-安全修复R6-scenario-test-2026-11-25.txt`
- `BB8-安全修复R6-static-test-2026-11-25.txt`
- `BB8-安全修复R6-交付报告-2026-11-25.md`
- `BB8-安全修复R7-scenario-test-2026-11-25.txt`
- `BB8-安全修复R7-static-test-2026-11-25.txt`
- `BB8-安全修复R7-隔离工程恢复与只读配置核验-2026-11-26.md`
- `BB8-安全修复R7-隔离构建-构建前源码快照-2026-11-26.sha256.tsv`
- `BB8-安全修复R7-隔离构建与差异报告-2026-11-26.md`
- `BB8-安全修复R7-基线恢复与补丁复核-2026-11-26.md`
- `BB8-安全修复R7-交付报告-2026-11-25.md`
- `BB8-电机控制现状只读审计-2026-11-24.md`
- `BB8-供电崩溃-进展与证据-2026-12-15.md`
- `BB8-供电链路专项诊断-2026-12-14.md`
- `BB8-故障现象报告-2026-12-14.md`
- `BB8-关闭路径核查-第二轮-2026-11-24.md`
- `BB8-关闭路径修复设计-2026-11-24.md`
- `BB8-关闭路径只读审计-2026-11-24.md`
- `BB8-交付清单-2026-11-24.txt`
- `BB8-连接故障只读诊断-2026-11-25.md`
- `BB8-连接修复-ps-syntax-check-2026-11-25.txt`
- `BB8-连接修复-交付报告-2026-11-25.md`
- `BB8-连接修复-运行验证-exitcode-2026-11-25.txt`
- `BB8-连接修复-运行验证-stderr-2026-11-25.txt`
- `BB8-连接修复-运行验证-stdout-2026-11-25.txt`
- `BB8-连接修复-运行验证报告-2026-11-25.md`
- `BB8-设备连接验证报告-2026-11-25.md`
- `BB8-设备实测报告-2026-11-24.md`
- `BB8-设备验证-serial-2026-11-25.txt`
- `BB8-升压模块接线记录-2026-11-27补录.md`
- `BB8-网络稳定性-只读审计-2026-11-24.md`
- `BB8-源码全文提取-2026-11-24.md`
- `BB8-源码提取-2026-11-24.txt`
- `BB8-真机测试前置安全检查准入清单-2026-11-26.md`
- `BB8桌面验证购买清单.md`
- `g2v3c-case4-latency-analysis.md`
- `g2v3c-flash-log.txt`
- `g2v3c-network-test-report.md`
- `g2v3c-refreeze-step1-source-check.md`
- `g2v3c-speaker-enable-analysis.md`
- `Phase0-补充审计报告-2026-11-24.md`
- `Phase0-只读审计报告-2026-11-24.md`
- `Phase1-架构修订设计-2026-11-24.md`
- `Phase1-架构修订设计-第六轮-2026-11-24.md`
- `Phase1-架构修订设计-第三轮-2026-11-24.md`
- `Phase1-架构修订设计-第四轮-2026-11-24.md`
- `Phase1-架构修订设计-第五轮-2026-11-24.md`
- `render_data.json`
- `RIG路线vsBB8对比.md`
- `videoPlayInfo_decoded.txt`
- `备忘-2026-11-29-晚间追加.md`
- `备忘-2026-12-01-重新配网排查.md`
- `本地OpenMuse接入说明.md`
- `待解决问题清单-软件侧-2026-11-23.md`
- `唤醒-录音频谱对比-2026-12-05.md`
- `记忆备份-20261121_104810.json`
- `交接-2026-11-22.md`
- `拼多多_名豆之约AI精灵_评估.md`
- `全部问题方案汇总-2026-11-23.md`
- `设备断网诊断-2026-11-24.md`
- `摄像头串口识别链路排查修复-2026-11-28.md`
- `视频内容.md`
- `完整状态报告-2026-11-23.md`
- `无缝对接提示词-新对话用.md`
- `项目交接简报-2026-11-20.md`
- `项目状态交接-2026-11-22.md`
- `行动清单-2026-11-21.md`
- `修复备忘-2026-11-23.md`
- `总进度-2026-11-21.md`

## archive\patches\  (补丁) — 33 个文件

- `BB8-G2v3b-lifecycle.diff`
- `BB8-G2v3c-at-lifetime.diff`
- `BB8-G2v3-implementation.diff`
- `BB8-IP获取修复-diff-start-robot24.ps1.patch`
- `BB8-TaskEngine-diff-bridge.py.patch`
- `BB8-TaskEngine-diff-task_engine.py.patch`
- `BB8-TaskEngine-P0P1安全修复-变更diff-2026-11-25.diff`
- `BB8-TaskEngine-P0P1-变更diff-2026-11-25.diff`
- `BB8-TaskEngine-Round2B4-final.diff`
- `BB8-TaskEngine-Round2B4修复.diff`
- `BB8-websocket-reconnect.diff`
- `BB8-安全修复R1-diff-bb8_board.cc.patch`
- `BB8-安全修复R1-diff-config.h.patch`
- `BB8-安全修复R2-diff-bb8_board.cc.patch`
- `BB8-安全修复R2-diff-bb8_motor.h.patch`
- `BB8-安全修复R2-diff-config.h.patch`
- `BB8-安全修复R3-diff-bb8_board.cc.patch`
- `BB8-安全修复R3-diff-bb8_motor.h.patch`
- `BB8-安全修复R4-diff-bb8_board.cc.patch`
- `BB8-安全修复R4-diff-bb8_motor.h.patch`
- `BB8-安全修复R4-diff-mcp_server.cc.patch`
- `BB8-安全修复R4-diff-mcp_server.h.patch`
- `BB8-安全修复R5-diff-bb8_board.cc.patch`
- `BB8-安全修复R5-diff-bb8_motor.h.patch`
- `BB8-安全修复R5-diff-mcp_server.cc.patch`
- `BB8-安全修复R5-diff-mcp_server.h.patch`
- `BB8-安全修复R6-diff-bb8_board.cc.patch`
- `BB8-安全修复R6-diff-bb8_motor.h.patch`
- `BB8-安全修复R6-diff-mcp_server.cc.patch`
- `BB8-安全修复R6-diff-mcp_server.h.patch`
- `BB8-安全修复R7-diff-bb8_board.cc.patch`
- `BB8-安全修复R7-diff-bb8_motor.h.patch`
- `BB8-连接修复-diff-start-robot24.ps1.patch`

## archive\logs\  (日志) — 27 个文件

- `BB8-build-full-2026-11-24.log`
- `BB8-flash-2026-11-24.log`
- `BB8-G2v3b-build.log`
- `BB8-G2v3-build.log`
- `BB8-G2v3c-build.log`
- `BB8-serial-2026-11-24.log`
- `BB8-安全修复R1-build-2026-11-24.log`
- `BB8-安全修复R2-build-2026-11-24.log`
- `BB8-安全修复R3-build-2026-11-24.log`
- `BB8-安全修复R4-build-2026-11-24.log`
- `BB8-安全修复R5-build-2026-11-24.log`
- `BB8-安全修复R6-build-2026-11-25.log`
- `BB8-安全修复R7-build-2026-11-25.log`
- `build-2026-11-24.log`
- `build-final-2026-11-24.log`
- `cap_watch_1532.csv`
- `g2v3c-refreeze-build.log`
- `g2v3c-refreeze-flash.log`
- `g2v3c-test1-boot.log`
- `power_baseline_1457.csv`
- `power_camoff_1543.csv`
- `power_camon_1613.csv`
- `power_guard_smoke.csv`
- `power_guard_smoke2.csv`
- `power_rewire_1700.csv`
- `power_usb_0914.csv`
- `reboot_watch_0949.csv`

## archive\media\  (图片/视频/网页) — 28 个文件

- `bing_rig.html`
- `cam_a.jpg`
- `cam_frame_test.jpg`
- `cam_live.html`
- `cam_live.jpg`
- `frame_01.jpg`
- `frame_02.jpg`
- `frame_03.jpg`
- `frame_04.jpg`
- `frame_05.jpg`
- `frame_06.jpg`
- `frame_07.jpg`
- `frame_08.jpg`
- `frame_09.jpg`
- `frame_10.jpg`
- `frame_11.jpg`
- `frame_12.jpg`
- `frame_13.jpg`
- `frame_14.jpg`
- `frame_15.jpg`
- `pdd_mingdou.html`
- `RIG小车_视频封面.jpg`
- `sub_12.jpg`
- `sub_13.jpg`
- `sub_14.jpg`
- `thumbs_hd.jpg`
- `video_720p.mp4`
- `视频缩略网格.jpg`

## archive\scripts\  (脚本) — 31 个文件

- `BB8-TaskEngine-P0P1安全修复-新增测试脚本-2026-11-25.py`
- `BB8-TaskEngine-Round2B4-新增测试脚本-2026-11-25.py`
- `BB8-TaskEngine-Round2审查修复-新增测试脚本-2026-11-25.py`
- `BB8-TaskEngine-恢复取消测试脚本.py`
- `BB8-TaskEngine-取消进程组测试脚本.py`
- `BB8-TaskEngine-真实进程测试脚本.py`
- `BB8-安全修复R1-static-checker.py`
- `BB8-安全修复R2-static-checker-v3.py`
- `BB8-安全修复R3-static-checker-v4.py`
- `BB8-安全修复R4-static-checker-v5.py`
- `BB8-安全修复R5-scenario-model-test.py`
- `BB8-安全修复R5-static-checker-v6.py`
- `BB8-安全修复R6-scenario-model-test.py`
- `BB8-安全修复R6-static-checker-v7.py`
- `BB8-安全修复R7-scenario-model-test.py`
- `BB8-安全修复R7-static-checker-v8.py`
- `cap_watch.ps1`
- `CHECK_ROBOT24.cmd`
- `check-robot24.ps1`
- `extract_frames.ps1`
- `FIX_WIFI_24G.cmd`
- `outbox_deadletter_test.py`
- `outbox_drop_test.py`
- `p0p1_race_test.py`
- `power_guard.py`
- `race_executor.cmd`
- `race_executor.py`
- `reboot_watch.ps1`
- `RESTORE_WLAN_5G.cmd`
- `START_ROBOT24.cmd`
- `start-robot24.ps1`

## archive\snapshots\  (代码快照) — 3 个文件

- `BB8-TaskEngine-Round2B4-task_engine.py.after`
- `BB8-TaskEngine-Round2B4-task_engine.py.before`
- `start-robot24.ps1.bak_20261121`

## archive\misc\  (其他) — 1 个文件

- `BB8-大脑接入接口提取-2026-11-27.zip`

## archive\packages\  — 整包（固件构建 / 证据包）

### backup-20261202  (2 个文件)

- `nvs_0x9000_20261202.bin`
- `nvs_0x9000_20261202_patched.bin`

### BB8-18717-重新刷写-2026-11-27  (16 个文件)

- `00-preflight-20261127.md`
- `01-preflash-identity-decoded.txt`
- `01-preflash-identity-meta.txt`
- `01-preflash-identity-raw.bin`
- `02-flash-18717-COM4.log`
- `03-startup-capture-note.md`
- `03-startup-decoded.txt`
- `03-startup-meta.txt`
- `03-startup-raw.bin`
- `04-flash-second-COM4.log`
- `05-startup-decoded.txt`
- `05-startup-meta.txt`
- `05-startup-raw.bin`
- `06-final-report-20261127.md`
- `capture_com4_readonly_115200_20261127.py`
- `capture_com4_readonly_20261127.py`

### BB8-R7-唤醒词配置修复-2026-11-26  (95 个文件)

- `05-reconfigure-wakeword.log`
- `06-build-wakeword.log`
- `07-flash-wakeword-fixed-COM4.log`
- `08-com4-startup-wakeword-decoded-2026-11-26.txt`
- `08-com4-startup-wakeword-meta-2026-11-26.txt`
- `08-com4-startup-wakeword-raw-2026-11-26.bin`
- `09-BB8-SAFE-TEST-IMPLEMENTATION.md`
- `09-bb8-safe-test-raw-2026-11-26.txt`
- `09-bb8-safe-test-source-diff-2026-11-26.patch`
- `09-precheck-current-state-2026-11-26.txt`
- `10-BB8-SAFE-TEST-FINAL.md`
- `10-bb8-safe-test-final-raw-2026-11-26.txt`
- `10-bb8-safe-test-final-source-diff-2026-11-26.patch`
- `10-session-recovery-decoded-2026-11-26.txt`
- `10-session-recovery-markers-2026-11-26.txt`
- `10-session-recovery-meta-2026-11-26.txt`
- `10-session-recovery-raw-2026-11-26.bin`
- `11-bb8-safe-test-full-source-diff-2026-11-26.patch`
- `11-precheck-idle-before-final-2026-11-26.txt`
- `11-token-acl-icacls-proof-2026-11-26.txt`
- `11-token-file-fix-incremental-diff-2026-11-26.patch`
- `11-token-file-fix-raw-2026-11-26.txt`
- `12-final-idle-wake-decoded-2026-11-26.txt`
- `12-final-idle-wake-meta-2026-11-26.txt`
- `12-final-idle-wake-raw-2026-11-26.bin`
- `12-final-idle-wake-stop.flag`
- `12-token-ownership-fix-incremental-diff-2026-11-26.patch`
- `12-token-ownership-fix-raw-2026-11-26.txt`
- `13-service-restart-blocked-report-2026-11-26.md`
- `13-service-restart-failure-stderr-2026-11-26.log`
- `13-service-restart-failure-stdout-2026-11-26.log`
- `14-service-start-blocked-report-2026-11-26.md`
- `14-service-state-capture-2026-11-26.txt`
- `14-service-stderr-2026-11-26.log`
- `14-service-stdout-2026-11-26.log`
- `15-token-flow-diagnostic-2026-11-26.txt`
- `16-token-cleanup-probe-2026-11-26.txt`
- `17-real-dir-cleanup-probe-2026-11-26.txt`
- `18-real-dir-exception-2026-11-26.txt`
- `19-last-diagnosis-root-cause-2026-11-26.md`
- `20-real-dir-acl-2026-11-26.txt`
- `21-test-output-2026-11-26.txt`
- `22-atomic-replace-real-dir-2026-11-26.txt`
- `23-final-fix-minimal-diff-2026-11-26.patch`
- `24-final-fix-report-2026-11-26.md`
- `25-service-stdout-2026-11-26.log`
- `26-service-stderr-2026-11-26.log`
- `27-device-connection-wait-2026-11-26.txt`
- `28-startup-device-not-ready-report-2026-11-26.md`
- `29-service-stop-raw-2026-11-26.txt`
- `30-service-stop-port-check-2026-11-26.txt`
- `31-final-port-check-2026-11-26.txt`
- `32-device-reconnect-baseline-2026-11-26.txt`
- `33-reconnect-stdout-2026-11-26.log`
- `34-reconnect-stderr-2026-11-26.log`
- `35-device-reconnect-observation-2026-11-26.txt`
- `36-server-log-after-reconnect-2026-11-26.log`
- `37-single-head-test-precondition-2026-11-26.txt`
- `38-single-head-test-server-log-2026-11-26.log`
- `39-single-head-test-service-stop-2026-11-26.txt`
- `40-single-head-test-final-port-check-2026-11-26.txt`
- `41-single-head-test-final-port-check-2-2026-11-26.txt`
- `42-single-head-test-report-2026-11-26.md`
- `43-com4-readonly-raw-2026-11-26.bin`
- `44-com4-readonly-decoded-2026-11-26.txt`
- `45-com4-readonly-capture-meta-2026-11-26.txt`
- `46-connect-path-source-excerpt-2026-11-26.txt`
- `47-device-connect-rootcause-report-2026-11-26.md`
- `bootloader.wakeword-fixed.bin`
- `COM4-readonly-identity.txt`
- `COM4-readonly-identity-30s.txt`
- `COM4-reset-boot-readonly-2026-11-26.raw`
- `COM4-reset-boot-readonly-2026-11-26.txt`
- `CORE8-AFTER.sha256.tsv`
- `CORE8-BEFORE.sha256.tsv`
- `EVIDENCE_INDEX.md`
- `FINAL_IDLE_WAKE_RESULT.md`
- `flash_args.wakeword-fixed`
- `FLASH_RESULT.md`
- `flasher_args.wakeword-fixed.json`
- `generated-assets.wakeword-fixed.bin`
- `ota-data-initial.wakeword-fixed.bin`
- `partition-table.wakeword-fixed.bin`
- `RESULT.md`
- `sdkconfig.before.txt`
- `sdkconfig.defaults.r7-recovery.before`
- `SDKCONFIG-DIFF.txt`
- `SESSION_RECOVERY_RESULT.md`
- `WAKEWORD_TEST_RESULT.md`
- `xiaozhi.wakeword-fixed.bin`

### BB8-安全锁排查-2026-11-27  (12 个文件)

- `01-bridge-raw-20261127-0949-0953.txt`
- `02-bridge-plain-20261127-0949-0953.txt`
- `03-server-decoded-20261127-0949-0953.txt`
- `04-recordings-list-20261127.txt`
- `05-esp32-source-18717-excerpt.txt`
- `06-bridge-decisions-20261127.txt`
- `07-最终排查报告-20261127.md`
- `08-对话记录-20261127.txt`
- `09-bridge-plain-after-0953.txt`
- `10-bridge-decisions-after-0953.txt`
- `11-小志陈述核查-20261127.md`
- `12-R7安全锁设计审查-20261127.md`

### BB8-安全修复R7-隔离构建证据-2026-11-26  (29 个文件)

- `01-reconfigure.log`
- `02-build-first-attempt-FAILED.log`
- `03-build-second-attempt-SUCCESS.log`
- `ARTIFACT_COMPARISON.md`
- `ARTIFACT_HASHES.md`
- `bootloader.rebuilt.bin`
- `BUILD_EVIDENCE_INDEX.md`
- `build-first.exit`
- `build-second.exit`
- `CONFIG_VERIFICATION.md`
- `dependencies.lock`
- `dependencies.resolved.md`
- `dependencies.resolved.tsv`
- `export-build1.log`
- `export-build2.log`
- `export-reconfigure.log`
- `flash_args`
- `flasher_args.json`
- `generated-assets.rebuilt.bin`
- `git-diff-tracked.patch`
- `git-status.txt`
- `ota-data-initial.rebuilt.bin`
- `partition-table.rebuilt.bin`
- `PROTECTED_FILE_HASHES.md`
- `sdkconfig.defaults.r7-recovery`
- `sdkconfig.generated.txt`
- `SNAPSHOT-AFTER-BUILD.sha256.tsv`
- `SNAPSHOT-BEFORE-BUILD.sha256.tsv`
- `xiaozhi.rebuilt.bin`

### BB8-功能1-Brain核心入口实施准备-2026-11-25  (8 个文件)

- `00-执行边界与证据索引.md`
- `01-模块边界与建议文件结构.md`
- `02-Request-Decision-Result协议定义.md`
- `03-12类旧功能迁移对照表.md`
- `04-Brain与Bridge调用时序图.md`
- `05-测试用例与Trace验收方案.md`
- `06-兼容风险与待裁定问题.md`
- `07-哈希与源码证据索引.md`

### BB8-架构事实核验-2026-11-25  (6 个文件)

- `00-结论与证据索引.md`
- `01-系统组件与调用关系图.md`
- `02-数据源读写权与关联关系表.md`
- `03-任务执行与结果回传链路.md`
- `04-能力缺失重复与未知项清单.md`
- `05-源码恢复现状报告.md`

### g2v3c-freeze-20261124  (8 个文件)

- `bootloader.bin`
- `FIRMWARE-MANIFEST.md`
- `flash_args`
- `generated_assets.bin`
- `ota_data_initial.bin`
- `partition-table.bin`
- `readback-xiaozhi.bin`
- `xiaozhi.bin`

### 配置副本  (5 个文件)

- `.config.yaml`
- `bridge.py`
- `opus.dll`
- `start_bridge.ps1`
- `start_xiaozhi.ps1`

