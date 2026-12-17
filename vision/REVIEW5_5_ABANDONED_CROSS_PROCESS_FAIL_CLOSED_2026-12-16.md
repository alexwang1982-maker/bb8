# BB-8 P2 Review5.5：WAIT_ABANDONED 跨进程故障隔离（fail-closed）

> 日期：2026-12-16（系统日期已到 12-17，本文件名沿用 Review 编号日期）　性质：**只读审查 + 文档修订**（未修改任何程序代码、配置、固件、生产 Bridge；未启动 P1/P2；未连接摄像头；未做真机测试；未删除/覆盖历史证据）。
> 基线：`G:\BB8\vision_p2` 分支 `review5.5` HEAD `9526549079ce82d6ecf144c38e5fe05db97aa913`（审计提交，其父为 `3305d71`），工作树 clean；未修改本地 `master` 主分支。
>
> **Review5.5.1 集中修订（2026-12-17）**：基于独立审计 `9526549` 与 `review5.5_readonly_audit/AUDIT_REPORT.md`，本文新增 **§14**，集中修订 D1–D7：安全边界、恢复 Session、两阶段恢复标记、TCP 状态、P1 启动形式、强制门禁层、已有流语义。**§14 与本文其他章节冲突时以 §14 为准**；旧版本/审计材料保留在 Git 历史，不新建 Review5.6。
> 本文档修订 Review5.4 §5/§7/§8/§9/§10/§11。语义一律三类标注：**[文档语义]**（Windows 公开文档描述，本机未复测）、**[设计推导]**、**[必须实测]**（未运行验证，不得写成已验证）。

---

## 0. 结论摘要

1. **问题成立**：Review5.4 的 `gate_degraded=True` 是 Bridge 进程内变量，P1 不可见；Bridge 释放 CameraGate 后，P1（或另一个 Bridge 请求线程）可能重新取得锁并连接/抓图，而旧 `/capture` 连接或 P1 流是否真正关闭未确认。
2. **方案：跨进程持久故障标记文件（存在即故障）**：`G:\BB8\data\vision\CAMERA_FAULT`。用 `os.open(O_CREAT|O_EXCL)` 原子创建；**文件存在本身即故障状态**，内容仅诊断；不依赖 CameraGate 或任何已 abandoned 的 Mutex 保护，因此无循环依赖。故障状态跨进程、跨 Session（文件系统）、跨进程重启/系统重启持续存在；只有受控恢复流程可删除。
3. **任一方遇到 `WAIT_ABANDONED`**：必须在**仍持有 CameraGate** 时先尝试持久化故障标记：
   - 标记创建成功（含已存在且可确认）→ 可以释放 CameraGate，但该次操作失败；后续所有相机操作因标记而失败；
   - 标记创建失败/无法确认 → **不得释放 CameraGate**，不得访问摄像头，进程进入 terminal fail-closed（持有锁、拒绝相机操作），记录并等待人工处理。**此时跨重启的持久保证无法证明（见 §6 未解决项），不得宣称绝对安全。**
4. **每次取得 CameraGate 后、任何相机操作前**都必须重新读取故障标记：
   - 明确不存在（`os.stat` 返回 `FileNotFoundError` 且父目录可访问）→ 允许继续；
   - 标记存在/内容损坏/空 → 故障，禁止相机操作，释放 gate（若确认标记存在）；本次失败；
   - 读取错误（权限/IO/父目录不可用/无法区分）→ **UNKNOWN → 禁止相机操作，且不释放 gate**（terminal，防其他进程取得）；不得仅依赖进程内变量。
5. **不自动清除**：释放 Mutex、进程退出、P1/Bridge 重启、系统重启都不会清除标记；只有受控恢复脚本在所有相机访问已停止、旧连接已核实关闭、故障标记可读/可删除时才能删除；条件不满足一律拒绝。
6. **机制评估**：文件标记（O_EXCL）作为主存储；命名事件/Mutex 不持久、不能单独用；注册表可作为可选冗余镜像但需额外 ACL/一致性；独立恢复协调器会引入新服务/部署依赖，不建议；共享内存不跨重启。**所有持久存储都不可用/不可写且相关进程最终退出/重启的场景，无法证明故障状态持续——明确列为未解决，不得编造保证。**
7. 生命周期图、状态机、异常路径、四状态矩阵补充、Windows 真实 API 测试矩阵已更新（§5–§10）；全部 Windows 运行时行为仍为 **[必须实测]**。

---

## 1. 基线证据（源码/文档位置）

| 事实 | 证据 |
|---|---|
| Review5.4 原方案 | Review5.4 §5.2/§8：`WAIT_ABANDONED` 时 Bridge `gate_degraded=True`（进程内），P1 启动失败；未设计跨进程持久状态 |
| CameraGate 获取/使用 | Review5.4 §6：P1 启动最早拿闸门直到首次连接完成；Bridge 每个 `/capture` 请求线程同线程拿闸门→复核活跃→抓图→释放；权限 `MUTEX_MODIFY_STATE|SYNCHRONIZE` |
| P1 启动顺序 | Review5.3/5.4 §5：闸门 → InstanceLock → 写 status 新身份 → CreateEvent/SetEvent → 连接摄像头 → 释放闸门 |
| P1 连接点 | `G:\BB8\vision\observer\observer.py:290-302` `_connect`；`:162-238` `_run_stream` |
| Bridge 抓图点 | `G:\openmuse\xiaozhi-server\bridge\bridge.py:2888-2922` `capture_image`；视觉入口 `:2959,3077,4582,4597` |
| 数据目录 | `G:\BB8\data\vision`（P1 status/events/evidence 所在）；新故障标记放在同目录，权限沿用 |
| 生产 Bridge | `G:\openmuse\xiaozhi-server\bridge\bridge.py`（唯一允许改；repo 禁改）；本轮未改 |

---

## 2. 问题描述（Review5.4 缺口）

Review5.4 在 `WAIT_ABANDONED` 后的处理：

```
Bridge: gate_degraded=True（仅本进程内存）→ ReleaseMutex → 后续本进程 /capture 拒绝
P1:     启动失败退出（不连摄像头）
```

缺口：
- P1 看不到 Bridge 的 `gate_degraded`；Bridge 释放 CameraGate 后，P1 可以正常取得 gate 并连接摄像头——但导致 abandoned 的旧 `/capture` 连接可能仍存在（Bridge 请求线程异常终止、进程仍存活时）。
- 反之，P1 持锁线程终止而进程存活时，Bridge 拿到 `WAIT_ABANDONED` 后释放 gate，新的 P1/Bridge 线程也可能继续访问摄像头；旧 P1 流是否关闭未确认（已有流语义见 §14 D7）。
- 进程重启后内存标记消失，故障状态被"自动清除"。
- 只检查一次故障状态与执行相机操作之间存在 check-then-act 竞态；需要证明不会在故障状态未知时访问摄像头。

---

## 3. 跨进程故障状态设计：文件标记（存在即故障）

### 3.1 存储位置与格式

- 路径：`G:\BB8\data\vision\CAMERA_FAULT`（固定路径；与 P1 status/events 同目录；可由配置 `camera_fault.file` 覆盖，但必须在同一数据目录，且不得在 C 盘）。
- **存在语义**：文件存在 = 全局故障；内容不参与"是否存在"的判定（空文件/半写/损坏仍是故障）。这是为了避免"内容写入中断导致看起来没有故障"。
- 建议内容（仅诊断；解析失败不影响故障判定）：

