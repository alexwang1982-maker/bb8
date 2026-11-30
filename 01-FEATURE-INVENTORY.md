# BB-8 全项目完整功能清单（只读盘点，待 ChatGPT 独立审核）

生成时间：2026-11-30  
状态：**盘点完成；所有候选均未获独立审核，不得刷写、不得启动运动功能、不得改 main、不得 push/merge。**

## 路径缩写

- `FW` = `D:\Temp\opencode\r7-isolated\xiaozhi-esp32-2.6.0\main`（已恢复的真实固件源码树）
- `SRV` = `G:\openmuse\xiaozhi-server\src\xiaozhi-esp32-server-main\main\xiaozhi-server`（当前运行服务端源码）
- `RE` = `G:\bb8-real-env-test\bridge`（real-env 分支旧桥）
- `DEP` = `G:\openmuse\xiaozhi-server\bridge`（当前部署桥/任务/规划副本）
- `WT` = `G:\bb8-autonomous-planning\bridge`（未提交工作树候选）
- `HERMES` = `G:\Hermes\home\hermes-agent`
- `OPENMUSE` = `G:\openmuse`

## 状态定义

- `真实/已部署`：源码真实，且有部署/运行证据。
- `真实/未物理验收`：源码真实，但缺少真实硬件动作或故障注入证据。
- `服务端真实/外部硬件失败`：服务端代码真实，真实外部设备/网络证据失败。
- `模拟/桩测试`：测试边界被 stub，仅验证逻辑，不代表真实硬件通过。
- `未接线/缺失`：代码或硬件链路不存在。
- `占位/无`：仅有接口占位或报告声称，无本地真实实现。

## 0. 功能总览

| # | 功能 | 实现状态 | 是否部署到机器人 | 验收结论 |
|---:|---|---|---|---|
| 1 | 语音采集与唤醒 | 真实/已部署 | 是（18717 固件） | 启动 PASS；用户唤醒实测 5/5；无音频质量实验室测试 |
| 2 | ASR / TTS | 服务端真实/已部署 | 是（服务端 + 固件链路） | 唤醒语音应答被观察；无独立准确率/音质验收 |
| 3 | 语音安全 / barge-in / mute / STREAM | 真实 abort + 队列清理；无显式固件 STREAM 状态机 | 是 | barge_in 故意关闭；无专门打断验收 |
| 4 | 视觉与摄像头 | 两条真实链路；服务端真实环境失败 | 固件已部署；服务端已部署 | stub 测试 PASS；真实摄像头三次超时、帧 0 字节 |
| 5 | 人体触碰 | 真实数字开关，非电容触摸 | 是 | 无物理按压验收 |
| 6 | 头部按键 | 真实短按/长按 | 是 | 无物理长按/急停验收 |
| 7 | 运动控制 | 真实开环 TB6612 | 是 | 构建/启动 PASS；禁止据此启动运动；无物理电机验收 |
| 8 | 电机安全 | 源码真实、代码完备 | 是 | 无故障注入/物理急停验收 |
| 9 | 传感器 | 限位真实；IMU/超声波缺失；摄像头 I2C no-ack | 部分 | 真实硬件验收不足 |
| 10 | 电池与电源 | BB8 专用未接线/缺失 | 否 | 无 BB8 电池验收 |
| 11 | 语义理解与工具路由 | 真实/已部署 | 服务端已部署 | 归一化与工作树一致；无实时硬件确认 |
| 12 | Hermes CLI / Skills | 真实/已部署 | 服务端调用链已部署 | 历史 Unknown skill 证据已复现；真实技能部分通过 |
| 13 | OpenMuse 长期记忆 | 真实/已部署 | 服务端已部署 | run4 marker 注入确认；单写入仅指会话显式记忆 |
| 14 | Task Engine | 真实/已部署，但 R19 验收失败 | 服务端已部署 | 旧版假成功；新版严格验证但 R19 live `pass=false` |
| 15 | 自主规划与多步骤执行 | 真实但未提交；工作树/部署镜像存在 | 镜像已部署 | R17/R18 局部通过；R19 总体失败 |
| 16 | Windows 服务端与云端 AI 接口 | 真实/已部署 | 是 | 服务监听证据存在；硬编码密钥高风险 |
| 17 | 设备 MCP 工具注册/调用 | 真实/已部署 | 服务端已部署 | 代码完整；本次无设备硬件验证 |
| 18 | 本地 Brain | 无本地 brain.py；外部 AGNES/OpenMuse 替代 | 服务端替代实现已部署 | `00-BRAIN-ABSENCE.txt` 证实本地实现不存在 |

---

## 1. 语音采集与唤醒

