# BB-8 P2 安全修复实施方案（Review5.5.1 对齐版，只读编制）

> 日期：2026-12-17
> 性质：**只读方案 + 证据**。本轮未修改任何代码、配置、固件、生产 Bridge、启动脚本；未启动 P1/P2/Bridge；未连接摄像头；未 commit/push/merge/PR；未执行真机测试。
> 审查基线：`G:\BB8\vision_p2`，分支 `review5.5`，HEAD `72e18e8e734c89feb76e454b06493fc84aca8088`，工作树 clean。生产 Bridge：`G:\openmuse\xiaozhi-server\bridge\bridge.py`，235,674B，SHA-256 `788dce7359f26627a474859b9b3437fac07e080b0238231f450d733025be3340`。完整哈希清单与标记检查见 `evidence/baseline_snapshot.txt`。
> 配套文件：`DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md`、`F1_F8_ROOT_CAUSE_MAP.md`、`REVIEW5_5_1_ACCEPTANCE_MATRIX.md`、`PHASE_FILE_CHANGES.md`、`TEST_AND_FAULT_INJECTION_PLAN.md`、`RISKS_AND_ROLLBACK.md`。
> **当前状态：等待 ChatGPT 独立架构审查；批准前不得实施、启动或部署任何代码。**

## 0. 结论先行

1. **当前代码不满足 Review5.5.1，不能进入 P2 实施/部署。** 文档提交 `79062f3` 只改文档，程序仍为 Review3 自建 `:81/stream` 采集器；全仓无 `CAMERA_FAULT`、`CAMERA_RECOVERY_PENDING`、`BB8CameraGate`、`BB8VisionCollectorActive`、`read_latest_shared_frame`、`recover_camera_fault`（证据：`evidence/baseline_snapshot.txt` 与上轮 `REPORT.md` F1–F12）。
2. **必须先处理 Review5.5.1 的设计矛盾/未决项**（详见 `DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md`）。其中最硬的两条：
   - **DC-1（D3 重启窗口）**：恢复脚本删除 `CAMERA_RECOVERY_PENDING` 后、释放 gate 前若直接系统重启且没有下一取得者，fault 与 pending 都不存在，重启后会误判 CLEAR，和“任一步失败/崩溃/重启至少一个标记存在”冲突。该项不得写成已满足。
   - **DC-2（SL-1）**：持久化存储不可用且持 gate 进程退出/重启后无法证明跨重启 fail-closed；只能靠 G1 门禁 + 人工/物理隔离，不能宣称跨重启保证。
3. **目标架构**：
   - P1 是唯一 `:81/stream` 采集器（P2 不再自建流、不再持有视频采集线程）；
   - 新增共享 `CameraGate`（`Local\BB8CameraGate`）+ 文件故障锁存 `CAMERA_FAULT` / `CAMERA_RECOVERY_PENDING`；
   - P1 `_connect()`、Bridge `capture_image()` 内部强制门禁，所有视觉入口统一经过 `_acquire_vision_frame()`；P1 活跃时四个入口都只能读 P1 共享帧，不 `/capture`；
   - 受控恢复脚本负责同 Session、停 P1/Bridge、全非终态 TCP、两阶段删标记；
   - 所有阶段先离线/故障注入验收，真实硬件验收单独门禁。
4. **安全性质不能靠文档/静态检查/普通单测证明**：本轮所有“通过”均为计划目标；离线 mock 只验证分支，Windows 真实 API（W 系列）与真机（R 系列）都尚未执行。P1 现有 65 项测试与 P2 现有 15 项测试的历史通过记录不代表 D1–D7/SL-1 已满足。
5. **需要审查方/用户先裁决**：P1 最小改动解冻、唯一部署路径、`bb8_context.py` 边界、默认总开关语义、多摄像头端点恢复判据、共享帧读取是否持 gate（见矛盾文档 §0.1）。

---

## 1. 目标、范围与非目标

### 1.1 目标

- 修复上轮 F1–F8（并纳入 F9–F12 的次级风险）：
  - F1：落地统一 CameraGate、持久故障标记、启动预检、恢复工具；
  - F2：所有 `WAIT_ABANDONED` 一律 fail-closed，先持 gate 持久化故障，失败则 terminal 持锁；
  - F3：P1 活跃/锁冲突/fault 时任何视觉入口不得回退 `/capture`，`capture_image()` 原语内强制门禁；
  - F4：默认关闭/关闭机制覆盖所有视觉入口，不只是 `vision_look` 的 P2 分支；
  - F5：清理 P2 自建线程的生命周期缺陷；新线程/租约具备单线程所有权、锁保护、超时后不误判死亡、可重入拒绝；
  - F6：故障/未知状态持久化，启动预检 + 每次取 gate 后重读；
  - F7：线程失败/故障后不返回旧帧给 VL；
  - F8：补齐 D2–D5、恢复脚本、停止脚本身份匹配两种 P1 启动形式。
- 保证 P1 已交付功能（观察/检测/事件/回放/锁/停止）不因 P2 修复而回归；不修改 P1 的检测器、事件、回放与 MJPEG 解析语义。

### 1.2 非目标

- 不把已有 P1 流强制终止（D7）；不承诺故障后摄像头零流量；
- 不解决 SL-1 跨重启保证；不新增服务/注册表/Global 命名对象（除非另行批准）；
- 不在本轮修改代码、不部署、不启动服务或真实硬件；
- 不改变 Qwen3-VL 非流式协议、语音/运动/舵机/设备控制逻辑；
- 不修改 `G:\BB8\repo\**`（旧快照，禁改）；不修改非运行副本 `G:\BB8\vision\**`，除非作为单独部署同步批准项。

