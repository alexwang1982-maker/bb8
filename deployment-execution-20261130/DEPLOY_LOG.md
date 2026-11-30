# BB-8 全部历史代码部署执行日志（2026-11-30）

状态：服务端已覆盖部署并重启；固件已重新编译并成功刷写；真机验证与受控运动测试已执行，存在明确失败项（详见文末最终报告）。  
授权来源：用户在本轮明确“解除并授权部署”“当前部署 worktree 直接覆盖”“授权受控运动测试”“按照 GPT 的来吧”。

## 已执行

1. 备份
   - 目录：`G:\bb8-deploy-execution-20261130\BACKUP_20261130_110739\`
   - 内容：生产 `bridge` 全目录、服务端配置与启动脚本、当前部署固件镜像集。
   - 清单：`BACKUP_20261130_110739\BACKUP_MANIFEST.csv`

2. 服务端代码整合
   - 来源：`G:\bb8-autonomous-planning\bridge\*.py`（用户确认的“当前部署 worktree”）
   - 暂存：`G:\bb8-deploy-execution-20261130\STAGING\bridge\`
   - 覆盖目标：`G:\openmuse\xiaozhi-server\bridge\*.py`
   - 未覆盖：用户数据、密钥、设备专属配置、`tasks.db`、日志、启动脚本。
   - 编译检查：`G:\openmuse\xiaozhi-server\.venv2\Scripts\python.exe -m py_compile` → OK
   - 覆盖后 SHA-256 校验：16/16 与暂存一致。
   - 清单：`DEPLOY_MANIFEST.csv`、`POST_OVERWRITE_MANIFEST.csv`

3. 服务重启
   - 脚本：`G:\openmuse\xiaozhi-server\bridge\restart_bridge.ps1`
   - 结果：旧 bridge PID 11768 / 10652 已停止；新 PID 20188 / 10668。
   - 端口：8000、8003、8890、8900 均监听。
   - 健康检查：`200 {"ok": true, "target": "http://127.0.0.1:8890"}`

## 固件

- 目标：按用户确认的推荐项，重新编译“R7 安全修复 + 唤醒词配置”固件。
- 源码：`D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0`
- 配置核验：`CONFIG_BOARD_TYPE_BB8=y`、`CONFIG_USE_AFE_WAKE_WORD=y`、`CONFIG_SEND_WAKE_WORD_DATA=y`、`CONFIG_SR_WN_WN9_NIHAOXIAOZHI_TTS=y`、`CONFIG_WAKE_WORD_DISABLED` 未设置。
- 工具链：`G:\esp-idf`，`IDF_TOOLS_PATH=G:\espressif`，Python 3.12.10。
- 构建日志：`firmware-build.log`
- 构建状态：**成功**（`Project build complete`，`xiaozhi.bin` 0x2089f0）。
- 新产物：
  - `xiaozhi.bin` SHA-256 `1754E02A6F4264C6CD4CA4586BA109E925C2A78AA45B1C2D20538FCA8A194F2A`
  - `xiaozhi.elf` SHA-256 `A754105CCB50A1940145E8A6614702F8E29D9DA8C645100BA34D09E436615102`
  - `generated_assets.bin` SHA-256 `E84FD68B57E769F34226917E5F6372D520AFABB7C23174F9010A1450A5B02A16`
  - 完整清单：`FIRMWARE_NEW_20261130\FIRMWARE_MANIFEST.csv`
- 早期刷写失败证据（已保留）：`idf.py -p COM4 flash` 曾报 `Could not open COM4, the port is busy or doesn't exist`；COM3/COM5 只读探测返回 `FileNotFoundError(2)`；`pnputil /restart-device` 返回 exit 1167。失败日志：`firmware-flash-COM4.log`。
- 用户重新连接后只读探测恢复：`COM4` 上 `esptool chip-id` 成功识别 `ESP32-S3 (QFN56) revision v0.2`，MAC `<redacted-mac>`（与历史记录一致）。
- 刷写状态：**成功**。`idf.py -p COM4 flash` 完成，日志包含 `Hash of data verified.`；未 erase、未按板键、未发运动命令。
- 刷写日志：`firmware-flash-COM4.log`（同一路径为最终成功日志，早期失败内容保留在审计包/终端记录中）。
- 启动证据：`startup-after-flash.raw`、`startup-after-flash.txt`（50 秒只读串口捕获，10929 字节）。
  - `Board: UUID=<redacted-uuid> SKU=bb8`
  - BB8 MCP 工具注册完整（self.selftest.motor / self.motor.drive / stop / head / eye / status / camera / behavior / i2c / brake_now / nav.stop / resume）。
  - `AudioService: Wake word detection enabled`，`Application: Idle state: voice processing off, wake word detection enabled`。
  - 摄像头 I2C 仍报 `no ack at 0x33` / `camera i2c not ready`，属于已知硬件/链路问题，未伪造通过。