```json
{
  "v": 1,
  "fault": "camera_gate_abandoned",
  "detected_by": "p1|bridge",
  "detected_at_wall": "2026-12-16T...+08:00",
  "boot_id": "<32 hex>",
  "session_id": 1,
  "pid": 1234,
  "proc_start_filetime": "133...",
  "gate_name": "Local\\BB8CameraGate",
  "detail": "WAIT_ABANDONED; camera resource state unconfirmed",
  "recovery_required": true
}
```

- 创建：`os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)`；创建成功后写上述 JSON（尽力）→ `flush`/`close`；随后 `SetFileAttributesW(path, FILE_ATTRIBUTE_READONLY)` 降低误删概率（[必须实测] Windows 行为/ACL）。
- 若创建返回 `EEXIST`：说明故障已存在；**必须能确认文件存在/可读**（见 3.2）；确认后无需重写（避免覆盖）。若无法确认 → UNKNOWN → 按 4.2 fail closed。
- 删除：**仅受控恢复脚本**允许；P1/Bridge 正常启动/停止/退出代码中禁止任何删除/重命名/清空。

### 3.2 读取与"明确不存在"的判定

- 读取必须在取得 CameraGate 之后（相机操作前）执行（§4.2），但**故障标记本身不依赖 CameraGate 锁保护**；CameraGate 只串行化相机操作与故障建立/恢复。
- 判定顺序：
  1. 先确认父目录存在且可访问（`os.stat("G:\\BB8\\data\\vision")` 成功且为目录）；父目录不存在/无权限/IO 错误 → **UNKNOWN**（不得判为"无故障"）。
  2. `os.stat(fault_path)`：
     - 成功 → 故障（无论内容是否可解析）；
     - `FileNotFoundError` → **CLEAR**（明确不存在）；
     - `PermissionError`/其他 `OSError` → **UNKNOWN**；
  3. 内容读取（诊断用）：`open(...,'rb').read()` 失败不影响故障判定（存在即故障）；若用于日志字段则按容错处理。
- 不允许只用 `os.path.exists()`：它把权限错误/父路径错误/卷不可用与"不存在"混在一起；本设计显式区分 `FileNotFoundError` 与其它 `OSError`，父目录先校验。
- 卷/磁盘不可用（G: 不存在）：父目录 `os.stat` 失败 → UNKNOWN → fail closed（禁止相机），不会被误判为 CLEAR。

### 3.3 权限、ACL 与信任边界

- P1 与 Bridge 通常同一用户；文件位于 `G:\BB8\data\vision`，继承目录权限。P1/Bridge 需要：创建/读取（正常故障建立/检查）；**不需要删除**。
- 建议 ACL：
  - 允许运行 P1/Bridge 的用户 SID：`FILE_GENERIC_READ | FILE_GENERIC_WRITE`（创建需要目录写权限，文件本身只读属性）；
  - **拒绝**普通用户/两个进程对该文件的 `DELETE`（或仅管理员/恢复账号可删），由恢复脚本以具备删除权限的身份运行；
  - 恢复账号需能清除只读属性并删除；若 ACL 配置失败 → 不允许启用故障保护（fail closed，见 §6 未解决）。
- **信任边界**：同用户/管理员拥有删除权限的恶意进程可以删标记；本设计只防"故障/重启/正常代码误清除"，不防同权限恶意绕过。必须在部署文档声明；若需要更强隔离，需独立低权限/服务账号与 ACL（另批，[必须实测]）。

### 3.4 生命周期（必须跨重启持续）

| 事件 | 故障标记行为 |
|---|---|
| 首次 `WAIT_ABANDONED` | 持 gate 创建标记（O_EXCL）；成功后释放 gate ×；失败则持 gate 不释放（§4.1） |
| Bridge/P1 正常退出 | 不删除、不清空；标记保留 |
| Bridge/P1 重启 | 启动时先读取：存在→拒绝相机访问；不自动清除 |
| 系统重启 | 文件在 G: 持久化；存在→拒绝；不自动清除 |
| 释放 CameraGate | 不改变标记 |
| 故障标记内容损坏/为空 | 仍视为故障；不解锁 |
| 受控恢复 | 满足条件后删除标记；之后新启动才可能 CLEAR |

---

## 4. 故障协议（P1/Bridge 共用）

### 4.1 遇到 `WAIT_ABANDONED`（同一线程、仍持有 gate）

```
WaitForSingleObject(gate, timeout) == WAIT_ABANDONED
  → 当前线程拥有 gate（abandoned 语义）
  → 尝试建立持久故障标记（O_CREAT|O_EXCL）：
      结果 A：创建成功 / 已存在且可确认存在
          → 标记已持久化（故障）
          → 不执行任何相机操作
          → 同线程 ReleaseMutex + CloseHandle（允许释放，因为故障已持久）
          → 返回失败；P1 启动失败；Bridge 本次失败
      结果 B：创建失败（权限/磁盘/IO/其他）或"已存在但无法确认"
          → 不得释放 gate（保持拥有，阻止其他进程取得）
          → 不执行任何相机操作
          → 进程进入 terminal fail-closed（记录错误码/路径；拒绝所有后续相机请求）
          → 不退出/不释放（若线程/进程最终死亡，跨重启保证见 §6 未解决项；安全边界与实施门禁见 §14 D1，不宣称跨重启 fail-closed）
```

- **为什么成功后可释放**：标记存在是持久故障；其他进程取得 gate 后会先读标记并拒绝。
- **为什么失败后不能释放**：没有持久证据；释放后另一方可能正常取得 gate 并访问摄像头。保持拥有是唯一能阻止其取得的手段；但这是进程内/内核对象级阻止，不跨重启。
- **P1 启动**：失败退出前必须按顺序清理（标记已持久/未持久分别处理；若未持久且持 gate，则不释放；见 §4.4 与 §5.3）。
- **Bridge 请求线程**：terminal 状态下该线程持有 gate 不能退出（退出会 release/abandon；abandon 又回到同类问题）；必须保持线程存活、拒绝后续操作，直到人工处理。设计上这是一个**受控挂起**（非崩溃），需在实现中明确日志与线程状态（[必须实测] 线程长期持有 mutex 的行为）。

### 4.2 正常取得 CameraGate 后（每次、任何相机操作前）

```
WaitForSingleObject(gate, timeout) == WAIT_OBJECT_0（或 ABANDONED 按 §4.1）
  → 读取故障标记（§3.2）：
      CLEAR（父目录可访问且文件明确不存在）
          → 允许执行相机操作（连接流 / /capture）
          → 完成后同线程 ReleaseMutex + CloseHandle
      FAULT（文件存在，含损坏/空）
          → 禁止相机操作；同线程 ReleaseMutex + CloseHandle（故障已持久）；返回失败
      UNKNOWN（权限/IO/父目录/卷不可用/无法区分）
          → 禁止相机操作；**不释放 gate**；terminal fail-closed；记录错误
```

- **每次**包括：P1 启动连接前、P1 重连每次 `_connect` 前、Bridge 每个 `/capture` 请求前；`vision_watch` 每个采样、face 每个取帧都经过统一入口。**强制执行层见 §14 D6（`capture_image()`/`_connect()` 内部）**。
- **不得**缓存"上次 CLEAR"的进程内结果；不得用 `gate_degraded` 等内存变量替代文件读取。
- **check-then-act 竞态证明**：
  - 相机操作只允许 gate 持有者执行；
  - 故障标记的**合法写入**只发生在 `WAIT_ABANDONED` 的 gate 持有者、且写完后才释放 gate；否则写入者不释放 gate；
  - 因此，当某进程持有 gate 并读到 CLEAR 时，其他合法进程不可能同时写故障标记（它们没有 gate）；读取后到相机操作之间不会有合法的新故障写入；
  - 唯一例外是外部同权限进程直接创建/删除文件（信任边界，§3.3）或恢复脚本；恢复脚本要求所有相机访问停止并持 gate。