- **实际代码位置**
  - `FW\boards\bb8\config.h:6-17,19-32`：I2S 采样率与麦克风/喇叭引脚，BOOT/HEAD 引脚。
  - `FW\boards\bb8\bb8_board.cc:1922-1927`：`NoAudioCodecSimplex` 构造。
  - `FW\audio\audio_service.cc:48-102,242-331,631-740`：Opus 初始化、音频输入任务、唤醒词使能与资源检查。
  - `FW\application.cc:1060-1067,1078-1154`：进入 listening、唤醒词触发状态转换。
  - `FW\protocols\protocol.cc:86-89`：发送 `{"type":"listen","state":"detect"}`。
- **入口与调用链**：I2S mic → `AudioInputTask` → Opus 编码 → WebSocket audio channel → 服务端 VAD/ASR；唤醒词命中 → `BeginWakeWordInvoke()` → `SendWakeWordDetected()` → 服务端 listen 控制。
- **当前实现程度**：**真实/已部署**。AFE/WakeNet 真实实现；不是占位。
- **依赖**：ESP-IDF I2S、Opus、AFE/WakeNet、资源 `wn9_nihaoxiaozhi_tts`、WebSocket 协议、服务端 ASR/TTS。
- **配置状态**：`AUDIO_INPUT_SAMPLE_RATE=16000`，输出 `24000`，simplex I2S；引脚 mic WS/SCK/DIN = GPIO4/5/6，spk DOUT = GPIO7；`CONFIG_USE_AFE_WAKE_WORD=y`、`CONFIG_SEND_WAKE_WORD_DATA=y`、`CONFIG_SR_WN_WN9_NIHAOXIAOZHI_TTS=y`、`CONFIG_LANGUAGE_ZH_CN=y`、`CONFIG_WAKE_WORD_DETECTION_IN_LISTENING=n`。
- **是否部署到机器人**：是。部署固件 BIN SHA-256 `18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79`。
- **已有测试及结果**：`G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\WAKEWORD_TEST_RESULT.md:7-16` 启动 PASS；`:20-27` 用户实测唤醒 5/5 成功、0 失败；`:39-48` 本地 WakeNet 日志较少是因后续语句发生在已打开 listening 会话内。
- **已知问题**：曾因恢复配置缺失导致 `CONFIG_WAKE_WORD_DISABLED=y`；修复版与原 R7 目标 `35303B6A...96E59` 非逐字节一致；无实验室音频质量验收。

## 2. ASR / TTS

- **实际代码位置**
  - `SRV\data\.config.yaml:37-95`：VAD/ASR/LLM/VLLM/TTS/Memory/Intent 模块选择。
  - `SRV\core\handle\textHandler\listenMessageHandler.py:29-56`：listen start/stop/detect 控制。
  - `SRV\core\connection.py`：对话缓存、超时、STREAM 停止请求。
  - `RE\bridge.py:651-661,1075-1081,1334-1368`：ASR 垃圾过滤与唤醒词抑制。
  - `G:\chatgpt\esp32-小机器人\配置副本\.config.yaml:11-16`：服务端 ASR/LLM/TTS 配置快照。
- **入口与调用链**：设备音频 → `SileroVAD` → `SherpaParaformerASR` → LLM `http://127.0.0.1:8900/v1`（bridge） → `EdgeTTS` → WebSocket 音频包回设备。唤醒词文本 `hiesp/hies/嗨esp` 被忽略。
- **当前实现程度**：**服务端真实/已部署**；固件侧不是本地识别器。
- **依赖**：SileroVAD、SherpaParaformerASR、OpenAI 兼容 bridge LLM、EdgeTTS、本地 voiceprint 服务（可选）、WebSocket。
- **配置状态**：`VAD=SileroVAD`，`ASR=SherpaParaformerASR`，`LLM=openai`，`VLLM=ChatGLMVLLM`，`TTS=EdgeTTS`，`Memory=openmuse`，`Intent=function_call`；TTS voice `zh-CN-XiaoxiaoNeural`，rate `+15`，volume `50`；VAD threshold `0.78/0.45`，min silence `800ms`。
- **是否部署到机器人**：是，服务端与固件链路均已部署。
- **已有测试及结果**：唤醒语音应答在串口/服务端证据中被观察到；`FINAL_REPORT.md:35` 记录英文技能名/视觉动词 ASR 误杀已通过白名单与长句放行修复。
- **已知问题**：无独立 ASR 准确率、TTS 音质验收；`close_connection_no_voice_time=300s` 是为减少固件重连提示音而调高，连接超时可达 360s。

## 3. 语音安全 / barge-in / mute / STREAM 生命周期

