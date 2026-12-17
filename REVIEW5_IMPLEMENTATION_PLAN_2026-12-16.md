# BB-8 P2 Review5：共享帧架构实施方案与风险门禁

> 日期：2026-12-16　性质：**只读核查 + 实施方案报告**（本轮未改任何代码/配置/固件/生产 Bridge，未启动 P1/P2，未连接摄像头，未部署/刷机/重启服务，未 commit/push/merge/PR）。
> 所有行号来自本机当前文件；硬件数字来自 2026-12-16 历史实测文档，不是本轮实测。
>
> **Review5.1 修订（2026-12-16）**：本文档部分内容已被 `REVIEW5_1_ARCHITECTURE_GAPS_2026-12-16.md` 修订；冲突处以 Review5.1 为准。修订涉及：跨重启 Boot ID、统一视觉入口与 P1 活跃事件、开关拆分、四状态矩阵、协议待测试标注、人脸同帧约束、测试矩阵分类；修订摘要见文末 §10。
>
> **Review5.2 修订（2026-12-16）**：事件生命周期部分已被 `REVIEW5_2_EVENT_LIFECYCLE_RACE_2026-12-16.md` 进一步修订；冲突处以 Review5.2 为准（锁后创建/置位事件、同名事件接管、Reset 清理权与顺序、进程存活校验解决 Bridge 持句柄崩溃竞态、四状态矩阵异常行、测试矩阵）；修订摘要见文末 §11。
>
> **Review5.3 修订（2026-12-16）**：进程存活判定/启动顺序/启动前窗口已被 `REVIEW5_3_PROCESS_LIVENESS_AND_STARTUP_RACE_2026-12-16.md` 进一步修订；冲突处以 Review5.3 为准（OpenEventW/OpenProcess 错误码分支、SYNCHRONIZE+WaitForSingleObject 存活判定、先写 status 新身份再 SetEvent、摄像头闸门互斥体 `Local\BB8CameraGate` 解决启动前窗口）；修订摘要见文末 §12。
>
> **Review5.4 修订（2026-12-16）**：已被 `REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md` 进一步修订；冲突处以 Review5.4 为准（OpenProcess 87 依据删除/W8 前 NULL→UNKNOWN、Local\ Session 隔离与核对/Global 备选、互斥体线程所有权、WAIT_ABANDONED fail closed、共享帧单快照、失败清理顺序）；修订摘要见文末 §13。
>
> **Review5.5 修订（2026-12-16）**：`WAIT_ABANDONED` 跨进程故障隔离已被 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md` 修订；冲突处以 Review5.5 为准（持久故障标记文件、每次取得 CameraGate 后重读、UNKNOWN 不释放、受控恢复、存储故障未解决）。修订摘要见文末 §14。
>
> **Review5.5.1 集中修订（2026-12-17）**：基于审计报告，Review5.5 §14 集中修订 D1–D7（SL-1 安全边界、恢复 Session、两阶段恢复标记、TCP 状态、P1 启动形式、原语强制门禁、已有流语义）；本文冲突处以 Review5.5 §14 为准。实施计划同步摘要见文末 §15。

---

## 0. 结论摘要

1. **生产运行版本是 `G:\openmuse\xiaozhi-server\bridge\bridge.py`**：`start_bridge.ps1:43-46` 用 `.venv2\Scripts\python311-venv.exe`、工作目录 `G:\openmuse\xiaozhi-server\bridge` 启动 `bridge.py`；当前运行进程 PID 9380 命令行即 `"G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe" bridge.py`。`G:\BB8\repo\bridge\bridge.py` 是 11/29 旧快照（无 P2，工作树 +805/-59 未提交），**禁止修改**。后续唯一允许修改的生产 Bridge 代码文件 = `G:\openmuse\xiaozhi-server\bridge\bridge.py`。
2. **目标架构确定为**：`一条 :81/stream 连接 → P1 唯一采集器 → 一份跨进程原子替换文件 latest_frame.bin → P1 检测/事件 + P2 vision_look 两个消费者`。P2 不再拥有 MJPEG 采集器，不再自建连接。
3. **建议策略：只要 P2 开启（`BB8_P2_LATEST_FRAME=1`），P2 一律不使用 `/capture` 兜底**（无论 P1 是否运行）：共享帧缺失/过期/损坏时做一次有界等待（默认 300ms），仍无有效帧就返回失败话术。这样从根上消除"P1 正在启动/正在运行但 P2 判错"的竞态，也不需要任何互斥体探测。P2 默认关闭时原 `vision_look` `/capture` 链路完全不变。
4. **互斥体探测禁止用于常规路径**：`OpenMutexW + WaitForSingleObject(0)` 在锁空闲/abandoned 时会**取得所有权**，必须同线程释放；探测线程持有期间会让 P1 的 `CreateMutexW(True)` 返回 `ERROR_ALREADY_EXISTS` 而拒绝启动，存在与 P1 启停的竞态。方案改为：P2 不探测互斥体；P1 活跃状态仅由 P1 的 `status.json`（含 `state`、`pid`、心跳 tick）表达，且不用于放行 `/capture`。
5. **P1 必须做增量修改（不可避免）**：新增共享帧发布（独立单槽写线程，默认 `share.enabled=false`）、`status.json` 启动态/心跳、`camera.host="auto"` 复用共享 IP 发现模块；检测/事件/锁/启停/被动观察职责不变。需用户批准解冻 P1 后才能实施。
6. **当前不具备直接进入代码实施的条件**：方案已完备，但需先获批准：①确认生产基线为 openmuse 版且禁止改 repo；②解冻并允许最小修改 P1；③批准"P2 开启即禁 `/capture`"策略（含 P1 未运行时）；④批准 P1 常驻策略（默认手动，不自动开机自启）；⑤批准修改生产 `bridge.py`（以及是否允许改 `start_bridge.ps1` 持久化开关）。电源稳定性门禁未通过前不得连真机/启动观察器。

---

## 1. 真实生产基线及文件哈希

### 1.1 生产 Bridge

| 项 | 值 | 证据 |
|---|---|---|
| 启动脚本 | `G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1`（3,069B，mtime 2026-12-06 15:50:38，SHA-256 `93a182df9935ea08faad45b0a95a2a892b2cc8db91d5ccf0750f9de052623570`） | 文件 |
| 实际启动行 | `:43` `$py = "G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe"`；`:46` `Start-Process -FilePath $py -ArgumentList "bridge.py" -WorkingDirectory "G:\openmuse\xiaozhi-server\bridge" ...` | `start_bridge.ps1:43,46` |
| 运行进程（本轮只读查询） | PID 9380，`python311-venv.exe bridge.py`；ExecutablePath `G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe` | `Win32_Process` 查询 |
| 运行版本文件 | `G:\openmuse\xiaozhi-server\bridge\bridge.py`，235,674B，mtime 2026-12-16 19:23:54，SHA-256 `788dce7359f26627a474859b9b3437fac07e080b0238231f450d733025be3340` | 文件哈希 |
| 是否含 P2 集成 | 是：`bridge.py:26-27`（开关打开才加 `G:\BB8\vision_p2` 到 `sys.path`）、`:2792-2793`（`P2_LATEST_FRAME` 默认 `"0"`、`P2_FRAME_MAX_AGE_MS=800`）、`:2934-2956`（`vision_look` 内 P2 分支） | 源码 |
| 唯一允许修改的 Bridge 文件 | **`G:\openmuse\xiaozhi-server\bridge\bridge.py`**。`start_bridge.ps1` 是否允许改（持久化环境变量）需单独批准；`G:\BB8\repo\**` 一律禁止 | 本报告建议 |

### 1.2 非运行版 repo Bridge（禁止修改）

| 项 | 值 |
|---|---|
| 路径 | `G:\BB8\repo\bridge\bridge.py`，170,314B，mtime 2026-11-29 20:51:30，SHA-256 `f0a07dce8a7d259af4b3ccc16d09cf0d3ff72b321f1f0a02153b1702bfd5c2bd` |
| 仓库分支 / HEAD | `fix/autonomous-planning-acceptance` / `e946cbc89f714e49c6ed82c0d107432fc524bae5`（`feat(planning): add autonomous goal-planning loop over existing Task Engine`） |
| 工作区状态 | `M bridge/bridge.py`；`git diff --stat`：`+805/-59`（864 行变更），未提交 |
| P2 集成 | **无**（grep 无 `BB8_P2_LATEST_FRAME/p2_frame_source/P2_LATEST_FRAME`） |
| 启动脚本 | repo 内无 `start*.ps1` 指向该文件 |
| 与运行版差异 | 文件小 65KB、日期早 17 天、无 P2、行号不同（`_cam_ip_by_mac` 在 repo 2268-2299，生产 2750-2781）；两份 `_cam_ip_by_mac()` 函数文本**逐字相同**（脚本比较 `identical=True`，各 32 行） |

### 1.3 P1 基线（`G:\BB8\vision`）

- 非 git 仓库（`vision\.git` 不存在）；`config.json:4` `"enabled": false`；无运行中的 observer 进程；`G:\BB8\data\vision\status.json` 不存在。
- `MANIFEST.sha256` 校验 **21/21 OK / 0 BAD**；`MANIFEST.sha256` 自身 SHA-256 `ef6b49cfcf58f1eaafe01b8190e26c001dd770c3f0a892c77b877a583e7e90bb`（2,026B）。
- 关键文件哈希：

| 文件 | 字节 | SHA-256 |
|---|---|---|
| `vision/observer/observer.py` | 18,392 | `410161a712fb7839e57dedccd7d40d514ff20a988750e76879d14c1ef1d8e186` |
| `vision/observer/mjpeg.py` | 10,205 | `95498ef0b8caac2e813e374d74a76721b3127a98e1c85c40189d5bcb3d612e25` |
| `vision/observer/instance.py` | 7,796 | `22dfd18e760edf4a8d56b26af63ff0588dd883efb5cc677592c8e56f2eb5efe9` |
| `vision/observer/frames.py` | 3,184 | `c41280f64d73fb38efc382fdd3651a7e5fd082b081f8502a317b28fda955d35c` |
| `vision/observer/config.json` | 1,542 | `e6339199d92e828d1e135c4a6526fab0df1272c173b3379333b0cc457da05a98` |
| `vision/observer/config.py` | 16,197 | `e7ca502dfb7875744e3d07a321b9690d04b23bfeb41b35cd51356b8ec1aacc52` |
| `vision/observer/supervisor.py` | 2,312 | `93c7be2c85915ca3acbe82aa7c661f908306d70fa9d9e317fed2d74ceedcf8b8` |
| `vision/observer/run_observer.py` | 7,495 | `3e4b17b12520d013eda7da0380f896ea62b9e0d3e229c6da5069af6a0653815b` |
| `vision/start_observer.ps1` | 2,498 | `31eac7fe2eae3def9060204b376c112604bdc90bd0267ac475d137a5e45e129d` |
| `vision/stop_observer.ps1` | 3,924 | `36e440d23a2ece719ead538004a895ea251cf519e6a3f33936b316d0c09920f2` |

### 1.4 P2 基线（`G:\BB8\vision_p2`）

- git 分支 `master`，HEAD `982939267f62d1c436c5fd7d6584bf0da1fdb5d1`（`Add BB-8 P2 Review4 architecture review report`），工作树 clean（dirty=0）；`MANIFEST.sha256` SHA-256 `73312a7200194dd342c97c81eca2edbdbecff46333b9e19c3865f48a156d1d19`（2,094B）。
- 关键文件哈希：

| 文件 | 字节 | SHA-256 |
|---|---|---|
| `vision_p2/p2_frame_source.py` | 17,803 | `d9d505b78859934a96651f127ecaae51e5954cb1e8c01c8797107051eb5a9a0d` |
| `vision_p2/p2_vision.py` | 3,091 | `a1e0dc2b2eb63640d332ba3780e53b4fe0275a92079aa638aeabc954ab7ecfbd` |
| `vision_p2/tests/test_p2_offline.py` | 19,494 | `15e0e1323dac76b32fb3114c020da746102a17a97e9eab40429fd9b99447557c` |

### 1.5 现有启停 / 服务管理基线

- P1 只有手动脚本：`start_observer.ps1:26-28` 要求 `config.enabled=true` 否则退出码 3；`:40-44` ping `cfg.camera.host`（可 `-SkipPing`）；`:49-54` `Start-Process python -m observer.run_observer`；`stop_observer.ps1` 写停止标记 → 用已核验句柄等待/超时 `TerminateProcess`（D6 修复版）。
- P1 `config.json:4` 默认 `enabled=false`；`start_bridge.ps1` 无 observer/vision 引用（hits=0）。
- 计划任务只有 `BB8-Xiaozhi-Guard`（TimeTrigger）与 `BB8-Xiaozhi-Guard-Boot`（BootTrigger），动作均为 `wscript.exe G:\robot24\guard\run-guard-hidden.vbs` → `guard-robot24.ps1`；该脚本只检查 8900/8000/8003 并启动 `start_bridge.ps1`（`guard-robot24.ps1:49-68`），**不管 P1**。无 bb8/vision/observer Windows 服务。

---

## 2. 当前 P1/P2/Bridge 调用关系（基线现状）

```
用户/模型 tool_call
  │
  ▼