- **不能依赖同一把已经被 abandoned 的 Mutex 来保护故障状态**：故障状态由文件存在性表达，原子性来自 `O_CREAT|O_EXCL`/文件系统，不依赖 CameraGate 的所有权；CameraGate 只用于串行化相机操作与故障建立，因此无循环依赖。

### 4.3 正常释放 CameraGate 的前置条件

- 只有当故障状态为 **CLEAR 或 FAULT（已持久）** 时才允许释放；
- **UNKNOWN 时不释放**（terminal hold）；
- P1 正常运行期间不持有 gate（启动连接完成后释放；后续重连每次拿 gate 并重新检查故障）；
- Bridge 每次 `/capture` 的 gate 生命周期限制在该请求线程内（§4.1/4.2）。

### 4.4 两个进程同时/先后发现

- CameraGate 是 mutex：多个等待者中，abandoned 时只有一个得到 `WAIT_ABANDONED` 并拥有；其他等待者随后得到 `WAIT_OBJECT_0`（在所有者释放后）或继续等待。
- 得到 `WAIT_ABANDONED` 的所有者负责建立标记；它释放后，其他等待者取得 gate 并读到 FAULT → 拒绝并释放（已知故障，安全）。
- 若所有者标记创建失败并 terminal hold，其他等待者永远拿不到 gate（超时/失败），不会访问摄像头。
- **两个发现者同时创建标记**：O_EXCL 保证只有一个创建成功；另一个得到 EEXIST 并确认存在（或 UNKNOWN→hold）。不会出现两个不同标记内容竞争；已存在内容不覆盖。
- **故障标记写入中断**：文件已存在（空/半写）→ 读取者按 FAULT 处理；不会误判 CLEAR；恢复需人工/受控流程。

---

## 5. 受控恢复流程

### 5.1 前置条件（缺一不可）

1. **P1 已停止**：无 `observer.run_observer` 进程（按命令行/可执行路径身份校验，不只 PID；启动形式覆盖见 §14 D5）；P1 的流连接已关闭。
2. **Bridge 已停止或处于明确维护态**：无该进程的 `/capture` 请求线程/连接；最稳妥是停止 Bridge 进程（生产重启需批准），并确认 `guard-robot24.ps1` 不会在恢复期间自动拉起 Bridge（临时停 guard 或维护开关）；否则恢复期间可能新起抓图。
3. **旧 HTTP/socket 已关闭**：从主机检查到摄像头 IP 的 `:80`/`:81` 无 `ESTABLISHED` 连接（`Get-NetTCPConnection -RemoteAddress <cam_ip> -State Established` 为空；等待 ≥2×`CAPTURE_TIMEOUT` 后复查；TIME_WAIT 不算活动连接）。摄像头 IP 用生产 `_cam_ip_by_mac()` 解析（若解析失败→拒绝恢复）。**该旧判据已由 §14 D4 扩展为全部非终态 TCP 状态。**
4. **故障标记可读且存在**（存在即故障；内容损坏/缺少 `session_id` 按 §14 D2 拒绝恢复，不再沿用“内容损坏不阻止恢复”）；若无法读取/权限不足 → 拒绝恢复。
5. **恢复脚本持有 CameraGate**（`MUTEX_MODIFY_STATE|SYNCHRONIZE`，同线程；Session 一致性按 §14 D2）：获取 `WAIT_TIMEOUT`/`WAIT_FAILED` → 拒绝；`WAIT_ABANDONED` → **不自动恢复**（说明仍有异常终止/资源未确认），要求人工进一步核查；`WAIT_OBJECT_0` 后保持持有到删除完成。
6. **明确恢复操作**：必须由操作员执行 `recover_camera_fault.ps1 -ConfirmAllCameraStopped`（建议再要求输入确认短语/`-FaultId` 匹配标记内容），不得由 P1/Bridge 自动调用。
7. **删除并验证**：清除只读属性 → 删除标记 → 再次 `os.stat` 确认不存在（父目录可访问）→ 写审计日志（时间/操作员/检查结果，不含图像）→ 释放 gate。任一步失败 → 标记保持/恢复失败，退出非零。**实际删除/验证序列按 §14 D3 的两阶段 `CAMERA_RECOVERY_PENDING` 执行。**

### 5.2 恢复失败/中断处理

- 删除失败（权限/只读/IO）→ 标记仍在 → 故障保持；释放 gate（若仍持有）后退出非零；不得反复尝试自动删除。
- 删除后验证失败/无法确认不存在 → 按 UNKNOWN，禁止相机；若标记可能已删但无法确认，必须人工检查（不得自动放行）。**该窗口由 §14 D3 的两阶段 `CAMERA_RECOVERY_PENDING` 关闭。**
- 恢复脚本在删除后、释放 gate 前崩溃：mutex abandoned；下一次取得 gate 的进程按 §4.1 重新建立故障标记（安全，回到故障态），恢复需重做。
- 恢复期间新 P1/Bridge 启动：它们等待 gate；恢复删除并释放后可能启动并看到 CLEAR。前提是旧相机访问确实已停止（前置条件 1–3）；若无法确认，恢复必须拒绝。
- **恢复不代表安全评审通过**：恢复只解除故障锁存，仍需按 Review5.3/5.4 的启动检查与测试重新验证。

---

## 6. 机制评估与不可保证项

| 机制 | 跨进程 | 跨重启/重启系统 | 原子性/一致性 | 依赖/复杂度 | 结论 |
|---|---|---|---|---|---|
| 文件标记 `O_CREAT\|O_EXCL`（存在即故障） | 是（文件系统） | 是（G: 持久化；除非被删除/磁盘损坏） | 创建原子；存在判定简单；内容可损坏但存在即故障 | 低；单点磁盘/权限 | **推荐主方案** |
| 命名事件/命名 Mutex | 同 Session 才共享 | **否**（对象在最后句柄关闭/重启后消失） | 事件 signaled 可查询但无持久性 | 低 | **不能单独使用**；最多辅助通知 |
| 注册表值（HKCU/HKLM） | 是（同用户/跨 Session） | 是 | RegSetValueEx 覆盖式；并发/ACL 需处理 | 中；C 盘注册表、权限/备份 | 可选冗余镜像，需另批与实测；不作为默认 |
| 独立恢复协调器（服务/进程） | 是 | 其自身状态需持久化 | 可集中序列化 | 高；新增服务/部署/可用性依赖 | 不推荐；违背最小改造 |
| 共享内存/文件映射 | 是（同机） | 否 | 需自定义同步 | 中 | 不满足重启持久 |
| 仅进程内变量（Review5.4） | 否 | 否 | — | 最低 | **已证明不足** |