- **实际代码位置**
  - `SRV\core\handle\abortHandle.py:9-22`。
  - `SRV\core\handle\receiveAudioHandle.py`：`BARGE_WINDOW_SECS=0.6`、`BARGE_BYTES=19200`。
  - `SRV\core\connection.py`：abort 时 `clear_queues()`、`client_abort=True`、`close_after_chat=False`。
  - `SRV\data\.config.yaml:23-35`：voiceprint/barge 配置。
  - `FW\application.cc:1396-1401`：固件 `AbortSpeaking()`。
  - `FW\protocols\protocol.cc:77-83`：固件发送 `type:"abort"`。
  - `FW\protocols\websocket_protocol.cc:70-106`：audio channel 开关。
  - `RE\bridge.py:2200-2241`：OpenAI 兼容 SSE 分块输出（注意这不是固件语音状态）。
- **入口与调用链**：abort → `handleAbortMessage()` → `conn.clear_queues()` → 发送 `{"type":"tts","state":"stop"}` → `clearSpeakStatus()`。STREAM 结束由 `listenMessageHandler.py:44-46` 的 `_send_stop_request()` 处理。固件打断经 `AbortSpeaking()` → `SendAbortSpeaking()`。
- **当前实现程度**：**真实 abort + 队列清理**；**未发现**固件显式大写 `STREAM`、`barge` 或 `mute` 状态机；mute 实际是 TTS-stop + 队列清空，不是硬件静音。
- **依赖**：WebSocket 控制消息、服务端连接状态、voiceprint（可选）。
- **配置状态**：`voiceprint.barge_in: false`；`ignore_unknown: false`；`enable_stop_tts_notify: false`。
- **是否部署到机器人**：是，服务端与固件 abort 路径已部署。
- **已有测试及结果**：服务端 P0 语音安全提交链存在：`8197bbb → 61a4ca1 → 047ec38 → 4cfb1ca → b520a22 → 55942d1 → 427e875 → 4e9b98b`；本次只读取代码/历史证据，未运行打断验收。
- **已知问题**：单麦无 AEC 参考通道，声纹打断关闭是故意安全策略；重新开启需固件 `Speaking.EnableVoiceProcessing=true` 并重烧；`ignore_unknown=false` 可让非主人/环境语音被应答；无专门 barge-in/mute 通过证据。

## 4. 视觉与摄像头

- **实际代码位置**
  - 固件：`FW\boards\bb8\bb8_board.cc:674-692`（UART 初始化）、`677-932`（缓存/发送/I2C）、`993-1104`（follow，默认关）、`1616-1661`（`self.camera.send`）、`1663-1673`（`self.camera.latest`）、`1725-1774`（`self.camera.i2c*`）。
  - 服务端：`RE\bridge.py:1172-1178,1224-1226,1245-1264,1284-1331,1396-1399,1834`；部署副本 `DEP\bridge.py` 同视觉块。
  - 服务端 VLLM 路由：`SRV\data\.config.yaml:43`，`SRV\core\providers\vllm`，`/mcp/vision/explain`。
- **入口与调用链**
  - 固件链路：UART2 TX17/RX18 + I2C SDA14/SCL8 addr 0x33 → camera 缓存 → `self.camera.latest` / `self.camera.send` MCP 工具。
  - 服务端链路：用户视觉问题 → `CAM_URLS` → `capture_frame()`（ARP 发现/last-known-good/多地址）→ SiliconFlow `Qwen/Qwen3-VL-8B-Instruct` → 回答或固定失败文案 `我现在看不清，等一下再试`；视觉轮次阻止设备工具。
- **当前实现程度**：**两条真实链路**；服务端视觉代码完整；固件摄像头工具真实。测试中 hub stub 仅验证逻辑，不能代表真实摄像头通过。
- **依赖**：独立 WiFi 摄像头 `/capture`、SiliconFlow VLM、bridge 视觉上下文、固件 UART/I2C 摄像头模块。
- **配置状态**：`BB8_CAM_URL` 默认 `http://192.168.1.9/capture`，回退 `http://192.168.4.1/capture`；`BB8_CAPTURE_TIMEOUT=3s`，单地址钳制 `[0.8,2.0]s`；`SF_VISION_TIMEOUT=6s`；`SF_VISION_MODEL=Qwen/Qwen3-VL-8B-Instruct`；密钥 `<REDACTED>`。
- **是否部署到机器人**：固件链路随 18717 部署；服务端链路已部署。
- **已有测试及结果**
  - `G:\bb8-real-env-test\evidence\vision-brain-context-tests.raw.txt:63-70`：stub 测试中视觉观察注入 Brain，视觉轮次阻止 `self_motor_drive`，`ALL_TESTS_PASS`。
  - `G:\bb8-real-env-test\evidence\FINAL_REPORT.md:21,25`：run4 C1/C5 失败；三个摄像头地址 `192.168.1.9`、`192.168.4.1`、`192.168.1.5` 全部超时；`c5-camera-frame.jpg` 0 字节；未模拟画面。
  - `WAKEWORD_TEST_RESULT.md:16`：`i2c probe(14,8) no ack at 0x33`，`camera i2c not ready (no ack)`，非致命。