小智服务 ──SSE──► 生产 bridge.py  G:\openmuse\xiaozhi-server\bridge\bridge.py (PID 9380)
                    │ vision_look() :2926
                    ├─ if P2_LATEST_FRAME (默认 0) :2934
                    │    └─ p2_frame_source.get_global().get(800ms) :2938-2939
                    │         └─ FrameSource._run 线程 :380
                    │              ├─ 抢互斥体 Local\BB8VisionObserverP1 :385
                    │              │    └─ 成功 → 自建第 2 条 :81/stream (_Client) :404-410 → FrameStore :207-238
                    │              └─ 失败(mutex_busy) → get()=None :387-391,443-447
                    │    └─ None → 继续 capture_image() :2959
                    │         └─ _cam_ip_by_mac() :2750/2895 → GET http://<ip>/capture :2816-2876
                    └─ 否则 → capture_image() :2959 → Qwen3-VL 非流式 :2988-2997

P1 观察器（独立进程，默认 enabled=false；当前未运行）
  run_observer.py:169 主线程
    setup() :88 → InstanceLock.acquire() :101 → CreateMutexW(True, Local\BB8VisionObserverP1) instance.py:73
    run() :133 → _run_stream() :162 → _connect() :290 → MjpegClient.open() mjpeg.py:127（唯一 :81/stream）
      → read_frame() :194 → _handle_frame() :241 → buffer.push(Frame) :256 → detector.update :267 → recorder :269
    文件输出：status.json(元数据) :318-366 / events.jsonl / 证据JPG / 日志；帧只在内存 RingBuffer frames.py:35-75
    close() :121 → _disconnect / status / lock.release() :127-129

其他 /capture 调用点（原有功能，不受 P2 开关控制）：
  vision_watch()        :3064 → 循环 2~4 次 capture_image() :3077
  remember_face()       :4581 → capture_image() :4582 → vision_look() :4585 → 写 FACE_DIR
  recognize_face()      :4593 → capture_image() :4597 → 直接 Qwen3-VL 比较 :4600-4620
```

---

## 3. 最终建议架构及数据流

```
                  ┌──────────────────────────────────────────────┐
                  │ P1 观察器进程（唯一采集器，唯一 :81/stream）     │
                  │  MjpegClient → _run_stream → _handle_frame     │
                  │     ├─ RingBuffer → ChangeDetector → EventRecorder（不变）
                  │     └─ share.enabled=true → 单槽发布线程
                  │           写 latest_frame.bin.tmp → os.replace → latest_frame.bin
                  │  status.json（state/pid/heartbeat tick/share 统计）
                  └───────────────┬──────────────────────────────┘
                                  │ 共享文件（同目录原子替换，纯文件 IPC）
                  ┌───────────────▼──────────────────────────────┐
                  │ 生产 bridge.py 进程（P2 消费者）               │
                  │  vision_look / vision_watch / face 路径         │
                  │    → read_latest_shared_frame(max_age_ms)       │
                  │       校验 magic/版本/长度/SHA-256/valid/帧龄     │
                  │       有效 → p2_vision.answer()（Qwen3-VL 非流式，不变）
                  │       无效 → 有界等待(默认300ms) → 仍无 → 失败话术
                  │       **不建 :81/stream，不调用 /capture**       │
                  └──────────────────────────────────────────────┘
