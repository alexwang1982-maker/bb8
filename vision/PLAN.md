# BB-8 P2 安全修复实施方案（Review2 只读修订版）

> 日期：2026-12-17
> 性质：**只读方案 + 证据**。本轮依据 ChatGPT 独立架构审查，只修改方案文档；未修改任何程序代码、配置、固件、生产 Bridge、P1、P2、启动脚本；未启动服务、未连接摄像头、未刷机/上电；未创建代码补丁、未进入 Phase 1；未 commit/push/PR（完成后单独上传文档）。
> 方案基线：`alexwang1982-maker/bb8` commit `0d21a2c957309ce7301011ae5ffaba924cdebf79`（上一版三份方案文档 + MANIFEST）。程序代码内容基线仍为 `G:\BB8\vision_p2` 分支 `review5.5` HEAD `72e18e8e734c89feb76e454b06493fc84aca8088`；`0d21a2c` 只新增文档，未改程序。生产 Bridge：`G:\openmuse\xiaozhi-server\bridge\bridge.py` 235,674B，SHA-256 `788dce7359f26627a474859b9b3437fac07e080b0238231f450d733025be3340`。哈希与标记证据见 `evidence/baseline_snapshot.txt`。
> 配套文件：`DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md`、`REVIEW2_CHANGELOG_AND_MAPPING.md`、`F1_F8_ROOT_CAUSE_MAP.md`、`REVIEW5_5_1_ACCEPTANCE_MATRIX.md`、`PHASE_FILE_CHANGES.md`、`TEST_AND_FAULT_INJECTION_PLAN.md`、`RISKS_AND_ROLLBACK.md`。
> **当前状态：Review2 修订完成，等待 ChatGPT 再次独立架构审查；批准前不得进入 Phase 1 或实施、启动、部署任何代码。**

## 0. 结论先行（Review2 更新）

1. **当前代码仍不满足 Review5.5.1，不能实施/部署。** 文档提交 `79062f3`/`0d21a2c` 只改文档，程序仍为 Review3 自建 `:81/stream` 采集器；全仓无 `CAMERA_FAULT`、`CAMERA_RECOVERY_PENDING`、`BB8CameraGate`、`BB8VisionCollectorActive`、`read_latest_shared_frame`、`recover_camera_fault`。
2. **本轮按 ChatGPT 审查完成 12 项修订**（详见 `REVIEW2_CHANGELOG_AND_MAPPING.md`）：
   - 所有 gate 接管者（含恢复程序）遇 `WAIT_ABANDONED` 必须先持久化 `CAMERA_FAULT`；失败不释放 gate、terminal/SL-1；新增“恢复程序作为第一接管者”故障注入；
   - DC-1 提交点重定义为“`recovery_committed` 审计落盘”，区分提交前失败与提交后重启；未证明审计持久性前保留未解决；
   - `BB8VisionCollectorActive` 明确为手动复位事件并规定完整生命周期；未知一律按 ACTIVE；
   - 共享帧定义线性化边界；gate 释放后的已复制帧属于在途请求，允许送 VL，但不承诺故障后立即取消；
   - `bb8_context._camera_online()` 纳入入口审查并提出明确处理；
   - `BB8_VISION_ENABLED` 明确为 **Bridge 视觉总开关，不覆盖 P1**，不得称全局；
   - Bridge Session 记录原子写、进程身份、Session 校验、缺失/损坏拒绝恢复；
   - DC-8 定稿：生产 P1 仅 `-m observer.run_observer`，脚本仍识别两种形式，未知解释器拒绝恢复；
   - DC-9 定稿：审计写失败保留标记/terminal hold，不是仅警告；
   - SL-1 与 D7 残余风险保留，不降低验收标准；
   - DC-3 给出“P1 完全冻结”与“允许最小安全加固”两种架构对比，**不自行决定解冻 P1**。
3. **目标架构（条件化）**：若审查批准架构 B（最小安全加固），P1 是唯一 `:81/stream` 采集器，P1 `_connect()` 与 Bridge `capture_image()` 统一走 `Local\BB8CameraGate` + fault/pending，P1 活跃时四入口只读共享帧；若选择架构 A（P1 完全冻结），Phase 2/3 不可实施，D6/P1 活跃矩阵标“不可实施（非通过）”，不得降低门禁。
4. **安全性质不能靠文档/静态检查/普通单测证明**：本轮所有“通过”均为计划目标；W 系列 Windows 真实验证与 R 系列真机验收均未执行；SL-1、DC-1（未证明前）、D7 零流量均为未解决/边界项。