### 1.3 术语

- **CameraGate**：`Local\BB8CameraGate` 命名互斥体，线程所有权，权限 `MUTEX_MODIFY_STATE | SYNCHRONIZE`。
- **FAULT_PERSISTED**：`CAMERA_FAULT` 文件存在（内容可损坏/空，存在即故障）。
- **PENDING**：`CAMERA_RECOVERY_PENDING` 文件存在（恢复未完成/状态未知）。
- **UNKNOWN**：父目录/标记不可访问、读错误、无法区分不存在与错误、或 gate 异常无法确认；一律禁止相机。
- **终态/terminal**：本进程内持久 latch，之后所有相机操作直接失败；若因标记失败持有 gate，则保持线程存活不释放（受控挂起）。
- **legacy_capture**：P1 不活跃且配置允许时，经 gate + fault 检查后的单帧 `/capture` 兼容路径。
- **p1_shared**：P1 活跃时四个视觉入口只读 P1 共享帧。

---

## 2. 现状摘要与根因链

完整逐项映射见 `F1_F8_ROOT_CAUSE_MAP.md`；此处只给方案依赖的根因事实（源码行号均为当前基线）。

| 发现 | 当前证据 | 根因/影响 |
|---|---|---|
| F1 | 全仓无 `CAMERA_FAULT`/`BB8CameraGate`/`recover_camera_fault`；文档提交 `79062f3` 无代码改动 | Review5.5.1 只停留在文档，无任何 fail-closed 基础 |
| F2 | `p2_frame_source.py:98-100` 把 `WAIT_ABANDONED` 记录为 `"abandoned"`；`:398-406` 仅写 `last_error` 后继续 `_Client.open()` 连流 | 异常终止的资源未确认却继续访问相机，直接违反 §4.1 |
| F3 | `bridge.py:2934-2959` P2 无帧/异常一律回退 `capture_image()`；`capture_image():2888-2922` 无 gate/fault；`vision_watch:3077`、`remember_face:4582`、`recognize_face:4597` 直接调用 `capture_image()` | P1 活跃/锁忙时与 P1 流抢占摄像头，四个入口绕过闸门 |
| F4 | `bridge.py:2792` 仅 `P2_LATEST_FRAME`；只有 `vision_look:2934` 检查，`:26-27` 仅 sys.path | 默认关闭不是安全边界，不覆盖所有视觉入口 |
| F5 | `p2_frame_source.py:359-369` `ensure_started()` 只看 `_thread is not None`；`:458-463` `stop()` 在 join 前 `_thread=None`、忽略 join 超时、不持 `_lock` | 线程未死即允许重启/停止竞态/旧线程泄漏 |
| F6 | 无启动预检；故障只在内存；`status`/`last_error` 不持久；`MutexError` 只影响本次 | 新进程/重启后可重新访问相机；无 UNKNOWN terminal |
| F7 | `FrameStore.get():226-233` 只看年龄；`FrameSource.get():443-447` 不看线程状态 | 线程已死 800ms 内旧帧仍可能送 VL |
| F8 | 无 recovery 脚本、Session 检查、pending、TCP 判据；`stop_observer.ps1:38`、`stop_observer_native.ps1:92-93` 只匹配 `observer\.run_observer` | 漏 `python run_observer.py` 启动形式；无法受控恢复 |
| 入口缺口 | `bb8_context.py:26-34` `_camera_online()` 直接请求 `http://192.168.1.8/status`；`CAM_URLS:2740-2741` 含 STA/AP 双地址 | D6 列举的入口清单不完整，恢复 D4 单 IP 判据可能漏连接（DC-4） |
| P1 现状 | `observer.py:88-114` 无 gate/preflight/session_id；`_connect:290-302` 直接 `MjpegClient.open()`；`_write_status:322-358` 无 `session_id`/`proc_start_filetime`/`boot_id`/heartbeat | D6 强制层与 D2/D5 身份字段均未实现 |

---

## 3. Review5.5.1 设计矛盾与未决项

必须先读 `DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md`。审查前不得擅自采用以下“未经批准的设计修订”：