```

- **P1 唯一采集器**：保留 `MjpegClient`、`_run_stream`、`RingBuffer`、检测/事件/锁/启停全部逻辑；只在 `_handle_frame` 的 `buffer.push(frame)`（`observer.py:256`）之后把同一个 `Frame` 交给发布器。
- **共享缓存**：`G:\BB8\data\vision\latest_frame.bin`（可配置），只保留最新一帧，有界（≤ `max_frame_bytes`+头）。
- **P2 纯读者**：删除生产路径中的自建 `_Client` 采集与 `FrameStore`；不再持有/探测视频互斥体；只读文件。
- **不新增微服务/复杂 IPC**：复用 P1 已在用的 `.tmp` + `os.replace` 原子写模式（`observer.py:360-364`、`events.py:172-180`）。

---

## 4. 必须解决的设计问题：明确方案

### 4.1 P1 常驻策略

**现状**：P1 只能手动 `start_observer.ps1` 启动、`stop_observer.ps1` 停止；`config.enabled=false` 默认闸门；无服务/计划任务；`BB8-Xiaozhi-Guard` 只守 bridge（`guard-robot24.ps1:49-68`），不碰 P1。

**最小方案（不擅自开机自启/后台常驻）**：
1. **默认 = 手动编排（不新增任何自启）**：
   - 启动顺序：①P1 配置 `enabled=true` 且 `share.enabled=true`（或环境变量）；②`powershell -File G:\BB8\vision\start_observer.ps1`；③检查 `G:\BB8\data\vision\status.json` 的 `state=running`、`frames.total>=1`、`share.published_seq>=1` 且 `latest_frame.bin` 年龄 <800ms；④以 `BB8_P2_LATEST_FRAME=1` 启动/重启 bridge（生产 bridge 当前 PID 9380，重启需单独批准，本轮不做）。
   - 停止顺序：先停 bridge（P2 无消费者）→ `stop_observer.ps1`（写停止标记→已核验句柄等待/超时强杀）→ 删除/忽略旧 `latest_frame.bin`（过期自动拒绝）。
2. **常驻（可选，需单独批准，默认关闭）**：在现有 `guard-robot24.ps1` 增加一个受配置开关（例如 `G:\BB8\data\vision\guard.enable` 文件或环境变量，默认不存在=关闭）保护的 P1 分支：
   - 检测：读取 `status.json` 的 `pid` + 进程身份（复用 D6 的 `python.exe`/路径/命令行 `observer.run_observer` 校验，或 `status.state` 心跳 tick 超过 15s 视为失联）；
   - 拉起：调用 `start_observer.ps1`（`enabled=true` 已配置），**带退避与最大重启次数**（例如 10 分钟内最多 3 次，超过则只告警不重启，防止摄像头掉电时死循环）；
   - 停止：仍只走 `stop_observer.ps1`，守护不覆盖人工停止（检测到 `observer.stop` 标记/人工停止后本次守护周期不再拉起）；
   - 状态检查：`python -m observer.run_observer --show-status` 或读 `status.json`；
   - **禁止**：加入 `BB8-Xiaozhi-Guard-Boot` 自启 P1、注册新 Windows 服务、修改 `config.json` 默认 `enabled=false`。是否启用常驻由用户明确批准后另开任务。

### 4.2 互斥体探测（关键纠偏）

**问题**：`OpenMutexW` 只是打开对象；随后 `WaitForSingleObject(handle, 0)` 在锁**空闲或 abandoned** 时会立即返回 `WAIT_OBJECT_0/WAIT_ABANDONED` 并让**当前线程取得所有权**，这不是"纯读取"：
- 必须由同一线程 `ReleaseMutex` + `CloseHandle`；若探测后忘记释放/线程退出，锁处于 owned/abandoned，P1 启动时 `CreateMutexW(None, True, name)` 会得到 `ERROR_ALREADY_EXISTS`（`instance.py:73-79`）而拒绝启动；
- 若探测线程刚取得、P1 同时启动，P1 被拒绝；探测释放后 P1 需人工重试，形成启停竞态；
- 若探测取得后 `ReleaseMutex` 失败被忽略，还会造成句柄/所有权问题。

**方案：P2 完全不做互斥体探测，不打开、不等待、不取得 `Local\BB8VisionObserverP1`。**
- "P1 是否活跃"只用于日志/诊断（不是 `/capture` 放行条件）：读取 P1 已有的 `status.json`（原子写，`observer.py:318-366`）：
  - P1 在 `setup()` 拿到锁后立即写一次 `state="starting"`（新增，见 4.3 修改清单）；进入 `_handle_frame` 后写 `state="running"` 及 `heartbeat_tick_ms`（建议每帧或每 1s 更新，`status_interval_s` 可保持 30s 但增加 `heartbeat_tick_ms` 字段；或单独心跳字段每次帧更新，文件仅 ~1KB）；
  - P2 判断 `state in ("starting","running")`、`pid` 对应进程存在且身份匹配（`python.exe` + `Python312\python.exe` + 命令行含 `observer.run_observer`，只读 `OpenProcess`/WMI，不触碰互斥体）、`now_tick - heartbeat_tick_ms <= 5000ms`；任一不满足 → 判定 P1 不活跃（仅用于日志）。
- 因为策略是"P2 开启即不使用 `/capture`"（见 4.4），P2 不依赖这个判断做危险回退，所以即使启动瞬间状态文件未写，也不会建立第二条连接。
- 若未来必须做互斥体探测，最低安全实现：专用短命线程 `OpenMutexW(SYNCHRONIZE)` + `WaitForSingleObject(0)`，在**同一线程**立即 `ReleaseMutex` + `CloseHandle`，`WAIT_TIMEOUT` 视为被占、`WAIT_OBJECT_0/ABANDONED` 视为空闲并立刻释放；且必须接受可能让 P1 启动失败的窗口并重试——**不推荐，本方案不采用**。

### 4.3 共享帧格式（单文件原子替换）

文件：`G:\BB8\data\vision\latest_frame.bin`（配置 `share.latest_frame_file`，与 `status.json` 同目录）。

```
偏移  长度  内容
0     4     magic = b"B8F5"
4     2     format_version = 1 (big-endian u16)
6     4     header_len (big-endian u32)
10    H     header JSON (UTF-8, 无 BOM)
10+H  L     JPEG bytes（L = header.jpeg_len）
```

header 必填字段：
```json
{"v":1,"publisher_id":"<pid>:<start_tick_ms>","seq":123,
 "ts_tick_ms":176500000000,"ts_wall_ns":1765000000000000000,
 "valid":true,"jpeg_len":16800,"sha256":"<64 hex>","source":"stream"}
```
- 写入（P1 发布线程）：`open(tmp, "wb")` 写 magic+version+header_len+header+jpeg → `flush()` → `close()` → `os.replace(tmp, latest_frame.bin)`；tmp 名 `latest_frame.bin.tmp.<pid>.<seq>`；**不做每帧 `fsync`**（避免主循环/写线程被磁盘延迟拖住；进程崩溃安全，断电极端情况由 magic/长度/sha256 校验失败拒绝）。
- 写入中断：崩溃在 `os.replace` 之前 → 旧 `latest_frame.bin` 完整保留，残留 tmp 在 P1 启动时清理（只删 `latest_frame.bin.tmp.*`）；`os.replace` 之后 → 新文件完整。读者永远看不到半文件。
- Windows 共享冲突：读者若正打开目标文件，`os.replace` 可能 `PermissionError`（Python `open` 不带 `FILE_SHARE_DELETE`）。写线程对 `os.replace` 做有限重试（例如 3 次 × 1–2ms），仍失败则保留旧文件、`publish_errors += 1`、限频日志；P2 读取时尽快 open/read/close（一次 `read()` 后立即关闭），并测试"读者持文件时写者重试"。若实测冲突频繁，备选：P2 用 `CreateFileW(FILE_SHARE_READ|WRITE|DELETE)` 打开（需 ctypes，纯标准库可做）。
- 有效性：`valid` 必须为 `true`；P1 解码失败（`observer.py:247-253`）时发布 `valid:false` 头（同格式、`jpeg_len:0`、带 `error` 字段），P2 拒绝，避免沿用更旧画面。
- 旧文件残留：P1 停止/崩溃后文件仍在，P2 以帧龄拒绝（> `max_age_ms`）；不依赖删除。
- P1 重启/序号重置：`seq` 从 1 重新开始；`publisher_id` 变化（pid+启动 tick）；P2 **不要求 seq 跨发布者递增**，只用 `publisher_id` 区分新发布者（用于日志/去重），有效性由时间戳/帧龄/校验决定。
- 并发读取：`os.replace` 原子切换，读者拿到旧文件或新文件完整内容；读取端校验 `magic/version/header_len/JSON/jpeg_len == 剩余字节/sha256/JPEG FFD8...FFD9`，任一不符返回 `None` + 原因。

### 4.4 P1 未运行时的 `/capture` 策略（需用户批准）

**建议：只要 `BB8_P2_LATEST_FRAME=1`（P2 开启），所有视觉入口一律不使用 `/capture`。**
- 理由：P1 启动瞬间（拿到锁/连流/首帧前）没有任何可靠、无竞态的信号能让 P2 证明"P1 不在"；任何状态文件/PID/互斥体探测都存在窗口，可能让 P2 在 P1 正在工作时抓 `/capture`。历史实测边拉流边抓图 340–743ms（审查文档 :62-70），且会抢摄像头。
- 行为：共享帧有效 → 使用；缺失/过期/损坏/`valid=false` → 有界等待（默认 300ms，20ms 轮询）→ 仍无 → 返回 `VISION_FAIL_MSG`（"我现在看不清，等一下再试"），日志打印原因（`no_frame`/`stale`/`invalid`/`corrupt`/`wait_timeout`）。不建流、不抓图。
- P2 关闭（默认 `BB8_P2_LATEST_FRAME=0`）→ 原 `vision_look`/`vision_watch`/`remember_face`/`recognize_face` 的 `/capture` 行为完全不变（保留原回退链路）。
- 若用户坚持"P1 未运行时允许 `/capture` 兜底"：必须接受启动竞态，并且需要 P1 在 `setup()` 拿锁后立即写 `status.json state="starting"` + P2 检查 pid 身份 + 心跳；仍建议在 P1 启动后 1s 内禁止 `/capture`。该方案更复杂且不能 100% 消除竞态，不推荐。

### 4.5 帧龄计算（跨进程、重启、墙钟调整）

- **主时钟：Windows `GetTickCount64()`**（`kernel32`，毫秒，系统启动以来，跨进程同源、同一次开机内一致、不受墙钟调整影响）。P1 发布 `ts_tick_ms`；P2 读取时 `now_tick = GetTickCount64()`；`age_tick = now_tick - ts_tick_ms`；若 `now_tick < ts_tick_ms`（系统重启/异常）→ 判无效拒绝；`age_tick > max_age_ms`（默认 800）→ 过期拒绝。
- **辅助墙钟**：header 同时存 `ts_wall_ns`（仅日志/诊断）。为防休眠/时钟跳变导致 tick 与真实时间不一致：若 `wall_age = now_wall_ns - ts_wall_ns` 明显大于 `max_age_ms + 1000ms` → 也拒绝（安全侧）；若 `wall_age < 0`（墙钟被往回拨）→ 不以墙钟判定，仍以 tick 为准并记录 `wall_clock_backward` 诊断；不因墙钟调整而误收旧帧。
- **进程重启**：GetTickCount64 跨进程连续，P1 重启后新帧 tick 正常；旧文件 tick 年龄持续增大 → 自动过期；`publisher_id` 变化，`seq` 重置不影响有效性判断。
- **系统重启**：tick 归零，`now_tick < ts_tick_ms` → 拒绝旧文件；新 P1 写新文件后正常。
- 实现：`latest_frame_io.py` 封装 `now_tick_ms()`（ctypes kernel32.GetTickCount64；非 Windows 测试环境回退 `time.monotonic_ns()//1e6`，但生产目标 Windows）。