---

## 1. 目标、范围与非目标

### 1.1 目标
- 修复 F1–F8（并纳入 F9–F12 次级风险）：统一 CameraGate；所有 `WAIT_ABANDONED` fail-closed；原语内门禁；全入口默认关闭；线程生命周期保护；故障持久化与受控恢复；补齐 D2–D5。
- 保证 P1 已交付功能（观察/检测/事件/回放/锁/停止）不回归；P1 是否可做最小安全加固必须由审查方/用户裁决，本方案不自行决定。

### 1.2 非目标
- 不强制终止已有 P1 流（D7），不承诺零流量；
- 不解决 SL-1 跨重启保证；不新增服务/注册表/`Global\` 对象（除非另批）；
- 本轮不改代码、不部署、不启动服务/硬件；不改 Qwen3-VL 协议、语音/运动/舵机/设备控制；
- 不修改 `G:\BB8\repo\**`；不改非运行副本 `G:\BB8\vision\**`（除非单独部署同步批准）。

### 1.3 术语（Review2 补充）
- **CameraGate**：`Local\BB8CameraGate`，线程所有权，权限 `MUTEX_MODIFY_STATE | SYNCHRONIZE`。
- **FAULT/PENDING/UNKNOWN/terminal** 同前；**terminal hold**：标记持久化失败/UNKNOWN 时不释放 gate、当前线程保持存活，按 SL-1 人工处理。
- **事务提交点（DC-1）**：`recovery_committed` 审计记录成功 `flush+fsync`，且 pending 已验证不存在；Gate 释放在提交点之后。
- **线性化点（DC-5）**：持 gate 期间完成共享帧校验并复制出不可变 `bytes` 快照、释放 gate 之前那一刻；之后的发送属于在途请求。
- **legacy_capture**：P1 不活跃且配置允许时，经 gate + fault 检查的 `/capture` 兼容路径；**p1_shared**：P1 活跃时只读共享帧。
- **Bridge 视觉总开关**：`BB8_VISION_ENABLED`（默认 `0`，待批），仅覆盖 Bridge 侧入口，**不覆盖 P1**。

---

## 2. 现状摘要与根因链

完整映射见 `F1_F8_ROOT_CAUSE_MAP.md`；行号来自当前程序基线。

| 发现 | 当前证据 | 根因/影响 |
|---|---|---|
| F1 | 无 `CAMERA_FAULT`/gate/recover 符号；文档提交未改程序 | 无 fail-closed 基础 |
| F2 | `p2_frame_source.py:98-100` 把 `WAIT_ABANDONED` 记为 `abandoned`；`:398-406` 继续连流 | 异常终止未确认即访问相机；恢复程序同样可能成为第一接管者，必须一并修复 |
| F3 | `bridge.py:2934-2959` 回退 `/capture`；`capture_image():2888-2922` 无 gate；`vision_watch:3077`、`remember_face:4582`、`recognize_face:4597` 直接调用 | 四入口绕过闸门，与 P1 流抢占 |
| F4 | 仅 `P2_LATEST_FRAME` 控制 `vision_look` 分支 | 开关不是全入口安全边界 |
| F5 | `p2_frame_source.py:359-369`、`:458-463` 线程竞态 | 自建采集线程生命周期缺陷 |
| F6 | 无预检/持久故障/terminal | 新进程可重新访问相机 |
| F7 | `FrameStore.get():226-233` 只看年龄 | 旧帧可能送 VL |
| F8 | 无恢复/Session/TCP；停止脚本漏形式 | 无法受控恢复 |
| 入口缺口 | `bb8_context.py:26-34` 直连 `/status`；`CAM_URLS:2740-2741` 多地址 | D6 清单不完整，D4 单 IP 可能漏检 |
| P1 现状 | `observer.py:88-114,290-302` 无 gate/preflight/身份 | 是否可改由 DC-3 裁决 |

---

## 3. Review5.5.1 设计矛盾与未决项（Review2 摘要）

必须先读 `DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md`。要点：

- **DC-1**：提交点重定义为 `recovery_committed` 落盘；提交前/后语义见 §5.2；未证明前仍标未解决；
- **DC-2**：SL-1 未解决，不得删验收项；
- **DC-3**：P1 完全冻结 vs 最小安全加固两架构待裁决，本方案不自行解冻；
- **DC-4**：`bb8_context._camera_online()` 推荐获准最小改动，否则标未覆盖绕过；多端点 TCP 待批；
- **DC-5**：共享帧线性化边界与在途请求边界见 §5.5；
- **DC-6**：`BB8_VISION_ENABLED` 是 Bridge 视觉总开关，不覆盖 P1；
- **DC-7**：Bridge Session 原子写/身份/缺失拒绝见 §5.2/§8.2；
- **DC-8**：生产形式仅 `-m`，脚本识别两种，未知解释器拒绝；
- **DC-9**：审计写失败保留标记/terminal hold；
- **DC-10**：D7 已有流/不承诺零流量与在途请求边界保留。

---

## 4. 统一 CameraGate 设计（目标方案，待审查）

### 4.1 模块与存放
新增纯标准库共享模块，供 P1（Python 3.12）与 Bridge（venv2 Python 3.11）导入，推荐 `G:\BB8\vision_p2\vision\`：
- `camera_gate.py`：`CameraGate`/`GateLease`/故障判定/`CAMERA_FAULT`/`CAMERA_RECOVERY_PENDING`/预检/terminal latch；
- `win_identity.py`：Session ID、进程创建 FILETIME、身份匹配、boot id（失败返回 `None`，不得退化）；
- 后续：`latest_frame_io.py`、`collector_event.py`、`frame_publisher.py`、`cam_discovery.py`、`fault_recovery.py`/`recover_camera_fault.ps1`。
- 导入/初始化失败 → 视觉子路径 fail closed，不回退旧 `/capture`。

### 4.2 命名对象与权限
- Gate：`Local\BB8CameraGate`（不擅改 `Global\`）。
- `OpenMutexW(MUTEX_MODIFY_STATE | SYNCHRONIZE, False, name)`；创建/打开/权限/WAIT_FAILED 失败一律拒绝。
- 超时：Bridge 单次操作 200ms；P1 启动上限 2000ms（待批）；P1 重连/共享帧读取 200ms；恢复脚本 WAIT_TIMEOUT 拒绝。参数集中定义、可测试。
- `GateLease` 记录 `owner_thread_id`；acquire/release 必须同线程；`ReleaseMutex` 失败记录并触发终态，禁止跨线程/线程池释放。

### 4.3 判定与故障协议（所有接管者统一，含恢复程序）
适用对象明确包括：**P1 `_connect()`、Bridge `capture_image()`、共享帧读取、恢复程序 `fault_recovery.py`**；恢复程序不豁免。

1. 进程 `terminal` latch 已置位 → 直接失败，不取 gate、不建 socket。
2. 启动预检（每进程首次）：父目录可访问、两标记明确不存在、可逆写探针成功；失败/不确定 → 禁用相机子路径，不得凭“没有标记”判 CLEAR。
3. 同线程取 gate：
   - `WAIT_TIMEOUT` / `WAIT_FAILED` → 关闭句柄，失败，不建 socket；
   - `WAIT_OBJECT_0` → 第 4 步；
   - `WAIT_ABANDONED` → 当前线程已获所有权，**必须先持 gate 持久化 `CAMERA_FAULT`**（`O_CREAT|O_EXCL`；`EEXIST` 用显式 `stat` 确认；写诊断 JSON 尽力；只读属性失败仅记录）：
     - 成功或确认已存在 → 不访问相机、不同情况下不删标记；同线程 `ReleaseMutex+CloseHandle` 后返回失败；
     - 创建失败或无法确认 → **不释放 gate**、置 terminal、当前线程保持存活，按 SL-1 人工/物理隔离；记录 `fault_persist_failed`。
4. 持 gate 后重读两标记（不缓存）：父目录不可访问 → UNKNOWN；fault/pending 存在 → FAULT/PENDING；明确均不存在 → CLEAR；其他错误 → UNKNOWN。
   - CLEAR：同一租约内完成操作后同线程释放；
   - FAULT/PENDING：禁止相机，可释放，不置 terminal（受控恢复后可继续）；
   - UNKNOWN：禁止相机，不释放 gate，terminal hold。
5. check-then-act 不覆盖同权限恶意进程与 SL-1；**恢复程序作为第一接管者必须遵循同一协议**，不得以“我是恢复程序”为由直接释放 gate 或删除标记。

### 4.4 读取语义与诊断
- `read_fault_state()` 返回 CLEAR/FAULT/PENDING/UNKNOWN 及 errno；禁止只用 `os.path.exists()`。
- 内容仅诊断；存在即 FAULT；恢复所需 `session_id` 解析失败 → 拒绝恢复。
- 结构化日志：`gate_wait_result`、`fault_state`、`fault_persist_ok/failed`、`terminal_hold`、`gate_release_failed`、`recovery_commit`、`p1_active`、`frame_source`、`capture_denied(reason)`；不含图像；路径仅 `G:\BB8\data\vision\*`。

---

## 5. 故障锁存、预检与受控恢复设计

### 5.1 标记与权限
- `G:\BB8\data\vision\CAMERA_FAULT`：`O_CREAT|O_EXCL` 原子创建，存在即故障；内容诊断字段建议 `v, fault, detected_by, detected_at_wall, boot_id, session_id, pid, proc_start_filetime, gate_name, detail, recovery_required`；正常退出/停止/重启不得删除。
- `CAMERA_RECOVERY_PENDING` 同理，存在即“恢复未完成/事务未提交”。
- ACL/只读属性/删除权限属 G1 实测；P1/Bridge 不需删除权限；恢复脚本需清除只读后删除；同权限恶意进程可绕过（信任边界）。

### 5.2 受控恢复流程（Review2 修订）
操作员显式执行 `recover_camera_fault.ps1 -ConfirmAllCameraStopped`（建议确认短语/`-FaultId`），禁止 P1/Bridge 自动调用。单线程 Python 恢复进程完成 gate/检查/删除/释放全在同一线程；P1/Bridge 必须先停，guard 不得自动拉起。

**前置条件（全部通过才允许删除任何标记）**
1. P1 已停止：枚举 `Win32_Process`，命令行识别 `-m observer.run_observer` 或路径/文件名 `run_observer.py`（两种形式都识别）；`ExecutablePath` 必须在白名单，**未知解释器/不可读 → 拒绝恢复**；任何 P1 候选存在/不同 Session/无法确认 → 拒绝；`status.json` 存在则 `session_id`/`pid`/`proc_start_filetime` 必须匹配。
2. Bridge 已停止/维护态：无 Bridge 进程/请求线程；`bridge_session.json` 历史存在、可读、身份与 Session 一致（缺失/损坏/不可确认 → 拒绝，见 DC-7）。
3. TCP 无旧连接：候选 IP 全部端点（STA/AP/MAC 发现 IP，按 DC-4 裁决覆盖）；`Get-NetTCPConnection` 远端 80/81；仅允许 `Closed/DeleteTCB/TimeWait`；其余状态及未知状态拒绝；等待 `≥2×CAPTURE_TIMEOUT`（≥6s）复查；查询失败 → 拒绝。
4. 标记可读且状态明确：fault JSON 含 `session_id` 且等于恢复 Session；损坏/缺字段/权限不足 → 拒绝；仅 pending 分支同样可核验。
5. Session 一致：恢复自身/标记/P1 status/Bridge 记录/候选进程逐项一致；不改 `Global\`。
6. 取 gate：`WAIT_TIMEOUT/WAIT_FAILED` → 拒绝；**`WAIT_ABANDONED` → 按 §4.3 故障发现者协议先持久化 `CAMERA_FAULT`**：成功→不访问/不删标记/同线程释放后退出非零；失败→**不释放 gate**、terminal hold、保持线程存活，进入 SL-1 人工处理；不得把 ABANDONED 当普通失败直接释放。取到 `WAIT_OBJECT_0` 后再次复查 P1/Bridge/TCP。
7. **恢复事务与提交点（DC-1/DC-9 修订）**：
   1. `O_CREAT|O_EXCL` 创建 `CAMERA_RECOVERY_PENDING`；若已存在，视为上次未完成，重新核验全部前置；创建失败 → 不删 fault，退出非零；
   2. 写 `recovery_started` 审计（attempt_id、Session、操作员、fault 摘要、时间），`flush+fsync`；失败 → 按 §5.2 失败路径；
   3. 清除只读并删除 `CAMERA_FAULT`；不存在（仅 pending 分支）跳过；显式 `stat` 验证 fault 明确不存在；
   4. 审计可写探针；删除 `CAMERA_RECOVERY_PENDING`；显式 `stat` 验证 pending 明确不存在；
   5. **提交点**：追加 `recovery_committed` 审计（attempt_id 与 started 匹配），`flush+fsync`；成功才表示恢复事务提交；
   6. 同线程 `ReleaseMutex+CloseHandle`（在提交点之后，释放本身不是提交点）。
8. **失败语义**：
   - **提交点前失败**（任一前置/删除/验证/审计失败，或 pending 已删但 committed 未落盘）：尽量重建/保留 `CAMERA_RECOVERY_PENDING`（`incomplete`），fault 保持原状态；重建失败或无法确认 → **不释放 gate**、terminal hold、SL-1；退出非零；同 Session 下一取得者若见 ABANDONED 按 §4.3 写 fault；系统重启时启动预检发现 `started` 无 `committed` → UNKNOWN/fail closed；
   - **提交点后失败/重启**：`recovery_committed` 已可靠落盘，故障已获授权解除，两标记缺失为预期 CLEAR；gate 释放失败仅记运维异常，不改变安全状态；
   - 上述重启语义依赖审计日志可靠持久 + 启动预检核验；**未由 W28 扩展证明前 DC-1 保持未解决，不得宣称通过**。
9. 恢复成功不等于安全评审通过；后续仍需正常启动检查与验收。

### 5.3 启动/运行期检查
- P1 启动（仅架构 B 获批时）：`enabled=true` 且非 replay → 预检 → gate → InstanceLock → status(starting，含身份) → SetEvent（手动复位事件）→ `_connect()` 使用启动租约 → 成功后释放；失败清理顺序“事件/status → InstanceLock → gate”，全在主线程。
- P1 重连：每次 `_connect()` 内重新取 gate 重读 fault/pending；ABANDONED 按 §4.3。
- Bridge：启动原子写 `bridge_session.json`（失败禁视觉）；首次相机操作前预检；每次 `capture_image()` 取 gate 重读；长驻进程 FAULT 恢复后不自动清 terminal。
- 共享帧读取：按 §5.5 线性化边界。

### 5.4 `BB8VisionCollectorActive` 生命周期（手动复位事件）
- 创建：`CreateEventW(NULL, TRUE, FALSE, "Local\\BB8VisionCollectorActive")`——**手动复位（bManualReset=TRUE）**、初始非信号态；仅 P1 创建/置位/复位/关闭，Bridge 只 `OpenEventW(SYNCHRONIZE)` 查询，不得复位。
- 置位：P1 成功取得 InstanceLock、写完带身份的 `status(starting)` 之后、连接摄像头之前 `SetEvent`。
- 复位/关闭：P1 优雅退出 `close()` 中先 `ResetEvent` → `CloseHandle` → 写 `stopped` → 释放 InstanceLock → 释放启动 gate；崩溃时事件保持信号态，但 pid/start_filetime 身份校验失败仍按 ACTIVE。
- 身份校验：Bridge 查询事件后必须用 `OpenProcess/GetProcessTimes` 核对 `status.json` 的 pid/start_filetime/Session；`OpenProcess` 返回 NULL（W8 前任意错误码）、事件不存在（`ERROR_FILE_NOT_FOUND`）、`WAIT_TIMEOUT`、`WAIT_FAILED`、权限不足、Session 不一致 → **一律按 ACTIVE fail-safe**，不 `/capture`、共享帧拒绝。

### 5.5 共享帧读取线性化边界（DC-5）
- 读端：同线程取 gate → 重读 fault/pending → 单次 open+完整 read+校验（magic/version/header_len/boot_id/valid/tick/长度/sha256/JPEG/publisher pid+start_filetime+Session）→ 复制为不可变 `bytes` → 同线程释放 gate → 再调用 VL。
- **线性化点 = 持 gate 完成校验与复制、释放 gate 之前那一刻**；gate 释放后该帧属在途请求，允许继续送 VL，即使其后 fault 被建立；**不承诺故障发生后立即取消在途 VL**。若产品要求即时取消，需另批机制，本方案不提供。
- 若复制完成前发现 fault/pending/UNKNOWN → 丢弃并返回失败；UNKNOWN 不释放 gate 并 terminal。VL 调用不在持 gate 期间执行。

---

## 6. 线程生命周期与并发保护

1. P2 自建采集线程移除：`_Client`/`_Mutex`/`FrameStore`/`FrameSource` 流路径不再在生产路径；旧测试仅历史证据。
2. Bridge 请求线程：`capture_image()` 在调用者线程完成 acquire→检查→HTTP→release；`vision_watch` 每采样独立 gate，不跨 sleep；ABANDONED 持久化失败/UNKNOWN 的 terminal 线程保持存活并持 gate，非相机服务继续（E51，需 W19/W24 验证）。
3. P1 发布线程（架构 B 且 `share.enabled=true` 时）：单槽 daemon、锁内替换、有界 join（≤1s）、停止超时保留引用不重启、全 try/except 隔离；`share.enabled=false` 不建线程/不写文件；单快照 open+read 校验，不二次打开/mmap。
4. P1 单实例锁：不改既有 `Local\BB8VisionObserverP1` 语义；正常运行不持 gate；启动租约同主线程释放。
5. 恢复脚本：同一单线程进程完成 gate/检查/删除/释放；ABANDONED 持久化失败时按 §4.3 terminal hold，不得跨进程/跨 runspace 转交 gate。

---

## 7. 默认关闭机制与全入口策略

### 7.1 入口清单（含 `bb8_context` 明确处理）

| 入口 | 当前行为/位置 | 目标门禁（Review2） |
|---|---|---|
| `/capture` 原语 | `bridge.py:2888-2922`；`_fetch_jpeg_tolerant:2816-2885` | 内部总开关、预检、gate、fault/pending、P1 活跃复核；禁止绕过 |
| `vision_look` | `:2926-3006`，P2 分支 `:2934-2956`，回退 `:2959` | 统一 `_acquire_vision_frame`，删除 P2 自建流 |
| `vision_watch` | `:3064-3113`，采样 `:3077` | 每采样统一取帧，不跨 sleep 持 gate |
| `vision_observe` | `:3115-3123` | 随 `vision_look` |
| `remember_face` / `recognize_face` | `:4581-4590` / `:4593-4626` | 各取帧一次，同帧保存/校验/VL |
| `self_camera_look` 分发 | `:515,1819,3742-3757,3937-3964` | 最终落到统一入口，不新增旁路 |
| `bb8_context._camera_online()` | `bb8_context.py:26-34` 直连 `/status` | **明确处理**：推荐批准最小改动，关/fault/unknown 时不打开 socket；获准时经 gate+fault 仅做 `/status`；未批准则标“未覆盖绕过”，不得声称全入口覆盖（DC-4） |
| P1 `/stream` | `observer.py:290-302` / `mjpeg.py:127-146` | 架构 B 获批后 `_connect()` 内强制 gate/fault；启动租约覆盖窗口 |
| P1 共享帧 | 计划新增 | 按 §5.5 线性化；故障返回失败 |
| 恢复脚本 | 新增 | 同 gate 协议，ABANDONED 不豁免；不统计为视觉服务入口 |

> Phase 5/6 必须再次静态枚举 `capture_image|_fetch_jpeg_tolerant|MjpegClient|socket.create_connection|/capture|/stream|/status|CAM_URL|CAM_URLS|192.168.`，新入口一律纳入或明确排除。

### 7.2 默认关闭与模式策略
- P1：`config.enabled=false`、`share.enabled=false`、`camera.dynamic_ip=false` 默认不变；生产形式仅 `python -m observer.run_observer`。
- P2：`BB8_P2_LATEST_FRAME=0` 仅为 P1 不活跃时的回退策略，不是安全边界。
- **Bridge 视觉总开关（DC-6 待批，非全局）**：`BB8_VISION_ENABLED` 默认 `"0"`，只覆盖 Bridge 侧全部视觉入口及获准后的 `_camera_online()`；**不覆盖 P1**。不得称为“全局视觉开关”；若需覆盖 P1 的全局开关需另批 P1 改动（架构 B 额外项）。关闭时 Bridge 各入口直接失败，不取 gate、不建 socket。
- P1 活跃判定：按 §5.4 手动复位事件 + 身份，UNKNOWN/不存在 → ACTIVE。
- 四状态矩阵（故障锁存最高优先级）：

| P1 | P2 | Bridge 四入口 | 摄像头连接 |
|---|---|---|---|
| 活跃/启动中/UNKNOWN | 0 或 1 | 只读 P1 共享帧；无有效帧/300ms 超时 → 失败，不 `/capture` | 仅 P1 一条 `:81/stream` |
| 不活跃 | 0（且 Bridge 开关/legacy 允许） | `capture_image` 内 gate+fault+复核不活跃 → legacy 单帧 | 仅单帧 HTTP |
| 不活跃 | 1 | 失败 | 无 |
| 任意 | fault/pending/UNKNOWN/terminal | 全部失败，不建 socket | 不新建/不抓图（已有流见 D7） |

---

## 8. P1 已交付功能保护与生产 Bridge 修改边界

### 8.1 P1 保护与 DC-3 未决
- 默认行为不变：`enabled=false` 不创建 Observer/不取 gate/不连相机；replay 不取 gate；检测器/事件/回放/MJPEG 解析/单实例锁语义不改。
- **本方案不自行决定解冻 P1**。两种架构能力差异见 `DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md` DC-3：架构 A（完全冻结）下 Phase 2/3 不可实施、相关验收标“不可实施（非通过）”；架构 B（最小加固）须用户明确批准，且共享帧发布另批。
- 回归门禁：P1 现有 65 项必须通过且不降断言；新增 additive 字段需审查；禁止为迁就 P2 改 P1 已交付语义。
- 唯一代码源 `vision_p2\vision`；`G:\BB8\vision` 副本不直接改。

### 8.2 生产 Bridge 修改边界
- 唯一允许修改的生产代码文件：`G:\openmuse\xiaozhi-server\bridge\bridge.py`；`G:\BB8\repo\**` 禁改。
- 限定视觉/策略块：导入共享模块；`BB8_VISION_ENABLED`（Bridge 总开关）、`_acquire_vision_frame`、`_query_p1_active`、Session/预检；`capture_image()` 内部强门禁；四入口统一；`main()` 原子写 `bridge_session.json`；不改运动/语音/任务/记忆/VL 协议。
- `bb8_context.py` 在边界外：按 DC-4 批准后才改，否则标未覆盖绕过。
- guard/启动脚本、环境变量持久化均需单独批准；`G:\BB8\vision\**` 副本不在改动列表。
- `p2_vision.py` 不改摄像头逻辑；`p2_frame_source.py` 去自建流。

---

## 9. 分阶段实施顺序（条件化，全部本轮不实施）

| 阶段 | 名称 | 关键改动 | 依赖/前置 | 主要风险 | 验收/回滚 |
|---|---|---|---|---|---|
| 0 | 审查与基线冻结 | 不改代码；裁决 DC-1–DC-10、DC-3 架构、G1/G2；备份哈希 | 本轮方案审查通过 | 未批准越界 | 证据 `baseline_snapshot.txt` |
| 1 | 共享安全核心 | 新增 `camera_gate.py`/`win_identity.py` + 测试；不接入入口 | Phase 0；W18/W23/W24/W26 | Windows 语义/权限误判 | O15–O20/O24/O26/W23/W24；删新文件回滚 |
| 2 | P1 安全加固 | 仅架构 B 批准：observer `_connect()` 门禁、预检、status 身份、手动复位事件 | Phase 1；P1 解冻批准 | P1 回归/锁顺序 | P1 65 + O29/W18/W19/W35；备份恢复；架构 A 下标不可实施 |
| 3 | P1 共享帧/活跃事件 | 仅架构 B + 共享帧另批：`latest_frame_io.py` 等，默认 false | Phase 2；W4/W14/W20 | 主循环阻塞/线程竞态 | 65 + O1–O13/W20；配置回滚 |
| 4 | 恢复工具/停止脚本 | `fault_recovery.py`/PS1；两种形式识别；**ABANDONED 第一接管者测试**；**commit 点前后故障注入**；Bridge session 记录格式落地 | Phase 1–3；DC-1/4/7/8/9 裁决 | 误删标记、漏识别、gate 异常释放 | O26–O28/O41/O42/W31–W34/W28 扩展；拒绝不删 marker |
| 5 | Bridge 统一门禁/P2 去流 | `bridge.py` 全入口/总开关/session/同帧 face；`p2_frame_source` shim；`bb8_context` 仅批准后改；§5.4/§5.5 生命周期 | Phase 1–4；DC-4/5/6/7 裁决 | 语音旁路破坏、默认值变更 | O29–O40/W35/W36/W37；四入口 socket=0 |
| 6 | 联合故障注入/部署门禁 | 双 Python 全测、W 系列、提交点/在途帧/未知解释器/审计失败注入、文档清单 | Phase 1–5；G1/G2 实测 | mock 当真实证明 | 全矩阵证据，不通过阻断 |
| 7 | 真机验收 | 电源门禁后 R1–R20 + R19/R20；受控故障/恢复 | Phase 6 + 独立批准 + G1 | 损坏硬件/已有流 | R 系列记录；不通过不得声称安全验收 |

> 新增测试编号见 `REVIEW5_5_1_ACCEPTANCE_MATRIX.md`：O41（恢复程序第一接管者 ABANDONED）、O42（提交点前后失败/重启）、W36（手动复位事件生命周期）、W37（线性化/在途）、FI-17（同 O41），均为计划项，**未执行**。

---

## 10. 测试与验收边界

1. 静态/只读：grep/调用图只证明文本存在，不是安全证明。
2. 离线 mock（双 Python `-B`）：O15–O42；断言故障/UNKNOWN/总开关关闭时 socket 调用 0 次、VL 调用 0 次；新增 O41/O42 覆盖恢复程序第一接管者与提交点。
3. Windows 真实 API（不连摄像头）：W18/W19/W23/W24/W26/W28–W37；W28 扩展验证提交点前后重启语义；W36 手动复位事件；W37 线性化/在途。
4. 故障注入：强杀持 gate 线程/进程（含恢复程序作为第一接管者）、标记写失败/权限/只读/磁盘异常、恢复各步中断与提交点前后重启、审计写失败、四入口并发、P1 活跃竞态、未知解释器恢复。
5. 真机（Phase 7）：仅审批+电源门禁+G1 后执行；不得把文档/静态/普通单测/模拟进程写成真机验证。

---

## 11. 风险与回滚

详见 `RISKS_AND_ROLLBACK.md`。摘要：
- 不可解决/未决：SL-1（DC-2）、DC-1（未证明前）、D7 零流量/在途取消、同权限信任、跨 Session `Local\`、摄像头侧资源、`bb8_context` 边界、旧 `/capture` 默认值。
- 回滚：Phase 1 删新文件；Phase 2–5 用 Phase 0 备份恢复并校验 SHA-256；回滚前停相机访问、检查 fault/pending；**禁止带 marker 运行不识别 marker 的旧代码**，先物理隔离或受控恢复；紧急止血 `BB8_VISION_ENABLED=0`（若已部署）、停 Bridge/P1、物理断电；不删除故障标记“伪装正常”。

---

## 12. 门禁、停止条件与本轮结论

### 12.1 审批门禁
- ChatGPT 对 Review2 再次独立审查通过；对 DC-1–DC-10 与 DC-3 架构给出裁决；
- 范围批准：P1 架构 A/B 选择、唯一部署路径、`bb8_context.py` 是否修改、Bridge 总开关、多端点 TCP、审计作为提交记录；
- G1：W23/W24/W26/W28/W30 证明故障存储异常可检测；异常时停 P1/Bridge 并物理隔离；
- G2：P1/Bridge/恢复同 Session（W16/W17）；
- 生产 Bridge 重启/配置修改/真机连接均单独批准；电源门禁前禁止 R 系列。

### 12.2 停止条件
- 发现新设计矛盾先列出，不自行改设计；
- 安全性质无法用可执行测试证明（SL-1、DC-1 未证明前、D7 零流量/即时取消）必须标未解决，不得用文档/静态/单测替代；
- 超出批准边界（`bb8_context.py`、`Global\`、新服务、P1 额外语义）先返回审批。

### 12.3 本轮结论
- 本轮只修订方案文档与证据，**未改代码/配置/未启动服务/未连硬件/未进入 Phase 1**。
- 等待 ChatGPT 再次审查；批准前不得实施。SL-1、D7、DC-1（未证明前）保留未解决/边界声明，不因本次修订而降低验收标准。
