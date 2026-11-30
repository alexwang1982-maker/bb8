# 固件/硬件只读审计（原始工作稿，待审核）

边界：未刷写、未发电机/运动命令、未改文件、未做 git 写操作。密钥已脱敏。

## 0. 关键结论

- 当前已部署固件候选：`18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79`，2026-11-27 两次刷写，启动与服务器连接证据完整。
- 完整 recovered 固件源码在 `D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0`（不是 G 盘）；`G:\chatgpt\esp32-小机器人` 只有日志/报告/patch/二进制/证据，无应用源码树。
- 唤醒词：真实 AFE/WakeNet；曾因恢复配置 `CONFIG_WAKE_WORD_DISABLED=y` 失效，已修复；用户实测 5/5 成功。
- 视觉：固件 UART/I2C 摄像头工具与服务端独立 WiFi 摄像头 `/capture` → Qwen3-VL 两条链路并存；服务端 `bridge.py:1171` 关于“固件没有摄像头代码”的注释已过期。
- 运动/电机安全：真实开环 TB6612 + estop + 看门狗 + 限位开关 + safety_gen + 物理 BOOT 长按解锁；无编码器/电流反馈；无物理电机验收证据。
- 头部“触碰”是 GPIO47 数字按压开关（复用 legacy touch 引脚），不是电容触摸；IMPACT(GPIO13) 现在只触发服务端 TTS，不再刹车/锁存。
- IMU、超声波、BB8 专用电池/电源：**缺失/未接线**。

## 1. 源码存在性

存在：`D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0\main\boards\bb8\bb8_board.cc`、`config.h`、`bb8_motor.h`；`main\application.cc`、`main\audio\audio_service.cc`、`main\mcp_server.cc/.h`、`main\protocols\protocol.h`/`websocket_protocol.cc`。较早部分恢复：`D:\Temp\opencode\r7-remote-trace-20261126\r7-recovery-work\r7\bb8_board.cc`。

不存在 BB8 应用源码：`G:\chatgpt\esp32-小机器人`、`G:\chatgpt`、`D:\Temp\opencode\xiaozhi-src`、`G:\openmuse\xiaozhi-esp32-2.6.0`、`G:\xiaozhi-esp32-2.6.0`。`G:\esp-idf` / `G:\espressif\compcache` 只是框架组件。

历史结论 `G:\chatgpt\esp32-小机器人\BB8-架构事实核验-2026-11-25\05-源码恢复现状报告.md` 的“源码未恢复”已被上述恢复树取代。

## 2. 配置（引脚/时序）

`D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0\main\boards\bb8\config.h:6-90`

```
6  AUDIO_INPUT_SAMPLE_RATE 16000
7  AUDIO_OUTPUT_SAMPLE_RATE 24000
12 AUDIO_I2S_MIC_GPIO_WS  GPIO_NUM_4
13 AUDIO_I2S_MIC_GPIO_SCK GPIO_NUM_5
14 AUDIO_I2S_MIC_GPIO_DIN GPIO_NUM_6
15 AUDIO_I2S_SPK_GPIO_DOUT GPIO_NUM_7
19 BOOT GPIO0
23 内置 RGB GPIO48；眼睛灯 GPIO2
30-32 HEAD_PRESS_GPIO GPIO_NUM_47
34-39 IMPACT_GPIO GPIO_NUM_13 (active-low)
41-49 电机 A(头): IN1=42 IN2=41 PWM=40；电机 B(行走): IN1=21 IN2=39 PWM=38
51-54 限位开关: 左=9 右=10 中=11
56-58 摄像头 UART TX=17 RX=18
60-64 摄像头 I2C SDA=14 SCL=8 addr=0x33
66-88 稳定 4ms×3、行走最大 5000ms、看门狗余量 250ms、头部余量 500ms、连续最大 10000ms、可恢复保持 5000ms、跟随冷却 5000ms、strikes=3
```

服务端配置（已脱敏）：`G:\bb8-real-env-test\bridge\bridge.py:1173-1185` `BB8_CAM_URL`（默认 `http://192.168.1.9/capture`）、`BB8_CAM_URLS`（回退 `http://192.168.4.1/capture`）、`BB8_CAM_MAC`；`:1220-1226` `SF_VISION_KEY=<REDACTED>`、`SF_VISION_MODEL=Qwen/Qwen3-VL-8B-Instruct`、`BB8_CAPTURE_TIMEOUT=3s`、`SF_VISION_TIMEOUT=6s`。`G:\chatgpt\esp32-小机器人\配置副本\.config.yaml` 与 `G:\TEMP\opencode\robot24-config-backup\.config.yaml`：server 8000/8003、WS `ws://192.168.137.1:8000/xiaozhi/v1/`、ASR `SherpaParaformerASR`、LLM `openai/openmuse`、TTS `EdgeTTS`，密钥 `<REDACTED>`。