### 4.6 P1 主循环风险（写入开销与失败隔离）

- 体量：历史帧 16.8KB × 4.14fps ≈ **69.5 KB/s**；每帧 sha256(16.8KB) 为 C 实现，预计 <0.1ms；主要风险是磁盘/杀毒/`os.replace` 共享冲突导致写阻塞。
- **不把写 I/O 放在主循环**：`share.enabled=true` 时 P1 启动一个**单槽发布线程**（daemon）：
  - `_handle_frame` 在 `buffer.push(frame)` 后调用 `publisher.offer(frame)`：仅加锁把 `pending = frame`、置 event，耗时微秒级；若写线程正在写，直接覆盖 pending 为最新帧（合并丢中间帧，只保最新）。
  - 写线程取 pending → 序列化+写 tmp+replace；失败（`PermissionError`/磁盘错误/路径不可写）捕获所有异常，`publish_errors += 1`、`last_publish_error` 限频日志，继续下一帧；**异常绝不向主循环抛出**。
  - `Observer.close()` 时 `publisher.stop(join_timeout=1s)`；线程 daemon，不阻塞退出。
  - 发布统计写入 `status.json`：`share: {enabled, published_seq, publish_errors, last_publish_ms, last_error}`；不改变现有 detector/events 字段。
- 兼容：`share.enabled=false`（默认）不创建线程、不写文件，P1 与已验收版本行为一致。
- 必测：写失败（只读目录/monkeypatch `os.replace` 抛错）时观察器继续检测/写事件、`publish_errors` 增长；离线假流测发布耗时与帧率影响（不得用离线值冒充真机 4.14fps 结论）。

### 4.7 动态摄像头 IP（复用生产 `_cam_ip_by_mac()`，不复制第二套）

- 现状：生产 `bridge.py:2747-2781` 定义 `CAM_MAC`、`_cam_ip_by_mac()`（ARP 按 MAC，30s 缓存）；唯一调用点 `bridge.py:2895`。P1 `config.json:7` 写死 `192.168.1.8`；P2 `p2_frame_source.py:185-193` 默认写死 `192.168.1.8`（或 `BB8_P2_CAM_HOST`/`BB8_CAM_URL`）。
- 方案：
  1. 新增共享模块 `G:\BB8\vision\cam_discovery.py`：把生产 `bridge.py:2747-2781` 的 `CAM_MAC`、`_cam_mac_ip_cache`、`cam_ip_by_mac()` **原样迁移**（代码逐字搬，不新写第二套逻辑），纯标准库。
  2. 生产 `bridge.py`：删除本地 `2747-2781` 定义，改为 `sys.path.insert(0, r"G:\BB8\vision")`（与 P2 路径同样方式，或在文件顶部已有 sys.path 后加一行）并 `from cam_discovery import cam_ip_by_mac as _cam_ip_by_mac`；`capture_image()` 2895 调用点不变。`G:\BB8\repo` 版不改。
  3. P1：`config.json` 增加 `camera.host: "auto"` 支持（建议实施时把生产配置改为 `"auto"`，保留显式 IP 兼容）；`observer._connect()` 若 host 为 `"auto"` 或空 → 调 `cam_discovery.cam_ip_by_mac()`，返回 None 则本轮连接失败走现有重连/退避（不写死 IP）；`start_observer.ps1:41-44` ping 目标若为 auto 先解析，解析不到则拒绝启动并提示。
  4. P2 不连摄像头，不需要 IP；不再保留 `SourceConfig.host` 的默认 IP 逻辑（共享读取模块不需要 host）。
- 单源保证：全工程仅 `G:\BB8\vision\cam_discovery.py` 一处 ARP/MAC 发现；bridge 与 P1 都 import 它。

### 4.8 其他 `/capture` 调用点

| 调用点 | 现状 | 建议 |
|---|---|---|
| `vision_look()` `bridge.py:2959` | P2 关闭或 P2 无帧时 `/capture` | P2 开启时改为共享帧（无效则有界等待/失败，不 `/capture`）；P2 关闭时保持原样 |
| `vision_watch()` `bridge.py:3064-3083` | 循环 2~4 次 `capture_image()`（间隔 2s），持续 8s | **需保护**：P1 活跃/共享模式下每个采样点读共享最新帧（`read_latest_shared_frame`），无有效帧则跳过；若一帧都取不到返回 `VISION_FAIL_MSG`；不得在 P1 拉流时循环抓 `/capture` |
| `remember_face()` `bridge.py:4581-4590` | `capture_image()` 存脸，再 `vision_look()` 校验；若 P2 开启则校验走共享帧而存储图来自 `/capture`，**两张图可能不同帧且与流冲突** | **需保护**：统一从共享帧取图并保存；P2 开启且无有效帧 → 返回"看不清，等摄像头好了再记"；P2 关闭保持原样 |
| `recognize_face()` `bridge.py:4593-4620` | `capture_image()` 取当前图，直接调 Qwen3-VL 比较 | **需保护**：P2 开启时从共享帧取当前图；无有效帧 → 失败话术；P2 关闭保持原样 |

统一实现建议：新增 `_get_current_frame_for_vision()` 辅助函数（bridge 内）：`P2_LATEST_FRAME` 为真 → 共享帧有界等待；否则 → 原 `capture_image()`。四个调用点全部走它，避免各自为政。注意 `vision_watch` 需要多次采样，共享模式下按间隔重读文件。

### 4.9 首次请求（P1 刚启动、共享帧未生成）

- P2 `vision_look`（及上述统一辅助函数）在 P2 开启时：
  - `deadline = now + BB8_P2_FRAME_WAIT_MS`（默认 **300ms**，配置范围 0–1000ms，可用环境变量 `BB8_P2_FRAME_WAIT_MS` 覆盖）；
  - 循环：读共享文件并校验；有效 → 立即返回使用；无效/缺失/过期 → sleep 20ms 再试；到 deadline → 停止等待，返回 `VISION_FAIL_MSG`（可日志区分 `no_file`/`stale`/`invalid`/`wait_timeout`），**不调用 `/capture`、不建流**。
  - 历史首帧 93–260ms（审查文档 :39-45），300ms 覆盖典型 P1 冷启动；超时也不无界等待。
  - 后续请求：若缓存有效直接使用（0 等待）；若 P1 暂停/断流超过 800ms → 最多等 300ms → 失败。总延迟有界 ≤ `max_age_ms` 判定 + 等待 300ms + VL 6s 超时。
- P1 启动侧：`setup()` 拿锁后写 `status.json state="starting"`（可选但建议），首帧 `_handle_frame` 后发布器写 `latest_frame.bin` 并把状态置 `running`。

---

## 5. 精确到文件的修改清单与改动边界（实施阶段，本轮不执行）

### 5.1 允许修改/新增的文件

