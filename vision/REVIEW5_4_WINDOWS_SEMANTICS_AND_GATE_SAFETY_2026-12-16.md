# BB-8 P2 Review5.4：Windows 语义与摄像头闸门安全修订

> 日期：2026-12-16　性质：**只读审查 + 文档修订**（未修改任何程序代码、配置、固件、生产 Bridge；未启动 P1/P2；未连接摄像头；未做真机测试；未 commit/push/merge/PR；未删除/覆盖原始报告与历史证据）。
> 基线：`G:\BB8\vision_p2` 本地 `master` HEAD `b2e83f822898fb9938b8f175fbc5275eb0e61f48`（对应 `p2-latest-frame`）；`REVIEW5_3_PROCESS_LIVENESS_AND_STARTUP_RACE_2026-12-16.md` 40,145B（SHA-256 `85972e3e…`）。
> 本文档修订 Review5.3 §3/§4/§5/§6/§7。语义一律三类标注：**[文档语义]**（Windows 公开文档描述，本机未复测）、**[设计推导]**、**[必须实测]**（未运行验证，不得写成已验证）。
>
> **Review5.5 修订（2026-12-16）**：本报告 §5/§7/§8/§9/§10/§11 的 `WAIT_ABANDONED` 处理已被 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md` 修订；冲突处以 Review5.5 为准（跨进程持久故障标记文件、全局 fail-closed、每次取得 CameraGate 后重读、UNKNOWN 不释放 gate、受控恢复、未解决存储故障）。修订摘要见文末 §14。

---

## 0. 结论摘要

1. **删除 `OpenProcess` 错误码 87 = "进程不存在" 的依据**：微软文档列出 87 的场景包含系统空闲进程 PID 0，并未保证所有已退出/不存在 PID 都返回 87。**W8 实测前，`OpenProcess` 返回 NULL 的所有错误码（含 87）一律按 UNKNOWN 处理**：活跃判定 UNKNOWN→ACTIVE fail-safe（不 `/capture`）；帧校验 UNKNOWN→拒绝 `publisher_unverified`（fail closed）。只有 W8 在目标 Windows 实测确认某错误码对应"进程不存在"后，才可把该错误码归为 DEAD。
2. **`Local\` 会话隔离**：`Local\BB8VisionObserverP1`、`Local\BB8VisionCollectorActive`、`Local\BB8CameraGate` 都在当前 Windows 登录会话命名空间内；P1 与生产 Bridge 必须处于**同一 Session**。P1 在 `status.json`/共享帧头记录 `session_id`；Bridge 启动时记录自己的 `session_id` 并与 P1 核对，不一致/无法确认 → fail closed（不 `/capture`、拒绝共享帧/不启用视觉共享路径），日志告警。无法保证同一 Session 时必须改用 `Global\` 并设计 ACL（需权限与实测），不能继续假设 `Local\` 共享。
3. **互斥体线程所有权**：Windows Mutex 是线程所有权，获取线程必须释放。P1 闸门获取/连接/释放在同一主线程完成；Bridge 闸门获取/`/capture`/释放在同一请求线程完成；禁止交给其他线程/线程池后由另一线程释放。Bridge 打开闸门需 `MUTEX_MODIFY_STATE | SYNCHRONIZE`（ReleaseMutex 需要修改权限）；事件查询只需 `SYNCHRONIZE`。
4. **`WAIT_ABANDONED` 不等于摄像头资源安全**：abandoned 只表示原**持有线程**终止，不保证整个进程退出，受保护资源可能不一致。P1 启动拿闸门遇 `WAIT_ABANDONED` → **启动失败退出**（不连摄像头）；Bridge 抓图拿闸门遇 `WAIT_ABANDONED` → **本次失败关闭**（不 `/capture`），并把进程内闸门标记为 degraded，后续 `/capture` 一律失败直到 Bridge 重启/人工恢复；两侧都必须在同一线程 `ReleaseMutex` 后返回失败；绝不直接使用摄像头。
5. **共享帧必须单快照读取**：一次 `open(path,'rb')` 读取完整文件内容（带上限）后立即关闭，再从**同一份 bytes** 解析 header、JPEG、长度和 SHA-256；禁止先读 header 关闭再重新打开读 JPEG。`status.json` 同样一次读取完整快照。
6. **失败清理顺序反向**：P1 启动失败清理改为 `清理 status/事件 → 释放 InstanceLock（单实例锁）→ 释放摄像头闸门`；避免第二 P1 先拿到闸门却因旧实例仍持单实例锁而失败。正常启动成功路径仍为连接完成即释放闸门（保留单实例锁）。
7. 四状态矩阵、生命周期图、异常路径、Windows 真实 API 测试矩阵已更新（§8–§10）；全部 Windows 运行时行为仍为 **[必须实测]**，本轮未执行任何测试。

---

## 1. 基线证据（源码位置）

| 事实 | 证据 |
|---|---|
| P1 锁获取/释放 | `G:\BB8\vision\observer\observer.py:88-114`（`:101-105` `InstanceLock.acquire`）；`:121-130` `close()`（`:127-129` release）；`instance.py:26,69-94,112-143`（`Local\BB8VisionObserverP1`，`CreateMutexW(True)`，183→`InstanceBusy`） |
| P1 状态写入 | `observer.py:318-366` `_write_status`（`:360-364` `.tmp`+`os.replace`）；`setup()` 目前不写 status |
| P1 连接摄像头 | `observer.py:290-302` `_connect`（`MjpegClient.open()` `mjpeg.py:127-146`）；`_run_stream` `:162-238` |
| Bridge 视觉入口 | `bridge.py:2926-3010` `vision_look`；`:3064-3083` `vision_watch`（`:3077` `capture_image`）；`:4581-4590` `remember_face`（`:4582` `capture_image`，`:4585` `vision_look`）；`:4593-4620` `recognize_face`（`:4597` `capture_image`）；`capture_image` `:2888-2922` |
| 生产 Bridge（唯一允许改） | `G:\openmuse\xiaozhi-server\bridge\bridge.py` 235,674B SHA-256 `788dce73…`；`start_bridge.ps1:43-46` 启动；repo 版禁改 |
| Review5.3 原设计（被本报告修订） | Review5.3 §3.1：87→INACTIVE/publisher_dead；§6 闸门 `Local\` 未讨论 Session；未明确线程所有权；`WAIT_ABANDONED` 视为获得并继续；§4.3 未明确单次快照读取；§5.3 部分失败路径先释放闸门再释放单实例锁 |

---

## 2. 修订一：`OpenProcess` 错误码 87 与失败分类

### 2.1 修正依据（[文档语义]）

- 微软 `OpenProcess` 文档列出的 `ERROR_INVALID_PARAMETER(87)` 场景包含传入系统空闲进程 PID 0 等无效参数；**文档没有保证"所有已退出/不存在的 PID 都返回 87"**。
- 因此 Review5.3 把 87 直接当作"进程不存在"并据此判 INACTIVE/`publisher_dead` 的依据不充分，必须删除。

### 2.2 W8 实测前的统一规则（[设计推导]）

| `OpenProcess` 结果 | 活跃判定（`query_p1_active`） | 帧校验（`read_latest_shared_frame`） | 备注 |
|---|---|---|---|
| 返回非 NULL | 继续身份匹配 + `WaitForSingleObject` 存活判定（§5 沿用 Review5.3，另见 §4 权限） | 同左 | — |
| 返回 NULL（**任何错误码，含 87/5/其他**） | **UNKNOWN → 按 ACTIVE fail-safe**，不 `/capture`；记录 `openprocess_err=<code>` | **UNKNOWN → fail closed 拒绝 `publisher_unverified`**，不 `/capture` | W8 实测前不放行任何 NULL 为 DEAD |

- **W8 必须实测的矩阵**（目标 Windows 环境、普通权限与受限权限各测）：
  1. 有效存活 PID（同用户进程、自身进程）→ 成功，记录 `GetLastError`；
  2. 已退出 PID（刚退出、句柄已关；以及已退出但测试仍持进程句柄）→ 返回 NULL 时的 `GetLastError`；
  3. 从未存在的 PID（随机大数/未分配）→ 返回 NULL 时的 `GetLastError`；
  4. 无效 PID 0、4（System）→ 错误码（文档 87 场景）；
  5. 受保护/跨用户进程（如系统进程、其他用户）→ 错误码（预期 5 `ERROR_ACCESS_DENIED`，实测确认）；
  6. 权限不足 token 调用同用户进程 → 错误码。
- **W8 结果落地规则**：只有在目标 Windows 实测中**稳定复现**且能区分"不存在"与"权限/其他"的错误码，才可在后续版本加入"该错误码 → DEAD"的白名单；仍无法区分的错误码继续 UNKNOWN。W8 之前本报告所有表格均为"全部 NULL→UNKNOWN"。
- 帧校验的 `publisher_dead` 仅可在以下情况使用：进程句柄已打开且身份匹配后 `WaitForSingleObject(handle,0)==WAIT_OBJECT_0`（已终止）；或在 W8 实测确认某错误码稳定表示不存在之后。`OpenProcess` NULL 在 W8 前一律 `publisher_unverified`。

---

## 3. 修订二：`Local\` 会话隔离与 Session 核对

### 3.1 问题（[文档语义]）

- Windows 命名对象命名空间：`Local\` 属于**当前登录会话（Session）**；不同 Session 中同名 `Local\` 对象互不可见、互不互斥。
- 受影响对象（全部是 `Local\`）：`Local\BB8VisionObserverP1`（P1 单实例互斥体）、`Local\BB8VisionCollectorActive`（活跃事件）、`Local\BB8CameraGate`（摄像头闸门）。
- 若 P1 与生产 Bridge 处于不同 Session：三者都不共享 → 单实例互斥失效（可各起 P1）、活跃事件查不到（误判 P1 未运行）、闸门失效（`/capture` 与流并发）。这不是闸门单点问题，是全部跨进程协调失效。

### 3.2 强制前提与核对方案（[设计推导]）

- **强制前提**：P1 与生产 Bridge 必须运行在**同一 Windows 登录 Session**（同一用户会话；`BB8-Xiaozhi-Guard` 若以计划任务运行，必须确认其启动的 bridge 与 P1 在同一 Session；若 guard 以 Session 0/后台会话运行，则默认 `Local\` 方案不可用，见 §3.3）。
- **Session ID 获取**：`ProcessIdToSessionId(GetCurrentProcessId(), &sid)`（`kernel32`，`ctypes`）；记录：
  - P1 在 `status.json` 写入 `session_id`；共享帧头写入 `session_id`；
  - Bridge 启动时（以及每次构造共享读取器时）计算自身 `session_id` 并写日志 `bridge_session_id=<n>`；P1 日志 `p1_session_id=<n>`；
  - Bridge 读取 P1 `status.json`/帧头后核对：`p1.session_id == bridge.session_id`；
  - 不一致或任一无法读取 → 记录 `session_mismatch`，**fail closed**：不 `/capture`；共享帧拒绝（`session_mismatch`）；活跃判定按 UNKNOWN→ACTIVE（不抓图）；所有视觉入口失败话术。
- **核对时机**：
  1. Bridge 启动自检：记录自身 Session；若已有 P1 `status.json`，核对并日志；不一致则禁用视觉 `/capture` 路径；
  2. 每次共享帧读取：校验帧头 `session_id` 与 Bridge 当前 `session_id` 一致（防止 P1 被换到别的 Session 运行）；
  3. 每次活跃查询：若读到 `status.json`/帧头 `session_id` 不一致 → UNKNOWN→ACTIVE（不 `/capture`）；
  4. 闸门本身无法跨 Session 检测（不同 Session 拿到不同对象）；所以必须靠上述记录/核对在 Bridge 侧 fail closed；P1 侧也应在 `status.json` 暴露 `session_id` 并在日志打印，运维核对两者一致后才启用视觉共享。
- **闸门名称**：默认仍 `Local\BB8CameraGate`；但仅在同 Session 核对通过时有效；Session 不一致视为部署配置错误，不得继续假设共享。

### 3.3 无法保证同一 Session 时：`Global\` 方案（需另行批准/实测）

- 若必须跨 Session：三个对象全部改为 `Global\` 前缀：`Global\BB8VisionObserverP1`、`Global\BB8VisionCollectorActive`、`Global\BB8CameraGate`（必须同时改，不能混用）。
- 权限/ACL：
  - 创建 `Global\` 对象通常需要 `SeCreateGlobalPrivilege`（服务/管理员上下文；普通交互用户可能被拒 `ERROR_ACCESS_DENIED`）；
  - 必须用显式 `SECURITY_ATTRIBUTES` + SDDL（`ConvertStringSecurityDescriptorToSecurityDescriptorW`）授予 SYSTEM/Administrators 及运行 P1/Bridge 的用户 SID 所需最小权限：
    - 事件：P1 需 `EVENT_MODIFY_STATE|SYNCHRONIZE`（Set/Reset），Bridge 仅 `SYNCHRONIZE`；
    - 闸门互斥体：P1/Bridge 需 `MUTEX_MODIFY_STATE|SYNCHRONIZE`（Wait 获取 + ReleaseMutex）；
    - 单实例互斥体：P1 需 `MUTEX_ALL_ACCESS`（或 `MUTEX_MODIFY_STATE|SYNCHRONIZE|QUERY` 等），其他进程无需打开；
  - 需处理创建失败（权限不足）fail closed、SDDL 错误、跨用户访问拒绝（W 系列实测）。
- 本报告默认仍推荐 `Local\` + 强制同 Session 核对（不要求管理员权限、改动小）；`Global\` 仅在用户确认需要跨 Session 时作为备选，并需完整 ACL 设计与真实 Windows 测试。**不得在未实测前假设 `Global\` 可用或 ACL 正确。**

---

## 4. 修订三：互斥体线程所有权

### 4.1 规则（[文档语义] + [设计推导]）

- Windows Mutex 由**线程**拥有：`WaitForSingleObject/CreateMutexW(initial owner)` 成功的线程负责 `ReleaseMutex`；其他线程调用 `ReleaseMutex` 失败（`ERROR_NOT_OWNER`，[文档语义] 需 W 实测确认错误码）；线程终止而未释放 → mutex 变 abandoned（§5）。
- 访问权限：打开/创建闸门互斥体需 `MUTEX_MODIFY_STATE(0x0001) | SYNCHRONIZE(0x00100000)` 才能 Wait 获取并 ReleaseMutex；仅 `SYNCHRONIZE` 的句柄 Wait 获得后无法 Release（`ReleaseMutex` 失败），必须避免。

### 4.2 P1 侧约束

- P1 摄像头闸门的 `CreateMutexW`/`Wait`、摄像头 `_connect()`（含重试等待）、`ReleaseMutex` 必须在**同一个主线程**完成（`run_observer.main` 主线程执行 `Observer.setup()`/启动序列/`_connect()`）。
- 禁止：把闸门句柄交给发布线程/其他线程释放；在 `Observer.close()` 的不同线程释放启动阶段闸门（正常启动后闸门已释放；若启动失败在启动序列内同一线程 finally 释放）；使用线程池/异步任务执行 `_connect()`。
- 闸门释放前若调用 `ResetEvent`/锁释放等，仍在同一主线程；顺序见 §7。

### 4.3 Bridge 侧约束

- Bridge 的 `ThreadingHTTPServer` 每个请求在各自 handler 线程执行；`capture_image()` 必须在该请求线程内完成：`acquire gate → 复核活跃 → /capture → release gate`（`try/finally`），**禁止**把 `/capture` 提交给线程池/子线程/异步任务后由另一线程释放闸门。
- `vision_watch` 循环：每个采样点在同一请求线程内独立 acquire→capture→release（不跨 sleep 持有闸门，避免阻塞 P1 启动；P1 运行期间不会 `/capture`）。
- `vision_look`/`remember_face`/`recognize_face` 同样在请求线程内走统一 `capture_image()`/闸门封装。
- 闸门打开权限必须是 `MUTEX_MODIFY_STATE | SYNCHRONIZE`；若 `OpenMutexW` 失败按错误码处理（权限/不存在/其他 → 不 `/capture`，记录）。
- 禁止任何跨线程释放；`ReleaseMutex` 返回值必须检查，失败记录错误码并按 fail closed 处理（例如本进程闸门状态标记异常）。

### 4.4 测试（真实 Windows API，[必须实测]）

- 同线程 `CreateMutexW/Wait(0)/ReleaseMutex` 成功；同线程 `OpenMutexW(MUTEX_MODIFY_STATE|SYNCHRONIZE)` 成功。
- 跨线程 `ReleaseMutex` 失败（记录错误码，预期 `ERROR_NOT_OWNER`）；跨线程释放不能"碰巧成功"。
- Bridge 多请求线程并发：每个线程各自 acquire/release；闸门串行化；无线程持有他人 mutex 释放；无 `ERROR_NOT_OWNER`。
- 仅 `SYNCHRONIZE` 打开闸门的句柄：Wait 可获取但 `ReleaseMutex` 失败 → 验证权限要求，避免实现用错权限。
- P1 启动失败路径在同一线程释放闸门（调用线程 ID 断言/日志）。

---

## 5. 修订四：`WAIT_ABANDONED` 资源安全处理

### 5.1 语义（[文档语义]）

- Mutex 的 abandoned 状态发生在**拥有它的线程终止**而未释放时（线程退出/被终止；不要求整个进程退出）。等待者 `WaitForSingleObject` 返回 `WAIT_ABANDONED` 并获得所有权，但**受保护资源可能处于不一致状态**。
- 因此：
  - 可能是 P1 进程崩溃（主线程死亡→进程退出）；
  - 也可能是 **Bridge 的某个请求线程**异常终止/被强杀，而 Bridge 进程仍存活，`/capture` 的 HTTP 连接可能未关闭；
  - 也可能是 **P1 的持锁线程**终止而 P1 其他线程仍存活（若实现引入多线程/异常路径），摄像头流可能仍存在；
  - 不能假设"前一个进程已崩溃、资源已释放"。

### 5.2 处理规则（[设计推导]）

| 获取者 | 遇到 `WAIT_ABANDONED` | 动作 | 后续 |
|---|---|---|---|
| P1 启动 | 等待闸门返回 `WAIT_ABANDONED` | **启动失败**：不调用 `_connect()`；同线程 `ReleaseMutex`+`CloseHandle`；写 status 失败/停止（尽力）；释放 InstanceLock（若已取得）；退出 | 记录 `gate_abandoned`；需人工/下一次启动重试；绝不建立新流 |
| Bridge `/capture` | 等待闸门返回 `WAIT_ABANDONED` | **本次失败关闭**：不执行 `/capture`；同线程 `ReleaseMutex`+`CloseHandle`；设置进程内 `gate_degraded=True`（并记录计数/日志）；返回失败话术 | 之后所有 `/capture` 直接失败（`camera_gate_degraded`）直到 Bridge 重启/人工批准恢复；共享帧读取路径不受闸门影响但若 P1 活跃仍不抓图 |
| Bridge 等待其他结果 | `WAIT_OBJECT_0` 正常；`WAIT_TIMEOUT`/`WAIT_FAILED` | 不抓图，返回失败（`camera_gate_busy`/`gate_wait_failed`），记录错误码 | 无 degraded（未获得所有权） |
| P1 等待其他结果 | `WAIT_OBJECT_0` 正常；`WAIT_TIMEOUT`/`WAIT_FAILED` | 启动失败退出（不连摄像头），释放已持资源 | — |

- **为什么不在 WAIT_ABANDONED 后直接恢复 `/capture`**：无法确认前持有线程的 HTTP `/capture` 连接是否已关闭、是否有残留 socket/摄像头会话；直接抓图可能叠加第二条连接。fail closed + degraded 标记确保不再使用摄像头，直到明确重启/人工恢复。
- **释放义务**：`WAIT_ABANDONED` 后当前线程已拥有 mutex，必须在同一线程 `ReleaseMutex` + `CloseHandle`（否则 mutex 再次 abandoned/泄漏）；`ReleaseMutex` 失败记录错误码并标记 degraded，不静默。
- **P1 单实例互斥体**不使用 Wait/abandoned 路径（`CreateMutexW(True)` + `ERROR_ALREADY_EXISTS`）；abandoned 单实例互斥体仍存在 → P1 收到 183 拒绝启动（安全侧），不适用本表。
- **事件**无 abandoned 语义（手动复位事件 Wait 不产生 WAIT_ABANDONED）。

### 5.3 测试（[必须实测]）

- 真实 Windows：线程 A 获取闸门后 `TerminateThread`/线程异常退出而不释放，线程 B `WaitForSingleObject` 返回 `WAIT_ABANDONED`；验证 B 按 fail-closed 不 `/capture`/不连接、B 同线程释放成功、无泄漏。
- 进程级：子进程持闸门被强杀 → 父进程 `WAIT_ABANDONED`；验证 degraded 标记生效、后续 `/capture` 拒绝。
- 线程级：同一进程内工作线程被终止但进程存活（模拟 Bridge 请求线程异常终止）→ 验证不会误以为进程死而放行 `/capture`。
- 验证 `WAIT_OBJECT_0` 与 `WAIT_ABANDONED` 分支区分（日志/返回值）。

---

## 6. 修订五：共享帧单快照读取

### 6.1 规则（[设计推导]）

- `read_latest_shared_frame()` 必须：
  1. `open(path, "rb")` **一次**，读取完整文件内容（上限 `max_frame_bytes + header_max + 1`，超过拒绝 `too_large`），立即 `close()`；
  2. 在**同一份 `bytes`** 上解析 magic/version/header_len/header JSON/JPEG bytes；
  3. 校验 `jpeg_len == len(buf) - 10 - header_len`、`sha256(jpeg)==header.sha256`、JPEG `FFD8…FFD9`；
  4. 禁止：先打开读 header/长度，关闭后按路径重新打开读 JPEG；禁止分两次读同一路径；禁止 `mmap` 或边读边解析时重新打开。
- `status.json` 同样一次 `open` 读完整 JSON（现有 P1 原子替换 `os.replace`），不做二次读取。
- 原子替换语义（[文档语义]）：`os.replace` 对同一路径替换是原子的；已打开的旧文件句柄继续指向旧文件内容；因此单次 open + 完整 read 得到的字节属于同一个版本（旧或新），不会混合两个版本的 header/JPEG。
- 若读取过程中文件被替换：已打开句柄仍读旧版本（完整旧文件），校验 header/JPEG/sha256 一致则有效；下一次读取得到新版本。校验失败（半文件/损坏）→ 拒绝 `corrupt`。
- 测试（离线 + Windows 真实 API）：并发写者循环 `os.replace` 不同帧（header seq + JPEG 内容/哈希均随 seq 变化），读者反复单快照读取，断言任何成功读取的 header.seq/长度/sha256/JPEG 内容完全自洽、无跨版本混合；模拟两次打开会混合的场景验证新实现不出现。

---

## 7. 修订六：失败清理顺序（反向释放）

### 7.1 规则（[设计推导]）

P1 启动失败时（已持有闸门，且可能持有 InstanceLock）：

```
清理顺序（失败路径）：
  1. 清理本次已建立的状态：若 event_owned → ResetEvent+CloseHandle（仅本次成功建立的）；尽力写 status state="error"/"stopped" 或恢复/清除本次 status（按 §5.3）
  2. 释放 InstanceLock（单实例互斥体 + observer.lock）   ← 先释放单实例锁
  3. 释放摄像头闸门（同线程 ReleaseMutex + CloseHandle）  ← 后释放闸门