- **已知问题**：`RE\bridge.py:1171` 仍称“BB8 固件没有摄像头代码”，与恢复源码矛盾；服务端 `camera_mgmt_request()` 可能发 `ai_mode:4/2`，而固件 `bb8_board.cc:1632-1655` 阻止 UART `ai_mode:2/4`；真实摄像头网络验收失败。

## 5. 人体触碰

- **实际代码位置**：`FW\boards\bb8\config.h:19-32`（HEAD_PRESS_GPIO GPIO47，复用 legacy TOUCH 引脚）；`FW\boards\bb8\bb8_board.cc:1821-1866`（按钮回调）。
- **入口与调用链**：头部按压开关 → `head_button_.OnPressDown/OnPressUp/OnLongPress` → 短按 `ToggleChatState()`；长按 `TriggerEstop("head long-press emergency stop")`。
- **当前实现程度**：**真实数字按压开关**；不是电容触摸传感器，不能称为“人体触摸传感器”实现。
- **依赖**：GPIO47 数字开关、按钮去抖/长按逻辑、Application 状态机、安全联锁。
- **配置状态**：`HEAD_PRESS_GPIO GPIO_NUM_47`，长按属于 estop 入口；物理解锁只能 BOOT 长按。
- **是否部署到机器人**：是，随 18717 固件部署。
- **已有测试及结果**：`WAKEWORD_TEST_RESULT.md:10-13` 只证明开关原始值可读、watchdog 开、follow 关；未发现物理按压验收。
- **已知问题**：无人体触碰/接近/电容检测实现；无物理按压/长按验收证据。

## 6. 头部按键

- **实际代码位置**：`FW\boards\bb8\bb8_board.cc:1831-1851`。
- **入口与调用链**：HEAD_PRESS GPIO47 → `OnPressUp`（短按，使用 PRESS_UP 避免双击分类漏判）→ `ToggleChatState()`；`OnLongPress` → `head_long_press_active_=true` → `TriggerEstop()`。
- **当前实现程度**：**真实/已部署**。
- **依赖**：GPIO47、Application、estop 联锁。
- **配置状态**：短按切聊天；长按急停并锁存，日志提示物理 BOOT 长按复位。
- **是否部署到机器人**：是。
- **已有测试及结果**：源码与启动配置存在；无物理短按/长按验收。
- **已知问题**：无物理验收；长按 estop 的实际时序和恢复时间未知。

## 7. 运动控制

- **实际代码位置**
  - `FW\boards\bb8\bb8_motor.h:14-105`：TB6612 GPIO/LEDC、SetSpeed、Brake。
  - `FW\boards\bb8\bb8_board.cc:1137-1187`（`MoveHeadBlocking`）、`1192-1231`（`MoveDriveBlocking`）、`1240-1331`（`CenterHead`）、`1366-1817`（MCP 工具）。
- **入口与调用链**：LLM/bridge → 设备 MCP `self.motor.drive` / `self.motor.stop` / `self.head.turn` / `self.head.center` / `self.motor.brake_now` / `self.motor.resume` → `Bb8Board` 阻塞移动函数 → `Bb8Motor::SetSpeed/Brake` → TB6612/LEDC。
- **当前实现程度**：**真实开环控制**；无编码器、电流反馈、闭环位置控制。
- **依赖**：TB6612、LEDC、限位开关、watchdog、safety generation、MCP 工具链。
- **配置状态**：头部电机 IN1=42/IN2=41/PWM=40；行走电机 IN1=21/IN2=39/PWM=38；最大行走 5000ms，连续最大 10000ms；follow 默认关；watchdog 开。
- **是否部署到机器人**：是，源码随 18717 固件部署。
- **已有测试及结果**：构建/启动 PASS；`WAKEWORD_TEST_RESULT.md:50-55` 明确未执行电机/头部/estop/故障注入测试。
- **已知问题**：**禁止依据源码启动运动功能**；物理方向、速度、限位效果均未验收；无电流/碰撞闭环反馈。

## 8. 电机安全

