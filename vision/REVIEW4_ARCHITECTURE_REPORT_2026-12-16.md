# BB-8 P2 Review4：真实硬件架构核查与纠偏报告

> 日期：2026-12-16　性质：只读架构审查报告（未修改任何代码/生产 Bridge/配置/固件，未启动 P1/P2，未连接摄像头，未提交/推送，未创建 PR）。
> 行号均来自本机当前文件；硬件数据来自 2026-12-16 历史实测文档，本轮未启动摄像头复核。

---

## 0. 审查结论（先给结论）

1. **P1 与 P2 目前没有共享任何帧数据**：只共享一个互斥体名字 `Local\BB8VisionObserverP1`。P1 的帧只在进程内 `RingBuffer`；P2 在 bridge 进程内另建了第二条 `:81/stream` 采集器与自己的 `FrameStore`。谁拿到锁谁拉流，不是"一份缓存两人消费"。
2. **当前 P2 在 P1 工作时会回退 `/capture`**：P1 持有互斥体 → P2 `mutex_busy` → `vision_look` 落回 `capture_image()` 抓 `/capture`。历史实测显示边拉流边抓图会把抓图拖到 340–743ms、并干扰流，这正是本次要纠偏的架构问题。
3. **摄像头 IP 动态发现没有复用**：`_cam_ip_by_mac()` 只在生产 `bridge.py` 的 `capture_image()` 使用；P1 配置写死 `192.168.1.8`，P2 `SourceConfig` 默认写死 `192.168.1.8`，均未调用 ARP/MAC 发现。
4. **Review3 的 `max_attempts` 语义是"重试次数"不是"总连接次数"**：P2 `max_attempts=3` 实测建立 **4 次**连接（`connections=4`）；P1 同一语义（`max_attempts=2` 时 `delay(1)`/`delay(2)` 有效、`delay(3)=None`，即 1 次初始 + 2 次重试 = 3 次连接）。命名与实现不一致，需要统一。
5. **目标架构必须修改 P1（不可避免）**：P1 是唯一已有采集器/缓存/互斥体的进程；最小方案是让 P1 在现有 `_handle_frame` 处原子发布最新帧文件，P2 只读该文件，不再自建流连接。P1 改动为增量式，但必须得到批准。

---

## 1. 真实代码核实

### 1.1 P1 采集器：连接、线程、生命周期、帧缓存

| 项 | 结论 | 证据（路径:行号） |
|---|---|---|
| 连接代码 | `MjpegClient.open()` 用 `socket.create_connection` 连 `cfg.camera.host:port`，发 `GET path`，`_read_headers` 校验 200+multipart | `G:\BB8\vision\observer\mjpeg.py:127-146`、`166-197` |
| 读帧 | `read_frame()` 按 JPEG marker 解析完整帧，`stall_timeout` 墙钟超时；无完整帧/对端关闭抛 `StreamError` 子类 | `G:\BB8\vision\observer\mjpeg.py:199-227` |
| 线程模型 | **单线程同步循环**：`Observer` 只用了 `threading.Event`（`observer.py:58`），无后台读帧线程；`run_observer.py:182` `obs.run()` → `observer.py:133-136` → `_run_stream()` | `G:\BB8\vision\observer\observer.py:58,133-136,162-238`；`run_observer.py:169-187` |
| 生命周期 | `main`：`obs.setup()`（拿锁）→ `obs.run()` → `finally obs.close()`（断开流、写 status、释放锁、清 buffer） | `run_observer.py:169-187`；`observer.py:88-130` |
| 连接建立 | `_connect()` 创建 `MjpegClient` 并 `open()`；`_run_stream` 里 `client.read_frame()` | `observer.py:290-302`、`194` |
| 帧缓存 | `RingBuffer` 只存在内存：默认 8 帧 / 4 MiB；`push()` 后 `latest()` 返回 `Frame(seq, jpeg, ts_mono, ts_wall, source)` | `observer.py:67`；`config.json:18-19`；`frames.py:18-32,35-75` |
| 消费 | `_handle_frame()`：解码成功 → `buffer.push(frame)` → 变化检测 `detector.update` → 事件记录 | `observer.py:241-282`（push 在 256 行） |
| 对外文件 | `status.json`（仅元数据，30s 或事件时原子写 `os.replace`）、`events.jsonl`、事件证据 JPG、日志、锁文件；**没有最新帧文件** | `observer.py:284-287,318-366`；`events.py:166-190` |

**结论**：P1 的帧缓存是进程内 `RingBuffer`，其他进程读不到；`status.json` 只有 `frames.total/fps_recent/last_age_ms` 等计数，没有 JPEG 字节（`observer.py:333-341`）。

### 1.2 P1 互斥体