## 3. 功能逐项（名称 / 位置 / 入口调用链 / 实现程度 / 依赖 / 配置 / 部署 / 测试 / 已知问题）

### 3.1 语音采集

- 位置：`bb8_board.cc:1922-1927`（NoAudioCodecSimplex 构造）；`audio_service.cc:48-102`（Opus 初始化）、`242-331`（AudioInputTask）。
- 入口链：I2S mic → `AudioInputTask` → Opus 编码队列 → WebSocket audio channel。
- 程度：**真实实现**。依赖 ESP-IDF I2S、Opus、AFE。配置见上表。
- 部署：已随 18717 固件部署；启动日志 PASS。
- 测试：`BB8-R7-唤醒词配置修复-2026-11-26\WAKEWORD_TEST_RESULT.md:7-16` 启动 PASS；无音频质量实验室测试。
- 问题：无独立采集质量验收。

### 3.2 唤醒词

- 位置：`audio_service.cc:665-699`（EnableWakeWordDetection）、`application.cc:1078-1154`（BeginWakeWordInvoke）、`1060-1067`（进入 listening 重置 decoder）、`protocol.cc:86-89`（发送 `{"type":"listen","state":"detect"}`）。
- 程度：**真实，已修复并部署**。依赖 AFE/WakeNet 资源 `wn9_nihaoxiaozhi_tts`。
- 配置修复：`BB8-R7-唤醒词配置修复-2026-11-26\RESULT.md:5-21`：`CONFIG_USE_AFE_WAKE_WORD=y`、`CONFIG_SEND_WAKE_WORD_DATA=y`、`CONFIG_SR_WN_WN9_NIHAOXIAOZHI_TTS=y`、`CONFIG_LANGUAGE_ZH_CN=y`、`CONFIG_WAKE_WORD_DETECTION_IN_LISTENING=n`。
- 测试：`WAKEWORD_TEST_RESULT.md:20-27` 用户实测 5/5 PASS；`:39-48` 本地 WakeNet 日志仅 2 条，因为后续语句在已打开 listening 会话内由云端 ASR 处理。
- 问题：唤醒词修复版与原 R7 目标 `35303B6A…96E59` 非逐字节一致；验收以 18717 hash 为准。

### 3.3 ASR / TTS

- 程度：**服务端/云端真实实现**，设备侧非本地识别器。ASR 配置 `SherpaParaformerASR`（`配置副本\.config.yaml:11-16`）；bridge 侧 ASR 垃圾过滤 `bridge.py:651-661,1075-1081,1334-1368`；TTS 音频下发 `application.cc:611-615`，`protocol.cc:86-89`。
- 部署：已部署（服务端 + 18717 固件）；唤醒语音应答被观察到。
- 问题：未做独立 ASR 准确率/TTS 质量验收。

### 3.4 语音安全（打断/静音/流生命周期）

- 位置：`application.cc:1396-1401` `AbortSpeaking()`；`protocol.cc:77-83` `SendAbortSpeaking()`（发送 `type:"abort"`，reason `wake_word_detected`）；`websocket_protocol.cc:70-106` audio channel 开/关；`bridge.py:2200-2241` SSE stream chunk 输出。
- 程度：**真实 abort + listening 生命周期**；**未发现**名为 `STREAM` 的固件状态或显式 barge/mute 状态机。
- 注意：bridge 的 SSE `stream` 是 HTTP 分块输出，不等于固件语音状态；不得混用术语。
- 测试：无专门打断/静音验收（服务端 P0 修复链另有证据，见服务端审计）。

### 3.5 视觉与摄像头

固件链路：
- `bb8_board.cc:674-692` `InitCameraUart()` UART2 115200 TX17/RX18 + `cam_rx` 任务；`677-932` 缓存/发送/I2C；`822` `ReadCamI2C()`；`993-1104` follow（默认关）；`1616-1661` `self.camera.send`（命令白名单）；`1663-1673` `self.camera.latest`（缓存文本 + age_ms）；`1725-1774` `self.camera.i2c*`。
- 程度：**真实固件代码**；启动有 `i2c probe(14,8) no ack at 0x33` / `camera i2c not ready` 非致命告警；无完整硬件识别验收。
- 问题：`bb8_board.cc:1632-1655` 阻止 `ai_mode:2/4`，而服务端 `bridge.py:1438-1441` 可能发出 `ai_mode:4/2`，该路径会被固件拒绝。