- **实际代码位置**：`FW\boards\bb8\bb8_board.cc:237-255`（`SafeSetSpeed`）、`275-311`（`MotorStart`）、`324-335`（`MotorFinish`）、`339-346`（`MotorBrakeNow`）、`350-363`（`TriggerEstop`）、`367-389`（`TriggerRecoverableStop`）、`396-441`（`ClearRecoverableStop`）、`474-522`（`SafetyClearAll`）、`532-584`（`WatchdogTask`）、`627-644`（`ReadSwitchStable/LimitHit`）；`FW\mcp_server.h:60-73`（safety_gen 上下文）。
- **入口与调用链**：MCP 请求捕获 `safety_gen` → 进入 `Application::Schedule` → 板级 `SafeSetSpeed()` 检查 `MotionBlocked()` → 允许或刹车拒绝；estop/recoverable stop 改变安全代次，旧请求失效。
- **当前实现程度**：**源码真实、代码完备**；不是占位。
- **依赖**：mutex、estop 锁存、可恢复停止、watchdog、限位开关、safety_gen、物理 BOOT 长按解锁。
- **配置状态**：开关稳定 4ms×3；watchdog margin 250ms/head 500ms；可恢复保持 5000ms；follow cooldown 5000ms；strikes=3；estop 后 follow=0，必须物理 BOOT 长按复位。
- **是否部署到机器人**：是。
- **已有测试及结果**：启动日志证明 watchdog/follow 配置；无物理故障注入/急停时序验收。
- **已知问题**：`TriggerImpact()`（`bb8_board.cc:390-391`）保留但当前无调用者；IMPACT 不再刹车；配置文件中未发现 estop/interlock 文本；不能从代码推断硬件互锁已完成验收。

## 9. 传感器

- **实际代码位置**
  - 限位开关：`FW\boards\bb8\config.h:51-54`，`FW\boards\bb8\bb8_board.cc:627-644`。
  - 摄像头 I2C：`FW\boards\bb8\config.h:60-64`，`FW\boards\bb8\bb8_board.cc:822,1725-1774`。
  - IMPACT：`FW\boards\bb8\config.h:34-39`，`FW\boards\bb8\bb8_board.cc:1853-1858`。
  - IMU/超声波：在 `FW\boards\bb8` 中未发现任何实现。
- **入口与调用链**：GPIO9/10/11 限位 → `ReadSwitchStable()` → `LimitHit()` → 运动安全逻辑；I2C 0x33 → camera 识别模式；IMPACT GPIO13 → `ImpactReaction()`（仅 TTS）。
- **当前实现程度**：限位**真实**；IMPACT 输入**真实但语义降级**；摄像头 I2C **真实但启动 no-ack**；IMU/超声波**缺失/未接线**。
- **依赖**：GPIO、I2C、按钮去抖、Application 回调。
- **配置状态**：限位左/右/中 = GPIO9/10/11；IMPACT GPIO13 active-low；camera I2C SDA14/SCL8 addr 0x33。
- **是否部署到机器人**：部分；IMU/超声波无部署。
- **已有测试及结果**：开关原始值可读；camera I2C no-ack；无 IMU/超声波测试。
- **已知问题**：IMU/超声波未实现；IMPACT 仅语音反应，不触发碰撞刹车/锁存；无传感器物理验收。

## 10. 电池与电源

- **实际代码位置**
  - `FW\boards\common\board.cc:45`：`Board::GetBatteryLevel(...) { return false; }`。
  - `FW\assets\lang_config.h:19-22,173-177`：通用充电/低电语言字符串。
  - `FW\application.cc:405,462,474,618,630,956,1114,1329,1338,1373,1456,1473`：通用 `SetPowerSaveLevel()` 调用。
  - `FW\boards\common\wifi_board.cc:282-296`：通用 `WifiBoard::SetPowerSaveLevel()`。
- **入口与调用链**：框架通用功耗调用存在；`Bb8Board` 未 override `GetBatteryLevel()`，因此没有 BB8 专用电池采样链。
- **当前实现程度**：**BB8 专用电池/电源缺失/未接线**；不是占位接口可用状态。
- **依赖**：若实现需 ADC/电量计/充电检测硬件；当前未发现。
- **配置状态**：无 BB8 电池引脚或阈值配置。
- **是否部署到机器人**：否（BB8 专用实现不存在）。
- **已有测试及结果**：无 BB8 电池测试。
- **已知问题**：任何低电语音都只是通用框架字符串，不代表真实 BB8 电池状态。

## 11. 语义理解与工具路由

- **实际代码位置**
  - `WT\semantic_router.py:1-13,22-30,48-49,511`；部署副本 `DEP\semantic_router.py` 与工作树仅 CRLF/LF 差异，归一化文本相同。
  - `WT\bridge.py:330-336,341-344`；`RE\bridge.py` 旧版对应语义路由段。