| 项 | 结论 | 证据 |
|---|---|---|
| 名称 | `Local\BB8VisionObserverP1` | `G:\BB8\vision\observer\instance.py:26` |
| 创建/获取 | `_NamedMutex.acquire()`：`CreateMutexW(None, True, name)`；`ERROR_ALREADY_EXISTS(183)` → 关闭句柄并抛 `InstanceBusy`；创建失败抛 `InstanceMutexError` | `instance.py:69-80` |
| 调用线程 | `InstanceLock.acquire()` 在 `Observer.setup()` 里由主线程调用；`release()` 在 `Observer.close()` 同一主线程调用 | `observer.py:101-104,127-129`；`run_observer.py:169-187` |
| 释放 | `ReleaseMutex(handle)` + `CloseHandle(handle)`；异常被 `try/except` 吞掉（未检查 `ReleaseMutex` 返回值） | `instance.py:82-94` |
| 锁文件 | 同目录 `observer.lock` 第 0 字节 `msvcrt.locking` 强制锁 + 命名互斥体双保险 | `instance.py:97-143` |

**结论**：P1 的取得与释放都在主线程，线程所有权正确；但释放失败被静默忽略（`instance.py:88-94`），这是 P1 现状，本报告仅指出，不在本轮修改。

### 1.3 P2 的连接、互斥体、缓存与 `/capture` 回退

| 项 | 结论 | 证据 |
|---|---|---|
| 连接 | 自己的 `_Client`（另一套 MJPEG 解析，独立于 P1），后台 `_run` 线程 `client.open()` / `read_frame()` | `G:\BB8\vision_p2\p2_frame_source.py:241-338,380-431` |
| 线程模型 | `FrameSource.ensure_started()` 启动 daemon 线程 `bb8-p2-frame-reader` | `p2_frame_source.py:359-369` |
| 互斥体 | 同名 `Local\BB8VisionObserverP1`；`_run` 线程 `CreateMutexW(None, False)` + `WaitForSingleObject(0)`，同线程 `ReleaseMutex`；`WAIT_ABANDONED` 接管；跨线程释放抛 `MutexOwnerError`；`ReleaseMutex` 失败抛 `MutexError` | `p2_frame_source.py:26,53-131,385-441` |
| 缓存 | 进程内 `FrameStore`：`put(jpeg)` 记 `time.monotonic()/time.time()/seq`；`get(max_age_ms)` 超龄返回 `None`，返回 `(jpeg, age_ms, seq)` | `p2_frame_source.py:207-238` |
| 过期拒绝 | `age_ms > max_age_ms` 返回 `None`；bridge 默认 `P2_FRAME_MAX_AGE_MS=800` | `p2_frame_source.py:226-233`；`bridge.py:2793` |
| `/capture` 回退 | `vision_look()` 的 P2 分支拿不到帧（含 `mutex_busy`）就打印日志并继续走 `capture_image()` → `/capture` | `bridge.py:2934-2961` |
| P2 默认关闭 | `BB8_P2_LATEST_FRAME` 默认 `"0"`；关闭时不加 `sys.path`，不进 P2 分支 | `bridge.py:26-27,2792,2934` |

**关键缺陷证据**：P1 正在拉流时 P2 拿不到互斥体 → `p2_frame_source.py:387-391` 置 `mutex_busy`，`get()` 在 `443-447` 返回 `None` → `bridge.py:2940-2942` 打印 `p2 no fresh frame (mutex_busy)` → 落到 `bridge.py:2959` `capture_image()`，即 P2 因 P1 正在工作而建立 `/capture` 连接。

### 1.4 生产 Bridge 的 `_cam_ip_by_mac()` 与调用位置

- **口径先纠正**：任务书写"生产代码：`G:\BB8\repo` 中的实际 `bridge.py`"，但本机启动脚本实际运行的是：
  - `G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1:43-46`：`$py = ...\.venv2\Scripts\python311-venv.exe`，`Start-Process ... "bridge.py" -WorkingDirectory "G:\openmuse\xiaozhi-server\bridge"`。
  - 生产文件：`G:\openmuse\xiaozhi-server\bridge\bridge.py`（235,674B，mtime 2026-12-16 19:23:54，SHA-256 `788dce7359f26627a474859b9b3437fac07e080b0238231f450d733025be3340`），含 P2 集成（`bridge.py:26-27,2792-2793,2934-2956`）。
  - `G:\BB8\repo\bridge\bridge.py`（170,314B，mtime 2026-11-29 20:51:30，SHA-256 `f0a07dce…c2bd`）：git 分支 `fix/autonomous-planning-acceptance`，HEAD `e946cbc`，工作树对该文件有 **+805/-59 未提交改动**；**没有 P2 集成**（grep 无 `BB8_P2_LATEST_FRAME/p2_frame_source`）；仓库里没有 `start*.ps1` 指向它。
  - 两份 `_cam_ip_by_mac()` 函数文本**逐字相同**（生产 `bridge.py:2750-2781`，repo `bridge.py:2268-2299`，各 32 行；已用脚本比较 `identical=True`）。