| # | 文件 | 类型 | 具体改动 | 边界 |
|---|---|---|---|---|
| 1 | `G:\BB8\vision\latest_frame_io.py` | 新增 | 共享帧格式常量、`pack_frame()`/`read_latest_frame()`/`now_tick_ms()`/原子写（tmp+replace+重试）、校验 | 纯标准库；不 import P1/P2 业务模块；不连网 |
| 2 | `G:\BB8\vision\cam_discovery.py` | 新增 | 从生产 `bridge.py:2747-2781` 原样迁移 `CAM_MAC/_cam_mac_ip_cache/cam_ip_by_mac()` | 逐字迁移，不新增第二套逻辑 |
| 3 | `G:\BB8\vision\observer\observer.py` | 修改 | ①`_handle_frame` 在 `buffer.push(frame)` 后调用 `publisher.offer(frame)`；②`setup()` 拿锁后写 `starting` 状态/心跳；③`_connect()` 支持 `host=="auto"` 调 `cam_discovery`；④`close()` 停发布线程；⑤`status` 增加 `share` 统计 | 不改 `_run_stream` 重连/检测/事件/锁逻辑；`share.enabled=false` 时零行为变化 |
| 4 | `G:\BB8\vision\observer\config.py` + `config.json` | 修改 | 新增 `share.enabled`（默认 `false`）、`share.latest_frame_file`（默认 `G:/BB8/data/vision/latest_frame.bin`）、`camera.host` 支持 `"auto"`；校验路径/范围 | 默认值保持关闭；不改其他配置默认值 |
| 5 | `G:\BB8\vision\observer\frame_publisher.py` | 新增 | 单槽后台发布线程（offer/写文件/重试/统计/stop） | 只写共享文件；异常隔离；daemon |
| 6 | `G:\BB8\vision\start_observer.ps1` | 修改（可选，需批准） | `host=="auto"` 时解析后再 ping；解析失败拒绝启动 | 不改启停闸门语义；不改 `enabled=false` 默认 |
| 7 | `G:\openmuse\xiaozhi-server\bridge\bridge.py` | 修改（唯一生产 Bridge 代码） | ①顶部加 `G:\BB8\vision` 到 `sys.path`，删除本地 `_cam_ip_by_mac` 改 import `cam_discovery`；②`vision_look` P2 块（2934-2956）改为共享帧有界读取（`p2_shared_frame`/`latest_frame_io`），不再调用 `p2_frame_source.get_global().get()`；③统一 `_get_current_frame_for_vision()` 并替换 2959、3077、4582、4597 四处 `capture_image()` 在 P2 开启时的分支；④新增 `BB8_P2_FRAME_WAIT_MS` 常量；⑤P2 开启时任何路径不落 `/capture` | 不改 `vision_observe/build_vision_context/attach_vision_context`、工具定义、路由、Qwen3-VL 非流式 payload、其他业务逻辑；P2 关闭时逐行行为不变；`capture_image()` 函数本身保留供 P2 关闭路径用 |
| 8 | `G:\BB8\vision_p2\p2_frame_source.py`（或新增 `p2_shared_source.py` 并改 bridge import） | 修改 | 生产路径改为只读共享文件 + 可选 status 读取；**删除/停用 `_Client` MJPEG 采集、`_Mutex`、`FrameStore` 的流路径**；保留共享读取校验/诊断 | 不连接摄像头、不创建 socket、不打开互斥体；不再需要 `Local\BB8VisionObserverP1` |
| 9 | `G:\BB8\vision_p2\p2_vision.py` | **不改** | Qwen3-VL 非流式调用、prompt、payload、timeout 全部不变 | — |
| 10 | `G:\BB8\vision\tests\*`、`G:\BB8\vision_p2\tests\*` | 修改/新增 | 见第 7 节测试 | 保留现有 53 + 15 项并适配 |
| 11 | `G:\robot24\guard\guard-robot24.ps1` | 可选，需单独批准 | 仅当显式开关启用时增加 P1 失联拉起分支（退避+最大次数） | 默认关闭；不改现有 bridge/端口守护逻辑；不加入 Boot 自启 |
| 12 | `G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1` | 可选，需单独批准 | 仅用于持久化 `BB8_P2_LATEST_FRAME` 等环境变量；最小方案可先不改，由操作者手动设置 | 不改密钥/模型/其他环境变量 |

### 5.2 明确禁止修改

- `G:\BB8\repo\**`（尤其 `repo/bridge/bridge.py`）：非运行版本、旧快照、脏工作树。
- `G:\BB8\vision\observer\detector.py`、`events.py`、`instance.py`、`mjpeg.py`、`replay.py`、`supervisor.py`（除配置/observer 明确改动外不碰）；P1 已验收的 D1–D7/Review3 行为不改。
- Qwen3-VL 请求协议（endpoint/model/messages/max_tokens/非流式）不改。
- 密钥、用户数据、设备配置、固件、`config.json` 的 `enabled=false` 默认值不改。
- `capture_image()`、`_fetch_jpeg_tolerant()` 原有实现不改（仅调用点按 P2 开关分流）。

---

## 6. 兼容性、回滚与数据保护

### 6.1 兼容性

- **P2 关闭（默认）**：`BB8_P2_LATEST_FRAME` 默认 `"0"` → bridge 不 import P2/共享帧，不启用新路径；`vision_look`、`vision_watch`、face 路径与现状一致；`capture_image()` 保留。
- **P1 `share.enabled=false`（默认）**：不创建发布线程、不写 `latest_frame.bin`、status 不多写文件；P1 现有 53 项测试与 D1–D7/Review3 行为不变；`enabled=false` 默认闸门不变。
- **同时开启**：P1 采集+发布；P2 读共享文件；摄像头只有 P1 一条 `:81/stream`；P2 不建立 `/capture`/`:81` 连接。
- **P1 重启/崩溃**：共享文件最多保留最后有效帧，超过 `max_age_ms` 被拒绝；P1 重启后 `publisher_id` 变化、`seq` 重置不影响读取；新首帧前 P2 有界等待 300ms 后失败。
- **P2/bridge 重启**：无状态，重新读文件即可；不影响 P1。
- **Python 3.11/3.12**：`latest_frame_io.py`、`cam_discovery.py`、publisher 全为纯标准库（ctypes/json/struct/hashlib/os/threading），在 bridge 的 `.venv2` py3.11 与系统 py3.12 均可运行；测试双版本。

### 6.2 回滚

1. 关闭开关：`BB8_P2_LATEST_FRAME=0`（bridge 回到原 `/capture` 链路）；P1 `share.enabled=false`（不写共享文件）。
2. 代码回滚：`bridge.py` 恢复修改前备份（实施前保存 `bridge.py.pre_p2_review5_<日期>` 并记录 SHA-256）；P1 恢复 `vision_backup_pre_review5_<日期>` 或按文件回退新增模块；P2 恢复 git HEAD（当前 `982939267f62…`）。
3. 清理：删除 `G:\BB8\data\vision\latest_frame.bin` 及 `latest_frame.bin.tmp.*`；不影响 `events.jsonl`/`evidence/`/`status.json`。
4. 重启 bridge 需单独批准（生产服务当前运行中 PID 9380）；回滚不需要动摄像头/固件/配置密钥。

### 6.3 数据保护

- `latest_frame.bin` 是摄像头画面（可能含人脸/环境），与现有 `evidence/*.jpg` 同目录同级敏感度：沿用 `G:\BB8\data\vision` 目录权限；不写 C 盘、不外传、不写日志字节；`share.latest_frame_file` 只允许配置在 `G:\BB8\data\vision` 下（config 校验）。
- 共享文件大小上限 = `camera.max_frame_bytes` + header（默认 256KB+~512B）；P1 发布前检查 `len(jpeg) <= max_frame_bytes`，超限不发布（`publish_errors`）。
- 不覆盖/不修改现有 `events.jsonl`、`evidence/`、`status.json`（仅追加 `share` 字段，保持原字段兼容）；不触碰 `observer.lock`/互斥体语义。
- 文件残留清理只删 `latest_frame.bin.tmp.*`（P1 启动时），不删其它文件。

---

## 7. 测试方案与验收清单

### 7.1 离线测试（实施后执行；本轮不执行）

**A. 共享帧格式/原子性（`latest_frame_io`）**
1. `pack/read` 往返：字段（version/seq/ts_tick/ts_wall/valid/jpeg_len/sha256）逐项一致；
2. 文件截断/缺尾/错 magic/版本不符/`jpeg_len` 不符/sha256 不符 → `read` 返回 `None` + 原因；
3. `valid=false` → 拒绝；
4. 原子写：写 tmp 后未 replace 时读者看到旧文件；replace 后看到新文件；tmp 残留不干扰；
5. 并发：1 写线程 + 4 读线程 10 秒无异常、无半帧、读者只拿到完整有效帧；
6. 模拟读者持有目标文件时 `os.replace` `PermissionError`：写端有限重试、保留旧文件、`publish_errors` 增长、不抛到主循环；
7. 过期/时钟：`now_tick - ts_tick > max_age_ms` 拒绝；`now_tick < ts_tick`（模拟重启）拒绝；墙钟前后跳不影响 tick 判定（辅助墙钟只做安全拒绝）；
8. `publisher_id` 变化 + `seq` 重置（模拟 P1 重启）后新帧仍被接受、旧帧过期拒绝。

**B. P1 发布器**
9. `share.enabled=false`：不创建线程、不产生文件、原有 53 项行为不变；
10. `share.enabled=true`：假流帧 → `latest_frame.bin` 内容与 `Frame` 一致（seq/ts/sha256）；
11. 解码失败（坏 JPEG）→ 发布 `valid:false`，不发布旧帧；观察器 `decode_errors` 计数/退出逻辑不变；
12. 写失败（只读目录/monkeypatch replace/open 抛错）→ 观察器继续处理后续帧、检测/事件正常、`publish_errors` 增加；
13. 发布耗时测量：假流 4.14fps 等效节奏下 `offer()` 主循环耗时、写线程单帧耗时、P1 实际处理帧率（离线值，不能冒充真机）。

**C. P2 共享读取与回退闸门**
14. P1 活跃（共享文件有效）→ `vision_look` 使用共享帧，payload 与 `p2_vision` 非流式一致；
15. 共享文件缺失/过期/损坏/`valid=false` → 有界等待 300ms 后返回失败话术；**monkeypatch `capture_image` 断言调用次数 0、`socket.create_connection` 调用次数 0**；
16. P1 刚启动（先无文件，100ms 后出现有效帧）→ 在等待窗口内成功读取，不 `/capture`；
17. P1 未运行（无文件）→ 按最终策略：P2 开启时失败话术、不 `/capture`（需用户批准该策略）；
18. P2 关闭（默认）→ `vision_look`/`vision_watch`/face 路径仍走 `capture_image()`，与原行为一致；
19. `vision_watch` 共享模式：间隔采样读取共享帧，不调用 `/capture`；`remember_face`/`recognize_face` 共享模式使用同一帧来源；
20. 互斥体：P2 不再打开/等待/持有 `Local\BB8VisionObserverP1`（测试断言 P2 代码路径不调用 OpenMutex/CreateMutex/WaitForSingleObject）；真实 Windows 测试保留 P1/P2 互斥体生命周期回归（P2 现有 4 项互斥体测试如保留旧模块需说明，或随旧采集器一起移除）。