**不可保证项（必须明确，不得编造）**：
- 若**持久化存储完全不可写/不可读**（G: 磁盘/权限故障）且故障检测进程最终退出/系统重启，则无法证明故障状态持续；本设计在进程存活期间通过"不释放 CameraGate"阻止相机访问，但**不能保证进程死亡/重启后仍阻止**。此时唯一安全措施是人工/物理隔离（如断开摄像头电源），不得声称软件已保证。**该条件为安全限制 SL-1，实施门禁见 §14 D1。**
- 若同权限的恶意/误操作进程直接删除故障标记或 ACL，软件无法阻止（信任边界）；只能通过 ACL/只读属性/审计降低风险。
- 恢复脚本无法枚举"摄像头侧"的所有旧连接（例如摄像头未及时关闭的 TCP 状态、其他主机/程序连接）；只能校验本机到摄像头的活动连接与进程状态，不能证明摄像头内部资源完全释放。
- 文件标记是单点（G:）；若磁盘损坏/目录被清理，故障状态可能丢失；是否需要注册表冗余/异地标记需用户决策。

---

## 7. 状态机与生命周期图

```
                    ┌──────────────┐
                    │    CLEAR     │  (父目录可访问 + 标记文件明确不存在)
                    └──────┬───────┘
                           │ 任一进程 WAIT_ABANDONED（持 gate）
                           ▼
                    ┌──────────────┐
                    │ ESTABLISHING │  创建 CAMERA_FAULT (O_EXCL)
                    └───┬──────┬───┘
             成功/已存在 │      │ 创建失败或无法确认
                        ▼      ▼
                ┌───────────┐  ┌──────────────────────────┐
                │  FAULT    │  │ FAULT_UNPERSISTED        │
                │ PERSISTED │  │ 持有 gate、不释放、不访问相机 │
                └─────┬─────┘  │ terminal fail-closed      │
                      │        │ 跨重启无法证明（未解决）      │
                      │        └──────────────────────────┘
                      │ 正常/重启启动读取 → 拒绝相机
                      │ 受控恢复（所有相机停止+连接核实+持 gate）
                      ▼
                    CLEAR（删除标记并验证）

每次取得 CameraGate 后：
  read fault:
    CLEAR  → 执行相机操作 → 释放
    FAULT  → 禁止 → 释放（已知故障）
    UNKNOWN→ 禁止 → 不释放（terminal）
```

---

## 8. 四状态矩阵补充（故障锁存维度）

| 状态 | P1 | Bridge/P2 | 相机访问 | 故障标记 | 行为 |
|---|---|---|---|---|---|
| 正常 CLEAR | 运行/停止 | 运行/停止 | 按原规则（P1 唯一流；Bridge 仅 P1 不活跃且 P2 关闭时 `/capture`） | 不存在 | 正常 |
| FAULT PERSISTED | 启动时读取→拒绝启动/退出；运行中不适用（故障发生时持 gate 的一方释放后，其他方拒绝） | 每个 `/capture` 读取→拒绝；P2 视觉入口失败 | **全部禁止**（无流、无 `/capture`） | 存在 | 需受控恢复 |
| FAULT_UNPERSISTED | 启动/重连遇到：持 gate、不连流、terminal | `/capture` 遇到：持 gate、不抓图、terminal | **全部禁止** | 不存在或无法确认 | 人工处理；跨重启未解决 |
| 恢复中 | 已停止（前置） | 已停止/维护（前置） | 恢复脚本持 gate，禁止其他相机操作 | 存在→删除 | 条件不满足则拒绝 |
| 恢复完成 CLEAR | 重启后按正常启动 | 重启后按正常 | 重新允许（仍需启动检查） | 不存在 | 恢复不等于验收通过 |

与 Review5.1/5.2/5.3/5.4 四状态矩阵的关系：原 P1/P2 开关矩阵仍有效，但**任何相机访问前增加"故障标记检查"门禁**；故障态优先级最高。

---

## 9. 异常路径（E35 起）

| # | 路径 | 期望 |
|---|---|---|
| E35 | `WAIT_ABANDONED` + 标记创建成功/已存在可确认 | 不访问相机；释放 gate；故障持续；P1 启动失败/Bridge 请求失败 |
| E36 | `WAIT_ABANDONED` + 创建失败（权限/磁盘/IO） | **不释放 gate**；不访问相机；terminal；记录；跨重启未解决 |
| E37 | 标记存在（空/半写/损坏） | 按 FAULT；禁止相机；不自动删；恢复需人工/受控 |
| E38 | 读取标记 PermissionError/IO/父目录/卷不可用 | UNKNOWN；禁止相机；**不释放 gate**；terminal |
| E39 | 标记明确不存在（父目录可访问） | CLEAR；允许按门禁继续 |
| E40 | 两个等待者：一个 WAIT_ABANDONED 建立标记，另一个随后 WAIT_OBJECT_0 | 后者读 FAULT→拒绝并释放；无相机 |
| E41 | 两个发现者尝试创建标记（理论/恢复并发） | O_EXCL 一个成功；另一个 EEXIST 确认；无法确认→terminal |
| E42 | 标记写入中断（创建后崩溃） | 文件存在→FAULT；不误判 CLEAR |
| E43 | 进程在标记失败后退出/被强杀 | gate 可能消失/abandoned；**跨重启无持久证据，未解决**；需人工/物理隔离 |
| E44 | 系统重启后标记仍存在 | 启动读取→拒绝相机；不自动清除 |
| E45 | 恢复条件不满足（P1/Bridge 未停、连接未清、gate 异常） | 拒绝删除；标记保留；退出非零 |
| E46 | 恢复脚本删除后崩溃/释放前崩溃 | gate abandoned；下一次取得者按 E35 重建故障；不误放行 |
| E47 | 恢复期间新 P1/Bridge 启动 | 等待 gate；恢复完成后若 CLEAR 才可能访问；恢复条件必须确保旧访问已停 |
| E48 | 标记被同权限外部进程删除/ACL 篡改 | 软件无法阻止（信任边界）；审计/ACL 降低；需人工核实 |
| E49 | G: 磁盘/目录不可用 | 父目录 stat 失败→UNKNOWN→禁止相机/持 gate；不误判 CLEAR |
| E50 | 标记创建成功但只读属性设置失败 | 存在即故障；记录；仍禁止相机；恢复需权限处理 |
| E51 | Bridge 请求线程持 gate terminal 不退出 | 其他相机请求超时失败；进程仍服务非相机功能；需人工处理（线程/进程状态核实） |

---

## 10. 测试矩阵（本轮未执行）

### 10.1 静态审查（本轮已完成）
- S1：确认 Review5.4 `gate_degraded` 仅进程内、P1 不可见；确认 CameraGate/P1/Bridge 调用点。
- S2：设计文件标记、O_EXCL、读取判定、恢复前置、状态机、异常路径、机制评估。
- S3：区分文档语义/设计推导/必须实测（§11）。

### 10.2 离线测试（mock 文件系统/API，Python 3.11/3.12）
| ID | 测试 | 期望 |
|---|---|---|
| O15 | 标记创建/存在/删除、`FileNotFoundError` vs PermissionError vs 父目录缺失 | 正确映射 CLEAR/FAULT/UNKNOWN |
| O16 | 并发创建标记（多线程/多进程模拟） | 一个成功/其他 EEXIST；均按 FAULT |
| O17 | 空/半写/损坏标记 | 均 FAULT；不误 CLEAR |
| O18 | 取得 gate 后标记从 CLEAR→FAULT（模拟合法写者顺序）/非法并发 | 合法顺序下 holder 读 CLEAR 时无新写者；非法模拟仅用于断言拒绝 |
| O19 | WAIT_ABANDONED + 创建成功 → 释放；创建失败 → 不释放 terminal | 调用顺序/释放行为断言 |
| O20 | UNKNOWN 读取 → 不释放 gate；后续请求全部失败 | 通过 |
| O21 | 标记跨"进程重启"模拟（同一临时目录再启动） | 仍 FAULT；不自动清除 |
| O22 | 恢复：条件不满足拒绝；全部满足删除并验证；删除失败保持 | 通过 |
| O23 | 恢复中断（删除后崩溃） → 下一次取得者重建故障 | 不误放行 |
| O24 | 标记写入失败/磁盘满/权限拒绝（mock OSError） | UNKNOWN/terminal；不相机 |
| O25 | 四状态矩阵 + 故障态优先级 + 所有视觉入口检查 | 通过 |