- 实现（生产 `bridge.py:2747-2781`）：
  - `CAM_MAC = os.environ.get("BB8_CAM_MAC", "80:45:6b:cf:b2:40").lower()`（2747）
  - 缓存 30s（2748,2752-2754）；Windows 走 `arp -a` 按 `80-45-6b-cf-b2-40` 匹配（2757-2766）；Linux 走 `/proc/net/arp`（2767-2775）；异常打印 `[bridge] cam mac lookup failed` 并返回 `None`（2776-2781）。
- 调用位置：
  - 生产 `bridge.py:2895`（`capture_image()` 内）：`dyn_ip = _cam_ip_by_mac()`，拼 `http://<ip>/capture` 置顶（2895-2901）；另有 `_cam_url_last_ok` 兜底（2904-2907）。
  - repo `bridge.py:2332` 同样在 `capture_image()` 内。
  - **P1/P2 均未调用**：`G:\BB8\vision\observer\*.py` 与 `G:\BB8\vision_p2\*.py` 中 grep `cam_ip|arp|CAM_MAC` 无匹配。
  - P1 地址来源：`config.json:7-9` 写死 `"host": "192.168.1.8", "port": 81, "path": "/stream"`；`start_observer.ps1:41-43` 直接 ping `$cfg.camera.host`。
  - P2 地址来源：`p2_frame_source.py:185-193`：`BB8_P2_CAM_HOST` 或 `BB8_CAM_URL` 主机名或写死 `192.168.1.8`。

### 1.5 P1 与 P2 是否真正共享帧数据？

**没有。** 逐项核对：

| 共享物 | 现状 | 证据 |
|---|---|---|
| 互斥体名字 | 共享（仅此一项） | `vision/observer/instance.py:26`；`vision_p2/p2_frame_source.py:26` |
| 帧缓存 | P1 `RingBuffer` 与 P2 `FrameStore` 各自独立，均为进程内对象 | `vision/observer/frames.py:35-75`；`vision_p2/p2_frame_source.py:207-238` |
| 文件 | P1 只写 `status.json`（元数据）/`events.jsonl`/证据 JPG/日志/锁；P2 不读任何 P1 文件 | `observer.py:318-366`；`events.py:166-190`；P2 grep `status.json|events.jsonl|BB8VISION` 无匹配 |
| 内存/管道/socket IPC | 无 | 两目录代码无共享内存/管道/本地 socket |
| bridge 与 P1 | bridge 不读 P1 `status.json`（grep `status.json|BB8VISION|observer.lock|latest_frame` 仅命中 P2 开关） | `bridge.py` 全文 grep |

### 1.6 摄像头硬件限制（历史实测，本轮未连摄像头复核）

来源：`G:\BB8\archive\docs\BB8-摄像头连续视频可行性审查-2026-12-16.md`

| 限制 | 值 | 证据行 |
|---|---|---|
| 端点 | `http://192.168.1.8:81/stream`（80 端口 `/stream` 404） | `:39` |
| 实际帧率 | **4.14 fps**（171 帧/40s） | `:40` |
| 分辨率 | **320×240** 锁死（`/control` 改 framesize 无效） | `:45,53` |
| 单客户端 | A 连接首帧 160ms；B 同时连接 4s 内 0 字节；浏览器与 bridge 不能并存 | `:72-81` |
| 正常关闭后重连 | 立刻可连，5 次硬断开重连首帧 280–1480ms 全成功 | `:81` |
| `/capture` 与流 | 能共存但抢摄像头：边拉流边抓 340.8ms（1Hz）/743.5ms（轮询）；结论"别让两条路同时跑，`/capture` 只留兜底" | `:62-70` |

---

## 2. 实际调用关系图（当前）

```
用户提问 / 模型 tool_call
        │
        ▼
小智服务 ──SSE──► 生产 bridge.py (G:\openmuse\xiaozhi-server\bridge\bridge.py)
                    │  vision_look()  :2926
                    ├─ if BB8_P2_LATEST_FRAME=1 (默认0)  :2934
                    │      └─ P2: p2_frame_source.get_global().get(800ms)  :2938-2939
                    │            └─ FrameSource._run 线程  :380
                    │                  ├─ 抢互斥体 Local\BB8VisionObserverP1  :385
                    │                  │     └─ 拿到 → 自建第 2 条 :81/stream (_Client.open/read_frame)  :404-410
                    │                  │            → FrameStore(内存)  :207-238
                    │                  └─ 拿不到(mutex_busy) → get()=None  :387-391,443-447
                    │      └─ None → 继续执行 capture_image()  :2959
                    │            └─ _cam_ip_by_mac()  :2750/2895 → GET http://<ip>/capture  :2816-2876
                    └─ 否则（P2 关闭/失败）→ capture_image() :2959 → Qwen3-VL 非流式 :2988-2997

P1 观察器（独立进程，默认 enabled=false）
  G:\BB8\vision\observer\observer.py:169 主线程
    setup() :88 → InstanceLock.acquire() :101 → CreateMutexW(True, Local\BB8VisionObserverP1) :instance.py:73
    run() :133 → _run_stream() :162 → _connect() :290 → MjpegClient.open() :mjpeg.py:127 (唯一 :81/stream)
      → read_frame() :194 → _handle_frame() :241 → buffer.push(Frame) :256 → detector.update :267 → events :269
    只写 status.json :318-366 / events.jsonl / 证据JPG / 日志；帧只在内存 RingBuffer(frames.py:35-75)
    close() :121 → _disconnect / status / InstanceLock.release() :127-129
```