**D. 集成/回归**
21. 离线假 MJPEG 服务器（127.0.0.1）只接受 1 条连接：P1（真实 observer 代码 + 假流配置）拉流并发布；P2 读取同一文件并调用 mock VL；断言服务器 `connections == 1`、P2 侧无 socket 连接；共享帧 JPEG 字节与 P1 收到的帧一致（按 seq/哈希）；
22. P1 53 项测试全部回归；P2 原 15 项（或改造后等价项）全部回归；Python 3.11.16 与 3.12.10 双版本运行并保存原始 UTF-8 输出；
23. 动态 IP：`cam_discovery` 单元测试（mock `arp -a` 输出）与 bridge/P1 共用同一函数；P1 `host="auto"` 解析成功/失败路径测试（不实际 ARP 外网）。

### 7.2 真机验收（电源稳定性门禁通过前禁止执行）

**前置门禁**：摄像头+主控供电稳定性验收通过（历史上拉流 20 分钟双掉线，共享 5V 掉压未验收；必须现场先过 30 分钟稳定门禁）。本轮/下一阶段实施完成后按以下清单现场验收，历史数据不能当本轮结论：

1. **单连接**：启动 P1（`enabled=true, share.enabled=true`），确认 `status.json` 正常；用另一客户端/浏览器尝试打开 `:81/stream` 应失败（证明单客户端且 P1 占流）；bridge 开 `BB8_P2_LATEST_FRAME=1`，用 `netstat`/日志确认 bridge 未新建 `:81` 或 `/capture` 连接（摄像头连接数保持 1）。
2. **同帧验证**：提问触发 `vision_look`，日志打印 `seq/ts_tick/age_ms`；与 P1 `status.json`/发布统计对齐，确认 P2 用的是 P1 发布的同一 `seq` 帧，不是独立缓存。
3. **失效门禁**：P1 运行中手动删除/改坏/让 `latest_frame.bin` 过期 → 提问返回失败话术，bridge 日志无 `/capture`、无新 `:81` 连接；P1 停止后同样按最终策略验证（不 `/capture`）。
4. **P1 崩溃恢复**：强杀 P1 → P2 在 800ms 后拒绝旧帧并失败；按常驻策略（若启用）观察 guard 退避拉起/人工重启；P1 重启后首帧恢复、`seq` 重置不误判。
5. **首次请求**：P1 刚启动立即提问，测有界等待（≤300ms）成功或失败行为，无长阻塞。
6. **耗时分解实测**（至少 20 轮，记录 avg/p90，区分各阶段）：提问→P1 帧龄（`ts_tick`/`age_ms`）、base64/图像上传、Qwen3-VL 完整响应（非流式，读 `usage`）、Brain 生成、小智 TTS 首音（现有日志「发送第一段语音」需补时间戳或压测脚本 `first_audio_received`）；1.5s 目标以实测判定，不能用历史 1526ms 代替。
7. **帧率/资源影响**：开/关 `share.enabled` 各 10 分钟，比较 P1 `fps_recent`、帧间隔、CPU、RSS、`publish_errors`、`last_publish_ms`；确认 4.14fps 不明显下降、不出现持续发布失败。
8. **摄像头 IP 漂移**：模拟/实际 DHCP 变更后 `_cam_ip_by_mac()` 发现新 IP，P1/bridge 都能连上新地址（需现场条件）。
9. **断电/重启**：断电重启后旧 `latest_frame.bin` 被 tick 归零拒绝，新 P1 首帧恢复；确认不误用旧画面。
10. **长期稳定性**：至少 30 分钟（最好与供电门禁同窗口）观察 P1/bridge 无崩溃、无泄漏、无第二条连接。

---

## 8. 未确认事项与需要用户决策的事项

| # | 事项 | 现状/风险 | 需要决策 |
|---|---|---|---|
| 1 | 生产 Bridge 基线口径 | 任务书写 `G:\BB8\repo`，实际运行是 `G:\openmuse\xiaozhi-server\bridge\bridge.py`（启动脚本+运行进程 PID 9380 证据）；repo 是旧快照且脏 | 确认唯一可改生产文件 = `G:\openmuse\xiaozhi-server\bridge\bridge.py`，repo 禁止修改 |
| 2 | P1 是否解冻修改 | 目标架构必须让 P1 发布共享帧/写 starting 状态/支持 auto IP；当前 P1 已验收冻结 | 批准 P1 最小增量修改（清单 §5.1 第 3/4/5/6 项） |
| 3 | P1 常驻策略 | 当前仅手动脚本，无服务/任务；guard 只守 bridge | 确认默认手动编排；是否批准可选 guard 分支（默认关闭）；是否禁止开机自启（建议禁止） |
| 4 | P2 开启时是否全面禁 `/capture`（含 P1 未运行） | 建议全面禁，消除启动竞态；若允许 P1 未运行时兜底需更复杂活跃检测且仍有竞态 | 明确批准策略（建议：P2 开启即禁 `/capture`；P2 关闭保持原链路） |
| 5 | 其他 `/capture` 调用点 | `vision_watch`/`remember_face`/`recognize_face` 在 P1 活跃时会抢摄像头；face 还可能出现存储帧与校验帧不一致 | 确认全部走统一 `_get_current_frame_for_vision()`（P2 开启用共享帧/失败，关闭保持原样） |
| 6 | 共享文件路径/保留 | 建议 `G:\BB8\data\vision\latest_frame.bin`，仅保留最新一帧，不清理旧证据 | 确认路径、权限、是否允许该目录写入摄像头画面；确认 P1 退出后残留文件由帧龄拒绝而非删除 |
| 7 | 是否允许修改 `start_bridge.ps1` | 最小方案可不改（由操作者设置环境变量）；持久化需改脚本 | 确认是否允许改启动脚本；若不允许，`BB8_P2_LATEST_FRAME=1` 需手动设置 |
| 8 | 是否允许修改 guard 脚本 | 仅常驻方案需要，默认关闭 | 单独批准；不批准则 P1 仅手动启停 |
| 9 | 电源门禁与真机状态 | 历史供电掉压未验收；本轮未连摄像头 | 先完成供电稳定性门禁，再批准真机验收；当前不得连接摄像头/启动观察器 |
| 10 | 1.5s 目标 | 历史帧龄 163ms+VL 1363ms≈1526ms（p90 2968ms），TTS 首音未测；生产 VL 非流式 | 确认是否接受非流式下 1.5s 仅为目标；是否为 TTS 首音加时间戳埋点（需改小智服务代码，另批准） |
| 11 | 互斥体探测替代确认 | 本方案不探测互斥体；若审查方坚持需要探测，需接受 P1 启动竞态或改 P1 启动重试 | 确认接受"不探测互斥体 + P2 开启禁 `/capture`" |
| 12 | 共享帧读取与 `os.replace` Windows 共享冲突 | Python `open` 默认不共享 delete；已设计重试+保留旧帧；是否需改用 `CreateFileW(FILE_SHARE_DELETE)` 取决于实测冲突频率 | 实施后离线压测决定；当前不预改 |
| 13 | P1 发布线程是否可接受 | 新增 daemon 单槽写线程（仅 share.enabled=true）；是否允许 P1 出现新线程需批准 | 与 P1 解冻一并批准 |

---

## 9. 明确结论：是否具备进入代码实施阶段的条件

**暂不具备直接进入代码实施的条件（方案已就绪，但门禁未批）。**

- 技术方案已闭环：唯一采集器（P1）、共享文件格式、跨进程单调帧龄、互斥体不探测、无 `/capture` 竞态策略、IP 单源、P1 主循环隔离、测试与回滚均已明确。
- 进入实施前必须获得用户/审查方对 §8 第 1–5、7、9、11 项的明确批准（尤其：确认生产基线为 openmuse 版、解冻并允许修改 P1、批准 P2 开启即禁 `/capture`、批准 P1 默认手动常驻策略）；任何一项未批准都不得动手。
- 当前硬约束继续生效：不连摄像头、不启动 P1/P2、不部署、不刷固件、不改生产 Bridge/配置/密钥、不 commit/push/merge/PR；电源稳定性门禁未通过前禁止任何真机验收。

（本报告为唯一新增文件；未修改任何代码/配置/固件/生产 Bridge。）

---

## 附录：原始核查输出摘要（本轮只读命令，逐字摘录关键行）

### A. start_bridge.ps1 实际启动行

```
43: $py = "G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe"
46: Start-Process -FilePath $py -ArgumentList "bridge.py" -WorkingDirectory "G:\openmuse\xiaozhi-server\bridge" -RedirectStandardOutput $log -RedirectStandardError $err -WindowStyle Hidden
47: Start-Process -FilePath $py -ArgumentList "bb8_context.py" -WorkingDirectory "G:\openmuse\xiaozhi-server\bridge" ...
```

