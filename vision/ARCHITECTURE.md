# BB-8 P2 最新视频帧问答 — 架构说明（2026-12-16）

## 0. 已核实的现有链路（以生产源码为准）

生产运行代码：`G:\openmuse\xiaozhi-server\bridge\bridge.py`（233,440B，2026-12-13 11:30:35），
由 `G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1:43-46` 用 `.venv2\Scripts\python311-venv.exe` 启动。
`G:\BB8\repo\bridge\bridge.py` 是 11/29 旧快照且工作树有未提交改动，**未触碰**。

| 环节 | 真实接口（源码位置） |
|---|---|
| 工具暴露 | `self_camera_look`（`bridge.py:510-528` 定义，`:1819-1820` 注入工具表，`:615-618` 内部白名单） |
| 触发路径 A | `semantic_router.py:228-235,291-293` 极窄整句快通道 → `bridge.py:3742-3757` |
| 触发路径 B | 模型 tool_call `self_camera_look` → `bridge.py:3937-3964` |
| 视觉执行 | `vision_observe()` `bridge.py:3079-3092` → `vision_look()` `bridge.py:2917-2970` |
| 抓图 | `capture_image()` `bridge.py:2879-2913` → `_fetch_jpeg_tolerant()` `:2807-2876`，裸 socket 抓 80 端口 `/capture`，自己解 chunked，见 `FFD9` 收工 |
| VL 调用 | `POST https://api.siliconflow.cn/v1/chat/completions`，`model=Qwen/Qwen3-VL-8B-Instruct`，`max_tokens=300`，`SF_VISION_TIMEOUT=6s`，**非流式**（`bridge.py:2958-2965`） |
| 上下文回灌 | `build_vision_context()` / `attach_vision_context()` `bridge.py:3095-3107`，作为 system 消息进入 Brain |
| 语音输出 | bridge SSE `_stream_reply()` `bridge.py:4275-4300` → 小智 `connection.py:1371-1378` `store_tts_text` → `sendAudioHandle.py:19-56`「发送第一段语音」→ 设备播放 |
| P1 观察器 | 独立进程，`G:\BB8\vision\observer\`，`:81/stream` 单客户端，命名互斥体 `Local\BB8VisionObserverP1`；其 `status.json` 不含帧内容，bridge 当前不消费 |

## 1. P2 设计（只加能力，不重写架构）

### 1.1 开关与兼容性

- `BB8_P2_LATEST_FRAME` 默认 `"0"`。关闭时 `bridge.py` 不把 P2 目录加入 `sys.path`，
  `vision_look()` 直接走原有 `capture_image()` 路径，行为与旧版一致。
- 开启时仅在 `vision_look()` 开头插入一个受保护分支；原有函数体、失败话术
  `VISION_FAIL_MSG`、`vision_observe`、语义路由、tool_call 拦截、上下文包装全部保留。

### 1.2 单连接与线程安全

- `G:\BB8\vision_p2\p2_frame_source.py` 是**独立模块**（不修改 P1 目录）。
- 获取 Windows 命名互斥体 `Local\BB8VisionObserverP1`（与 P1 同一契约），
  **取得、持有、释放全部在同一个 `_run` 后台线程完成**（Review3 修复）：
  - `_run` 线程用 `CreateMutexW(None, False, name)` + `WaitForSingleObject(0)` 取得所有权；
    `WAIT_OBJECT_0` 为正常取得，`WAIT_ABANDONED` 表示前一持有者异常退出、当前线程接管并记录；
    `WAIT_TIMEOUT` → `mutex_busy`；`WAIT_FAILED`/未知状态 → `mutex_error`，均**不建立视频连接**。
  - 取得锁后全程持有一条 `:81/stream` 连接；线程 `finally` 里由**同一线程** `ReleaseMutex` +
    `CloseHandle`；跨线程调用释放会抛 `MutexOwnerError`，`ReleaseMutex` 返回 `False` 抛 `MutexError`，不静默吞。
  - 拿不到（P1 在跑或另一个 P2 在跑）→ 状态 `mutex_busy`，`get()` 返回 `None`，
    `vision_look` 立即回退 `/capture` 原链路。
- `FrameStore` 用 `threading.Lock` 保护最新帧；读帧线程写，提问线程读，无裸共享。
- 帧时间戳：写入时同时记录 `time.monotonic()`（算年龄）与 `time.time()`（日志）；
  `get(max_age_ms)` 超过阈值返回 `None`，**绝不使用过期画面**。默认 800ms，可用
  `BB8_P2_FRAME_MAX_AGE_MS` 调整。

### 1.3 断线与超时

- `stall_timeout`（墙钟，从上一个完整帧起算）截断"对端只滴字节不成帧"；
- **只有收到完整有效帧才清零失败计数**（Review3 修复）。HTTP 200 + multipart 握手成功
  只置 `handshake_ok`，不清零；错误分为 `connect` / `no_frame` / `corrupt` 三类并分别计数，
  `stats().failures` 可查；有效帧计入 `valid_frames`。
- 异常后关闭 socket，指数退避有上限，`max_attempts` 次后状态置 `failed` 并停止，
  后续所有请求回退原链路；不会无限重连、不会无上限缓存（只保留 1 帧）。

### 1.4 只读保证

`p2_vision.py` 只做：base64 → POST Qwen3-VL → 解析文本。模块中不含任何
motor/servo/head/move 相关导入或调用；测试 `test_no_control_tool_imports` 静态核验。

### 1.5 日志

- `p2 no fresh frame (<status>) -> fallback capture`
- `p2 latest-frame ok age=<ms> vl=<ms> tokens=<usage> (non-stream)`
- `p2 vl failed <ms> (<error>) -> fallback capture`
- `p2 unavailable: <exc> -> fallback capture`

## 2. 为什么这样能避免第二条摄像头连接

P1 与 P2 都先抢同一个内核命名互斥体，且都只在持锁期间建立 `:81/stream` 连接。
互斥体持有期间 Windows 不回收该进程对象，因此两个进程不可能同时进入"持锁 + 拉流"状态。
代价：P1 正在跑时 P2 拿不到锁，P2 就不拉流而走 `/capture` 回退——这是刻意的保守选择。

## 3. 明确不做

- 不修改 `G:\BB8\vision`（P1 已验收代码）；不改 `bridge.py` 之外的服务代码。
- 不连真实摄像头、不启动观察器、不部署、不重启服务、不刷固件。
- 不假设 Qwen3-VL 支持流式输出（源码确认非流式）。
- 不调用任何电机/头部/运动工具；不改密钥、用户数据、设备配置。
- 不执行 `git commit/push/merge`，不删分支。