---

## 3. 当前架构与目标架构差异

目标：**一条摄像头 MJPEG 连接 → 一个采集器 → 一份带时间戳的最新 JPEG 帧缓存 → P1 和 P2 分别消费。**

| 维度 | 当前 | 目标 | 差异/结论 |
|---|---|---|---|
| MJPEG 连接数 | P1 或 P2 谁拿到互斥体谁连；同一时刻最多 1 条 | 永远只有 P1 采集器 1 条 | P2 的 `_Client` 应退出生产路径 |
| 帧缓存 | P1 `RingBuffer` 与 P2 `FrameStore` 两份、互不可见 | 一份共享缓存（含 ts/seq/valid） | 需要 P1 原子发布文件 |
| P1 消费 | 自己的 RingBuffer | 同一份缓存（P1 仍用 RingBuffer 做检测/事件，发布 latest） | P1 行为不变，增加发布 |
| P2 消费 | 自己的 FrameStore | 直接读共享缓存，拒绝过期 | 需替换 P2 读源 |
| P1 工作时 P2 | 拿不到锁 → 回退 `/capture`（与流抢摄像头） | 读共享缓存；缓存不可用/过期时**禁止** `/capture`，有界等待或返回失败话术 | 当前直接违反要求 4 |
| 摄像头 IP | bridge `_cam_ip_by_mac()`；P1/P2 各自写死 `192.168.1.8` | 统一复用 `_cam_ip_by_mac()` | P1/P2 需改用共享发现函数 |
| 共享帧字段 | P1 `Frame(seq,jpeg,ts_mono,ts_wall,source)` 仅在内存；P2 仅 jpeg/monotonic/seq | 跨进程文件含采集时间戳、序号、有效性 | 需定义文件格式 |
| IPC | 无（仅共享互斥体名字） | 复用现有文件机制（P1 已用 `os.replace` 原子写 status.json/证据JPG） | 不新建服务/复杂 IPC |

---

## 4. 最小改造方案

### 4.1 设计（不新建服务、不引入 socket/共享内存 IPC）

- **唯一采集器 = P1**：复用 P1 已有 `MjpegClient`、`_run_stream`、`RingBuffer`、互斥体。P1 继续用 `Frame` 做变化检测与事件记录（`observer.py:241-282` 不变）。
- **唯一共享缓存 = 一个原子替换文件**：`G:\BB8\data\vision\latest_frame.bin`（与 `status.json` 同目录，沿用 `observer.py:360-364` 的 `.tmp` + `os.replace` 模式）。
- **P2 = 纯读者**：不再创建 `:81/stream` 连接，不再持有流互斥体（只需非破坏性探测 P1 是否在运行，用于回退闸门）。
- **P2 回退规则（满足要求 4）**：
  1. 共享文件有效且 `age <= BB8_P2_FRAME_MAX_AGE_MS` → 直接送 Qwen3-VL（非流式，接口不变）。
  2. 文件缺失/过期/无效，且探测到 P1 持有 `Local\BB8VisionObserverP1` → **禁止调用 `capture_image()`**；最多做一次有界等待（建议 ≤300ms，覆盖 P1 刚启动首帧；历史首帧 93–260ms，见审查文档 :39-45/81），仍无有效帧则返回失败话术（或"稍等"），不建第二条连接。
  3. P1 未运行（互斥体无人持有）→ 允许走原有 `capture_image()` `/capture` 单帧兜底（无 MJPEG 连接，不与流抢摄像头，保持 P1 关闭时旧行为可用）。
- **IP 发现统一**：把生产 `_cam_ip_by_mac()` 原样抽到共享模块（建议 `G:\BB8\vision\cam_discovery.py`，常量 `CAM_MAC`、`cam_ip_by_mac()` 与缓存 30s 逻辑逐字保留）；生产 `bridge.py` 改为 `from cam_discovery import cam_ip_by_mac as _cam_ip_by_mac`（保留调用点 2895 不变）；P1 `_connect`/`start_observer.ps1` 在 `host == "auto"`（或 env `BB8_CAM_HOST=auto`）时调用同一函数，失败回退配置值；P2 不连摄像头，不需要 IP。