### 10.3 Windows 真实 API 测试（本机 Windows，不连摄像头；**未执行**）
| ID | 测试 | 期望 |
|---|---|---|
| W23 | `os.open(O_CREAT\|O_EXCL)` 原子并发创建；`EEXIST`、只读属性、ACL/删除权限 | 记录真实行为；一个成功；删除仅恢复账号 |
| W24 | 真实 `WAIT_ABANDONED`：线程终止（进程存活）/进程强杀；所有者持有/释放 gate；标记创建成功/失败（只读目录/ACL） | 按 fail-closed；terminal 行为记录 |
| W25 | 文件写入中断（强杀在 write 各阶段）、空文件/损坏文件读取 | 仍 FAULT；不误 CLEAR |
| W26 | 磁盘/目录不可用模拟（盘符移除/ACL 拒绝）与父目录判定 | UNKNOWN；不误 CLEAR |
| W27 | 恢复脚本：进程/连接检查、gate 获取（含 WAIT_ABANDONED 拒绝）、删除/验证、审计 | 条件不满足拒绝；满足才清除 |
| W28 | 重启持久性：进程/系统重启后标记仍在；P1/Bridge 启动拒绝相机；恢复后允许 | 通过/记录 |
| W29 | 恢复与新进程竞争：恢复持 gate 时新 P1/Bridge 启动；恢复完成/中断 | 不并发相机；中断回故障 |
| W30 | 权限拒绝（读取/创建/删除）与信任边界测试 | UNKNOWN/fail closed；记录局限 |

### 10.4 真机测试（电源门禁后）
- 保留 R1–R18；新增 R19：制造 `WAIT_ABANDONED`（不真杀生产？在测试机/受控进程）→ P1/Bridge 均拒绝相机；标记持久；恢复流程需停所有相机并验证连接；恢复后重新验收。
- 真机测试不得在未批准的 production 上制造异常；电源门禁未过不得进行。

---

## 11. 语义分类（官方文档 / 设计推导 / 必须实测）