- **入口与调用链**：完整用户表达 + 最小上下文 → router 输出 `intent/capability/parameters/confidence` → bridge 决定是否走 fast lane 或 AGNES/OpenMuse；意图集合 `chat/vision/task/device_control/memory/music/local_fast/clarify/unresolvable`。`_MODEL_THRESHOLD=0.75`，`_DECISION_THRESHOLD=0.55`。
- **当前实现程度**：**真实/已部署**；router 明确不注册工具、不授予权限，设备能力只接受 bridge 提供的 detector。
- **依赖**：bridge detector、AGNES/OpenMuse、工具白名单、内存检索。
- **配置状态**：`PLAN_TOOLS=(SUBMIT_TASK_TOOL, CHECK_TASK_TOOL)+planner.PLAN_TOOLS`；`INTERNAL_TOOL_NAMES`；技能别名把 `note-taking/notes/document/document-notes` 映射到 `document-to-action-items`。
- **是否部署到机器人**：服务端已部署。
- **已有测试及结果**：`FINAL_REPORT.md:12,34` 记录“不要执行任何动作”误判电机停止已修复；`:35` 记录 ASR 长句视觉动词放行修复。
- **已知问题**：无实时硬件确认；模型不能凭路由 invent hardware tool，这是设计约束而非缺陷。

## 12. Hermes CLI / Skills