### 4.2 共享帧文件格式（建议）

单文件、原子替换，避免两文件替换乱序：

```
[4B magic "B8F1"][4B big-endian header_len][UTF-8 JSON header][JPEG bytes]
header = {"v":1,"seq":123,"ts_wall":1765...,"ts_mono":...,"source":"stream",
          "valid":true,"bytes":16800,"sha256":"...","decode_ok":true}
```

- 写入：P1 在 `_handle_frame` 的 `buffer.push(frame)`（`observer.py:256`）之后写 `.tmp` + `os.replace`；解码失败（`observer.py:247-253`）写 `valid:false` 头（seq/时间戳/错误），让 P2 明确拒绝而不是沿用更旧的画面。
- 读取校验：magic/version、`valid is True`、`seq > 0`、`bytes == len(jpeg)`、`sha256`、JPEG `FFD8…FFD9`、`0 <= now_wall - ts_wall <= max_age_ms`（容忍负值阈值）；任何一项失败返回 `None + 原因`。
- 注意：P1 重启后 `seq` 从 1 重新开始，P2 不得用"seq 必须递增"作为唯一有效性判据；以 `ts_wall` 年龄 + 文件原子性为准，seq 只用于日志/去重观察。

### 4.3 具体修改文件清单（建议，尚未实施）

| # | 文件 | 改动 | 说明 |
|---|---|---|---|
| 1 | **新增** `G:\BB8\vision\latest_frame_io.py` | 共享帧编码/解码/原子发布/读取校验（纯标准库，无 P1 依赖） | P1、P2 都 import |
| 2 | **新增** `G:\BB8\vision\cam_discovery.py` | 从生产 `bridge.py:2747-2781` 原样迁移 `CAM_MAC/_cam_ip_by_mac` | 单一 IP 发现真源 |
| 3 | 改 `G:\BB8\vision\observer\observer.py` | `_handle_frame` 在 `buffer.push` 后发布共享帧；解码失败发布 `valid:false`；`_connect` 支持 `host=="auto"` 调 `cam_discovery` | 增量，不改检测/事件逻辑 |
| 4 | 改 `G:\BB8\vision\observer\config.py` + `config.json` | 新增 `share.enabled`（建议默认 `false`，显式开启才写文件）、`share.latest_frame_file`（默认 `G:/BB8/data/vision/latest_frame.bin`）；校验路径/开关 | 保持 P1 默认行为不变 |
| 5 | 改 `G:\openmuse\xiaozhi-server\bridge\bridge.py` | ①用 `cam_discovery` 替换本地 `_cam_ip_by_mac`；②`vision_look` P2 块（2934-2956）改为读共享帧 + P1 互斥体探测闸门：P1 活跃且无有效帧时**禁止**落到 `2959 capture_image()`；P1 不活跃时才允许原 `/capture` 兜底 | 生产改动仅此文件 |
| 6 | 改 `G:\BB8\vision_p2\p2_frame_source.py`（或新增 `p2_shared_source.py` 并改 bridge import） | 删除/停用生产路径的自建 `_Client` 流采集与 `FrameStore`；改为 `read_latest_shared_frame()` + `probe_p1_active()`（`OpenMutexW`+`WaitForSingleObject(0)` 非破坏探测） | P2 不再建立任何视频连接 |
| 7 | 改 `G:\BB8\vision_p2\p2_vision.py` | **不改**（Qwen3-VL 非流式 payload 保持） | 仅复用 |
| 8 | 改 `G:\BB8\vision\tests\*`、`G:\BB8\vision_p2\tests\*` | 见第 6 节测试方案 | 现有 53+15 项保留并扩展 |

### 4.4 是否需要修改 P1，及其兼容性影响

- **需要修改 P1（不可避免）**：P1 是现有唯一 `:81/stream` 采集器与 `RingBuffer` 持有者；不让 P1 发布帧，就只能让 P2 自己拉流（违反单连接）或引入新服务（禁止）。最小改动是新增发布调用 + 配置开关 + 可选 IP 解析。
- **兼容性影响**：
  - `share.enabled` 默认 `false` 时 P1 行为与已验收版本逐字节一致（不写新文件、不改检测/事件/锁/启停）；开启后每帧额外写 ~16.8KB（4.14fps ≈ 70KB/s）+ 原子 rename，需实测对 4.14fps 主循环的耗时影响（风险项）。
  - P1 的互斥体名称、获取/释放线程、单实例锁、`enabled=false` 默认闸门、无运动/语音/控制调用全部保持（P1 grep 无 motor/servo/tts/speak 调用，`observer/__init__.py:7` 声明边界）。
  - P1 仍是被动观察：只多写一个本地文件，不读 bridge、不调工具。
  - 若 P1 不启动，则共享缓存不存在；P2 在 P1 未运行时仍走原 `/capture` 单帧兜底，旧链路可用。