### 11.1 Windows 公开文档语义（本机未复测）
- 命名 Mutex abandoned：拥有线程终止未释放 → 等待者 `WAIT_ABANDONED` 并获所有权；资源可能不一致；不要求进程退出。
- Mutex 线程所有权；`ReleaseMutex` 需 `MUTEX_MODIFY_STATE`；跨线程释放失败。
- 命名对象生命周期/句柄；`Local\` Session 命名空间（Review5.4）。
- 文件 `O_CREAT|O_EXCL` 创建原子性（文件系统语义）；`os.replace` 原子替换；文件属性/ACL 行为。
- 进程对象 signaled/句柄保持（Review5.3）。

### 11.2 设计推导
- 文件存在即故障；O_EXCL 原子创建；空/损坏仍故障；读取区分 FileNotFound/Permission/父目录/IO；UNKNOWN 不释放 gate。
- `WAIT_ABANDONED` → 持 gate 建标记；成功可释放；失败不释放 terminal。
- 每次取得 gate 后、相机操作前读标记；CLEAR 才允许；FAULT 拒绝；UNKNOWN 拒绝且持 gate。
- 故障不随释放/退出/重启自动清除；恢复需停 P1/Bridge、验证连接、持 gate、显式删除。
- check-then-act 安全性依赖"故障写入只在 gate 持有者且释放前完成；否则不释放"；无合法并发写者。
- 持久存储完全不可用时跨重启不可保证（明确未解决）。

### 11.3 必须实测（未执行）
- W23–W30 全部；O15–O25 离线 mock 只验证逻辑，不能替代真实 Windows；R19 真机需电源门禁与批准。特别：O_EXCL/ACL、WAIT_ABANDONED 线程/进程场景、磁盘不可用、只读属性/删除权限、恢复脚本、重启持久性。

---

## 12. 对 Review5.4/5.3/5.2/5.1/计划 的修订点（同步更新）

1. **Review5.4 §5/§8**：删除"`gate_degraded` 进程内标记足够"的表述；改为跨进程持久故障标记文件 + 全局 fail-closed；`WAIT_ABANDONED` 后未持久化标记不得释放 gate；每次 gate 获取后重读标记；UNKNOWN 不释放。
2. **Review5.4 §6/§7**：故障状态不受 CameraGate 互斥保护（O_EXCL 文件存在性）；CameraGate 仅串行化相机操作与故障建立；恢复需停所有相机访问并持 gate。
3. **Review5.4 §10/§11**：新增 W23–W30、O15–O25、E35–E51、状态机/生命周期图；明确持久存储不可用为未解决项，不得宣称绝对保证。
4. **Review5.3 §5.3/§6**：失败清理顺序与闸门 terminal hold 的交互（标记失败不释放 gate；恢复前不得重启）；补充跨进程故障状态前置检查。
5. **Review5.2/5.1/计划**：四状态矩阵增加"故障锁存"最高优先级；所有相机入口（含 face/watch）必须经过故障检查；`BB8_P2_LATEST_FRAME`/共享帧策略不变，但故障态下 P1 不连流、Bridge 不 `/capture`、视觉失败。
6. **MANIFEST**：新增本报告并更新所有被修订文档哈希。

---

## 13. 未解决风险 / 待决策 / 结论

### 13.1 未解决（不得编造保证）
1. **持久化存储完全不可用**（G: 磁盘/权限/目录不可用）且故障检测进程最终退出/系统重启：无法证明故障状态持续；terminal hold gate 只能覆盖进程存活期。唯一安全措施是人工/物理隔离；软件无法保证。
2. **同权限外部进程删除标记/ACL**：信任边界外，软件无法阻止；ACL/只读/审计只能降低概率。
3. **摄像头侧资源状态**：本机无法枚举摄像头内部旧连接/会话；恢复只能验证本机进程与到摄像头的活动 TCP，不能证明摄像头端完全释放。
4. **文件标记单点**：G: 磁盘损坏/目录清理可能丢失故障状态；是否需要注册表/异地冗余需用户决策（会增加权限/一致性复杂度）。
5. **Bridge 请求线程 terminal 长期持有 gate**：线程/进程行为（不退出、拒绝相机）需真实 Windows 验证；进程被外部强杀后跨重启保证回到第 1 条。

### 13.2 待决策
1. 故障标记路径/文件名、ACL/只读属性、恢复账号权限；
2. 是否增加注册表冗余镜像（提升存储故障容忍，代价：C 盘注册表/ACL/一致性/恢复双清）；
3. 恢复脚本的具体交互与审计格式；是否允许管理员强制清除（需人工确认）；
4. terminal fail-closed 的 UI/日志行为（Bridge 线程挂起 vs 进程退出；进程退出会失去跨重启保证）；
5. 信任边界是否接受同用户可删标记（若不接受，需低权限账号/服务化 ACL，另批）。

### 13.3 结论
- Review5.5 完成了跨进程故障状态、fail-closed 协议、恢复流程、机制评估、状态机/异常/测试矩阵的文档设计；**未改任何代码/配置/固件/生产 Bridge，未启动/连接/部署，未执行测试**。
- **不自行宣布实施门禁通过**；上述未解决项（尤其持久存储不可用）必须在进入实施前由审查方/用户明确接受或补充方案；所有 Windows 运行时行为仍 [必须实测]，mock 不得写成真实验证。

---

## 14. Review5.5.1 集中修订（D1–D7，2026-12-17）

> 本节基于审计报告 `review5.5_readonly_audit/AUDIT_REPORT.md`（commit `9526549`）修订；与本文其他章节冲突时以本节为准。所有 Windows 行为仍为 [必须实测]。

### 14.0 修订状态总表

| 项 | 状态 | 一句话 |
|---|---|---|
| D1 | **仍未解决（安全限制 SL-1）** | 持久标记写失败且持有 gate 的进程退出/重启后，无法证明跨重启 fail-closed；明确安全边界与实施门禁，不伪装已解决 |
| D2 | **已解决（设计）** | 恢复程序必须核验自身与 P1/Bridge 的 Session 一致；不一致/无法确认则拒绝恢复 |
| D3 | **已解决（设计）** | 新增 `CAMERA_RECOVERY_PENDING` 两阶段恢复标记；删除/校验/崩溃/重启都不会被解释为 CLEAR |
| D4 | **已解决（判据修订，需 W33）** | 不只查 ESTABLISHED；所有非终态 TCP 状态均阻止恢复 |
| D5 | **已解决（设计，需 W31/W34）** | 身份匹配覆盖 `-m observer.run_observer` 与 `run_observer.py` 两种启动形式，并叠加可执行路径/进程身份 |
| D6 | **已解决（层次明确，需 O29/W35）** | 门禁强制在 `capture_image()` 与 P1 `_connect()` 内部，不依赖调用点纪律 |
| D7 | **已明确安全目标/验收边界（需 R20）** | 故障标记只禁止新访问，不终止已有 P1 流；零摄像头访问不由本机制保证 |

### 14.1 D1：CAMERA_FAULT 创建失败/进程退出/系统重启的安全边界

#### 14.1.1 可证明的范围

| 场景 | 结论 | 依据 |
|---|---|---|
| R1：`CAMERA_FAULT` 已持久创建 | 跨进程重启/系统重启后，新进程读标记 → 拒绝相机 | 文件存在性 + 启动/每次取 gate 后读取（本文 §3、§4） |
| R2：标记写入失败，但检测进程仍存活并持有 CameraGate | 其他合作进程无法取得 gate → 不能新连流/`/capture`；检测进程自身也不访问相机 | Mutex 所有权；标记失败不释放 gate（§4.1） |
| R3：标记写入失败，且持有 gate 的线程/进程最终退出、被强杀或系统重启 | **无法证明**故障状态持续；若 gate 对象因无句柄而销毁，新进程可能新 gate + 无标记 → 读 CLEAR → 访问相机 | [设计推导] + Windows 对象生命周期（[文档语义]，待实测）；本文 §6 行 220–222 已承认 |

#### 14.1.2 明确禁止的表述

- **不得**写“CAMERA_FAULT 创建失败时仍跨重启 fail-closed”。
- **不得**把 R2 的“持有 gate 阻止其他进程”等同于 R3 的“跨重启持续阻止”。
- **不得**用“已记录未解决”替代实现门禁；R3 是**安全限制 SL-1**，不是已解决项。

#### 14.1.3 处理策略（可证明的边界 + 门禁，不新增架构）

1. **优先持久化**：`WAIT_ABANDONED` 后必须先在持 gate 状态下创建/确认 `CAMERA_FAULT`；成功才可释放 gate（§4.1/§4.3）。
2. **持久化失败 = terminal**：不释放 gate、不访问相机、不退出；记录 `fault_persist_failed`（§4.1）。这只覆盖 R2。
3. **启动预检（新增，最小检查）**：P1/Bridge 在启用相机前检查：
   - 故障存储父目录可访问、`CAMERA_FAULT` 与 `CAMERA_RECOVERY_PENDING` 均明确不存在；
   - 对故障存储做一次**可逆写探针**（创建临时文件→删除→确认），失败/不确定 → 不启用相机。
   预检失败时不得以“没有标记”推断 CLEAR。预检**不能**修复 R3 的历史缺口，只防止存储不可用时新启相机。
4. **实施门禁 G1**：只有满足以下条件才允许编写/部署相机访问代码：
   - Windows 实测证明 G: 故障存储（`O_EXCL` 创建、读取、删除/只读属性）在权限拒绝、磁盘不可用、写入中断下行为可检测（W23/W24/W26/W28）；
   - 运行环境提供**可靠持久存储**与监控；一旦发生 `fault_persist_failed`/存储异常，必须停止 P1/Bridge 并**人工/物理断开摄像头**，不得自动重启相机；
   - 若无法满足，必须把“禁止相机访问”下降为**环境/人工门禁**，不得宣称软件 fail-closed。
5. **文档/验收边界**：故障恢复流程在 R3 后无法自动判定；必须由操作员确认/物理隔离后才能重新启用；本设计不提供 R3 的软件保证。

### 14.2 D2：恢复程序必须核验 Windows Session

#### 14.2.1 核验方法（不改为 Global Mutex）

- 恢复脚本（`recover_camera_fault.ps1`）启动时：
  1. `ProcessIdToSessionId(GetCurrentProcessId(), &sid)` 取得自身 `recovery_session_id`；
  2. 读取 `CAMERA_FAULT` 内容：要求 `session_id` 存在且等于 `recovery_session_id`；若内容损坏/字段缺失/无法读取 → **拒绝恢复**（不再沿用“内容损坏不阻止恢复”的旧规则）；
  3. 若 `detected_by=="p1"`：要求 P1 `status.json` 存在且 `status.session_id == recovery_session_id`；否则拒绝；
  4. 若 P1 `status.json` 存在（无论 detected_by），其 `session_id` 必须等于 `recovery_session_id`；否则拒绝；
  5. 扫描所有 P1 进程（§14.5）并核对 Session ID；任何 P1 进程存在于不同 Session → 拒绝；
  6. Bridge 必须已停止/维护态；Bridge 启动时记录的 `bridge_session_id`（日志/诊断字段）必须等于 `recovery_session_id`；若历史值不可得 → 拒绝（无法确认同 Session）。
- 恢复脚本随后才允许获取 CameraGate；`Local\` gate 只有在上述 Session 一致时才与 P1/Bridge 共享。
- **不得擅自改 `Global\`**；若必须跨 Session，停止任务并返回用户/审查方批准（Review5.4 §3.3 的 Global+ACL 另批，[必须实测]）。

#### 14.2.2 失败行为

- 任一 Session 不一致/缺失/不可确认 → **不删除任何标记、不释放故障锁存、退出非零**；记录 `recovery_session_mismatch`。
- 恢复进程与 P1/Bridge 不同 Session 时，不允许以“gate 已持有”作为阻止相机操作的依据（Local\ 对象不共享）。

#### 14.2.3 测试

- W31：恢复脚本在同一/不同 Session（可构造时）运行；marker/status session 匹配/不匹配/缺失 → 允许/拒绝；拒绝时不删除标记。
- W16/W17（已有）：Session ID/Local 可见性复核。
- 无实际证据：未执行。

### 14.3 D3：删除成功但后续验证失败/恢复崩溃/系统重启

#### 14.3.1 新增两阶段恢复标记（同为文件存在性机制，不新增架构）

- 新路径：`G:\BB8\data\vision\CAMERA_RECOVERY_PENDING`（同目录、同权限/只读建议、内容仅诊断；**存在即“恢复未完成/状态未知”**）。
- 启动/每次取 gate 后检查：`CAMERA_FAULT` **或** `CAMERA_RECOVERY_PENDING` 任一存在/内容不可读/读取不确定 → **禁止相机**；两者都明确不存在且父目录可访问 → 才可能 CLEAR。
- 恢复顺序（全程持 CameraGate、同 Session）：
  1. 通过 §14.2 前置检查；
  2. 原子创建 `CAMERA_RECOVERY_PENDING`（`O_CREAT|O_EXCL`）；若已存在，视为上一次恢复未完成，重新核验前置条件；无法核验 → 拒绝；
  3. 删除 `CAMERA_FAULT`；
  4. 验证 `CAMERA_FAULT` 明确不存在（父目录可访问）；
  5. 删除 `CAMERA_RECOVERY_PENDING`；
  6. 验证 pending 明确不存在；写审计；释放 gate。
- 任一步失败/异常/崩溃/系统重启：至少 `CAMERA_FAULT` 或 `CAMERA_RECOVERY_PENDING` 之一存在 → 新进程读为 FAULT/UNKNOWN → 不访问相机；**不依赖恢复进程内存**。
- 若只有 pending 存在（fault 已删或本来不存在）：恢复必须重新完成前置检查（含 Session/TCP/进程）后才能删除 pending；否则拒绝。
- 若 pending 创建失败：**不得删除 `CAMERA_FAULT`**；恢复失败退出；标记保持。
- 若删除 fault 成功但验证失败：pending 仍存在 → 不 CLEAR；恢复失败/重试需重新核验。
- 若恢复在删除 pending 后、释放 gate 前崩溃：gate abandoned；下一取得者按 §4.1 建立 `CAMERA_FAULT` → 回到故障态。
- 系统重启：两个文件都在 G: 持久；启动检查任一存在 → 拒绝相机；必须重新恢复。

#### 14.3.2 状态转换（替换 §7 的 CLEAR/FAULT 简单图）

```
CLEAR
  ├─ 故障检测 → FAULT_PERSISTED
  ├─ 恢复开始 → PENDING（创建成功；若创建失败则保持 FAULT/拒绝）
  └─ PENDING 已存在 → 视为未完成恢复（禁止相机）