### B. 运行中进程（Win32_Process 查询，节选）

```
PID=9380 Name=python311-venv.exe Exe=G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe Cmd="G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe" bridge.py
PID=3120 Name=python311-venv.exe Exe=G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe Cmd="G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe" bb8_context.py
（无 observer.run_observer 进程）
```

### C. repo 状态

```
branch=fix/autonomous-planning-acceptance
HEAD=e946cbc89f714e49c6ed82c0d107432fc524bae5 feat(planning): add autonomous goal-planning loop over existing Task Engine
 M bridge/bridge.py
 bridge/bridge.py | 864 +++++++++++++++++++++++++++++++++++++++++++++++++++----
 1 file changed, 805 insertions(+), 59 deletions(-)
```

### D. P1/P2 状态与清单

```
P2: branch=master HEAD=982939267f62d1c436c5fd7d6584bf0da1fdb5d1 dirty=0 MANIFEST sha256=73312a7200194dd342c97c81eca2edbdbecff46333b9e19c3865f48a156d1d19
P1: .git exists=False MANIFEST sha256=ef6b49cfcf58f1eaafe01b8190e26c001dd770c3f0a892c77b877a583e7e90bb enabled=False file_count=52（MANIFEST 21/21 OK）
status.json exists=False
```

### E. 计划任务（与 P1 无关）

```
BB8-Xiaozhi-Guard      State=Ready Trigger=TimeTrigger Action=wscript.exe G:\robot24\guard\run-guard-hidden.vbs
BB8-Xiaozhi-Guard-Boot State=Ready Trigger=BootTrigger Action=wscript.exe G:\robot24\guard\run-guard-hidden.vbs
guard-robot24.ps1:53 $bridgeScript = 'G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1'
guard-robot24.ps1:59 GuardLog 'DOWN: 8900 (bridge) - launching start_bridge.ps1'
（guard 脚本中无 observer/vision_p2/BB8VISION/BB8_P2 命中）
```

### F. P1/P2 关键调用行（只读摘录）

```
P1 mjpeg.py:127 def open / :199 def read_frame
P1 observer.py:162 _run_stream / :241 _handle_frame / :256 self.buffer.push(frame) / :290 _connect / :318 _write_status
P1 instance.py:26 MUTEX_NAME="Local\\BB8VisionObserverP1" / :73 CreateMutexW(None, True, self.name) / :82-94 release
P2 p2_frame_source.py:26 MUTEX_NAME / :90 CreateMutexW(None, False, self.name) / :94 WaitForSingleObject / :385 acquire / :437 release_owned
P2 p2_frame_source.py:207-238 FrameStore / :341-462 FrameSource / :426-431 max_attempts 判定
bridge.py:2750-2781 _cam_ip_by_mac / :2895 调用 / :2926 vision_look / :2934-2956 P2 分支 / :2959 capture_image
bridge.py:3077 vision_watch / :4582 remember_face / :4597 recognize_face 的 capture_image 调用
```

---

## 10. Review5.1 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_1_ARCHITECTURE_GAPS_2026-12-16.md`。对本文档的修订/取代：

1. **帧有效性（修订 §4.5、§4.3）**：`GetTickCount64` 不能单独识别系统重启（反例：旧周期 uptime=1000ms 写帧、重启后新 uptime=1500ms 会被误判 500ms 新鲜）。共享帧头新增 `boot_id`（`NtQuerySystemInformation(SystemBootEnvironmentInformation=90)` 的 `BootIdentifier` GUID），P1/P2 同源读取并精确比对；不匹配/缺失/查询失败 → 无条件拒绝（fail closed），不退化到仅 tick。Boot ID API/跨重启行为列为**待测试**。
2. **统一视觉入口（修订 §4.4、§4.8、§4.9）**：新增只读、无所有权语义的 Windows 手动复位命名事件 `Local\BB8VisionCollectorActive` 作为 P1 活跃信号（`OpenEventW+WaitForSingleObject(0)+CloseHandle`，不探测互斥体、不取得锁）。**P1 活跃时**：`vision_look`、`vision_watch`、`remember_face`、`recognize_face` 全部必须读 P1 共享帧，`BB8_P2_LATEST_FRAME` 不再决定帧源；无有效帧有界等待 300ms 后失败，**不 `/capture`**。**P1 不活跃时**：`BB8_P2_LATEST_FRAME=0` 保留原 `/capture` 兼容行为；`=1` 为失败行为、不 `/capture`、不建流。
3. **开关拆分（修订 §4.1、§5.1）**：P1 配置新增两个独立默认关闭开关——`share.enabled`（共享帧发布，默认 `false`）与 `camera.dynamic_ip`（P1 动态 IP 发现，默认 `false`，开启时用共享 `cam_discovery.cam_ip_by_mac()`，失败走重连、不落回写死 IP）；两者互不隐含。`BB8_P2_LATEST_FRAME` 重定义为"P1 不活跃时的回退策略开关"（默认 `"0"`）。
4. **四状态矩阵（新增）**：
   - P1 关 / P2 关：无观察器；视觉入口原 `/capture`；无 `:81/stream`；无共享帧。
   - P1 开 / P2 关：P1 独占唯一 `:81/stream`；P1 活跃 → 全部视觉入口读共享帧（不受 P2 开关影响）；`share.enabled=false` 或无有效帧 → 有界等待后失败；不 `/capture`。
   - P1 关 / P2 开：P1 未运行 → 有界等待后失败；**不 `/capture`、不建流、不建第二采集器**（无任何摄像头连接）。
   - P1 开 / P2 开：同 P1 开/P2 关，全部读共享帧；帧无效/过期/Boot ID 不符 → 失败；不 `/capture`。
5. **协议复核（修订 §4.3）**：`os.replace` 与 Windows 读者共享冲突（Python `open` 不带 `FILE_SHARE_DELETE` 可能 `PermissionError`）、发布线程异常隔离、P1 退出清理、命名事件语义、`os.replace` 原子性均标注**待测试**，不得写成已验证；P1 崩溃由活跃事件消失立即拒绝（不依赖等 800ms）。
6. **人脸一致性（修订 §4.8）**：`remember_face` 只取帧一次，同一 JPEG 既保存又送 VL 校验（禁止调用会再次取帧的 `vision_look()`）；`recognize_face` 只取帧一次，同一 JPEG 作为当前图送模型；两入口都走统一 `_acquire_vision_frame()`。
7. **测试矩阵（修订 §7）**：按静态审查 / 离线测试 / Windows 真实 API 测试 / 真机测试四类重列（详见 Review5.1 §7）；跨重启 Boot ID 拒绝的真实重启验证、命名事件语义、`os.replace` 并发共享冲突均列为 Windows 真实 API/系统级待测；离线测试不替代真机结论；电源稳定性门禁通过前禁止真机测试。
8. **新增/修订决策项（修订 §8、§9）**：`share.enabled=false` 时 P1 活跃事件是否允许存在（推荐允许，作为源仲裁基座）、`BB8_P2_LATEST_FRAME` 新语义、P1 活跃且 share=false 时视觉入口失败、同开机内 P1 重启旧实例帧是否接受、优雅退出是否删除 `latest_frame.bin`、是否允许改生产 `bridge.py`/解冻 P1/改 `start_bridge.ps1` 与 guard——均待用户批准。
9. **本轮状态**：Review5.1 仅修订文档，未改任何代码/配置/固件/生产 Bridge，未运行测试；不宣布实施门禁通过。

---

## 11. Review5.2 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_2_EVENT_LIFECYCLE_RACE_2026-12-16.md`。对 §10/Review5.1 的事件生命周期修订：

1. **启动顺序**：P1 先成功取得原有单实例锁（`observer.lock` + `Local\BB8VisionObserverP1` 互斥体，`observer.py:101-105`、`instance.py:69-94`），**再** `CreateEventW` + `SetEvent`，写 status(starting/pid/proc_start_filetime) 后，才连接摄像头（`observer.py:290-302`）。锁失败的第二实例在触碰事件前退出；事件在摄像头连接前置位。
2. **同名事件**：`CreateEventW` 返回 `ERROR_ALREADY_EXISTS` 时由持锁 P1 接管现有对象并 `SetEvent`（`event_adopted=true`）；`CreateEventW` 失败 → 释放锁、启动失败、不连摄像头。禁止未持锁进程 Create/Open/Set/Reset；Bridge 仅以 `SYNCHRONIZE` 打开且不调用 Set/Reset。
3. **清理权/顺序**：仅 `event_owned=True` 的 P1 可 `ResetEvent`；`Observer.close()` 顺序 = disconnect → 停发布线程 → `ResetEvent`+`CloseHandle` → status stopped → `InstanceLock.release()`；Reset 必须在释放互斥体之前。
4. **崩溃/重启竞态**：Bridge 可能持 `OpenEventW` 句柄使事件对象在 P1 崩溃后仍存活且 signaled，不能声称事件随进程退出消失。`status.json` 与共享帧头新增 `pid` + `proc_start_filetime`；活跃判定 = 事件 signaled + 进程存活 + 创建时间匹配；帧校验增加 `publisher_dead`/`publisher_reused`，旧帧立即拒绝；`UNKNOWN` fail-safe 按 ACTIVE；不缓存事件句柄。
5. **四状态矩阵/生命周期图/异常路径/测试矩阵**：增加 P1 崩溃但句柄保活、P1 启动中、P1 启动前窗口等异常行；新增 W3/W5/W6/W7/W8/W10/W11/W12/W13/W14、O2–O9、R13–R15；明确区分 Windows 文档语义 / 设计推导 / 必须实测（Review5.2 §7）。
6. **本轮状态**：Review5.2 仅修订文档，未改任何代码/配置/固件/生产 Bridge，未运行测试；不宣布实施门禁通过。