---

## 5. Review3 剩余问题核查

### 5.1 `max_attempts` 语义（重试次数 vs 总连接次数）

| 实现 | 代码行为 | 实测/推导 | 结论 |
|---|---|---|---|
| P2 `p2_frame_source.py:426-431` | 失败时先判断 `if self.attempts >= max_attempts: failed`，否则 `attempts += 1` 再退避 | `max_attempts=3` → 第 1/2/3 次失败后 `attempts` 变为 1/2/3 继续，第 4 次失败才 `3>=3` 退出；测试原始输出 `evidence_review3/unittest_py312.txt:38`：`attempts=3 no_frame=4 connections=4` | **实际允许 max_attempts 次重试 = max_attempts+1 次连接**；名字 `max_attempts` 误导 |
| P1 `observer.py:176-191,213-226` + `supervisor.py:26-36` | 失败 `attempt += 1`，`delay(attempt)` 在 `attempt > max_attempts` 返回 None 退出 | `ReconnectPolicy(max_attempts=2).delay(1)=0.1, delay(2)=0.1, delay(3)=None`（只读计算） | 同样 **max_attempts 次重试 = max_attempts+1 次连接** |

**建议**（报告不实施）：二选一并全仓库统一：
- 方案 A（推荐，语义直观）：`max_attempts` 定义为**总连接次数**；判断改为 `if self.attempts + 1 >= max_attempts: failed`，P2 测试断言 `connections == max_attempts`；P1 同理把 `delay` 判定改为 `attempt >= max_attempts`（需评估 P1 已验收行为变更）。
- 方案 B：保留现有行为，改名 `max_retries` 并更新注释/README/测试断言 `connections == max_retries + 1`。
当前 P1/P2 实现一致（都是重试次数），但名称/注释不一致，必须明确。

### 5.2 状态转换核实（P2）

| 事件 | 代码路径 | status 变化 | 计数变化 |
|---|---|---|---|
| 连接失败（open 抛错） | `_run` phase="open" → `_classify` 返回 `connect`（`372-378`） | 保持原状态（首次为 `starting`）→ 重试期间不变；达上限 `failed`（426-428） | `failures["connect"] += 1`；未达上限 `attempts += 1` |
| 无完整 JPEG（stall/recv 超时/对端关闭/只给头） | `phase="read"` → `no_frame`（378） | `handshake_ok`（409）→ 重试期间保持 `handshake_ok`/旧状态；达上限 `failed` | `failures["no_frame"] += 1`；`attempts` 同上；**握手成功不清零** |
| 损坏帧 | `_extract` 结构非法(-1)只 `corrupt_resyncs += 1` 丢 2 字节继续（329-332），不抛错；仅 `帧长异常`（<64 或 >max，335-337）抛 `StreamError` → `_classify` 因文本含"帧长异常"归 `corrupt` | 同上 | `failures["corrupt"] += 1`（仅帧长异常）；结构非法最终可能以 `no_frame`（stall）收场 |
| 断流（对端关闭/超时） | `read_frame` 抛 `StreamError`（295-316） | 同上 | 归 `no_frame`（P2 不区分"断流"与"无帧"） |
| 有效完整帧 | `read_frame` 返回 → `store.put`、`frames_total += 1`、`valid_frames += 1`、`attempts = 0`、`last_failure_kind=""`、`status="streaming"`（410-417） | `streaming` | 清零 `attempts`；`failures` 累计值保留 |

补充：P2 在重试等待期间没有独立 `reconnecting` 状态（`status` 停留在上一次值），`stats()` 只能通过 `attempts/last_failure_kind` 判断；这是可观测性缺口。P1 的状态机在 `observer.py:162-238`：`FrameTooLarge` 累计 `consecutive_corrupt` 达 10 退出；`StreamStalled` 累计 `consecutive_stalls` 达 `max_consecutive_stalls` 退出；其他断流/连接失败按 `attempt` 退避；有效帧后 `attempt`/`consecutive_corrupt` 清零（230-234）。

### 5.3 Windows 互斥体生命周期 / 句柄释放 / P1/P2 一致性