服务端链路：
- `bridge.py:1168-1241` 配置/触发词；`1244-1277` `capture_image()`（ARP 动态 IP + last-known-good + 多地址，帧 ≥1000 字节）；`1281-1331` `vision_look()` 调 SiliconFlow Qwen3-VL；`1370-1384` `vision_request()`；`1387-1400` `vision_observe()`（失败固定短句，不伪造）；`1403-1415` context；`1418-1479` 摄像头管理意图映射到下划线工具名；`1802-1839` 调度顺序。
- 程度：**真实实现**；`VISION-BRAIN-CONTEXT-REPORT.md:23-38,62-78` stub 测试 ALL_TESTS_PASS；`vision-brain-context-tests.raw.txt:63-70` 实证片段显示观察注入 Brain、视觉轮次阻止 `self_motor_drive`。
- 真实环境验收：**失败**：`FINAL_REPORT.md:21-27` C1/C5 摄像头超时、帧 0 字节；`:42` 三个地址 `192.168.1.9`/`192.168.4.1`/`192.168.1.5` 全部超时；未模拟帧。

### 3.6 人体触碰 / 头部按键 / IMPACT

- 位置：`bb8_board.cc:1821-1866`。BOOT 短按（配置模式 / ToggleChatState）、头部短按（OnPressUp，避免双击漏判）、头部长按（TriggerEstop("head long-press emergency stop")）、IMPACT 按下（仅 `ImpactReaction()` 服务端 TTS，无刹车/锁存）、BOOT 长按（`SafetyClearAll()` 唯一物理解锁）。
- 程度：**真实数字开关**；“touch”非电容触摸；头部短/长按真实；IMPACT 为真实输入但语义已改为仅语音。
- 部署：开关原始值在启动日志中可读；未发现物理按压验收测试。

### 3.7 运动控制

- 位置：`bb8_motor.h:14-105`（GPIO/LEDC、SetSpeed、Brake）；`bb8_board.cc:1137-1187` MoveHeadBlocking、`1192-1231` MoveDriveBlocking、`1240-1331` CenterHead、`1366-1817` MCP 工具。
- 工具：`self.selftest.motor`、`self.motor.drive`、`self.motor.stop`、`self.head.turn`、`self.head.center`、`self.eye.set`、`self.status`、`self.camera.*`、`self.behavior.set`、`self.motor.brake_now`、`self.nav.stop`、`self.motor.resume`。
- 程度：**真实开环 TB6612**；无编码器/电流反馈/闭环位置；follow 默认关（`1901-1904`），看门狗开（`1906-1909`）。
- 验收：仅构建/启动 PASS；`WAKEWORD_TEST_RESULT.md:50-55` 明确未执行任何电机/头部/estop/故障注入测试。**禁止据此启动运动功能。**

### 3.8 电机安全

- 位置：`bb8_board.cc:237-255` SafeSetSpeed（mutex + MotionBlocked + brake + 拒绝非 0 速度）、`275-311` MotorStart、`324-335` MotorFinish、`339-346` MotorBrakeNow、`350-363` TriggerEstop（safety_gen++、双电机 brake、follow=0，日志要求物理 BOOT 长按复位）、`367-389` TriggerRecoverableStop、`396-441` ClearRecoverableStop、`474-522` SafetyClearAll、`532-584` WatchdogTask、`627-644` ReadSwitchStable/LimitHit。
- `mcp_server.h:60-73` `McpRequestContext` 携带 `safety_gen` 穿过 `Application::Schedule` 队列；`bb8_board.cc:1877-1879` 注册来源。
- 程度：**源码真实、代码完备**；无物理故障注入验收；`TriggerImpact()`（390-391）保留但当前无调用者。

### 3.9 传感器

- 限位开关 GPIO9/10/11：真实（稳定滤波 4ms×3）。
- IMU/MPU/陀螺/加速度计、超声波/HC-SR：在 `boards\bb8` 中**不存在/未接线**。
- 摄像头 I2C：代码真实，设备启动 no-ack。

### 3.10 电池与电源

- `boards\common\board.cc:45` `Board::GetBatteryLevel(...) { return false; }`；`Bb8Board` 未 override。
- 通用语言字符串 `assets\lang_config.h:19-22,173-177`；通用 `SetPowerSaveLevel()` 调用（`application.cc:405,462,474,618,630,956,1114,1329,1338,1373,1456,1473`）与 `boards\common\wifi_board.cc:282-296`。
- 程度：**BB8 专用电池/电源缺失/未接线**；任何低电语音都是通用框架行为，未验证 BB8 硬件。

## 4. 运行时服务（Windows 服务端）