FAULT_PERSISTED/PENDING
  ├─ 恢复前置通过：PENDING 存在 → 删除 FAULT → 验证 → 删除 PENDING → 验证 → CLEAR
  ├─ 任一步失败/崩溃/重启 → FAULT 和/或 PENDING 保持 → 禁止相机
  └─ 只有 PENDING、FAULT 不存在 → 仍需重新核验全部前置后才能删 PENDING
```

#### 14.3.3 测试

- O26：pending/fault 组合（仅有 fault、仅有 pending、两者都有、两者都无）→ 启动判定为 FAULT/UNKNOWN/CLEAR 的正确映射。
- O27：恢复顺序（pending 创建→删 fault→验证→删 pending）；删除 fault 后验证失败、pending 创建失败、pending 删除失败、恢复崩溃 → 不 CLEAR。
- W32：真实 Windows 文件系统上复现删除后校验失败/进程强杀/重启；新进程必须拒绝相机。
- W28 扩展：系统重启后 fault/pending 均持久。
- 无实际证据：未执行。

### 14.4 D4：恢复必须检查全部非终态 TCP 状态

#### 14.4.1 判据（替换“只查 ESTABLISHED”的旧规则）

- 使用 `Get-NetTCPConnection -RemoteAddress <camera_ip>` 并对远端端口 `80`/`81` 过滤；**允许**仅以下状态：
  - `Closed`、`DeleteTCB`、`TimeWait`（内核已无应用层 socket；TimeWait 为正常关闭后的残留；是否等待其消失由现场验收定义）；
- **拒绝**（视为旧连接未关闭）：
  - `Established`、`SynSent`、`SynReceived`、`FinWait1`、`FinWait2`、`CloseWait`、`Closing`、`LastAck`；
  - `Bound`/`Listen` 若匹配到该远端（保守拒绝；正常远端过滤下不应出现）。
- 等待 `≥2×CAPTURE_TIMEOUT` 后复查；若仍存在任何拒绝状态 → 拒绝恢复。
- 状态名/行为以目标 Windows 的 `Get-NetTCPConnection` 为准，[必须实测]；不得只凭 Linux/TCP 常识推断。

#### 14.4.2 测试

- W33：构造/观察 `CloseWait`、`FinWait*`、`SynSent`、`TimeWait` 等状态（可用本地回环/测试进程，不连摄像头），验证恢复判据：非终态拒绝、终态允许；记录 Windows 实际状态名。
- W27 扩展：恢复脚本对状态表逐项断言。
- 无实际证据：未执行。

### 14.5 D5：P1 所有支持启动形式的身份识别

#### 14.5.1 已确认的启动形式（源码）

| 形式 | 证据 |
|---|---|
| `python -m observer.run_observer` | `start_observer.ps1:49-50`；README 示例 |
| `python run_observer.py`（直接脚本） | `G:\BB8\vision\observer\run_observer.py:4-8` 用法 |

- 不得只按字符串 `observer.run_observer` 推断；直接脚本形式不含该串。

#### 14.5.2 恢复/存活扫描规则

- 枚举 `Win32_Process`（或等价只读 API），对每个候选：
  1. `ExecutablePath` 必须是允许的 Python 解释器（至少 `Python312\python.exe`；若支持 venv/其他，需列入明确白名单，[待确认]）；
  2. `CommandLine` 必须匹配以下**任一**：
     - 包含 `-m observer.run_observer`；
     - 包含路径/文件名 `run_observer.py`（直接脚本形式）；
  3. 若 `status.json` 存在：其 `pid` + `proc_start_filetime` 必须与候选进程一致；任何不一致/无法确认 → 视为“存在 P1/不确定” → 恢复拒绝；
  4. 候选进程 Session 必须与恢复一致（§14.2）。
- 匹配策略宁可**误报**（拒绝恢复），不可漏报（放行相机）；不确定即拒绝。
- 若生产要求只允许一种启动形式，应在部署/启动脚本中固定并测试；另一种形式必须显式不支持并记录。

#### 14.5.3 测试

- W34：分别用 `-m observer.run_observer` 与 `python run_observer.py` 启动测试 P1（离线/无摄像头配置），恢复扫描必须都能识别；用无关 `run_observer.py` 同名脚本验证误报时拒绝而非放行。
- W31 扩展：身份/status/Session 组合。
- 无实际证据：未执行。

### 14.6 D6：门禁强制在相机原语内部

#### 14.6.1 生产 Bridge 调用路径（源码核实）

- `capture_image()` 定义：`G:\openmuse\xiaozhi-server\bridge\bridge.py:2888-2922`；其内部唯一 socket 抓帧 `_fetch_jpeg_tolerant()` `:2816-2876`。
- `capture_image()` 调用点（全部）：
  - `:2959` `vision_look`；
  - `:3077` `vision_watch`；
  - `:4582` `remember_face`；
  - `:4597` `recognize_face`。
- 无其他调用点（对生产 bridge 全文扫描；`capture_image` 是唯一 `/capture` 原语）。

#### 14.6.2 强制层（实施要求，本轮不改代码）

- **Bridge**：把“获取 CameraGate（同线程）+ 检查 `CAMERA_FAULT`/`CAMERA_RECOVERY_PENDING` + `capture_image` HTTP + 释放”放进 `capture_image()` 内部（或让 `capture_image()` 只作为内部函数并强制断言持锁/无故障）。所有 4 个调用点及未来调用自动受控；故障/UNKNOWN → 返回 `None`，不得打开 socket。
- **P1**：`observer._connect()`（`observer.py:290-302`；唯一调用者 `_run_stream:178`）内部先取 gate、检查 fault/pending，再 `MjpegClient.open()`；覆盖启动与每次重连。故障/UNKNOWN → 不连流，按 §4/§5 处理。
- **共享帧读取**：`read_latest_shared_frame()` 在返回前检查 fault/pending；故障/UNKNOWN → 返回失败，不把旧帧送入 VL（不建立 socket）。
- 仅靠“调用点都改”不算闭环；必须在原语内部强制，测试 O29/W35 断言绕过调用点也无法打开 socket。

#### 14.6.3 测试

- O29：mock `copy`/`capture_image` 直接调用（不经 wrapper）时，故障态必须不调用 `_fetch_jpeg_tolerant`/socket。
- W35：真实 Windows 下 monkeypatch/桩 socket，故障态调用 `capture_image`/`_connect` 不得产生连接；静态枚举全部调用点。
- 无实际证据：未执行。

### 14.7 D7：已有 P1 视频流的处理语义与验收边界

#### 14.7.1 安全目标（明确降级）

- `CAMERA_FAULT` 是**新访问门禁**：禁止 P1 新建/重连 `:81/stream`、禁止 Bridge 新建 `/capture`、禁止共享帧被用于视觉。
- **不终止**已经建立的 P1 `:81/stream` 或已进入内核/HTTP 栈的 `/capture` 连接；没有跨进程强制关闭另一个进程 socket 的机制。
- 因此**不保证“故障后零摄像头访问”**；只保证合作组件不再发起新访问。若产品要求零流量，必须通过停止 P1/Bridge（进程终止）或物理断电实现，并单独验收。

#### 14.7.2 已有流的处理

- 故障发生后，运行中的 P1 若仍持有流：标记不关闭它；恢复前置检查（§14.4 非终态 TCP）会拒绝清除，直到 P1 停止/流关闭。
- 操作员必须按 `stop_observer.ps1`/停止 Bridge 流程终止相关进程；确认所有非终态 TCP 消失后，才允许恢复。
- 若 P1 持锁线程终止但进程/其他线程仍持有流：同样必须停止 P1 进程；恢复不得仅凭“marker 存在”清除。
- 现有流在故障期间继续传输属于**已知安全限制**，不是“已全部禁止”。

#### 14.7.3 测试

- R20：制造故障标记（测试进程）时 P1 仍有流 → 断言 Bridge/P2 不新建连接，但 P1 流可能继续；停止 P1 后 TCP 检查允许恢复；不得断言“零流量”。
- W24 扩展：线程终止但进程存活时，记录旧流是否仍存在；恢复必须拒绝直到进程停止/连接终态。
- 无实际证据：未执行。

### 14.8 生命周期/状态机（替换冲突段落）

```
启动/每次相机操作：
  取 CameraGate（同线程，MUTEX_MODIFY_STATE|SYNCHRONIZE）
    → 读 CAMERA_FAULT + CAMERA_RECOVERY_PENDING
       两者均明确不存在（父目录可访问）→ 允许相机操作
       任一存在/不可读/不确定 → 禁止；若 UNKNOWN 且刚取得 gate → 不释放（terminal）
    → 操作完成 → 释放 gate