---

## 12. Review5.3 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_3_PROCESS_LIVENESS_AND_STARTUP_RACE_2026-12-16.md`。对 §10/§11 的修订/取代：

1. **OpenEventW 失败**：仅 `GetLastError()==ERROR_FILE_NOT_FOUND(2)` → INACTIVE；`ERROR_ACCESS_DENIED(5)`/其他 → UNKNOWN 按 ACTIVE fail-safe，不 `/capture`，记录错误码。
2. **OpenProcess 失败**：仅明确进程不存在错误码（文档语义 87，需 W8 实测）→ INACTIVE/publisher_dead；5/其他 → UNKNOWN（活跃 ACTIVE fail-safe；帧 `publisher_unverified` 拒绝），不 `/capture`。
3. **进程存活**：`GetProcessTimes` 仅身份匹配；`OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE)` + `WaitForSingleObject(handle,0)`：TIMEOUT 存活、OBJECT_0 已终止、FAILED UNKNOWN；读帧期间保持句柄、读后复核，拒绝 `publisher_exited_during_read`。
4. **启动顺序**：摄像头闸门 → InstanceLock → 写 status.json 新身份(state=starting,pid,proc_start_filetime,boot_id) → CreateEventW(initial signaled)/接管+SetEvent → 连接摄像头 → 释放闸门；失败清理顺序见 Review5.3 §5.3；旧 status 残留不再形成"新事件+旧身份"窗口。
5. **启动前窗口确定性方案**：新增命名互斥体 `Local\BB8CameraGate`；P1 启动最早拿闸门直到首次连接摄像头完成；Bridge 所有 `/capture` 路径先拿闸门（200ms 超时）再复核活跃，活跃跳过、非活跃才持闸抓图；两侧串行化，启动前窗口内也不会与 `/capture` 重叠。代价/风险/备选见 Review5.3 §6（需批准新增互斥体与修改所有 `/capture` 调用点）。
6. **矩阵/异常/测试**：四状态矩阵增加启动中/权限拒绝/闸门 abandoned/旧 status 残留；异常路径 E1–E22；测试矩阵 W1–W15、O1–O13、R16–R18；文档语义/设计推导/必须实测分类更新（均未执行测试）。
7. **本轮状态**：Review5.3 仅修订文档，未改任何代码/配置/固件/生产 Bridge，未运行测试；不宣布实施门禁通过。

---

## 13. Review5.4 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md`。对 §11/§12 的进一步修订：

1. **OpenProcess 87**：删除"87=进程不存在"依据；W8 实测前所有 OpenProcess NULL（含 87/5/其他）→ UNKNOWN：活跃 ACTIVE fail-safe（不 `/capture`）；帧 `publisher_unverified` 拒绝；W8 目标 Windows 实测有效/已退出/不存在/PID 0/4/受保护/受限 token 后才允许白名单。
2. **Local\ Session 隔离**：单实例互斥体、活跃事件、摄像头闸门都受 Session 命名空间限制；P1 与生产 Bridge 必须同 Session；P1 `status.json`/共享帧头记录 `session_id`（`ProcessIdToSessionId`），Bridge 启动与每次读取核对；不一致 fail closed；无法保证则需 `Global\`+SDDL ACL（需权限与实测，另批）。
3. **互斥体线程所有权**：P1 主线程、Bridge 请求线程各自同线程 acquire/connect/capture/release；禁止线程池/异步转交；权限 `MUTEX_MODIFY_STATE|SYNCHRONIZE`；`ReleaseMutex` 失败必须记录/失败处理。
4. **WAIT_ABANDONED**：不视为可继续；P1 启动失败不连流；Bridge 本次失败 + `gate_degraded=True` 后续 `/capture` 全部失败直到重启/人工恢复；两侧同线程释放；线程终止≠进程退出。
5. **共享帧单快照**：一次 `open`+完整 `read` 同一 bytes 解析 header/JPEG/长度/sha256；禁止二次打开；`status.json` 同样。
6. **失败清理顺序**：状态/事件清理 → `InstanceLock.release` → 摄像头闸门 `ReleaseMutex`（同线程）；正常成功/关闭顺序不变。
7. **矩阵/异常/测试**：E23–E34、W8/W16–W22；全部 Windows 行为仍 **[必须实测]**，本轮未执行。
8. **本轮状态**：Review5.4 仅修订文档，未改任何代码/配置/固件/生产 Bridge，未运行测试；不宣布实施门禁通过。

---

## 14. Review5.5 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md`：

1. **跨进程持久故障标记**：`G:\BB8\data\vision\CAMERA_FAULT` 存在即故障；`O_CREAT|O_EXCL` 原子创建；内容仅诊断，空/半写/损坏仍故障；跨进程/跨重启持久；仅受控恢复删除；不依赖 CameraGate/Mutex 保护（无循环依赖）。
2. **WAIT_ABANDONED**：持 gate 先建/确认标记；成功可释放；失败/UNKNOWN 不释放 gate、不访问相机、terminal fail-closed；`gate_degraded` 进程内变量不足。
3. **每次取得 CameraGate 后、相机操作前重读**：CLEAR 才允许；FAULT 拒绝并释放；UNKNOWN 拒绝且不释放；禁止缓存进程内状态。
4. **恢复**：停 P1 与 Bridge（或维护态）、验证本机到摄像头 :80/:81 无 ESTABLISHED、持 CameraGate、显式删除并验证、审计；条件不满足拒绝；故障不因释放/退出/重启自动清除。
5. **check-then-act 证明**：合法故障写入仅发生在 abandoned 的 gate 持有者、且写完才释放；否则持有不释放；因此持有 gate 读到 CLEAR 后无合法新故障写入；外部同权限删除属信任边界。
6. **未解决**：持久存储完全不可用且进程最终退出/重启时无法保证；同权限删除/ACL、摄像头侧资源不可枚举、文件单点；不得宣称绝对保证。
7. E35–E51/W23–W30/O15–O25/R19 补充；全部 Windows 行为仍 **[必须实测]**，本轮未执行。
8. **本轮状态**：Review5.5 仅修订文档，未改任何代码/配置/固件/生产 Bridge，未运行测试；不宣布实施门禁通过。

---

## 15. Review5.5.1 实施计划同步摘要（2026-12-17，冲突处以 Review5.5 §14 为准）

1. **D1 安全边界/门禁**：`CAMERA_FAULT` 创建失败、gate 持有者退出/强杀/系统重启后，若标记未持久化，**不保证**跨重启 fail-closed（SL-1）；实施门禁 G1 要求故障存储可靠性经 W23/W24/W26/W28 实测 + 启动存储预检 + 异常时停机/物理断开；不得宣称跨重启保证。
2. **D2 恢复 Session**：恢复脚本必须 `ProcessIdToSessionId` 核验自身、marker `session_id`、P1 `status.json.session_id`、Bridge `bridge_session_id` 一致；不一致/缺失/不可确认 → 拒绝恢复、标记保留；不改为 Global Mutex。
3. **D3 两阶段恢复**：新增 `CAMERA_RECOVERY_PENDING`；启动检查 fault 或 pending 任一存在即禁止相机；恢复顺序为创建 pending → 删除 fault → 验证 → 删除 pending → 验证；删除后校验失败/崩溃/重启都不 CLEAR；测试 O26/O27/W32/W28。
4. **D4 TCP 状态**：恢复不得只查 ESTABLISHED；允许仅 `Closed/DeleteTCB/TimeWait`，拒绝 `Established/SynSent/SynReceived/FinWait1/2/CloseWait/Closing/LastAck/Bound/Listen`（远端过滤下）；状态名/行为以目标 Windows 实测 W33 为准。
5. **D5 P1 身份**：覆盖 `python -m observer.run_observer` 与 `python run_observer.py` 两种支持形式；结合 ExecutablePath/进程创建时间/status/ Session，不能只靠字符串；不确定即拒绝恢复；测试 W34/W31。
6. **D6 强制层**：门禁必须放进 `capture_image()`（覆盖 bridge 4 个调用点及未来）与 P1 `_connect()`（覆盖启动/重连）内部；共享帧读取也检查 fault/pending；仅改调用点不算闭环；测试 O29/W35。
7. **D7 已有流语义**：故障标记只禁止新访问，不终止已有 P1 `:81/stream`/在途 `/capture`；不宣称零摄像头访问；恢复需停 P1/Bridge 并确认所有非终态 TCP 消失；测试 R20/W24。
8. **状态机/异常/测试**：Review5.5 §14 的状态机、E52–E61、O26–O29、W31–W35、R20 为新增基线；旧 E1–E51/W1–W30 仍有效。
9. **本轮状态**：仅修订文档；未改代码/配置/固件/生产 Bridge，未启动/连接/部署，未运行测试；不宣布实施门禁通过。