```

- 理由：若先释放闸门再释放单实例锁，等待闸门的第二 P1 会先拿到闸门、随后 `InstanceLock.acquire` 因旧实例尚未释放而失败退出（可用性问题）；反向释放后，第二 P1 拿到闸门时单实例锁已空闲，可正常启动。
- 不改变正常启动成功路径：`连接摄像头完成（成功或首次失败返回）→ 释放闸门`（单实例锁保留整个运行期）。
- 不改变正常关闭路径：`disconnect → stop publisher → ResetEvent+CloseHandle → status stopped → InstanceLock.release()`（P1 正常运行时不持有闸门，无需释放）。
- 若启动失败时尚未取得 InstanceLock（如闸门获取后锁失败）：只需释放闸门（顺序自然）。
- 若启动失败时未取得闸门（闸门超时/失败）：直接退出，无资源。
- 同样适用于异常退出：`finally` 中按"事件/状态清理 → 释放 InstanceLock → 释放闸门"顺序；必须在同一线程释放闸门（§4）。

### 7.2 测试

- 失败路径调用顺序断言（离线 mock + 真实 Windows 多进程）：先 InstanceLock.release 后 gate release；第二 P1 等待闸门后成功获取单实例锁并启动。
- 模拟第二 P1 在旧 P1 启动失败瞬间竞争：不出现"拿到闸门却因旧锁失败"的误失败（允许因其他原因失败时如实记录）。
- 正常关闭/异常退出顺序回归（Reset 在 InstanceLock.release 之前）。

---

## 8. 更新后的四状态矩阵（Review5.4 增量）

> P1 活跃 = 事件 signaled 且进程身份/存活确认（OpenProcess 非 NULL + 创建时间匹配 + `Wait(0)==WAIT_TIMEOUT`；UNKNOWN 按 ACTIVE）；INACTIVE 仅当明确事件对象不存在（OpenEvent ERROR_FILE_NOT_FOUND）或事件未置位且无存活 P1 身份、或进程句柄已打开后 `Wait(0)==WAIT_OBJECT_0`（已终止）。OpenProcess NULL 在 W8 前一律 UNKNOWN。

| 状态 | 观察器 | 视觉问答（4 入口） | 摄像头连接 | 共享帧 | `/capture` | 备注 |
|---|---|---|---|---|---|---|
| **P1 关闭 / P2 关闭** | 未运行 | 原 `capture_image()`：先拿闸门（`MUTEX_MODIFY_STATE|SYNCHRONIZE`，同线程，200ms 超时），拿到后复核活跃（INACTIVE）才持闸抓图；超时/abandoned/degraded → 失败不抓图 | 仅 `/capture` 单帧；无 `:81/stream` | 不读 | 持闸门时允许 | 兼容原行为；Session 不一致时 fail closed |
| **P1 开启 / P2 关闭** | P1 运行，唯一 `:81/stream`；启动最早拿闸门（同主线程）→ 锁 → status → 事件 → 连接 → 释放闸门 | ACTIVE → 4 入口全读共享帧（单快照，session 匹配，boot_id/tick/发布者存活前后复核）；share=false/无效 → 有界等待 300ms 后失败 | 仅 P1 一条流；无 `/capture` | share=true 有效 | 禁止 | 权限/其他错误→UNKNOWN→ACTIVE 不抓图 |
| **P1 关闭 / P2 开启** | 未运行 | INACTIVE → 300ms 后失败；不 `/capture`、不建流 | 无任何摄像头连接 | 不读 | 禁止 | — |
| **P1 开启 / P2 开启** | P1 运行，唯一流 | ACTIVE → 全读共享帧；无效/发布者退出 → 失败；不 `/capture` | 仅 P1 一条流 | 有效（share=true） | 禁止 | — |
| **异常：P1 启动中** | 闸门持有中 | Bridge `/capture` 等闸门 200ms 超时/失败不抓图；若事件已置位 → ACTIVE 有界等待失败 | 仅 P1 即将建立的一条流；无 `/capture` 重叠 | 尚无帧 | 超时失败 | 同 Session 才共享闸门 |
| **异常：不同 Session（P1 与 Bridge）** | 可能运行中 | 核对 `session_id` 不一致 → fail closed：不 `/capture`、共享帧拒绝 `session_mismatch`、活跃 UNKNOWN→ACTIVE | 不产生 Bridge 侧连接 | 拒绝 | **禁止** | 需改用 `Global\`+ACL 或修正 Session 部署 |
| **异常：P1 崩溃（事件句柄被保活）** | 进程已死 | 事件 signaled → 进程存活校验：`Wait(0)==WAIT_OBJECT_0` → INACTIVE；OpenProcess NULL（W8 前含 87）→ UNKNOWN→ACTIVE 不抓图；帧 `publisher_dead`（仅 Wait OBJECT_0）或 `publisher_unverified`（NULL）拒绝 | P2 关且 INACTIVE 且闸门正常 → 可 `/capture`；否则失败 | 旧帧拒绝 | 条件允许 | 不误判死亡/不误放行 |
| **异常：`WAIT_ABANDONED`（P1 或 Bridge 线程终止）** | 不确定 | Bridge `/capture` 本次失败 + `gate_degraded` 后续全部失败；P1 启动失败不连流；共享帧若 P1 仍活跃可读？若事件/进程校验 ACTIVE 则读共享帧（不 `/capture`）；无法确认则失败 | 不新建连接/不抓图 | 仅当可确认 P1 存活且帧有效 | **禁止** | 见 §5 |
| **异常：权限拒绝（OpenEvent 5 / OpenProcess 5）** | 运行中 | UNKNOWN→ACTIVE；不 `/capture`；帧 `publisher_unverified` 拒绝 | 仅 P1 流 | 不误用帧 | 禁止 | 记录错误码 |
| **异常：旧 status 残留** | 新 P1 启动/退出 | 新顺序 status 先写新身份再 SetEvent；旧 pid 死亡→INACTIVE；status 写失败未建事件/未连摄像头 | 无 | 无 | 视状态 | 见 §5.3（Review5.3） |

---

## 9. 异常路径清单（增量/修订）

| # | 路径 | 期望 |
|---|---|---|
| E23 | `OpenProcess` 返回 NULL（任意错误码，含 87） | W8 前一律 UNKNOWN：活跃 ACTIVE fail-safe、帧 `publisher_unverified` 拒绝；不 `/capture`；记录错误码 |
| E24 | P1/Bridge Session 不一致 | fail closed：不 `/capture`、帧 `session_mismatch`、活跃 UNKNOWN→ACTIVE；日志；改用 Global\ 需另批 |
| E25 | P1 与 Bridge 不同 Session 且各自创建 Local\ 对象 | 对象不共享；Bridge 侧无法核对时不得假设；Session 核对缺失按 fail closed 处理（部署前必须验证同 Session） |
| E26 | 跨线程释放闸门（P1 或 Bridge） | 禁止；`ReleaseMutex` 失败记录；线程所有权测试断言失败；代码审查禁止异步/线程池转交 |
| E27 | Bridge 用仅 `SYNCHRONIZE` 句柄获取闸门后 Release | 权限不足失败；必须申请 `MUTEX_MODIFY_STATE|SYNCHRONIZE` |
| E28 | P1 启动拿闸门遇 WAIT_ABANDONED | 启动失败退出；不连摄像头；同线程释放；status 清理 |
| E29 | Bridge 拿闸门遇 WAIT_ABANDONED | 本次不 `/capture`；同线程释放；`gate_degraded=True`；后续 `/capture` 全部失败直到重启/人工恢复 |
| E30 | 同一进程内请求线程终止导致 abandoned（进程存活） | 按 E29 fail closed，不能误判进程死放行 `/capture` |
| E31 | 共享帧读取两次打开导致跨版本混合 | 禁止；必须单次 open+完整 read 同一 bytes；测试断言无混合 |
| E32 | 失败清理顺序：先释放闸门再释放单实例锁 | 禁止；必须 InstanceLock.release 先、gate release 后；第二 P1 不应因旧锁误失败 |
| E33 | 启动失败时清理顺序中途异常 | 尽力按顺序；每步 try/finally 保证后续释放；记录错误；不连摄像头 |
| E34 | `os.replace` 时读者正读单快照 | 读者拿旧或新完整版本；校验通过才接受；无半帧 |

（Review5.3 的 E1–E22 仍有效，其中涉及 87→INACTIVE、`WAIT_ABANDONED` 直接继续、先释放闸门再释放锁的条目由 E23–E33 取代。）

---

## 10. Windows 真实 API 测试矩阵（更新）

> 本轮未执行任何测试；以下均为实施阶段必须执行的 [必须实测]。离线 mock 只验证分支逻辑，不得写成真实 Windows 验证。

| ID | 测试 | 期望/记录 |
|---|---|---|
| W8 | `OpenProcess` 错误码矩阵：有效 PID、刚退出 PID（持/不持句柄）、不存在 PID、PID 0/4、受保护/跨用户、受限 token | 记录各场景实际 `GetLastError`；W8 前全部按 UNKNOWN 处理；实测后仅稳定可区分的错误码可入 DEAD 白名单 |
| W16 | Session ID：`ProcessIdToSessionId` 读自身与另一进程；同一 Session 两个进程/P1 与 Bridge 同 Session 核对；跨 Session 构造（若可） | 同 Session 一致；跨 Session 核对失败→fail closed；记录真实行为 |
| W17 | `Local\` vs `Global\` 对象可见性：跨 Session 同名 Local\ 不可见；Global\ 创建权限（普通用户/管理员）与 SDDL ACL 访问（若启用 Global\） | 记录真实结果；未实测前不假设 Global\ 可用 |
| W18 | 互斥体线程所有权：同线程 acquire/release 成功；跨线程 ReleaseMutex 失败（记录错误码）；仅 SYNCHRONIZE 句柄 Wait 后 Release 失败；`MUTEX_MODIFY_STATE|SYNCHRONIZE` 成功 | 通过；错误码记录 |
| W19 | `WAIT_ABANDONED`：线程终止（同进程另一线程存活）→ 等待者获 WAIT_ABANDONED；进程强杀 → WAIT_ABANDONED；验证 fail-closed/degraded/同线程释放/无泄漏 | 通过；记录行为 |
| W20 | 单快照读取：写者循环 `os.replace` 不同 seq 帧，读者单次 open+read 全量，校验 header/JPEG/sha256 自洽；对比两次打开混合场景 | 无跨版本混合；旧/新完整版本可接受 |
| W21 | 失败清理顺序：启动失败（status/事件/连接失败）顺序断言 + 第二 P1 竞争闸门/锁；无死锁、第二 P1 不被旧锁误失败 | 通过 |
| W22 | 权限拒绝场景（受限 token/DACL）：OpenEvent 5 / OpenProcess 5 → UNKNOWN→ACTIVE、帧拒绝、不 `/capture` | 通过/记录 |
| W1–W7、W9–W15 | 沿用 Review5.2/5.3（事件句柄保活、Wait 进程存活、读帧期间退出、Boot ID、os.replace、强杀/休眠等） | 全部仍待实测 |

离线测试 O 系列增加：OpenProcess 全部 NULL→UNKNOWN、Session 不一致 fail closed、跨线程释放被拒（mock 断言）、WAIT_ABANDONED degraded、单快照解析（构造混合字节断言拒绝）、清理顺序断言；保留 P1 53+P2 15 双 Python 回归。真机 R 系列增加：Session 一致性核对、`/capture` 与 P1 启动并发、权限拒绝、abandoned 场景（不强制真机制造线程终止，可用测试进程）。

---

## 11. 语义分类（官方文档 / 设计推导 / 必须实测）

### 11.1 Windows 公开文档语义（本机未复测）
- `OpenProcess` 失败错误码：文档列出 `ERROR_INVALID_PARAMETER(87)` 含 PID 0 等场景，**未保证所有不存在/已退出 PID 返回 87**；权限不足为 `ERROR_ACCESS_DENIED(5)`；其他错误码存在。
- `Local\` 命名对象属于当前 Session 命名空间；跨 Session 不可见；`Global\` 需要相应权限与安全描述符。
- Mutex 为线程所有权；非拥有线程 `ReleaseMutex` 失败；拥有线程终止未释放 → abandoned；`WaitForSingleObject` 返回 `WAIT_ABANDONED` 并授予所有权，资源可能不一致。
- Mutex 访问权限：`MUTEX_MODIFY_STATE` 允许 ReleaseMutex，`SYNCHRONIZE` 允许等待。
- `WaitForSingleObject(process_handle,0)` 需 `SYNCHRONIZE`；进程终止后进程对象 signaled；进程句柄保持对象存活。
- `os.replace` 原子替换；已打开文件句柄继续指向旧文件内容。

### 11.2 设计推导
- W8 前 OpenProcess 所有 NULL → UNKNOWN（活跃 ACTIVE fail-safe；帧 `publisher_unverified` 拒绝）；W8 后才允许按实测白名单区分 DEAD。
- 强制 P1/Bridge 同 Session；P1 status/帧头记录 `session_id`，Bridge 启动与每次读取核对；不一致 fail closed；跨 Session 才考虑 Global\+ACL（另批）。
- P1 主线程、Bridge 请求线程各自同线程 acquire/release 闸门；权限 `MUTEX_MODIFY_STATE|SYNCHRONIZE`；禁止异步/线程池转交。
- `WAIT_ABANDONED` 一律 fail closed：P1 启动失败；Bridge 本次失败 + `gate_degraded` 持续拒绝直到重启/人工恢复；同线程释放。
- 共享帧/status 单次 open + 完整 read 同一 bytes 解析。
- 失败清理顺序：状态/事件清理 → InstanceLock.release → gate release（同线程）。
- 上述判定不依赖未实测的错误码/权限/跨 Session 行为。

### 11.3 必须实测（未执行）
- W8、W16–W22 以及 W1–W15 全部；O 系列离线 mock；R 系列真机（电源门禁后）。特别：W8 错误码、W16 Session、W17 Local/Global 可见性与 ACL、W18 线程所有权/权限、W19 WAIT_ABANDONED、W20 单快照并发、W21 清理顺序。

---

## 12. 对 Review5.3/5.2/5.1/计划 的修订点（同步更新）

1. Review5.3 §3.1：删除 87→INACTIVE 的文档依据；W8 前所有 OpenProcess NULL→UNKNOWN（活跃 ACTIVE fail-safe、帧 `publisher_unverified`）；W8 实测后才允许白名单。
2. Review5.3 §6/§3：新增 Session ID 记录/核对、强制同 Session、Local\ 三个对象全部受会话隔离影响、Global\+ACL 备选；不一致 fail closed。
3. Review5.3 §6：明确 P1 主线程 / Bridge 请求线程同线程 acquire/connect/capture/release；权限 `MUTEX_MODIFY_STATE|SYNCHRONIZE`；禁止线程池/异步转交。
4. Review5.3 §6/§8：`WAIT_ABANDONED` 不再"视为获得并继续"；P1 启动失败、Bridge 本次失败 + `gate_degraded`；线程终止≠进程退出；同线程释放。
5. Review5.3 §4.3/§5：共享帧与 status 单快照读取（一次 open+完整 read）；禁止二次打开。
6. Review5.3 §5.3/§8：失败清理顺序改为先 InstanceLock.release 后 gate release（正常成功/关闭顺序不变）。
7. 矩阵/异常/测试/语义分类同步更新（§8–§11）；所有 Windows 行为仍 [必须实测]。

---

## 13. 未确认/待决策/结论

- 待实测：W8 错误码矩阵、W16/W17 Session/Local/Global、W18 线程所有权/权限、W19 WAIT_ABANDONED、W20 单快照、W21 清理顺序、W22 权限拒绝，以及 Review5.1–5.3 的 W1–W15；所有均为 [必须实测]，本轮未执行。
- 待用户/审查方决策：
  1. 默认 `Local\` + 强制同 Session 核对，还是直接采用 `Global\`+ACL（需管理员/服务权限与 ACL 设计）；
  2. 生产 Bridge 与 P1 的实际启动 Session 如何保证（guard 计划任务运行 Session；是否需要改 guard/启动方式）；
  3. `WAIT_ABANDONED` 后 `gate_degraded` 的恢复方式：仅 Bridge 重启/人工批准，还是提供受控恢复命令；
  4. W8 实测前是否接受"OpenProcess 所有失败按 UNKNOWN，P1 崩溃后只能靠 Wait(0)==WAIT_OBJECT_0 判死，OpenProcess 失败时视觉失败/不抓图"的可用性代价；
  5. Session 核对失败时是否完全禁用视觉共享（本报告 fail closed 建议）。
- **结论**：本报告完成 Review5.4 六项修订；未改任何代码/配置/固件/生产 Bridge，未启动/连接/部署/提交，未执行任何测试。**不自行宣布实施门禁通过**；等待 ChatGPT 独立审查与用户批准；即使 Review5.4 通过，也需单独批准代码实施并完成 Windows 真实 API 测试，真机测试仍受电源稳定性门禁约束。

---

## 14. Review5.5 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md`。对 §5/§7/§8/§9/§10/§11 的修订/取代：