- **P1**：`_NamedMutex.acquire()` 主线程 `CreateMutexW(None, True, name)`（`instance.py:73`）；`release()` 在 `Observer.close()` 主线程 `ReleaseMutex + CloseHandle`（`instance.py:82-94`；`observer.py:127-129`；`run_observer.py:187`）。同线程，生命周期覆盖整个 `run()`。缺陷：`ReleaseMutex` 返回值未检查、异常被吞（`instance.py:88-94`）。
- **P2**：`_run` 线程 `CreateMutexW(None, False)` + `WaitForSingleObject(0)` 取得（`p2_frame_source.py:90-94`）；`WAIT_OBJECT_0`/`WAIT_ABANDONED` 获得所有权；`WAIT_TIMEOUT` → `MutexBusy`；`WAIT_FAILED`/未知 → `MutexError` 并关闭句柄（100-109）；`finally` 同一线程 `release_owned()`（`432-441`）；跨线程抛 `MutexOwnerError`（117），`ReleaseMutex` 失败抛 `MutexError`（130）。
- **一致性**：名字相同（`Local\BB8VisionObserverP1`）；P1 用 `bInitialOwner=True` 检测 `ERROR_ALREADY_EXISTS`，P2 用 `bInitialOwner=False` + `WaitForSingleObject(0)`；两者互斥语义一致（P2 持有期间 P1 的 `CreateMutexW(True)` 返回 183 并关闭句柄；P1 持有期间 P2 得到 `WAIT_TIMEOUT`）。P2 被强杀后互斥体 `WAIT_ABANDONED`，P2 可接管并记录；P1 强杀后 P2 也可接管。测试证据：`evidence_review3/unittest_py312.txt:42-43`（跨进程 BUSY/OK、句柄增量 0）。

### 5.4 首次 P2 请求是否必然因缓存未预热回退 `/capture`

**是（实际必然，理论上仅极窄竞态）。** 证据链：
- `vision_look` 首次调用 `_src.get(800)`（`bridge.py:2938-2939`）。
- `get()` 先 `ensure_started()` 启动后台线程（`p2_frame_source.py:443-447`），**紧接着** `store.get()`；此时线程尚未完成 TCP 连接/HTTP 头/首帧解析，`store._jpeg is None` → 返回 `None`。
- 历史首帧耗时 93–260ms（审查文档 :39-45 区间；:81 重连首帧 280–1480ms），远大于 `store.get()` 的微秒级调用；因此首轮必落 `bridge.py:2940-2942` → `2959 capture_image()`。
- 若 P1 正持有互斥体，`_run` 线程异步置 `mutex_busy`，`get()` 同样返回 `None` → 同样回退 `/capture`。

### 5.5 1.5 秒目标与耗时分解（有无真实测量依据）

| 阶段 | 数值 | 来源/性质 |
|---|---|---|
| 取帧（帧龄） | 平均 163ms / 最大 660ms | 历史实测，审查文档 :92；**非本轮** |
| 图像传输（base64+上传 SiliconFlow） | 未单独测量；被包含在 VL 总耗时内 | 历史 VL 总耗时包含，未拆分（审查文档 :93,104-105）；**未确认** |
| 模型推理（Qwen3-VL-8B 非流式） | 平均 1363ms / p90 2968ms（非流式 1289ms，886–2054ms） | 历史实测，审查文档 :93,104；**非本轮** |
| 模型流式首字 | 724ms / 总 1312ms | 历史实测，审查文档 :105；**生产 `vision_look` 非流式，不能用** |
| TTS 合成 + 下发 | **无数值型实测**；生产代码只有文本日志「发送第一段语音」（`sendAudioHandle.py:35`），`connection.py:1375` 调 `store_tts_text`；压测脚本 `performance_tester_stream_tts.py:460-481` 有 `first_audio_received` 字段但无生产记录 | **未实测** |
| 语音首音（端到端） | **未实测**；1.5s 只是目标/预算 | 历史单轮（帧龄+VL）=1526ms（审查文档 :94）不含 ASR、LLM/Brain、TTS 首音；文档 :19 "流式首字可压到 1.0–1.2s" 依赖 VL 流式，当前生产非流式 |

结论：**1.5 秒没有端到端真实测量依据**；现有历史数据只能说明"帧龄 163ms + VL 平均 1363ms ≈ 1526ms"，且 p90 2968ms、TTS 未计入。本轮 P2 离线只测到假流取帧 16ms、mock VL 0ms（`evidence_review3/unittest_py312.txt:39-41`），不能当真实耗时。

---

## 6. 测试方案（实施后执行；本轮不执行）

1. **P1 发布单元测试**：原子替换（无半文件）、header 字段（seq/ts_wall/ts_mono/valid/source/bytes/sha256）、解码失败写 `valid:false`、写文件异常不影响检测主循环。
2. **P2 读取单元测试**：文件不存在/过期/valid=false/截断/sha256 不符/JPEG 尾缺失 → 拒绝；合法文件 → 返回 `(jpeg, age_ms, seq)`；并发读线程安全；P1 重启 seq 回绕不误判。
3. **单连接集成测试（离线假服务器 127.0.0.1）**：假 MJPEG 服务器只接受 1 条连接；P1（或 P1 的发布器）拉流写共享文件；P2 读取同一文件并调用 mock VL；断言假服务器 `connections == 1`、P2 侧 `socket.create_connection` 调用次数为 0。
4. **回退闸门测试**：P1 持有互斥体 + 无有效缓存 → `vision_look` 不得调用 `capture_image()`（monkeypatch 断言未调用），有界等待后返回失败话术；P1 不持有互斥体 → 允许原 `/capture` 兜底（保持旧行为）。
5. **Windows 互斥体真实测试**：保留 Review3 的 15 项（多线程所有权、跨进程、句柄泄漏、WAIT_FAILED），并增加"P2 探测不破坏 P1 持锁"测试。
6. **回归**：P1 现有 53 项 + P2 现有 15 项在 Python 3.11 与 3.12 全部通过；P1 默认 `enabled=false`、`share.enabled=false` 时输出与旧版一致。
7. **性能测试**：P1 每帧发布耗时（目标 <2ms/帧，不能把 4.14fps 拖到掉帧）；P2 读文件耗时；连续 10 分钟稳定性（离线假流）。