- **实际代码位置**
  - `HERMES\hermes_cli\_parser.py:225-314`：`-q/--query` 231-234、`-s/--skills` 255、`--continue/-c` 275-276、`--create-if-missing` 277-281、`--max-turns` 290-291、`--run-budget` 292-298、`--safe-mode` 307-308。
  - `RE\task_engine.py:1382-1395`；`WT\task_engine.py:1368-1424`（R19 wrapper）。
  - `HERMES\skills\`：`document-to-action-items`、`meeting-action-items`、`weekly-review-planning`、`obsidian` 等目录存在。
- **入口与调用链**：Task Engine 子进程 → `chat -q <query> [--image ...] --continue <fence> --create-if-missing [-t ...] [-s <skills>] [--max-turns 8] [-m <model>]` → R19 wrapper 前置 `--profile --json-report --read-root --read-file --launch-nonce --` → Hermes 技能执行 → 结果回灌任务引擎。`--safe-mode` 故意省略。
- **当前实现程度**：**真实/已部署**；技能 slash command 以用户消息注入，不进入 system prompt（prompt-cache 不变量）。
- **依赖**：Hermes CLI、已安装技能、OpenMuse 任务模型、R19 隔离包装器。
- **配置状态**：技能白名单；`BB8_TASK_RESTRICTED=1` 时 `--max-turns 8`；`OPENMUSE_TASK_HERMES_MODEL` 环境变量；`--safe-mode` 禁用。
- **是否部署到机器人**：服务端调用链已部署。
- **已有测试及结果**：原始证据中 `Unknown skill(s)` 共 115 处，包含 run3 `note-taking` 目录误用、privacy/round4 的 `__definitely_not_a_real_skill__` 与 `bb8-nonexistent-skill-zz` 等故意负例；代码注释 `WT\bridge.py:337-340`、`WT\task_engine.py:1387-1390` 记录修复。`FINAL_REPORT.md:14,37` 将 `note-taking` 映射为真实技能 `document-to-action-items`。
- **已知问题**：历史 `Unknown skill(s)` 是负例/旧别名错误，不是当前通用 Hermes 故障；`--safe-mode` 会强制 provider=auto 导致失败，不能重新加入；无本轮真实硬件验证。

## 13. OpenMuse 长期记忆

- **实际代码位置**
  - `G:\bb8-autonomous-planning\bb8_memory.py:114-129,121-128`。
  - `SRV\core\providers\memory\openmuse\openmuse.py:82-115,89-97`。
  - `G:\openmuse\uv\tools\openmuse\Lib\site-packages\openmuse\server\api.py:677-689`。
  - `G:\openmuse\sync_memory.py:98-127,104-123`。
  - `SRV\agent-base-prompt.txt:82-83`。
- **入口与调用链**：服务端 LLM turn → `MemoryProvider.query_memory()` → `GET /api/memory` → `bb8_memory.retrieve()` → `<memory>` 注入 → AGNES/bridge。显式写入由 bridge 的 `POST /api/memory` 完成；服务端 provider `save_memory()` 是刻意 no-op，避免连接关闭时重复写同一句话。OpenMuse API 提供 `GET/POST /api/memory`、`DELETE /api/memory/{id}`、`/api/memory/tidy`、`/api/memory/changes`。
- **当前实现程度**：**真实/已部署**。注意“single writer”只适用于**会话显式记忆**；`sync_memory.py` 是另一路 digest 全局写入器。
- **依赖**：OpenMuse 8890、server token、bb8_memory 相关性/冲突/过期策略、bridge 显式写入路径。
- **配置状态**：`agent-base-prompt.txt:82-83` native memory injection；触发词包含 `请记住/以后叫我/帮我记住` 等；否定词 `不记住/没记住/别记住/不用记住/记住不`；服务端 provider 排除 `digest`。
- **是否部署到机器人**：服务端已部署。
- **已有测试及结果**：`FINAL_REPORT.md:22` 引用 `run4/c2-context-memory.raw.json`，marker `BLUE-LANTERN-77` 实际注入 AGNES context；`:33` 记录 `BB8_INJECT_OPENMUSE_MEMORY=1` 与去重修复。
- **已知问题**：digest 写入不属于 single-writer 范围；跨进程写入边界需审核；未对当前实时记忆 API 状态重跑验证。

## 14. Task Engine

- **实际代码位置**
  - 旧版：`RE\task_engine.py:21-54,80-155,158-196,845-907,1738-1796`。
  - 工作树/部署版：`WT\task_engine.py:80-153,156-194,843-905,1592-1650,1307-1719`。
- **入口与调用链**：`POST /tasks/submit` → SQLite `tasks.db` → worker 执行 → outbox/result 回灌 bridge → `GET /tasks/verify/status/result` → Brain context。路由包括 submit/cancel/pause/resume/retry/status/verify/find-step/list/events/result/health。
- **当前实现程度**：**真实/已部署**；工作树版 `verified_status()` 有四条件契约：`status=succeeded`、当前 error 空、`result_json.exit_code==0`、stdout 含期望 marker。终态集合 `{cancelled, succeeded, failed, unknown}`。
- **依赖**：SQLite、Hermes、bridge outbox、任务去重键、file system audit、R19 隔离包装器。
- **配置状态**：`retry_policy=safe/never`；Hermes 白名单；R19 wrapper flags `--profile --json-report --read-root --read-file --launch-nonce --`。
- **是否部署到机器人**：服务端已部署。
- **已有测试及结果**
  - 旧版 `FINAL_REPORT.md:23`：C3 出现 `error.exit_code=-99` 却写成 `succeeded`；C4 第二步未提交。
  - `FINAL_REPORT.md:27`：同 key 重复提交 `duplicate=true`，幂等被报告/原始证据确认。
  - R19 `REPORT.json:1747` `pass=false`；`:1752` `passed=0`；stage 1 缺 marker `BB8ACC-ACCEPT-R19-L1-A-OK`，stage 2 未执行。
- **已知问题**：旧版假成功已记录；工作树版更严格但 R19 live 总体失败；不能宣称当前生产验收通过。

## 15. 自主规划与多步骤执行

- **实际代码位置**
  - `WT\planner.py:1-11,17-30`；`WT\bridge.py:330-336,594-631,637-650,655-679,830-842,845-926,1073-1203,1205-1233,1235-1295,1297-1298,1445,3070/3188/3199`；`WT\tests\planning_loop_cases.py`（2253 行）。
  - 辅助：`WT\fs_audit.py`、`WT\no_write_isolation.py`、`WT\no_write_launcher.py`、`WT\hermes_direct.py`。
- **入口与调用链**：用户目标 → material preflight → attachment → isolation state → LLM `submit_goal_plan` → plan identity `_goal_plan_id` → 映射到 Task Engine step API → `review_goal_progress` → review handler → 强制 review gate → finish 要求真实终态与原用户事实。planner 本身不含队列、重试循环、任务状态表或 agent framework。
- **当前实现程度**：**真实但未提交**；部署目录存在与工作树一致的镜像（semantic_router 仅 EOL 差异）。
- **依赖**：bridge、Task Engine、Hermes、OpenMuse AGNES、fs_audit、R19 隔离、review gate。
- **配置状态**：`MAX_STEPS=8`、`MAX_DEPENDENCY_DEPTH=8`；工具 `submit_goal_plan`/`review_goal_progress`；`fs_audit.clean` 要求 snapshot 成功、root/instance 匹配、时间戳递增、零文件变化。
- **是否部署到机器人**：服务端镜像已部署；Git 未提交/未 push/未 merge。
- **已有测试及结果**：R17 `VALIDATION_REPORT.md:5` 通过，专项单测 25/25、隔离真实 L6 1/1；R18 `all_checks_passed=true`，live 1/1、audit clean；R19 单测 42/42、隔离 PASS、fs audit clean，但 live 总体 `pass=false`。
- **已知问题**：R16 曾 5/6 失败（`L6-real-success-determination`）；R18 保留两个单测失败证据；R19 最新真实生产失败；未提交改动 4 项 + 1714 未跟踪条目必须整体保留审核。

## 16. Windows 服务端与云端 AI 接口

- **实际代码位置**
  - `G:\openmuse\start_openmuse.ps1:1-30`；`G:\openmuse\start_robot_brain.ps1`；`G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1:1-26`；`G:\openmuse\xiaozhi-server\bridge\restart_bridge.ps1`；`G:\robot24\boot.ps1`；`G:\robot24\guard\guard-robot24.ps1`。
- **入口与调用链**：`boot.ps1` 启动热点、OpenMuse 8890、bridge 8900、xiaozhi 8000/8003；guard 检查 8000/8003，失败时按冷却/熔断拉起 `start_xiaozhi.ps1`；bridge 指向 OpenMuse 8890 并调用 AGNES/DeepSeek；视觉调用 SiliconFlow。
- **当前实现程度**：**真实/已部署**。
- **依赖**：PowerShell、Python、OpenMuse、xiaozhi-server、bridge、网络云服务。
- **配置状态**
  - OpenMuse：data `G:\openmuse\data`，config `G:\openmuse\config\config.toml`，workspace `G:\openmuse\workspace`，host `0.0.0.0`，port `8890`。
  - Robot brain：port `8891`，data-robot/config robot.toml，host `0.0.0.0`。
  - Bridge：`OPENMUSE_BRIDGE_TARGET=http://127.0.0.1:8890`，token file `G:\openmuse\data\server_token`（`<REDACTED>`），poll `0.2s`，`BRIDGE_LLM=deepseek`，DeepSeek `deepseek-chat`，timeout `60s`。
  - AGNES：primary `https://apihub.agnes-ai.com/v1` / `agnes-3.0-flash` / `60s`；fallback `https://api.agnes-ai.cn/v1`。
  - Vision：SiliconFlow `Qwen/Qwen3-VL-8B-Instruct`。
  - Server WS `ws://192.168.1.7:8000/xiaozhi/v1/`；vision `http://192.168.1.7:8003/mcp/vision/explain`。