- `G:\robot24\boot.ps1:1-15,24-64,68-88`：热点、OpenMuse 8890、bridge 8900、xiaozhi 8000/8003 的启动编排；boot.log 超 1MB 轮转；捕获 stdout/stderr 与 rc；等待网关；调用 start/check 脚本。
- `G:\robot24\guard\guard-robot24.ps1:1-15,32-56,63-122`：幂等看门狗；PAUSE.flag、10 分钟锁、120s 冷却、每小时 3 次熔断 `CIRCUIT_OPEN`；检查 8000/8003；拉起 `start_xiaozhi.ps1`。
- `G:\robot24\guard\state.json:1-7`：最近重启 `2026-11-30T07:58:36`、`08:01:03`。`G:\robot24\logs\guard.log:3933-3992`：至 2026-11-30 10:15 持续 `OK: ports 8000/8003 listening`。

## 5. 固件候选与构建/刷写证据

| 候选 | 源码/证据路径 | 构建结果（原始关键行） | 刷写 | 状态 |
|---|---|---|---|---|
| G2v3 / G2v3b / G2v3c | 历史 `D:\Temp\opencode\xiaozhi-src`（现已不存在） | `BB8-G2v3-build.log:2468` 等 `Project build complete.` | 历史 | 已被 freeze 取代 |
| g2v3c freeze `A19BDDD6…93321` | `G:\chatgpt\esp32-小机器人\g2v3c-freeze-20261124\FIRMWARE-MANIFEST.md` | `g2v3c-refreeze-build.log:2496` `Successfully created ESP32-S3 image.`; `:2500` binary size `0x2057b0`; `:2507` build complete | `FIRMWARE-MANIFEST.md:27` `5/5 … Hash of data verified … EXIT=0`；回读一致 | 11-24 冻结；`:46` 明确“未执行任何网络/功能测试” |
| R1–R7 安全修复轮 | `BB8-安全修复R*-build-2026-11-2*.log`；源码现已不存在 | R1 `:133`, R2/R3/R6 `:132`, R4 `:137`, R5/R7 `:55` 均 `Project build complete.` | 本轮未刷 | 历史证据 |
| R7 隔离重建 `5148A007…7B228` | `D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0`；`BB8-安全修复R7-隔离构建证据-2026-11-26\BUILD_EVIDENCE_INDEX.md:3-32` | 首次失败 `02-build-first-attempt-FAILED.log:2534` `error: 'void EyeLed::SetThinking(bool)' marked 'override', but does not override`；`:2546` `ninja: build stopped`；二次成功 `03-build-second-attempt-SUCCESS.log:160,171` | 未发现刷写证据 | 未部署；`CONFIG_VERIFICATION.md:20` 仍 `CONFIG_WAKE_WORD_DISABLED=y` |
| 唤醒词修复版 | 同恢复源码；`BB8-R7-唤醒词配置修复-2026-11-26\RESULT.md:5-38` | `06-build-wakeword.log:2395` image created；`:2399` size `0x207050`；`:2406` build complete | `07-flash-wakeword-fixed-COM4.log:167-172` `Wrote 2125904 bytes`、`Hash of data verified.`、exit 0 | 已刷写 |
| **18717（当前部署）** | App `18717EDF…CABF79`；ELF `DE235A43…CE9636` | 同唤醒词修复版构建；编译时间 `Nov 26 2026 11:30:39` | `02-flash-18717-COM4.log:163-170` `FLASH_EXIT=0`；`04-flash-second-COM4.log:163-171` 再次 `FLASH_EXIT=0` | **当前已部署**；`06-final-report-20261127.md:219-229` 指纹/刷写/服务器检查全 PASS |

部署指纹（`G:\chatgpt\esp32-小机器人\BB8-18717-重新刷写-2026-11-27\06-final-report-20261127.md:221-229`）：BIN SHA256 `18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79`；版本 2.6.0；编译 `Nov 26 2026 11:30:39`；ELF SHA256 `DE235A43E5E5F71FEA44D2686B1D010BEF8A9452732918A48478595187CE9636`；运行分区 `ota_0`；MAC `<REDACTED_MAC>`；ClientID `<REDACTED_CLIENT_ID>`。

## 6. 明确未知/证据缺口

真实摄像头 UART 识别质量、真实 `/capture` 端到端验收、固件显式 STREAM/barge/mute 状态机、电机物理方向/速度、estop 物理时序与恢复、IMPACT 语音反应物理验收、BB8 电池/充电/低电行为、IMU/超声波、原 R7 逐字节复现——均无证据或未实现。禁止把源码真实等同于验收通过。