- 服务端复查：`/health` 与 `/tasks/health` 均 200；bridge PID 8276，目标 8890 PID 11952，xiaozhi PID 14812。

## 真机逐项验证（部署后）

证据根目录：`G:\bb8-deploy-execution-20261130\VALIDATION_20261130\`  
基线清单：`BASELINE_MANIFEST.csv`（16/16 生产 `.py` 与 staging SHA-256 一致）  
设备标识：MAC `<redacted-mac>`，ClientID/Board UUID `<redacted-uuid>`，SKU `bb8`。

| 项目 | 结果 | 证据 |
|---|---|---|
| bridge `/health` | 通过 | `server-health.json`：`200 {"ok": true, "target": "http://127.0.0.1:8890"}` |
| `/v1/models` | 通过 | `server-models.json`：`200`，`id=openmuse` |
| `/tasks/health` | 通过 | `server-tasks-health.json`：`200`，workers=2，running=0，receiver=null |
| 生产文件哈希 | 通过 | `BASELINE_MANIFEST.csv` 16/16 一致 |
| 本地单元测试 | 通过 | `unit-tests.out.txt` / `unit-tests.err.txt`：42 tests，OK（仅代码级，不算真机验收） |
| 固件启动/版本 | 通过 | `startup-after-flash.txt`：v2.6.0，OTA `ota_0`，Wake word detection enabled，`22 tools registered: 18 visible to the model, 4 user-only` |
| 安全启动状态 | 通过 | 同上：`switch raw L/R/C/HEAD/IMPACT=1`，`SW00 ...=0`，`follow mode: off`，`watchdog: on (drive cmd max 5000ms, continuous max 10000ms, head margin 500ms)` |
| USB 硬复位后重连 | 通过（后续需唤醒词） | `usb-reset-COM4.log`：chip-id exit 0；复位后仍 `connection_missing`，见 `after-usb-reset-bb8_r7_status.json` |
| 唤醒词建立 MCP 会话 | 通过 | 用户口述「小智小智」后 `after-wake-bb8_r7_debug.json`：`ws_state=OPEN, mcp_ready=true, tool_count=18` |
| 真机 `self.status` | 通过 | `after-wake-bb8_r7_status.json`、`pre-motion-status-check.json`：全字段 0，`stop_source=NONE` |
| 拔 USB 后电池供电/MCP 保持 | 通过 | `usb-unplugged-bb8_r7_debug.json`、`usb-unplugged-bb8_r7_status.json`：`ok=true`, MCP ready |
| 摄像头 I2C / capture | **失败** | `startup-after-flash.txt`：`no ack at 0x33` / `camera i2c not ready`；`camera-*.txt`：`192.168.1.5/capture` 连接失败，`192.168.1.9/capture` 与 `192.168.4.1/capture` 超时，`127.0.0.1:8003/mcp/vision/explain` 200 但仅 104 bytes |
| R18 live 复测 | **失败** | `r18-postdeploy.err.txt`：`audit before failed ... audit_roots_not_configured`；生产 bridge 未配置 `BB8_FS_AUDIT_ROOTS`，无 `REPORT.json` |
| R19 live 复测 | **失败** | `r19-postdeploy.err.txt`：180s 隔离探针超时，无 `REPORT.json`；`r19-postdeploy2.err.txt`：`R19 input material is not configured/readable`；`r19_diag_matrix.*`：AppContainer 可启动 `cmd.exe`，但所有 Python 子进程挂起，uv-python 为 `CreateProcessW (Win32 error=2)` |
| 历史 run1–run4 真机回归 | 未全通过 | `G:\bb8-real-env-test\evidence\real-env-continuous\run{1..4}\SUMMARY.json`：分别 1/7、5/7、2/7、3/7 通过；run4 camera 0 bytes |
| 历史 R18 / R19 | R18 通过 / R19 失败 | `autonomous-acceptance-accept_r18_l6\REPORT.json`：1/1；`autonomous-acceptance-accept_r19_l1\REPORT.json`：0/1 |

## 受控运动测试（已执行，固定安全端点）

用户确认：已拔 USB、运动区无人无障碍。全程未按板键、未用语音运动指令、未降低功率/时长标准。  
证据目录：`VALIDATION_20261130\R8_20261130_155436\`（`SUMMARY.json` 及各步骤原始响应、`server-log-evidence.txt`）。

| 步骤 | 固定参数/语义 | 结果 |
|---|---|---|
| `brake-now` | 置域 R，`brake_now_stop=1`、`stop_source=BRAKE_NOW`、`safety_gen 1→2` | 通过 |
| `resume`（保持期内） | 拒绝：`refused: minimum hold not elapsed`，R/gen/source 不变 | 通过 |
| `resume`（保持期后） | 清除 R，`stop_source=NONE`、`safety_gen 2→3` | 通过 |
| `nav-stop` | 置 `visual_stop=1`、`stop_source=VISUAL`、`safety_gen 3→4` | 通过 |
| `drive-refusal` | `speed=30, duration_ms=500` 被拒：`refused: visual obstacle stop ...`，电机 0、gen 不变 | 通过 |
| `resume`（导航停止后） | 清除 R，`safety_gen 4→5` | 通过 |
| 运动前门禁 | 全部阻断字段 0、`stop_source=NONE` | 通过 |
| `drive-test` | 固定 `speed=30, duration_ms=3000` | 通过；设备返回 `true` |
| 运动后状态 | `head_motor=0, drive_motor=0`，P/R 全 0，`stop_source=NONE`，`safety_gen=5` | 通过 |
| `head-test-left` | 固定 `left / speed=30 / 100ms` | 通过；设备返回 `ok: head turned left`，前后状态全 0 |
| 持久化单次锁 | 头部测试后 `executed.lock` 已生成 | 按设计一次性生效，后续该端点将拒绝 |

服务端日志 `server-log-evidence.txt` 原始记录：`self.motor.drive {'speed': 30, 'duration_ms': 3000}` → 15:54:56 返回 `true` → 15:54:57 `self.status` 双电机为 0、无 P/R 锁存。

## 最终结论

- **当前部署版本**：服务端 16 个 `.py` 来自 `G:\bb8-autonomous-planning\bridge\`（staging SHA-256 与生产一致）；固件 `xiaozhi.bin` SHA-256 `1754E02A6F4264C6CD4CA4586BA109E925C2A78AA45B1C2D20538FCA8A194F2A`，设备 v2.6.0 / `ota_0`。
- **通过项**：服务端健康、哈希一致性、编译、固件刷写与启动、唤醒词、MCP ready、真机 `self.status`、全部 R8 安全互锁域、固定低功率轮式运动、固定头部小转。
- **失败/未通过项**：摄像头 I2C/capture 链路；R18 live（审计根未配置）；R19 live（材料/隔离探针配置缺失 + Python 子进程在 AppContainer 内挂起）；历史 run1–run4 回归未全通过；物理急停/IMPACT 与 P 域 BOOT 长按解锁未做（用户不要按板键）。所有原始失败证据保留，未伪造通过。
- **回滚点**：服务端 `BACKUP_20261130_110739\bridge\`；固件 `BACKUP_20261130_110739\firmware\`，原 BIN SHA-256 `18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79`。
- **仓库状态**：审计包分支 `review/deploy-audit-20261130` @ `9a9f99ab79245c221c6dbcb391374ffad50cca9b`；执行记录分支 `review/deploy-execution-20261130` @ `a069f8ead30cb9c24c62c025cb3a95dc012b6259`（54 个脱敏文件）；`main` @ `563ff60472c8351b756b6563bfa36913bfe18c3e` 未改；未 push 部署代码、未 merge、未清理历史。
- 后续如需继续：补齐 `BB8_FS_AUDIT_ROOTS` / `BB8_INPUT_MATERIALS` / no-write 隔离环境后再重跑 R18/R19；摄像头需硬件排查；物理急停/IMPACT 需用户另行授权板键操作。

## 门禁说明

- 用户已明确接受 R19 live `pass=false` 风险并选择“当前部署 worktree 直接覆盖”。
- 受控运动测试已授权，但将按低功率、无人在运动范围、异常即停的方式执行；不在无人确认互锁的情况下开放自主导航/全速动作。