- **是否部署到机器人**：是。
- **已有测试及结果**：`G:\robot24\guard\state.json` 显示 `LastStart=2026-11-30T08:01:03.3061569+08:00`；`G:\robot24\logs\guard.log:3933-3992` 至 2026-11-30 10:15 持续 `OK: ports 8000/8003 listening`。
- **已知问题**：**高风险**：`start_openmuse.ps1:15,21` 与 `start_bridge.ps1:12` 存在硬编码密钥字面量（本报告已脱敏）；robot-brain 使用 8891/独立 data/config，工具面可能与 8890 不同；配置快照不等于运行时绑定证明。

## 17. 设备 MCP 工具注册 / 调用链

- **实际代码位置**
  - `SRV\core\providers\tools\device_mcp\mcp_client.py:12-26`。
  - `SRV\core\providers\tools\device_mcp\mcp_handler.py:206-288`。
  - `SRV\core\connection.py`：hello → LLM → MCP orchestration。
- **入口与调用链**：设备 hello 宣告 MCP → server 发送 `initialize id=1`、`tools/list id=2` → `MCPClient.next_id=3` → LLM 选择工具 → `UnifiedToolHandler` → `ToolManager` → `DeviceMCPExecutor.execute()` → `call_mcp_tool()` → `mcp_handler` 发送 JSON-RPC `tools/call` 到设备 WebSocket → `call_results` future 解析。
- **当前实现程度**：**真实/已部署**；JSON-RPC id 复用 bug 已修复，第一个 `tools/call` 使用 id=3。
- **依赖**：设备 MCP server、WebSocket、工具名映射、LLM tool call。
- **配置状态**：`tools/list` 由设备声明；bridge 侧有内部工具白名单；视觉轮次阻止物理工具。
- **是否部署到机器人**：服务端链路已部署。
- **已有测试及结果**：代码注释引用 issue #3461；本次未做设备硬件验证。
- **已知问题**：无设备物理确认；MCP 工具真实存在不等于允许执行运动。

## 18. 本地 Brain（无本地实现，外部替代）

- **实际代码位置**：全盘 `brain.py`、`brain\__init__.py` 搜索结果 0；证据 `D:\Temp\opencode\bb8_zip_extract\00-BRAIN-ABSENCE.txt`。
- **入口与调用链**：`ASK_BRAIN_TOOL` / `ASK_BRAIN_NAME="ask_brain"`（`RE\bridge.py:176-191`）→ `BridgeHandler._handle_agnes_chat()`（`:1685-1705`，`MAX_BRAIN_ROUNDS=4`）→ `get_thread()`/`run_turn()`（`:132-172`）→ OpenMuse `8890` API + AGNES → `brain_result` 回灌 OpenAI 兼容上下文。
- **当前实现程度**：**占位/无本地 Brain；外部真实实现已部署**。
- **依赖**：OpenMuse HTTP API、server token、AGNES、bridge。
- **配置状态**：`BASE=OPENMUSE_BRIDGE_TARGET`，默认 `http://127.0.0.1:8890`；鉴权 Bearer token `<REDACTED>`。
- **是否部署到机器人**：外部替代链路已部署。
- **已有测试及结果**：ZIP 接口提取与多次 real-env dump 记录 `ask_brain` 调用。
- **已知问题**：不得把 `ask_brain` 工具描述为本地 `brain.py` 实现；本地文件确实不存在。