---

## 7. 硬件风险

| 风险 | 说明 | 依据 |
|---|---|---|
| 单客户端 | 任何第二个 `:81/stream` 连接会读超时/互相踢流；必须确保只有 P1 采集器 | 审查文档 :72-81 |
| 流与 `/capture` 互抢 | 边拉流边抓图 340–743ms，干扰流；P1 活跃时 P2 禁止 `/capture` | 审查文档 :62-70 |
| 帧率低 | 4.14fps，帧间隔 avg 242ms/p95 399ms/max 1691ms；`max_age_ms=800` 可能拒绝偶发慢帧（宁可回退不用的过期画面） | 审查文档 :40,92 |
| 分辨率低 | 320×240 锁死，小字/远景识别不可靠 | 审查文档 :45,53 |
| IP 漂移 | DHCP 会漂 IP；必须用 `_cam_ip_by_mac()`；ARP 缓存 30s，ARP 表无记录时返回 None | `bridge.py:2744-2781` |
| 供电掉压 | 历史出现拉流 20 分钟后摄像头+主控同时掉线（共享 5V）；真机验收仍阻断 | 记忆/审查文档 |
| 文件 I/O | 每帧写 16.8KB + rename；杀毒/磁盘慢会拖慢 P1 主循环；需实测 | 本报告风险 |
| 墙钟跳变 | P2 用 `ts_wall` 算年龄；系统时间跳变会导致误拒/误收；需用合理容差与单调兜底 | 设计风险 |
| P1 未运行 | 目标缓存不存在；P2 走 `/capture` 兜底（仅 P1 不活跃时允许） | 设计约定 |
| 旧缓存残留 | P1 退出后 `latest_frame.bin` 仍在；P2 必须靠 `ts_wall` 年龄拒绝（>800ms） | 设计约定 |

---

## 8. 未确认事项（不得猜测）

1. **"生产代码"口径冲突**：任务书写 `G:\BB8\repo` 的 bridge.py 是生产代码，但 `start_bridge.ps1:43-46` 实际启动 `G:\openmuse\xiaozhi-server\bridge\bridge.py`；repo 版 170KB、无 P2、工作树有 +805/-59 未提交改动且无启动脚本。需审查方确认以哪份为生产基线（本报告以启动脚本指向的 openmuse 版为运行代码，同时注明 repo 版 `_cam_ip_by_mac` 与生产逐字相同）。
2. **P1 是否允许修改**：目标架构必须让 P1 发布共享帧；需批准后才可改 P1（当前 P1 是已验收冻结代码）。
3. **P1 是否常驻**：当前 `config.json:4` `enabled=false`，P1 默认不运行；若 P1 不常驻，目标"共享缓存"只在 P1 运行时存在，P2 会走 `/capture` 兜底（P1 不活跃时）——是否符合产品预期需确认。
4. **`/capture` 在 P1 活跃时是否绝对禁止**：本报告建议禁止；历史只证明"能共存但拖慢"，未测"拖慢是否导致 P1 漏事件/掉帧"。若允许，需要给出可接受阈值与实测依据。
5. **真实端到端耗时**：取帧/图像传输/模型推理/TTS/语音首音均无本轮实测；1.5s 是否可达未确认。
6. **真实硬件状态**：本轮未连摄像头，无法确认当前固件/供电/在线状态；4.14fps/320×240/单客户端均为 2026-12-16 历史实测。
7. **共享文件 I/O 开销**：未实测 4.14fps 下每帧原子写的耗时与对 P1 主循环的影响。
8. **P1 释放互斥体忽略 `ReleaseMutex` 返回值**（`instance.py:88-94`）：是否纳入修复需审查方决定（本轮只报告）。
9. **其他 `capture_image()` 调用点**：`vision_watch`（`bridge.py:3077`）、`remember_face`（4582）、`recognize_face`（4597）也走 `/capture`；是否在 P1 活跃时一并禁止或保持现状，未定义。

---

## 9. 本轮执行边界

未修改任何代码/配置/固件/生产 Bridge；未启动 P1/P2；未连接摄像头；未部署；未刷固件；未执行 git commit/push/merge；未创建 PR。仅生成本报告文件。