1. **跨进程故障标记**：新增 `G:\BB8\data\vision\CAMERA_FAULT`（存在即故障；`O_CREAT|O_EXCL` 原子创建；内容仅诊断；空/半写/损坏仍故障）。故障状态不依赖 CameraGate 或任何已 abandoned 的 Mutex 保护；跨进程/跨 Session（文件系统）/跨重启持久；只有受控恢复可删除。
2. **WAIT_ABANDONED**：持 gate 时先创建/确认故障标记；成功可释放 gate；失败/无法确认则**不释放 gate**、不访问相机、terminal fail-closed（进程存活期阻止其他取得；跨重启在存储不可用时无法保证，列为未解决）。删除"`gate_degraded` 进程内变量足够"的表述。
3. **每次取得 CameraGate 后、相机操作前重读标记**：CLEAR（父目录可访问+文件明确不存在）才允许；FAULT 拒绝并释放；UNKNOWN（权限/IO/父目录/卷）拒绝且**不释放 gate**；禁止只依赖进程内状态/缓存。
4. **不自动清除**：释放 Mutex/进程退出/P1/Bridge 重启/系统重启都不清除标记；恢复需停 P1 与 Bridge（或维护态）、验证本机到摄像头 :80/:81 无 ESTABLISHED、持 CameraGate、显式删除并验证、写审计；条件不满足拒绝。
5. **check-then-act 证明**：合法故障写入只发生在 abandoned 的 gate 持有者且写完才释放；否则持有不释放；因此持有 gate 读到 CLEAR 后无合法新故障写入；外部同权限删除属信任边界。
6. **未解决**：持久化存储完全不可用且进程最终退出/重启时无法保证故障持续；同权限外部删除/ACL、摄像头侧资源不可枚举、文件单点；不得宣称绝对保证。
7. 状态机/生命周期图/E35–E51/测试矩阵 W23–W30、O15–O25、R19 已补充；全部 Windows 行为仍 **[必须实测]**，本轮未执行。