- DC-1：D3 删除 pending 后重启窗口——本方案不宣称满足，验收矩阵列未解决；
- DC-2：SL-1——不宣称跨重启保证，仅实施 G1 门禁与人工物理隔离；
- DC-3：P1 安全加固/共享帧改动必须单独批准；路径以 `vision_p2\vision` 为基线；
- DC-4：`bb8_context._camera_online()` 与多端点 TCP 检查待批；
- DC-5：共享帧读取保守按“gate + 重读 + 复制后释放”设计，待确认；
- DC-6：新增默认关闭总开关与旧 `/capture` 兼容冲突，待裁决；
- DC-7：Bridge Session 历史记录与 `Local\` 同 Session 部署门禁；
- DC-8：P1 直接脚本形式与 Python 白名单；
- DC-9：恢复审计失败语义；
- DC-10：D7 已有流/零流量边界。

---

## 4. 统一 CameraGate 设计（目标方案，待审查）

### 4.1 模块与存放

新增纯标准库共享模块，供 P1（Python 3.12）与生产 Bridge（venv2 Python 3.11）导入；推荐放在 `G:\BB8\vision_p2\vision\`（与 P1 包同目录，Bridge 在现有 `sys.path` 上增加该目录）：

- `camera_gate.py`：`CameraGate`、租约 `GateLease`、故障状态判定、`CAMERA_FAULT`/`CAMERA_RECOVERY_PENDING` 创建/读取、启动预检、终态 latch；
- `win_identity.py`：当前 Session ID（`ProcessIdToSessionId`）、进程创建时间 FILETIME、`OpenProcess`/`GetProcessTimes` 身份匹配、boot id 读取（`NtQuerySystemInformation(90)`，失败返回 `None` 不得退化）；
- 后续 Phase 3 新增 `latest_frame_io.py`、`collector_event.py`、`frame_publisher.py`；Phase 4 新增 `fault_recovery.py`、`recover_camera_fault.ps1`；Phase 5 迁移 `cam_discovery.py`。
- **不得**把安全性建立在 `BB8_P2_DIR` sys.path 存在或旧 `p2_frame_source` 上；导入/初始化失败即视觉子路径失败关闭（返回失败，不打开 socket）。

### 4.2 命名对象与权限

- Gate 名：`Local\BB8CameraGate`（Review5.5.1 D2 明确不擅自改 `Global\`）。
- 获取/打开：`OpenMutexW(MUTEX_MODIFY_STATE | SYNCHRONIZE, False, name)`；不存在时可用 `CreateMutexW(None, False, name)` 创建后再等待；创建/打开失败、权限不足、WAIT_FAILED 一律拒绝，不降级。
- 等待超时：Bridge 单次相机操作默认 `200ms`（Review5.4）；P1 启动等待建议上限 `2000ms`（需批准）；P1 重连与共享帧读取建议 `200ms`；恢复脚本 `WAIT_TIMEOUT` 直接拒绝。所有值集中定义、可测试。
- `GateLease` 记录 `owner_thread_id`、handle、状态；`acquire` 与 `release` 必须在**调用它的同一线程**执行；`release` 检查 `ReleaseMutex` 返回值，失败则记录错误并触发进程终态/使句柄关闭，不得静默吞掉。禁止线程池/异步转交释放（Review5.4 §4）。

### 4.3 判定与故障协议（每次相机操作前）

对 P1 `_connect()`、Bridge `capture_image()`、共享帧读取（DC-5 保守方案）统一执行：

1. 进程内 `terminal` latch 已置位 → 直接失败，不取 gate、不建 socket。
2. 启动预检（每进程首次/启动时）：父目录可访问；`CAMERA_FAULT` 与 `CAMERA_RECOVERY_PENDING` 均明确不存在（不是 `exists()` 粗判）；在数据目录做可逆写探针（唯一临时文件 `O_CREAT|O_EXCL` → 写 → 关闭 → 删除 → 确认不存在）。失败/不确定 → 相机子路径禁用（P1 不启用相机；Bridge 该进程所有视觉失败，日志 `camera_preflight_failed`），不得以“没有标记”推断 CLEAR。
3. 同线程取 gate（带超时）：
   - `WAIT_TIMEOUT`：关闭句柄，返回 busy/失败，不打开 socket；
   - `WAIT_FAILED`/其他：关闭句柄，返回失败/UNKNOWN，不打开 socket；
   - `WAIT_OBJECT_0`：进入第 4 步；
   - `WAIT_ABANDONED`：当前线程已获得所有权 → 立即持 gate 执行“持久化故障”：
     a. 用 `os.open(fault, O_CREAT|O_EXCL|O_WRONLY)` 创建 `CAMERA_FAULT`；若返回 `EEXIST`，必须用显式 `stat` 确认文件存在（`FileNotFound`/其他错误均视为不确定）；写入诊断 JSON（尽力；空/半写/损坏仍是 FAULT），设置只读属性（失败仅记录 E50）；
     b. 持久化成功或已确认存在：不访问相机；同线程 `ReleaseMutex + CloseHandle`；返回失败（后续请求读 FAULT 拒绝，fault 持续）；
     c. 创建失败或无法确认：**不释放 gate**、置进程终态、不访问相机；当前线程必须保持存活（P1 主线程/Bridge 请求线程受控挂起，不能返回后让线程退出导致 abandoned）；记录 `fault_persist_failed`，按 SL-1 处理（人工/物理隔离）。
4. 正常持 gate 后重读两标记（不缓存上次 CLEAR）：
   - 先 `stat(父目录)`；失败/非目录 → UNKNOWN；
   - `stat(fault)`：成功存在 → FAULT；`FileNotFoundError` → 继续；其他 OSError/权限 → UNKNOWN；
   - `stat(pending)`：成功存在 → PENDING（禁止）；`FileNotFoundError` → 两者均明确不存在；其他 OSError → UNKNOWN；
   - **CLEAR**：允许本次相机操作；操作在同一线程、同一租约内完成；完成后同线程释放；
   - **FAULT/PENDING（已持久）**：禁止相机操作；同线程释放 gate；返回失败；不置 terminal，以便受控恢复后长驻进程可恢复服务；
   - **UNKNOWN**：禁止相机操作；**不释放 gate**；置 terminal 并保持线程存活（同 §4.1 结果 B）。
5. check-then-act 证明依赖：所有合法相机 socket 只能在持有 gate 且读到 CLEAR 后打开；故障写入只在 `WAIT_ABANDONED` 持有者、写完或确认存在后才释放；故障标记本身不依赖 gate（O_EXCL/文件存在性），无循环依赖（Review5.5 §4.2）。该证明不覆盖同权限恶意进程篡改（信任边界）与 SL-1。

### 4.4 读取语义与诊断

- `read_fault_state()` 返回 `CLEAR / FAULT / PENDING / UNKNOWN` 及原因/errno；禁止只用 `os.path.exists()`；父目录不可访问不能判 CLEAR。
- 内容解析仅用于诊断：JSON 读取失败不影响“存在即故障”；恢复所需的 `session_id` 解析失败则按 D2 拒绝恢复（而不是拒绝故障判定——故障判定仍是存在）。
- 所有状态转换写结构化日志：`gate_wait_result`、`fault_state`、`fault_persist_ok/failed`、`terminal_hold`、`gate_release_failed`、`session_mismatch`、`p1_active`、`frame_source`、`capture_denied(reason)`；不记录图像字节；路径固定 `G:\BB8\data\vision\*`，不写 C 盘。
- 当前本机检查：`G:\BB8\data\vision\CAMERA_FAULT`、`CAMERA_RECOVERY_PENDING` 均不存在（`evidence/baseline_snapshot.txt`），`status.json` 为 `state: stopped`；本方案**不得**在本轮创建/删除这些文件。

---

## 5. 故障锁存、预检与受控恢复设计

### 5.1 标记与权限

- `G:\BB8\data\vision\CAMERA_FAULT`：`O_CREAT|O_EXCL` 原子创建，存在即故障；内容仅诊断（建议字段：`v, fault, detected_by, detected_at_wall, boot_id, session_id, pid, proc_start_filetime, gate_name, detail, recovery_required`）；成功后尽力写只读属性；P1/Bridge 正常退出/停止/重启/释放 gate **不得删除/重命名/清空**。
- `G:\BB8\data\vision\CAMERA_RECOVERY_PENDING`：同上，存在即“恢复未完成/状态未知”；启动与每次取 gate 后与 fault 同等禁止相机。
- ACL/只读属性、删除权限属于部署与 G1 实测项（W23/W24/W30）；P1/Bridge 只需创建/读取，不需要删除权限；恢复脚本需清除只读并删除。默认信任边界：同权限外部进程可删标记/改 ACL，软件不防恶意同权限进程（写入风险文档）。

### 5.2 受控恢复流程（`recover_camera_fault.ps1`）

操作员显式执行：`recover_camera_fault.ps1 -ConfirmAllCameraStopped`（建议额外要求输入确认短语或 `-FaultId` 匹配），禁止 P1/Bridge 自动调用。实现为一个单线程 Python 恢复进程（由 PS1 薄包装调用），确保 gate 的获取/检查/删除/释放全在同一线程完成；P1/Bridge 必须先停止，guard 不得自动拉起。

前置条件（缺一不可，**全部通过后才允许删除任何标记**）：

1. **P1 已停止**：
   - 枚举 `Win32_Process` 候选：`ExecutablePath` 必须在明确白名单（生产 Python312 路径；其他 venv/解释器需批准入表）；`CommandLine` 匹配 `-m observer.run_observer` 或路径/文件名 `run_observer.py`（D5，两种形式都识别；匹配到但解释器不确定 → 拒绝）；
   - 任何 P1 候选存在 / 不同 Session / 无法确认 → 拒绝；
   - 若 `status.json` 存在：读取必须成功，`session_id`、`pid`、`proc_start_filetime` 必须与恢复 Session/候选一致；`detected_by=="p1"` 时 status 必须存在且 session 匹配；不一致/缺失 → 拒绝（D2/D5）。
2. **Bridge 已停止/维护态**：确认无 Bridge 请求线程/进程（按可执行路径+命令行+status/诊断身份核验）；`bridge_session.json` 历史 `bridge_session_id` 必须存在且等于 `recovery_session_id`；历史不可得/不一致 → 拒绝（D2/DC-7）。
3. **TCP 无旧连接**：解析摄像头端点的全部候选 IP（至少 MAC 发现的 IP；按 DC-4 待批扩展 `CAM_URLS` 的 STA/AP 全部端点；解析失败/不确定 → 拒绝）；`Get-NetTCPConnection -RemoteAddress <ip>` 过滤远端端口 `80/81`：
   - 允许仅 `Closed`、`DeleteTCB`、`TimeWait`；
   - 拒绝 `Established`、`SynSent`、`SynReceived`、`FinWait1`、`FinWait2`、`CloseWait`、`Closing`、`LastAck`、`Bound`、`Listen` 及任何未知状态；
   - 等待 `≥ 2×CAPTURE_TIMEOUT`（当前 3s → ≥6s）后复查；仍存在任一拒绝状态 → 拒绝恢复。查询失败/无 cmdlet → 拒绝。
4. **标记可读且状态明确**：`CAMERA_FAULT` 存在且可读；内容 JSON 必须含 `session_id` 且等于 `recovery_session_id`（损坏/缺字段/权限不足 → 拒绝）；若存在仅 pending（fault 不存在），pending 内容亦需可解析/可核验（DC-9/实现细节待确认）。
5. **Session 一致**：`ProcessIdToSessionId` 取恢复进程 `recovery_session_id`；marker/P1 status/所有 P1 候选/Bridge 历史均必须一致；不允许改 `Global\`。
6. **获取 CameraGate**：在前置检查通过后尝试；`WAIT_TIMEOUT`/`WAIT_FAILED` → 拒绝；`WAIT_ABANDONED` → **不自动恢复**（记录 `recovery_gate_abandoned`，不得删除标记；同线程释放该次获得的 gate 后退出非零；若释放失败置 terminal）；`WAIT_OBJECT_0` 后保持 gate 直到删除完成；取得 gate 后**再次复查** P1/Bridge 进程与 TCP 状态（避免检查后竞态）。
7. **两阶段删除（D3 原文顺序）**：
   1. 原子创建 `CAMERA_RECOVERY_PENDING`（`O_CREAT|O_EXCL`）；若已存在，视为上次未完成，重新核验全部前置后继续；创建失败 → 不删除 fault，失败退出；
   2. 若 fault 存在：清除只读属性 → 删除 `CAMERA_FAULT`；不存在（仅 pending 分支）跳过；
   3. 显式 `stat` 验证 `CAMERA_FAULT` 明确不存在（父目录可访问）；否则 pending 保留、失败；
   4. 清除只读属性 → 删除 `CAMERA_RECOVERY_PENDING`；
   5. 显式 `stat` 验证 pending 明确不存在；失败 → 失败（fault 已无、pending 仍在或不确定，后续启动按 PENDING/UNKNOWN 拒绝）；
   6. 写审计日志（不含图像；记录时间、操作员、Session、检查项、fault id/摘要、结果；审计失败语义见 DC-9）；
   7. 同线程释放 gate。
8. **失败/中断**：任一前置或步骤失败 → 退出非零；fault 和/或 pending 至少一个保留（**但 DC-1 的删除 pending 后释放前重启窗口除外，需审查决策**）；不得自动重试删除；恢复成功后仍需按正常启动检查/验收，不等于安全评审通过。

### 5.3 启动/运行期检查

- P1 启动：在 `enabled=true` 且非 replay 时，启动预检 → gate → InstanceLock → 写 status(starting，含 session/proc 身份) → 创建/置位活跃事件 → `_connect()` 使用同一启动租约 → 连接成功或本次失败后释放 gate（Review5.3/5.4 顺序）；失败清理顺序为“status/事件 → InstanceLock → gate”，且全在同一主线程。
- P1 重连：每次 `_connect()` 内部重新取 gate、重读 fault/pending；FAULT/PENDING/UNKNOWN/busy 不建流；WAIT_ABANDONED 按 §4.3。
- Bridge：启动写 Bridge Session 诊断（失败则视觉路径禁用）；首次相机操作前做预检；每次 `capture_image()` 取 gate 重读；长驻进程在 FAULT/持久化恢复后不自动清除 terminal（UNKNOWN/预检失败 terminal 保持至重启/人工处理）。
- 共享帧读取：Phase 3/5 的 `read_latest_shared_frame()` 按 DC-5 保守方案取 gate 检查标记；故障/UNKNOWN 返回失败且不把旧帧送 VL。

---

## 6. 线程生命周期与并发保护

1. **P2 自建采集线程彻底移除**：`p2_frame_source.py` 的 `_Client`、`_Mutex`、`FrameStore`、`FrameSource` 流路径不再存在于生产路径；改为 fail-closed 兼容 shim 或由共享帧读取模块取代。现有 F5/F7/F9/F10 的线程竞态随之消除；保留旧测试仅作历史证据，不把旧测试通过当作新实现验收。
2. **Bridge 请求线程与租约**：
   - `capture_image()` 在调用者请求线程内完成 `acquire → 检查 → HTTP → release`；禁止提交线程池后由其他线程释放；
   - `vision_watch` 每个采样点单独 `capture_image()`，不在 `sleep(interval)` 期间持 gate（Review5.4 §4.3）；
   - `WAIT_ABANDONED` 持久化失败/UNKNOWN 的 terminal 线程**不得返回后退出**：在请求线程内受控挂起并持 gate，拒绝后续相机请求；非相机 HTTP 功能继续服务。该线程永久占用属于设计上的受控挂起（E51），需要 W19/W24 与运维人工处理流程验证；不把它写成“进程死锁可忽略”。
3. **P1 新发布线程（Phase 3，`share.enabled=true` 时才创建）**：
   - 单槽 daemon 线程，`offer(frame)` 只做锁内替换 pending + 事件唤醒；写/序列化/`os.replace` 重试全部 try/except 隔离，不向 `_handle_frame` 抛异常；
   - `stop()` 在持有自己的状态锁下：置 stop 标志、等待/join（有界，例如 ≤1s）、只有确认线程退出才清线程句柄/允许再次启动；超时则保留线程引用并标记 `publisher_stop_timeout`，下次不得并发起新线程；`start()` 幂等，不依赖 `_thread is not None` 粗判；
   - 共享帧读取端以单次 open+完整 read 的同一 `bytes` 解析（Review5.4 §6）：校验 magic/version/header_len/boot_id/valid/tick 年龄/长度/sha256/JPEG `FFD8…FFD9`、publisher pid+start_filetime+session；不二次打开、不 mmap；启动清理仅 `latest_frame.bin.tmp.*`；
   - `share.enabled=false` 默认不创建线程、不写文件、status 不增 share 字段，维持 P1 已交付行为；活跃事件（若批准）是不受 share 开关控制的最小新增内核对象（Review5.1 决策 3，需批准）。
4. **P1 单实例互斥体**：不改变既有 `InstanceLock` 语义（`Local\BB8VisionObserverP1`、`ERROR_ALREADY_EXISTS` → busy）；不将 CameraGate 混入单实例锁。`close()` 的启动租约释放必须在同一主线程；正常运行时 P1 不持 gate。
5. **恢复脚本线程**：同一单线程进程内完成 gate acquire/检查/删除/release；不得把 gate 跨进程/跨 PowerShell runspace 转交；失败路径显式同线程 release（除非持久化失败协议要求保持）。

---

## 7. 默认关闭机制与全入口策略

### 7.1 入口清单（当前源码核查）

| 入口 | 当前行为/位置 | 目标门禁 |
|---|---|---|
| 直接 `/capture` 原语 | `bridge.py:2888-2922 capture_image()`；`_fetch_jpeg_tolerant():2816-2885` | 内部强制总开关、预检、gate、fault/pending、P1 活跃复核；禁止调用方绕过 |
| `vision_look` | `bridge.py:2926-3006`；P2 分支 `2934-2956`，回退 `capture_image():2959` | 统一 `_acquire_vision_frame`；删除 P2 自建流路径；VL 仅收有效 bytes |
| `vision_watch` | `bridge.py:3064-3113`；采样 `capture_image():3077` | 每采样统一取帧（共享帧或受控 legacy），不持 gate 跨 sleep |
| `vision_observe` | `bridge.py:3115-3123` 调 `vision_look` | 随 `vision_look` 统一 |
| `remember_face` | `bridge.py:4581-4590`；`capture_image:4582`，再 `vision_look:4585` | 统一取帧一次；保存图与 VL 校验图同一 bytes，禁止跨帧混用（Review5.1 §6） |
| `recognize_face` | `bridge.py:4593-4626`；`capture_image:4597` | 统一取帧一次；同一 img 送 VL/比对 |
| `self_camera_look`/触发路径 | `bridge.py:515, 1819, 3742-3757, 3937-3964` 等最终到 `vision_observe`/`vision_watch` | 不新增旁路；由底层入口统一控制 |
| `bs` 上下文摄像头状态 | `G:\openmuse\xiaozhi-server\bridge\bb8_context.py:26-34` 直连 `/status` | **待批准边界外修改**：关闭/fault/unknown 不探测或经 gate；否则列为未解决绕过（DC-4） |
| P1 `/stream` | `observer.py:290-302 _connect()` / `MjpegClient.open():127-146` | `_connect()` 内部强制 gate + fault/pending；启动租约覆盖锁/状态/连接窗口 |
| P1 共享帧 | 当前不存在；`latest_frame.bin` 计划新增 | `read_latest_shared_frame` 校验 fault/pending/gate（DC-5）与完整性；故障返回失败 |
| 恢复脚本 | 当前不存在 | 自身 gate + 前置校验；不统计为视觉服务入口 |

> 说明：本清单按当前静态扫描列出所有已知摄像头 HTTP/流入口；Phase 5/6 需再次静态枚举 `capture_image|_fetch_jpeg_tolerant|MjpegClient|socket.create_connection|/capture|/stream|/status|CAM_URL|CAM_URLS|192.168.`，任何新入口必须纳入。

### 7.2 默认关闭与模式策略

- **P1 默认关闭不变**：`config.enabled=false` 默认，`run_observer.py:162-167` 在创建 Observer 前拦截；`share.enabled=false` 默认；`camera.dynamic_ip=false` 默认。
- **P2 开关重新定义**：`BB8_P2_LATEST_FRAME` 默认 `"0"`，仅作为“P1 不活跃时的回退策略”（0=受控 legacy `/capture`，1=失败且不 `/capture`）；**不再是 P1 活跃时的帧源决定者，也不是安全边界**。
- **全局视觉总开关（DC-6 待批）**：建议新增 `BB8_VISION_ENABLED` 默认 `"0"`；当不为 `"1"` 时，Bridge 所有视觉入口（四个 wrapper + `capture_image()` 内部）立即返回失败，不取 gate、不打开 socket、不探测 `/status`（如 `bb8_context` 获准修改）。生产若需保留任何视觉功能，必须显式设为 `"1"`，作为批准部署项写入启停配置；P1 observer 仍只受自身 `enabled` 与 gate/fault 约束。
- **P1 活跃判定与终态**：P1 启动时在 gate 保护下创建/置位 `Local\BB8VisionCollectorActive`（Review5.2/5.3：锁后、连接前；status 先写新身份再 SetEvent）；Bridge 用 `OpenEventW(SYNCHRONIZE)` + `WaitForSingleObject` + `OpenProcess/GetProcessTimes` 身份/存活校验，`OpenProcess` 返回 NULL 任意错误码（W8 前）一律 UNKNOWN→按 ACTIVE fail-safe；`Local\` 同 Session 不一致/无法确认 → fail closed，不 `/capture`、共享帧拒绝。
- **四状态目标矩阵**（在故障锁存最高优先级之后）：

| P1 | P2 (`BB8_P2_LATEST_FRAME`) | Bridge 四个视觉入口 | 摄像头连接 |
|---|---|---|---|
| 活跃（含启动中/UNKNOWN） | 0 或 1 均不改变 | 只读 P1 共享帧；无有效帧/300ms 等待超时 → 失败，不 `/capture`、不建流 | 仅 P1 一条 `:81/stream` |
| 不活跃 | 0（且总开关/legacy 允许） | 经 `capture_image()` 内部 gate + fault + 再复核 P1 不活跃 → legacy 单帧 `/capture` | 仅单帧 HTTP；无流 |
| 不活跃 | 1 | 失败；不 `/capture`、不建流 | 无 |
| 任意 | 任意且 fault/pending/UNKNOWN/terminal | 全部失败；不建 socket | 不新建/不抓图（已有 P1 流见 D7） |

---

## 8. P1 已交付功能保护与生产 Bridge 修改边界

### 8.1 P1 保护策略

- **默认行为不变**：`enabled=false` 时 `run_observer.py` 不创建 Observer、不取 gate、不调摄像头；replay 模式不取 gate、不访问摄像头；检测器/事件/回放/MJPEG 解析/单实例锁语义不修改。
- **最小侵入**：P1 安全改动（`_connect()` 强制层、启动预检、status 身份字段）与共享帧/活跃事件改动分阶段、分别批准；共享帧发布默认关闭；所有新增输出字段为 additive，不破坏旧字段。
- **回归门禁**：P1 现有 `vision/tests/test_observer_offline.py`、`test_hwtest_fixes.py` 共 65 项全部通过且不修改其断言语义（若新增字段导致旧测试需更新，只允许兼容性不降低的 additive 更新并经审查）；新增 gate/fault/shared 测试单独文件。
- **禁止为迁就 P2 改变 P1 已交付语义**：不把 `enabled=false` 改成默认开启；不改事件编号/证据文件/状态字段含义；不把 P2 失败转嫁给 P1；不让 P1 读取 P2 状态。
- **同一部署基线**：只以 `vision_p2\vision` 为代码源；`G:\BB8\vision` 副本不直接修改，若生产实际运行该路径，需单独同步/部署批准并校验哈希。

### 8.2 唯一允许修改的生产 Bridge 文件与边界

- **允许修改的生产代码文件只有** `G:\openmuse\xiaozhi-server\bridge\bridge.py`（Review5/5.1 约定）；`G:\BB8\repo\**` 禁改。
- `bridge.py` 修改必须限定在视觉与安全相关代码块：
  1. 顶部/共享模块导入与 `BB8_P2_DIR`/`G:\BB8\vision_p2\vision` 路径（仅新增，失败时视觉失败关闭，不抛到语音主流程）；
  2. 视觉配置/策略区（`2790-2813` 附近）：引入 `BB8_VISION_ENABLED`、`BB8_P2_LATEST_FRAME` 重定义、`_acquire_vision_frame`、Session/预检/策略单例；
  3. `capture_image()`（`2888-2922`）：内部总开关 + gate + fault/pending + P1 活跃复核 + HTTP + release；保留返回值 `bytes/None` 与重试/超时对外语义；
  4. `vision_look`（`2926-3006`）：移除 P2 自建流分支（`2934-2956`），改用 `_acquire_vision_frame`；保留 VL payload 非流式协议；
  5. `vision_watch`（`3064-3113`）：每采样统一取帧；
  6. `remember_face`/`recognize_face`（`4581-4626`）：统一取帧 + 同帧保存/校验；
  7. `main()`（`4748-4785`）：启动时写 `bridge_session.json` 并做预检/日志；写入失败禁用视觉子路径，不阻塞非视觉服务；
  8. 不修改运动、头部、语音、任务引擎、会话、记忆等无关代码；不修改 Qwen3-VL 模型/超时/密钥逻辑。
- **不修改但依赖审批的邻近文件**：
  - `G:\openmuse\xiaozhi-server\bridge\bb8_context.py`：`_camera_online()` 直连摄像头 `/status`，属于边界外缺口（DC-4）；未批准前入口清单保持“未覆盖”，不得宣称全入口门禁。
  - `start_bridge.ps1`/guard：如需持久化 `BB8_VISION_ENABLED=1` 或恢复期间停 guard，需单独批准；方案不默认改启动脚本。
  - `G:\BB8\vision\**` 副本：非当前审查基线，不在本方案改动列表。
- **共享模块路径**：Bridge 通过现有 `BB8_P2_DIR`（默认 `G:\BB8\vision_p2`）导入 `p2_vision`/新 `vision` 共享模块；`p2_vision.py` 不改摄像头访问逻辑（仅 VL）；`p2_frame_source.py` 不再生产采集。

---

## 9. 分阶段实施顺序（概要；文件/改动详情见 `PHASE_FILE_CHANGES.md`）

> 所有阶段在本轮**不实施**；每阶段必须先通过离线/故障注入与审查门禁，才开始下一阶段代码；任何阶段不自动部署/重启生产或连接摄像头。

| 阶段 | 名称 | 关键改动 | 依赖 | 主要风险 | 验收/回滚 |
|---|---|---|---|---|---|
| 0 | 审查与基线冻结 | 不改代码；批准 DC-1–DC-10、P1 改动、G1/G2；备份基线哈希 | 本轮方案审查通过 | 未批准即实施导致越界 | 无代码回滚；证据 `baseline_snapshot.txt` |
| 1 | 共享安全核心（新模块） | 新增 `camera_gate.py`、`win_identity.py` 与离线/Windows API 测试；不接入现有入口 | Phase 0；W18/W23/W24/W26 实验室能力 | Windows 语义误判、路径/权限 | O15–O20/O24/O26 等 mock；W23/W24；回滚删除新文件 |
| 2 | P1 CameraGate/预检/身份 | `observer.py` `_connect()` 强制门禁、setup 启动租约/预检、status 加 session/proc 身份；`run_observer.py` 退出码/清理；新增测试 | Phase 1；P1 解冻批准 | P1 65 回归、启动顺序死锁/锁顺序 | P1 65 + 新 gate O/O29/W18/W19/W35；回滚 P1 文件备份，保留 marker 协议 |
| 3 | P1 活跃事件/共享帧 | 新增 `latest_frame_io.py`、`collector_event.py`、`frame_publisher.py`、`cam_discovery.py`；`observer.py`/`config.py`/`config.json` 增加默认 false 的共享与事件生命周期 | Phase 2；Review5.1/5.2/5.3 批准；W4/W14/W20 实测 | P1 主循环阻塞/发布线程竞态、P1 行为变化 | 65 + P2 新共享帧测试 O1–O13；`share.enabled=false` 零新线程；回滚配置/文件 |
| 4 | 恢复工具与 P1 停止身份 | 新增 `fault_recovery.py`/`recover_camera_fault.ps1`；更新 `stop_observer.ps1`/`_native.ps1` 两种启动形式；恢复测试 | Phase 1–3；D2–D5；DC-1/7/8/9 裁决 | 误删标记、漏识别 P1、gate 异常释放 | O26–O28、W31–W34；拒绝时不删 marker；回滚工具/脚本 |
| 5 | Bridge 统一门禁/P2 去采集 | 修改 `bridge.py`（`capture_image` 内部 gate、`_acquire_vision_frame`、四入口、同帧 face、session、总开关）；`p2_frame_source.py` 去流改 shim；更新 P2 测试；`bb8_context.py` 仅批准后改 | Phase 1–4；DC-4/5/6/7 裁决 | 生产 Bridge 语音旁路破坏、四入口不一致、默认值变更 | O29/O30–O40 桥接测试、W35；四入口 socket 计数 0；回滚 bridge 备份 + 总开关关闭 |
| 6 | 联合故障注入与部署门禁（无真机） | 不新增运行功能；执行双 Python 全测试、W 系列、进程/文件/权限/重启故障注入、文档/manifest 更新、部署前检查表 | 全部 Phase 1–5；G1/G2 实测 | 把 mock 当真实证明；SL-1 遗留 | 全矩阵证据；不通过即阻断；回滚按阶段 |
| 7 | 真机验收（独立批准，最后） | 电源门禁后执行 R1–R20；制造受控故障/恢复流程（不未经批准破坏生产） | Phase 6 通过 + 用户/审查批准 + 电源门禁；G1 环境 | 损坏硬件/生产服务；已有流不终止 | R 系列记录；未通过不得声称安全验收；物理隔离兜底 |

---

## 10. 测试与验收边界

详见 `TEST_AND_FAULT_INJECTION_PLAN.md` 与 `REVIEW5_5_1_ACCEPTANCE_MATRIX.md`。核心分层：

1. **静态/只读检查**：全仓 grep/调用图确认所有入口、无旧符号残留；只证明文本存在性，不是运行时安全证明。
2. **离线 mock/单测（Python 3.12 与 3.11 venv2，`-B`）**：O15–O29+ 新增；P1 65 回归；P2 新共享帧协议；fake FS/时钟/WinAPI；断言故障/UNKNOWN 时 `socket.create_connection`/`_fetch_jpeg_tolerant`/`MjpegClient.open` 调用 0 次。不得写 pycache、不修改 repo。
3. **Windows 真实 API/进程测试（不连真摄像头）**：W18/W19/W23/W24/W26/W28–W35；真实互斥体线程/进程废弃、O_EXCL/ACL/只读、Session、TCP 状态矩阵、P1 两种启动形式；测试目录隔离在 `G:\BB8\tmp` 或实验室，不污染 `G:\BB8\data\vision`（除非批准的隔离环境）。
4. **故障注入**：强杀持 gate 线程/进程、标记写失败/权限拒绝/只读目录/磁盘异常、恢复各步中断、系统重启持久性、四入口并发、P1 活跃时 capture 竞态、恢复与新进程竞争；区分模拟与真实。
5. **最后真实硬件（Phase 7）**：仅在审批、电源稳定门禁、G1 通过后执行；验证真实摄像头互斥/恢复/已有流边界；不得把文档/静态检查/普通单测/模拟进程结果写成真实硬件验证。

---

## 11. 风险与回滚

详见 `RISKS_AND_ROLLBACK.md`。摘要：

- **不可解决/需人工边界**：SL-1（DC-2）、D3 重启窗口（DC-1）、D7 已有流/零流量、同权限信任边界、摄像头侧资源不可枚举、文件单点、跨 Session `Local\` 部署限制、`bb8_context` 边界、旧 `/capture` 默认可用性（DC-6）。
- **回滚原则**：
  - Phase 1 新文件可直接移除；
  - Phase 2–5 必须用实施前备份（SHA-256 校验）恢复；P1/P2/Bridge 任一项回滚前先停全部相机访问、检查 `CAMERA_FAULT`/`CAMERA_RECOVERY_PENDING`；**禁止带着 marker 直接运行不识别 marker 的旧代码**，必须先物理断开/停止摄像头，或在批准下受控恢复后再回滚；
  - 紧急止血优先关闭 `BB8_VISION_ENABLED=0`（如获批）、停止 Bridge/P1、物理断摄像头电源；不得自动删除故障标记；
  - 回滚代码不自动删除 `latest_frame.bin`/模型/密钥/现有事件/人脸文件；新增测试/文档不修改历史证据。

---

## 12. 门禁、停止条件与本轮结论

### 12.1 必须满足的审批门禁

- **审查门禁**：ChatGPT 独立架构审查通过本方案及 `DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md` 的待决问题；
- **范围批准**：P1 解冻（安全加固 + 共享帧/活跃事件分别批准）、唯一部署路径、是否修改 `bb8_context.py`、是否新增 `BB8_VISION_ENABLED` 默认 0、多端点 TCP 检查；
- **G1（D1）**：W23/W24/W26/W28/W30 证明 G: 故障存储创建/读取/删除/只读/权限/磁盘异常可检测；运行环境有可靠持久存储与监控；异常时停 P1/Bridge 并人工/物理断开摄像头；否则不得允许编写/部署相机访问代码；
- **G2**：P1/Bridge/恢复脚本同 Windows 登录 Session，并经 W16/W17 验证；
- **部署/硬件门禁**：生产 Bridge 重启、配置修改、任何真机连接均单独批准；电源稳定性门禁通过前禁止 R 系列。

### 12.2 停止条件

- 若审查发现新的设计矛盾，先停并列出，不自行修改设计；
- 若安全性质无法用可执行测试证明（如 SL-1 跨重启、DC-1 重启窗口、D7 零流量），必须在验收矩阵标“未解决”，不得用文档/静态/单测替代；
- 若需要超出批准边界的代码（`bb8_context.py`、`Global\`、新服务、注册表、P1 额外语义改变），先返回审批，不擅自扩围。

### 12.3 本轮结论

- 本轮只产出方案与证据，**未改代码/配置/未启动服务/未连接硬件**。
- 当前基线未通过 Review5.5.1；本方案给出可审查的阶段化最小修复路径，等待 ChatGPT 独立架构审查与用户批准后再进入实施。