故障：
  WAIT_ABANDONED → 持 gate 创建/确认 CAMERA_FAULT
       成功 → 可释放 gate；本次失败；后续读 FAULT 拒绝
       失败/UNKNOWN → 不释放 gate；terminal；跨重启见 SL-1（不保证）

恢复（同 Session + 停 P1/Bridge + TCP 全终态 + 持 gate）：
  创建 CAMERA_RECOVERY_PENDING（O_EXCL）
    → 删除 CAMERA_FAULT
    → 验证 fault 不存在
    → 删除 CAMERA_RECOVERY_PENDING
    → 验证 pending 不存在
    → 释放 gate
  任一步失败/崩溃/重启 → fault/pending 至少一个存在 → 禁止相机
```

### 14.9 新增/调整异常路径

| # | 路径 | 结果 |
|---|---|---|
| E52 | 恢复进程与 marker/P1/Bridge Session 不一致/缺失 | 拒绝恢复；不删除标记 |
| E53 | 创建 `CAMERA_RECOVERY_PENDING` 失败 | 不删除 fault；恢复失败；禁止相机 |
| E54 | 删除 fault 成功但验证失败/权限/IO | pending 保留；禁止相机；不得 CLEAR |
| E55 | 仅有 pending（fault 不存在） | 视为未完成恢复；禁止相机；重新核验后才可删 pending |
| E56 | 恢复删除 pending 后、释放 gate 前崩溃 | gate abandoned；下一取得者重建 fault；禁止相机 |
| E57 | 系统重启时 fault/pending 存在 | 启动拒绝相机；需恢复 |
| E58 | 旧连接处于 CLOSE_WAIT/FIN_WAIT/SYN_SENT 等 | 恢复拒绝；不得删除标记 |
| E59 | P1 以 `python run_observer.py` 启动 | 身份扫描必须识别；漏识别即恢复缺陷 |
| E60 | 绕过 wrapper 直接调用 `capture_image`/`_connect` | 原语内部强制检查；故障态不得打开 socket |
| E61 | 故障时已存在 P1 流 | 标记不终止；恢复需停 P1；不宣称零流量 |

### 14.10 测试矩阵增量

**离线（mock）**
- O26：fault/pending 四种组合与启动判定。
- O27：两阶段恢复顺序、删除后验证失败、pending 创建/删除失败、崩溃/重启后不 CLEAR。
- O28：Session/身份匹配（marker/P1 status/Bridge session）。
- O29：原语内部强制门禁（绕过 wrapper 不得 socket）。

**Windows 真实 API（未执行）**
- W31：恢复 Session 一致性（同/异/缺失）；拒绝时不删标记；P1 两种启动形式。
- W32：两阶段恢复 + 删除后校验失败/强杀/重启；fault/pending 持久。
- W33：TCP 状态矩阵（Established/CloseWait/FinWait*/SynSent/TimeWait 等）与恢复判据。
- W34：P1 身份 `-m observer.run_observer` vs `python run_observer.py`；误报拒绝。
- W35：`capture_image()`/`_connect()` 内部强制门禁；故障态无 socket。
- W28 扩展：重启后 fault/pending 均持久。

**真机（电源门禁后）**
- R20：故障时 P1 已有流；停止 P1 后才可恢复；不宣称零流量。
- R19 扩展：恢复全流程；Session/TCP/身份/Pending。

### 14.11 与旧章节的映射

- 本节取代：§3.1（单文件故障状态 → 增加 pending）、§3.2/§3.4（启动检查）、§4.1（D1/R3 边界）、§4.2/§4.3（强制层/UNKNOWN）、§5.1（Session/TCP/身份）、§5.2（两阶段恢复）、§6（D1/D7 限制）、§7（状态机）、§8（矩阵补充 pending/SL-1）、§9（新增 E52–E61）、§10（新增 O26–O29/W31–W35/R20）、§13（结论/未解决项）。
- 旧版本保留：Git commit `9526549` 及其父 `3305d71`；未覆盖历史证据。
- 本节不引入新服务/新架构；`CAMERA_RECOVERY_PENDING` 是同一“文件存在性”机制的第二个标记，用于关闭 D3 的删除/验证窗口。
