# BB-8 P2 Review5.3：修复进程存活判定与启动窗口竞态

> 日期：2026-12-16　性质：**只读审查 + 文档修订**（未修改任何程序代码、配置、固件、生产 Bridge；未启动 P1/P2；未连接摄像头；未做真机测试；未 commit/push/merge/PR；未删除/覆盖原始报告与历史证据）。
> 基线：`G:\BB8\vision_p2` 本地 `master` HEAD `dedbce633896e4f4e856540ebde40e95e5068c36`（对应 `p2-latest-frame`），工作树 clean；`REVIEW5_2_EVENT_LIFECYCLE_RACE_2026-12-16.md` 34,707B（SHA-256 `283ff27c…`）。
> 本文档修订 Review5.2 §2/§3/§4/§5/§6。语义一律三类标注：**[文档语义]**（Windows 公开文档描述，本机未复测）、**[设计推导]**、**[必须实测]**（未运行验证，不得写成已验证）。
>
> **Review5.4 修订（2026-12-16）**：本报告 §3/§4/§5/§6/§7 已被 `REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md` 修订；冲突处以 Review5.4 为准（删除 OpenProcess 87=不存在的依据、W8 前 NULL 全按 UNKNOWN；Local\ Session 隔离与 session_id 核对/Global 备选；互斥体线程所有权；WAIT_ABANDONED fail closed；共享帧单快照读取；失败清理先释放单实例锁再释放闸门）。修订摘要见文末 §14。
>
> **Review5.5 修订（2026-12-16）**：`WAIT_ABANDONED` 的跨进程故障隔离已被 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md` 修订；冲突处以 Review5.5 为准（持久故障标记文件、每次取得 CameraGate 后重读、UNKNOWN 不释放 gate、受控恢复、存储故障未解决）。修订摘要见文末 §15。

---

## 0. 结论摘要

1. **`OpenEventW` 失败不再一律 INACTIVE**：`OpenEventW` 返回 NULL 后立即读 `GetLastError()`：只有 `ERROR_FILE_NOT_FOUND(2)` 才表示命名对象不存在 → INACTIVE；`ERROR_ACCESS_DENIED(5)` 及其他错误 → **UNKNOWN（按 ACTIVE fail-safe，不 `/capture`）**；记录具体错误码。每次调用前 `SetLastError(0)` 防止旧错误码污染。
2. **`OpenProcess` 失败不再一律 publisher_dead**：只有明确"进程不存在"的错误码（Windows 文档语义为 `ERROR_INVALID_PARAMETER(87)`，需实测确认）才判进程不存在；`ERROR_ACCESS_DENIED(5)` 及其他错误 → **UNKNOWN**；活跃判定按 ACTIVE fail-safe，帧身份校验按 **fail closed 拒绝帧**（`publisher_unverified`），绝不 `/capture`。
3. **进程存活判定改为 `SYNCHRONIZE` + `WaitForSingleObject(process_handle, 0)`**：`GetProcessTimes` 仅用于身份匹配（创建时间），不能证明进程仍在运行；`OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE)` 后：`WAIT_TIMEOUT` = 仍在运行；`WAIT_OBJECT_0` = 已终止；`WAIT_FAILED` = UNKNOWN。**读取共享帧期间保持该进程句柄不关**，读完/校验后再 `WaitForSingleObject(handle,0)` 复核一次；若已 signaled → 拒绝 `publisher_exited_during_read`。进程身份句柄同时防止读取期间 PID 被复用。
4. **启动顺序改为**：`取得 P1 单实例锁 → 写入本次 pid/proc_start_filetime/state="starting" 的 status.json → CreateEventW（初始 signaled）/接管并 SetEvent → 连接摄像头`。旧 `status.json` 残留不会在新 P1 SetEvent 后仍被读到旧身份。明确 status 写入失败、事件创建/Set 失败、异常退出的清理顺序（均不连接摄像头、不遗留可误判状态）。
5. **启动前窗口确定性解决**：新增独立 **摄像头闸门互斥体** `Local\BB8CameraGate`：P1 进程启动最早阶段先拿闸门，再拿单实例锁、写 status、建/置事件、连摄像头，连完（成功或失败）释放闸门；Bridge 所有 `/capture` 路径先拿闸门（有界超时），拿到后复核 P1 活跃事件，活跃则跳过抓图，非活跃才 `/capture` 并持闸完成。两侧由闸门串行化 → **P1 启动前窗口内也不可能与 `/capture` 重叠**，不再靠"测量窗口耗时"宣称单摄像头约束。代价：新增一个命名互斥体、修改所有 `/capture` 调用点、Bridge 在 P1 启动期间抓图会快速失败（返回失败话术）；详见 §6。
6. 四状态矩阵、事件/闸门生命周期图、异常路径、Windows 真实 API 测试矩阵已更新（§7–§10）；全部 Windows 运行时行为仍为 **[必须实测]**，本轮未执行任何测试。

---

## 1. 基线证据（源码位置）

| 事实 | 证据 |
|---|---|
| P1 锁获取/释放 | `G:\BB8\vision\observer\observer.py:88-114`（`:101-105` `InstanceLock.acquire`）；`:121-130` `close()`（`:127-129` release）；`instance.py:26,69-94,112-143`（`Local\BB8VisionObserverP1`，`CreateMutexW(True)`，183→`InstanceBusy`） |
| P1 状态写入 | `observer.py:318-366` `_write_status`（`:360-364` `.tmp`+`os.replace`）；`setup()` 目前不写 status；`_maybe_write_status` `:284-287` |
| P1 连接摄像头 | `observer.py:290-302` `_connect`（`MjpegClient.open()` `mjpeg.py:127-146`）；`_run_stream` `:162-238` |
| Bridge 视觉入口 | `bridge.py:2926-3010` `vision_look`；`:3064-3083` `vision_watch`（`:3077` `capture_image`）；`:4581-4590` `remember_face`（`:4582` `capture_image`，`:4585` `vision_look`）；`:4593-4620` `recognize_face`（`:4597` `capture_image`）；`capture_image` `:2888-2922` |
| 生产 Bridge（唯一允许改） | `G:\openmuse\xiaozhi-server\bridge\bridge.py` 235,674B SHA-256 `788dce73…`；`start_bridge.ps1:43-46` 启动；repo 版禁改 |
| Review5.2 原设计（被本报告修订） | Review5.2 §3.2：`if h == NULL: return INACTIVE`；`OpenProcess` 失败直接 INACTIVE；`GetProcessTimes` 匹配后 return ACTIVE；顺序为 `SetEvent → 写 status`；启动前窗口只列 W14 待测 |

---

## 2. 问题一：`OpenEventW` 失败处理（修订 Review5.2 §3.2）

### 2.1 错误码分支（[文档语义] + [设计推导]）

每次查询前 `ctypes.set_last_error(0)`；`OpenEventW(SYNCHRONIZE, FALSE, name)` 返回 NULL 后立即 `ctypes.get_last_error()`：

| `GetLastError()` | 含义 | 判定 | 依据 |
|---|---|---|---|
| `ERROR_FILE_NOT_FOUND` (2) | 命名事件对象不存在 | **INACTIVE** | [文档语义] OpenEvent 找不到对象返回该错误；[设计推导] 对象不存在说明 P1 从未创建或已无句柄残留 |
| `ERROR_ACCESS_DENIED` (5) | 对象存在但无权以 `SYNCHRONIZE` 打开（或安全描述符拒绝） | **UNKNOWN → 按 ACTIVE** | [文档语义] 权限错误不等于对象不存在；[设计推导] fail-safe 不 `/capture` |
| 其他（如 `ERROR_NOT_ENOUGH_MEMORY` 8、`ERROR_INVALID_NAME` 123 等） | 无法确认对象是否存在 | **UNKNOWN → 按 ACTIVE** | [设计推导] 只有明确不存在才允许 INACTIVE |
| 返回非 NULL 但 `WaitForSingleObject(h,0)`：`WAIT_TIMEOUT` | 事件对象存在但未置位 | 先查 status/帧身份与进程存活：若 P1 存活且状态 starting/running → **ACTIVE**（fail-safe，防外部 Reset/关闭窗口误判）；否则 **INACTIVE** | [设计推导]；[必须实测] W2/W3 |
| `WAIT_OBJECT_0` | 事件置位 | 进入进程存活判定（§4） | [文档语义] |
| `WAIT_FAILED` | Wait 失败 | **UNKNOWN → 按 ACTIVE**，记录 `GetLastError()` | [设计推导] |

- 所有错误码写入日志/诊断字段（如 `event_open_err=<code>`），不静默。
- `OpenEventW` 成功查询后立即 `CloseHandle`，不缓存句柄；Bridge 只申请 `SYNCHRONIZE`，不申请 `EVENT_MODIFY_STATE`。

---

## 3. 问题二：`OpenProcess` 失败处理（修订 Review5.2 §3.2/§3.3）

### 3.1 错误码分支

`OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, pid)` 返回 NULL 后立即 `GetLastError()`：

| `GetLastError()` | 含义 | 活跃判定（`query_p1_active`） | 帧校验（`read_latest_shared_frame`） | 依据 |
|---|---|---|---|---|
| `ERROR_INVALID_PARAMETER` (87) | 文档语义：pid 无效/进程不存在（**需 W8 实测确认当前 Windows 行为**） | **INACTIVE**（进程已死） | 拒绝 `publisher_dead` | [文档语义] + [必须实测] |
| `ERROR_ACCESS_DENIED` (5) | 进程存在但无权限（受保护/跨用户） | **UNKNOWN → 按 ACTIVE**（不 `/capture`） | **fail closed**：拒绝 `publisher_unverified`（不 `/capture`） | [文档语义] + [设计推导] |
| 其他错误（`ERROR_NOT_ENOUGH_MEMORY` 等） | 无法确认 | **UNKNOWN → 按 ACTIVE** | 拒绝 `publisher_unverified` | [设计推导] |
| 返回非 NULL | 进程对象有效（**但进程可能已终止**，见 §4） | 继续创建时间匹配 + `WaitForSingleObject` | 同左 | [文档语义] |

- **不再把 NULL 一律当 `publisher_dead`**；日志记录 `openprocess_err=<code>`。
- 活跃判定与帧校验的差异：活跃判定 UNKNOWN 必须 fail-safe 按 ACTIVE（避免 `/capture` 抢摄像头）；帧校验 UNKNOWN 必须 fail closed 拒绝帧（避免使用无法确认发布者的画面）——两者共同结果都是不 `/capture`、不误用帧。

---

## 4. 问题三：进程存活判定（修订 Review5.2 §3.2）

### 4.1 `GetProcessTimes` 不能证明存活（[文档语义]）

`GetProcessTimes` 只返回创建/退出/内核/用户时间；进程终止后，只要还有进程句柄，进程对象仍存在，创建时间仍可读。**创建时间匹配只能证明"是这个进程对象"，不能证明"它还在运行"**。进程对象在进程终止时变为 signaled（[文档语义]）。

### 4.2 最终存活判定协议（[设计推导] + [必须实测]）

```
# 通用：验证 pid + expected_creation 对应进程存活
OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, pid)
  NULL → 按 §3.1 错误码：87→DEAD；5/其他→UNKNOWN
GetProcessTimes(h, &creation,...)   # 仅身份匹配
  creation != expected_creation → DEAD（PID 复用/身份不符）
WaitForSingleObject(h, 0)           # 存活判定
  WAIT_TIMEOUT  (0x102) → ALIVE（当前仍在运行）
  WAIT_OBJECT_0 (0x000) → DEAD（已终止）
  WAIT_FAILED   (0xFFFFFFFF) → UNKNOWN（读 GetLastError）
```

- `OpenProcess` 必须带 `SYNCHRONIZE`（0x00100000）权限，否则 `WaitForSingleObject` 不可用（[文档语义]）。
- `query_p1_active()` 返回三态：`ALIVE`→ACTIVE；`DEAD`→INACTIVE；`UNKNOWN`→按 ACTIVE fail-safe。

### 4.3 读取共享帧前后竞态与句柄保持（[设计推导]）

进程可能在 `OpenProcess` 成功后、或 `Wait(0)` 返回 `WAIT_TIMEOUT` 后、或帧读取过程中退出。**帧读取必须保持同一个进程句柄并前后复核**：

```
read_latest_shared_frame(max_age_ms):
  1. 打开并校验共享文件头：magic/version/header JSON/boot_id/valid/tick/wall
  2. 取帧头 pid + proc_start_filetime；OpenProcess(QUERY_LIMITED|SYNCHRONIZE)
       - 失败按 §3.1（87→publisher_dead 拒绝；5/其他→publisher_unverified 拒绝）
  3. GetProcessTimes(handle) == 帧头 proc_start_filetime，否则拒绝 publisher_reused
  4. WaitForSingleObject(handle, 0) == WAIT_TIMEOUT，否则拒绝 publisher_not_running（已终止）
  5. ★ 保持 handle 不关，读取/校验 JPEG 字节（jpeg_len、sha256、FFD8…FFD9）
  6. ★ 读完后再 WaitForSingleObject(handle, 0)：
       WAIT_OBJECT_0 → 拒绝 publisher_exited_during_read
       WAIT_FAILED   → 拒绝 publisher_unverified
       WAIT_TIMEOUT  → 仍存活
  7. finally CloseHandle(handle)
  8. 返回 (jpeg, meta)   # 此时帧来自刚刚确认存活的 P1 进程
```

- **句柄保持的意义**：持有进程句柄期间，内核进程对象不会销毁、PID 不会被复用（[文档语义]：进程对象在最后一个句柄关闭后才删除），因此"身份匹配 → 读帧 → 复核"针对的是同一个进程对象；若在读取期间退出，复核 `WAIT_OBJECT_0` 立即拒绝，不依赖 800ms 帧龄过期。
- **残余窗口**：复核通过后、Bridge 把帧送入 Qwen3-VL 之前 P1 仍可能退出；此时帧确实是存活 P1 刚刚发布且 ≤800ms 的真实帧，不是"已退出 P1 的旧帧"；若要求更严格可在发送前再查一次活跃（增加一次系统调用，收益很小），列为决策项。
- **活跃判定竞态**：`query_p1_active()` 在检查后、P1 可能立即退出；P2 关闭时若据此走 `/capture`，需要 §6 的闸门互斥体保证不与新 P1 连接重叠；P2 开启时任何 INACTIVE/UNKNOWN 均不 `/capture`（UNKNOWN 按 ACTIVE）。
- 帧有效性完整顺序：`文件可读 → magic/version/header_len → JSON → boot_id 匹配 → valid==true → tick 年龄 ≤max_age（now>=ts）→ 墙钟辅助 → jpeg_len/sha256/JPEG 结构 → 发布者 pid/创建时间匹配 → 存活前置检查 → 读 JPEG → 存活复核`。
- **[必须实测]**：`OpenProcess` 对已退出进程的错误码（87?）、`GetProcessTimes` 对终止进程仍可读、`WaitForSingleObject` 的 `WAIT_OBJECT_0/WAIT_TIMEOUT/WAIT_FAILED` 行为、`SYNCHRONIZE` 权限缺失时 Wait 的失败码、进程退出后句柄保持与 PID 复用行为。

---

## 5. 问题四：启动顺序与失败清理（修订 Review5.2 §2.1）

### 5.1 最终启动顺序（[设计推导]）

```
P1 进程启动
  │
  ├─ 0. 【Review5.3 新增】取得摄像头闸门互斥体 Local\BB8CameraGate（见 §6；有界等待）
  │      - WAIT_OBJECT_0 / WAIT_ABANDONED（前持有者崩溃）→ 获得；WAIT_TIMEOUT/WAIT_FAILED → 启动失败退出（不连摄像头）
  │
  ├─ 1. InstanceLock.acquire()（observer.lock + Local\BB8VisionObserverP1 互斥体）
  │      - 失败（InstanceBusy）→ 释放闸门 → 退出；不写 status、不触碰活跃事件
  │
  ├─ 2. 写入本次身份 status.json（原子 tmp+os.replace）：
  │      state="starting", pid=os.getpid(), proc_start_filetime=GetProcessTimes(self),
  │      boot_id, started_at, heartbeat_tick_ms, share 统计
  │      - 写入失败 → 释放闸门 → 释放 InstanceLock → 退出；不创建/置位活跃事件、不连摄像头
  │
  ├─ 3. CreateEventW(NULL, TRUE(manual reset), TRUE(initial signaled), "Local\\BB8VisionCollectorActive")
  │      - NULL → 尽力写 status state="error"/"stopped" → 释放闸门 → 释放锁 → 退出；不连摄像头
  │      - ERROR_ALREADY_EXISTS → 持锁者接管：SetEvent(h) 确保 signaled；SetEvent 失败 → 同上失败清理
  │      - event_owned=True
  │
  ├─ 4. 此时 status 已是本次新 pid/创建时间/starting，事件已 signaled
  │      → 活跃查询：OpenEvent 成功+signaled → 读 status（新身份，进程存活）→ ACTIVE
  │      → 旧 status 残留窗口已消除（status 先于 SetEvent 写入）
  │
  ├─ 5. 连接摄像头 _connect()（事件已置位；连接窗口内 P2 看到 ACTIVE，不 /capture）
  │      - 连接失败：P1 保持运行/按现有重连退避；事件保持 signaled；P2 见 ACTIVE 无帧→有界等待失败，不 /capture
  │      - 连接成功或失败返回后：释放摄像头闸门（见 §6）
  │
  └─ 6. 正常运行（收帧/检测/事件/发布共享帧）
```

### 5.2 关闭/异常清理顺序（[设计推导]）

```
Observer.close()（正常退出/异常 finally）：
  a. _disconnect（关闭流）
  b. 停发布线程（join≤1s，share.enabled=true）
  c. 若 event_owned：ResetEvent(event_handle) → CloseHandle(event_handle)   # 必须在释放单实例锁之前
  d. 写 status.json state="stopped"（尽力；失败仅日志）
  e. InstanceLock.release()（释放互斥体+文件锁）
  f. 【若启动阶段在释放闸门前异常】释放摄像头闸门（finally 保证）
```

### 5.3 失败路径清理表

| 失败点 | 已持有资源 | 清理顺序 | 结果 |
|---|---|---|---|
| 步骤 0 闸门获取失败/超时 | 无 | 直接退出 | 不写 status、不碰事件、不连摄像头；已有 P1 不受影响 |
| 步骤 1 单实例锁失败（第二实例） | 闸门 | 释放闸门 → 退出 | 不写 status、不碰事件、不影响第一实例（status/事件均未触碰） |
| 步骤 2 status 写入失败 | 闸门、InstanceLock | 释放闸门 → 释放 InstanceLock → 退出 | 未创建事件、未连摄像头；旧 status 可能残留但事件不存在/旧事件 signaled 时旧 pid 已死 → 活跃查询 INACTIVE（不会误 ACTIVE） |
| 步骤 3 `CreateEventW` 返回 NULL | 闸门、InstanceLock、新 status(starting) | 尽力写 status state="error"/"stopped"（或删除 status）→ 释放闸门 → 释放 InstanceLock → 退出 | 不连摄像头；无有效事件；进程退出后 status 的 pid 死亡 → INACTIVE |
| 步骤 3 接管已有事件但 `SetEvent` 失败 | 同上 | 同上（event_owned 仅在 SetEvent 成功后置 True；失败不 Reset 以免影响他人？见注） | 不连摄像头 |
| 步骤 5 摄像头连接失败 | 闸门、锁、status、事件（已 signaled） | 释放闸门；P1 继续现有重连/退避；达上限退出时走 §5.2 | 事件保持 signaled（P1 仍活跃）；P2 不 `/capture`；退出时 Reset/Close/status stopped/release |
| 运行期未捕获异常 | 全部 | `run_observer.main` 的 `finally obs.close()` → §5.2 | 正常清理；进程被强杀时由 OS 关闭句柄，见 §6/§8 |

> 注（SetEvent 失败与已有事件）：若 `CreateEventW` 返回已存在事件但 `SetEvent` 失败，该对象可能是其他调用方/遗留对象；本进程未成功建立"本次事件生命周期"（`event_owned=False`），按任务要求不得 Reset，只做 status 失败清理并释放锁退出；日志记录错误码。该分支极少见，需 W6 实测。
>
> 注（旧 status 残留）：新顺序下 status 身份先写、SetEvent 后置；若新 P1 在步骤 2 后崩溃，status 里是新 pid（已死）→ 进程存活校验 DEAD → INACTIVE；旧 P1 的旧事件对象若仍被 Bridge 句柄保活且 signaled，也会因 status 新 pid 已死而判 INACTIVE（不误 ACTIVE）；旧帧因 publisher pid/创建时间不匹配被拒绝。若新 P1 在步骤 2 写 status 前崩溃：旧 status + 旧事件（可能 signaled）→ 旧 pid 已死 → INACTIVE。两种崩溃路径均不会把已退出 P1 当活跃。

---

## 6. 问题五：启动前窗口的确定性方案（摄像头闸门互斥体）

### 6.1 为什么"测量窗口"不够

当前顺序中 P1 进程启动到取得单实例锁/置位事件之间，活跃事件不存在；P2 关闭时 Bridge 可能走 `/capture`。即使窗口只有几十毫秒，只要存在并发调度，就可能与 P1 随后建立的 `:81/stream` 重叠（`/capture` 与流抢摄像头，历史实测 340–743ms 拖慢）。不能靠"测窗口耗时"宣称单摄像头约束成立，需要确定性互斥。

### 6.2 方案：独立摄像头闸门互斥体 `Local\BB8CameraGate`

新增一个**命名互斥体**（不是服务、不是复杂 IPC），只用于串行化"摄像头 HTTP 使用权"：

- **P1 侧**：
  - 进程启动最早阶段（`run_observer.main` 进入 `Observer.setup()` 之前，甚至在任何 status/事件操作之前）`CreateMutexW(NULL, FALSE, L"Local\\BB8CameraGate")` + `WaitForSingleObject(handle, timeout)`（有界等待，如 5s；`WAIT_OBJECT_0` 或 `WAIT_ABANDONED` 视为获得；`WAIT_TIMEOUT`/`WAIT_FAILED` → 启动失败退出，不连摄像头）；
  - 持有闸门期间完成：单实例锁 → status 身份 → CreateEvent/SetEvent → 连接摄像头（成功或首次连接尝试结束）；
  - 连接尝试结束（成功则流已建立；失败则进入重连循环、事件仍 signaled）后 `ReleaseMutex` + `CloseHandle`；
  - 之后正常运行不再持有闸门（P1 活跃由事件+进程存活表达）。
- **Bridge `/capture` 侧**（所有调用点统一走 `capture_image()` 内或包装层）：
  - `CreateMutexW/OpenMutexW` 闸门 + `WaitForSingleObject(handle, gate_timeout)`（建议 200ms，可配）；
  - `WAIT_TIMEOUT` / `WAIT_FAILED` → **不 `/capture`**，返回失败（`camera_gate_busy`，P1 正在启动/抓图进行中）；`WAIT_ABANDONED` → 视为获得（前一持有者崩溃）；
  - 获得后**再次查询 P1 活跃**：ACTIVE/UNKNOWN → 不 `/capture`，释放闸门，按策略返回失败；INACTIVE 且 P2 关闭 → 执行原 `capture_image()`（HTTP `/capture` 在持闸期间完成）→ 释放闸门；
  - P2 开启：任何情况下不 `/capture`（Review5.1 策略），闸门仅用于 P1 启动与遗留 `/capture` 的互斥。
- **串行化效果**：
  - 若 Bridge 先拿到闸门：P1 启动在步骤 0 等待；Bridge 完成 `/capture` 并释放后 P1 才继续连流 → 不重叠；
  - 若 P1 先拿到闸门：Bridge 等待闸门最多 200ms → 超时不抓图返回失败（P1 启动/连接期间不会 `/capture`）→ P1 连接完成释放闸门；之后 Bridge 查活跃事件 ACTIVE → 不 `/capture`；
  - 因此**进程启动前窗口内也不会与 `/capture` 重叠**，单摄像头使用约束是确定性的（对使用同一闸门的进程；不覆盖绕过闸门的外部客户端，见风险）。
- **锁顺序/死锁**：P1：闸门 → InstanceLock；Bridge：闸门 → 查询活跃（不拿 InstanceLock）→ `/capture`；不存在"持 InstanceLock 等闸门"的路径（P1 只在启动时先拿闸门，运行期不拿；close 不拿闸门），无环路死锁。
- **P1 崩溃**：OS 关闭句柄并 abandon 闸门；Bridge `WAIT_ABANDONED` 视为获得，随后按活跃事件+进程存活判定（P1 已死 → INACTIVE；P2 关闭可 `/capture`，P2 开启失败），不会卡死。
- **代价**：
  1. 新增一个命名互斥体（会话级 `Local\`），需 P1 与 Bridge 都改；
  2. Bridge 所有 `/capture` 路径（`vision_look`、`vision_watch` 循环、`remember_face`、`recognize_face`、`capture_image()` 本身）必须统一走闸门，遗漏任一调用点即失去保证；
  3. P1 启动期间（连接超时可能数秒）视觉请求会快速失败（200ms 闸门超时→失败话术），而不是等待或抓图——这是安全取舍；
  4. 闸门本身有超时/abandoned/权限错误处理；`CreateMutexW` 失败/`Wait` 失败按 fail-closed（不 `/capture`）；
  5. 启动脚本可不改（闸门由 P1 进程自身获取，覆盖直接 `python -m observer.run_observer` 启动）；但若未来有外部脚本直接拉 `:81/stream` 或 `/capture`，不在闸门覆盖范围。
- **备选方案对比**：
  - 备选 B：取消 `/capture` 兼容（P2 关闭也永不抓图）→ 简单但破坏旧行为，需产品接受；不推荐默认。
  - 备选 C：`start_observer.ps1` 在启动 python 前创建"starting 标记/事件" → 直接 python 启动绕过、脚本崩溃留残留需 TTL，且"未持锁进程触碰活跃事件"违反 Review5.2 规则；不采用。
  - 备选 D：仅靠进程列表检测 P1 进程存在 → 仍有"检查后进程启动"竞态；不采用。
  - **推荐 A：摄像头闸门互斥体**（确定性、不新建服务、不依赖启动脚本）。

---

## 7. 更新后的四状态矩阵（含启动/崩溃/权限/闸门语义）

> P1 活跃 = `query_p1_active()` 返回 ACTIVE（事件 signaled 且进程存活/身份匹配；UNKNOWN 按 ACTIVE fail-safe）。INACTIVE = 明确对象不存在（OpenEvent ERROR_FILE_NOT_FOUND）或事件未置位且无存活 P1 身份，或进程明确已终止/身份明确不匹配。

| 状态 | 观察器 | 视觉问答（4 入口） | 摄像头连接 | 共享帧 | `/capture` | 备注 |
|---|---|---|---|---|---|---|
| **P1 关闭 / P2 关闭** | 未运行 | 原 `capture_image()`（需先拿闸门，拿不到→失败不抓图） | 仅提问时一条 `/capture`；无 `:81/stream` | 不读/无 | **允许**（持闸门时） | 原行为兼容；P1 启动中闸门被 P1 持有→Bridge 200ms 超时失败不抓图 |
| **P1 开启 / P2 关闭** | P1 运行，唯一 `:81/stream`；启动最早拿闸门，锁→status→事件→连接，连完释放闸门 | ACTIVE → 4 入口全读共享帧（不受 P2 开关影响）；share=false/无有效帧→300ms 有界等待后失败 | 仅 P1 一条 `:81/stream`；视觉入口不 `/capture` | share=true 有效 | **禁止** | 帧校验含 boot_id/tick/发布者存活前后复核 |
| **P1 关闭 / P2 开启** | 未运行 | INACTIVE → 有界等待 300ms 后失败；不 `/capture`、不建流/采集器 | 无任何摄像头连接 | 不读 | **禁止** | 不偷偷回退 |
| **P1 开启 / P2 开启** | P1 运行，唯一流 | ACTIVE → 全读共享帧；无效/过期/发布者退出→失败；不 `/capture` | 仅 P1 一条流 | 有效（share=true） | **禁止** | 同上 |
| **异常：P1 启动中（拿闸门/锁/写 status/建事件/连接中）** | 启动中 | 闸门被 P1 持有：Bridge 若尝试 `/capture` 等待 200ms 超时→失败不抓图；若事件已置位（锁后 status 后）→ ACTIVE→有界等待失败不 `/capture` | 仅 P1 即将建立的一条流；无并发 `/capture` | 尚无帧 | **禁止/超时失败** | 确定性闸门覆盖启动前窗口 |
| **异常：P1 崩溃（事件对象可能被 Bridge 句柄保活且 signaled）** | 进程已死 | 事件 signaled → 进程存活校验：OpenProcess 87/WAIT_OBJECT_0/身份不符 → INACTIVE；UNKNOWN（权限/其他错误）→ ACTIVE fail-safe 不 `/capture`；旧帧 publisher_dead/reused/exited 拒绝 | 无 P1 流；P2 开→无连接；P2 关→可持闸门 `/capture` | 旧帧拒绝 | P2 关时允许（持闸门） | 权限错误不能当死亡；不能误放行 |
| **异常：P1 崩溃时持有闸门** | 进程已死 | 闸门 abandoned；Bridge `WAIT_ABANDONED` 获得，查活跃→INACTIVE（P2 关可抓图；P2 开失败） | 无并发 | 旧帧拒绝 | 视 P2 | 不卡死 |
| **异常：P1 存活但 OpenEvent/OpenProcess 权限拒绝** | 运行中 | UNKNOWN → ACTIVE fail-safe；不 `/capture`；帧校验 `publisher_unverified` 拒绝 → 失败话术 | 仅 P1 流 | 不误用帧 | **禁止** | 权限错误不误判死亡 |
| **异常：P1 存活但 status 残留旧 pid** | 运行中 | 新顺序 status 先写新身份再 SetEvent，无旧身份窗口；若 status 写失败则未建事件/未连摄像头退出 | 无 | 无 | 视 P2/闸门 | 旧 status 残留不会误 ACTIVE（旧 pid 已死） |

---

## 8. 更新后的生命周期图（事件 + 闸门）

```
P1 启动：
  [0] 拿闸门 Local\BB8CameraGate（WAIT_OBJECT_0/ABANDONED 获得；超时/失败退出）
   → [1] InstanceLock.acquire（observer.lock + Local\BB8VisionObserverP1）
       失败 → 释放闸门 → 退出（不写 status/不碰事件/不连摄像头）
   → [2] 写 status.json（state=starting, pid, proc_start_filetime, boot_id, heartbeat）
       失败 → 释放闸门 → 释放锁 → 退出（不建事件/不连摄像头）
   → [3] CreateEventW(manual reset, initial TRUE, Local\BB8VisionCollectorActive)
       失败 → 尽力写 status error/stopped → 释放闸门 → 释放锁 → 退出
       已存在 → 接管+SetEvent（失败同上，不 Reset）
   → [4] 事件 signaled 且 status 已是新身份 → 活跃查询 ACTIVE
   → [5] _connect() 摄像头（成功或首次失败返回）→ 释放闸门
   → [6] 运行（重连期间事件保持 signaled；收帧/发布）

P1 正常关闭：
  close(): disconnect → stop publisher → ResetEvent+CloseHandle → status stopped → InstanceLock.release()
  （启动阶段若尚未释放闸门，finally 释放闸门）

P1 崩溃：
  OS 关闭句柄/abandon 闸门/关闭流 socket；事件对象可能因 Bridge 句柄存活且 signaled
  Bridge: 闸门 ABANDONED 可取得；活跃查询=事件 signaled→进程存活校验（OpenProcess+GetProcessTimes+Wait(0)）
          DEAD/身份不符→INACTIVE；UNKNOWN→ACTIVE；帧校验 publisher_dead/reused/exited→拒绝

Bridge /capture 路径：
  acquire 闸门(≤200ms) 失败/错误 → 不抓图，返回失败(camera_gate_busy)
  获得 → query_p1_active(): ACTIVE/UNKNOWN → 释放闸门，不抓图（失败/共享帧路径）
                         INACTIVE 且 P2 关闭 → 持闸门 capture_image() → 释放闸门
```

---

## 9. 异常路径清单（E1–E22，更新）

| # | 路径 | 期望 |
|---|---|---|
| E1 | 第二 P1 启动，单实例锁被占 | 拿闸门→锁失败→释放闸门退出；不写 status、不碰事件 |
| E2 | 闸门获取超时/失败（P1 启动） | 启动失败退出，不连摄像头 |
| E3 | status 写入失败（锁后、事件前） | 释放闸门→释放锁→退出；不建事件、不连摄像头；旧 status 残留不会误 ACTIVE |
| E4 | 持锁后 `CreateEventW` 失败 | 尽力 status error/stopped→释放闸门→释放锁→退出 |
| E5 | 持锁后事件已存在 | 接管+SetEvent；SetEvent 失败→不 Reset、status 失败清理、释放锁退出 |
| E6 | P1 正常关闭 | disconnect→stop publisher→ResetEvent+Close→status stopped→release lock（Reset 在 release 前） |
| E7 | P1 崩溃，无其他事件句柄 | OS 关闭句柄→对象销毁→OpenEvent FILE_NOT_FOUND→INACTIVE |
| E8 | P1 崩溃，Bridge 持有事件句柄 | 对象存活且 signaled；进程存活校验 DEAD/身份不符→INACTIVE；帧 publisher_dead→拒绝 |
| E9 | OpenEventW 返回 NULL，错误码 2 | INACTIVE（明确对象不存在） |
| E10 | OpenEventW 返回 NULL，错误码 5/其他 | UNKNOWN→ACTIVE fail-safe，记录错误码，不 `/capture` |
| E11 | OpenProcess 返回 NULL，错误码 87 | 进程不存在→INACTIVE/publisher_dead（需 W8 实测确认错误码） |
| E12 | OpenProcess 返回 NULL，错误码 5/其他 | UNKNOWN：活跃→ACTIVE fail-safe；帧→拒绝 publisher_unverified；均不 `/capture` |
| E13 | 进程在 `OpenProcess` 成功后、`Wait(0)` 前退出 | Wait 返回 WAIT_OBJECT_0→DEAD；帧拒绝 |
| E14 | 进程在 `Wait(0)` 返回 WAIT_TIMEOUT 后、读帧中退出 | 读帧保持句柄，读后复核 WAIT_OBJECT_0→拒绝 publisher_exited_during_read |
| E15 | 进程在复核后、送 VL 前退出 | 已确认存活时读到的 ≤800ms 帧；不再 `/capture`；列为残余窗口/决策项 |
| E16 | 进程句柄保持期间 PID 复用 | 句柄持有使进程对象不销毁、PID 不复用；身份一致；关闭后才可复用 |
| E17 | 权限拒绝导致无法验证 | 活跃 UNKNOWN→ACTIVE；帧 `publisher_unverified` 拒绝；不 `/capture` |
| E18 | 旧 status 残留 + 新 P1 启动 | status 先写新身份再 SetEvent；旧 status 旧 pid 已死→INACTIVE；不会误 ACTIVE |
| E19 | P1 启动前窗口与 `/capture` 并发 | 闸门串行化：Bridge 先拿→P1 等；P1 先拿→Bridge 200ms 超时失败不抓图 |
| E20 | Bridge 持闸门 `/capture` 时 P1 启动 | P1 等待闸门（有界 5s）；超时启动失败退出；不重叠 |
| E21 | P1 崩溃时持有闸门 | 闸门 abandoned；Bridge WAIT_ABANDONED 获得；按活跃判定处理，不卡死 |
| E22 | Bridge 绕过闸门的其他 `/capture` 调用/外部客户端 | 不在保证范围（信任边界）；所有 bridge 调用点必须统一走闸门（测试断言） |

---

## 10. 测试矩阵（静态 / 离线 / Windows 真实 API / 真机；本轮均未执行）

### 10.1 静态审查（本轮已完成）
- S1：确认源码位置（`observer.py:101-105,121-130,290-302,318-366`、`instance.py:69-94`、`bridge.py:2959,3077,4582,4597`）。
- S2：确认 Review5.2 四缺口位置并给出修订（§2–§6）。
- S3：区分文档语义/设计推导/必须实测（§11）。未运行任何程序测试。

### 10.2 离线测试（mock Windows API，Python 3.11/3.12，不连真机）
| ID | 测试 | 期望 |
|---|---|---|
| O1 | `OpenEventW` NULL + 错误码 2 / 5 / 其他（mock） | 2→INACTIVE；5/其他→UNKNOWN→ACTIVE，不 `/capture` |
| O2 | `OpenProcess` NULL + 错误码 87 / 5 / 其他 | 87→INACTIVE/publisher_dead；5/其他→UNKNOWN（活跃 ACTIVE、帧 `publisher_unverified` 拒绝），不 `/capture` |
| O3 | 身份匹配 + Wait(0)：TIMEOUT/OBJECT_0/FAILED | TIMEOUT→存活；OBJECT_0→DEAD；FAILED→UNKNOWN |
| O4 | 读帧期间退出：读前 TIMEOUT、读后 OBJECT_0 | 拒绝 `publisher_exited_during_read`（即使 tick 年龄<800ms、boot_id 相同） |
| O5 | 句柄保持：读帧期间不 CloseHandle，读后复核后 finally Close | 调用顺序断言；PID 复用由句柄保持防护 |
| O6 | 启动顺序断言：闸门→InstanceLock→写 status→CreateEvent/SetEvent→_connect→release 闸门 | 调用顺序正确；任一失败路径清理顺序正确（不连摄像头/不误 Reset） |
| O7 | 旧 status 残留 + 新 P1 启动（mock） | 新 status 先于 SetEvent 写入；活跃查询读新身份 ACTIVE；旧身份不误判 |
| O8 | status 写失败 / CreateEvent 失败 / SetEvent 失败 | 清理顺序正确；不连摄像头；不遗留误 ACTIVE 状态 |
| O9 | 闸门：Bridge 先拿 vs P1 先拿；WAIT_TIMEOUT/WAIT_ABANDONED/WAIT_FAILED | 串行化；超时/失败不 `/capture`；abandoned 可取得 |
| O10 | 闸门调用点全覆盖：vision_look/watch/remember_face/recognize_face/capture_image | 每个 `/capture` 路径都经过闸门（静态+动态断言） |
| O11 | 四状态矩阵（含异常行） | 仅 P1 关/P2 关持闸门时允许 `/capture`；其他无 `/capture` |
| O12 | 人脸同帧/统一入口/首次请求/共享帧协议/Boot ID/原子写/回滚回归（Review5.1–5.2 O 系列） | 全过；P1 53+P2 15 双 Python 回归 |
| O13 | 单连接集成假 MJPEG | 服务器 connections=1；P2 无 socket；同 seq/sha256 一致 |

### 10.3 Windows 真实 API 测试（本机 Windows，不连摄像头；**本轮未执行**）
| ID | 测试 | 期望 |
|---|---|---|
| W1 | `OpenEventW` 不存在→`ERROR_FILE_NOT_FOUND(2)`；无权限→`ERROR_ACCESS_DENIED(5)`（用受限 DACL/跨用户构造，若可）；其他错误 | 错误码与分支符合设计；无法构造权限场景时如实标注 |
| W2 | 手动复位事件 `Wait(0)` 多次状态不变；初始 signaled 创建 | 通过 |
| W3 | 句柄保活：测试进程持事件句柄→杀 P1→对象仍存在且 signaled→进程存活校验 INACTIVE | 通过（方案核心验证） |
| W4 | 无句柄残留：P1 退出无人持句柄→OpenEvent 失败(2) | 通过 |
| W5 | 第二 P1 锁失败不触碰事件（真实多进程） | 事件状态/句柄不变 |
| W6 | 事件权限：Bridge 以 `SYNCHRONIZE` 打开调用 Reset/Set 应失败；`EVENT_MODIFY_STATE` 可修改；SetEvent 失败分支 | 记录真实结果 |
| W7 | 关闭顺序竞态压测（多轮 P1 启停） | 无"新 Set 被旧 Reset" |
| W8 | `OpenProcess` 对不存在 pid 的错误码（预期 87，实测确认）；对受保护/跨用户进程 5；`PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE` 权限 | 记录真实错误码，若与预期不符修订分支表 |
| W9 | `GetProcessTimes` 对存活/已终止（持句柄）进程均可读；创建时间稳定；PID 复用（系统级难强制，mock+记录） | 通过/记录限制 |
| W10 | `WaitForSingleObject(process_handle,0)`：存活=TIMEOUT、退出后=OBJECT_0、无 SYNCHRONIZE 时 FAILED | 通过 |
| W11 | 读帧期间杀 P1：保持句柄、读后复核 OBJECT_0 拒绝；关闭句柄后 PID 可复用（系统级） | 通过/记录 |
| W12 | 闸门互斥体：`CreateMutexW/Wait` 超时、abandoned（杀持有者）、权限错误、句柄泄漏；P1 启动与 Bridge `/capture` 并发压力（多轮） | 无重叠、无死锁、无泄漏 |
| W13 | 启动窗口：P1 进程启动到闸门获取/事件 Set 的耗时；Bridge 在窗口内 `/capture` 被闸门挡住/超时 | 无并发 `/capture`+流；记录耗时 |
| W14 | `NtQuerySystemInformation(90)` Boot ID、`os.replace` 并发共享冲突、强杀/休眠/墙钟（Review5.1–5.2 遗留） | 记录真实行为 |
| W15 | 权限拒绝模拟（受限 token/ACL）对 OpenEvent/OpenProcess 分支 | UNKNOWN→ACTIVE / 帧拒绝 / 不 `/capture` |

### 10.4 真机测试（电源稳定性门禁通过前禁止执行）
- 保留 R1–R15，并补充：
  - R16：P1 启动瞬间提问（P2 关闭）：Bridge 被闸门挡住，返回失败而非 `/capture`；P1 连接成功后视觉恢复（P2 关闭时仍按共享帧/失败？注意 P2 关闭+P1 活跃→共享帧；无有效帧→失败）。验证无 `/capture`+`:81` 重叠。
  - R17：P1 启动期间另一客户端直接访问 `/capture`（绕过闸门）→ 不在保证范围，记录行为/风险确认。
  - R18：权限场景（如以受限用户运行 Bridge）→ 不 `/capture`、失败话术，不误判 P1 死亡。

---

## 11. 语义分类（官方文档 / 设计推导 / 必须实测）

### 11.1 Windows 公开文档语义（本机未复测）
- `OpenEventW` 找不到对象返回 NULL + `ERROR_FILE_NOT_FOUND(2)`；权限不足返回 `ERROR_ACCESS_DENIED(5)`；其他错误码存在。
- `OpenProcess` 对无效/不存在 pid 返回 NULL + 错误码（文档/实现通常为 `ERROR_INVALID_PARAMETER(87)`，**需 W8 实测确认**）；权限不足 `ERROR_ACCESS_DENIED(5)`。
- 进程对象在进程终止时变为 signaled；`WaitForSingleObject(process_handle, 0)` 需要 `SYNCHRONIZE` 权限；进程句柄在进程终止后仍有效，直到关闭；对象在最后一个句柄关闭后删除（PID 复用前提）。
- `GetProcessTimes` 读取创建时间等，不表示进程是否仍运行。
- `CreateEventW` 手动复位、初始状态、`ERROR_ALREADY_EXISTS(183)`；命名事件无所有者，访问由安全描述符/句柄权限决定。
- `CreateMutexW/WaitForSingleObject` 的 `WAIT_OBJECT_0/WAIT_ABANDONED/WAIT_TIMEOUT/WAIT_FAILED`；持有者进程终止 → abandoned。

### 11.2 设计推导
- OpenEvent 仅错误码 2 → INACTIVE，其余 UNKNOWN→ACTIVE；OpenProcess 仅明确不存在（87）→ DEAD，其余 UNKNOWN（活跃 ACTIVE / 帧拒绝）。
- 存活判定 = 创建时间匹配（身份）+ `WaitForSingleObject(process_handle,0)`（TIMEOUT 存活/OBJECT_0 终止/FAILED UNKNOWN）。
- 读帧期间保持进程句柄 + 读前/读后两次 Wait 复核；拒绝 `publisher_dead/reused/not_running/exited_during_read/unverified`。
- 启动顺序：闸门 → 单实例锁 → 写新身份 status → CreateEvent（初始 signaled）/SetEvent → 连接摄像头 → 释放闸门；失败清理表 §5.3。
- 摄像头闸门互斥体 `Local\BB8CameraGate` 串行化 P1 启动连接与 Bridge 全部 `/capture` 调用；Bridge 超时 200ms 失败不抓图；P1 超时 5s 启动失败；abandoned 视为获得。
- `WAIT_TIMEOUT` 事件分支结合 status/进程存活判定（防外部 Reset/关闭窗口误判）。
- 启动前窗口由闸门确定性覆盖；不再以测量窗口替代约束。

### 11.3 必须实测（未执行，不得写成已验证）
- W1–W15 全部；重点 W1/W8（错误码）、W3/W11（句柄保活与读帧退出）、W10（Wait 语义）、W12/W13（闸门并发/启动窗口）、W14（Boot ID/os.replace/休眠）；O1–O13 离线 mock 仅验证逻辑分支，不能替代真实 Windows 验证；R1–R18 真机（需电源门禁）。

---

## 12. 对 Review5.2/5.1/计划 的修订点（同步更新）

1. Review5.2 §3.2：`if h == NULL: return INACTIVE` 改为按 `GetLastError()` 分支（仅 2→INACTIVE，5/其他→UNKNOWN→ACTIVE）；`OpenProcess` NULL 按错误码分支（87→DEAD，5/其他→UNKNOWN）；存活判定改为 `SYNCHRONIZE` + `WaitForSingleObject(process_handle,0)`，`GetProcessTimes` 仅身份匹配；读帧保持句柄+读后复核。
2. Review5.2 §2.1/§3.2：启动顺序改为 `闸门 → 锁 → 写 status 新身份 → CreateEvent(initial signaled)/SetEvent → 连接摄像头 → 释放闸门`；补充失败清理表。
3. 新增 §6 摄像头闸门互斥体方案解决启动前窗口（确定性），取代"只测 W14 窗口耗时"的旧表述。
4. 四状态矩阵/生命周期图/异常路径/测试矩阵按 Review5.3 §7–§10 更新；旧 §7.1 文档语义分类保留并补充错误码/进程句柄/闸门语义。
5. 决策项新增：是否批准新增 `Local\BB8CameraGate` 互斥体并修改所有 `/capture` 调用点；Bridge 闸门超时（200ms）与 P1 闸门超时（5s）取值；事件 `WAIT_TIMEOUT` 是否结合存活判定；OpenProcess 错误码 87 以实测为准；残余窗口 E15 是否追加发送前复核。

---

## 13. 未确认/待决策/结论

- 未确认/待实测：所有 Windows API 错误码与运行时行为（W1–W15）、闸门并发压力、启动窗口、权限拒绝场景、真实重启 Boot ID、真机电源门禁。
- 待用户/审查方决策：闸门互斥体方案及超时参数、`/capture` 全部调用点统一改造、事件 WAIT_TIMEOUT 分支、E15 发送前复核、是否允许修改生产 `bridge.py`/解冻 P1。
- **结论**：本报告完成 Review5.3 四项缺口与启动窗口确定性方案的文档修订；本轮未改任何代码/配置/固件/生产 Bridge，未启动/连接/部署/提交，未执行任何测试。**不自行宣布实施门禁通过**，等待 ChatGPT 独立审查与用户批准。

---

## 14. Review5.4 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md`。对 §3/§4/§5/§6/§7 的修订/取代：

1. **OpenProcess 错误码 87（取代 §3.1）**：删除"微软文档确认不存在进程返回 87"的表述；文档 87 场景包含 PID 0 等，不保证所有已退出/不存在 PID 返回 87。**W8 实测前，OpenProcess 返回 NULL 的所有错误码（含 87/5/其他）一律 UNKNOWN**：活跃判定 UNKNOWN→ACTIVE fail-safe（不 `/capture`）；帧校验 UNKNOWN→拒绝 `publisher_unverified`（fail closed）。W8 在目标 Windows 实测有效/已退出/不存在/无效 PID/受保护/受限 token 后才允许按实测白名单区分 DEAD。
2. **Local\ 会话隔离（新增 §3.2/§3.3）**：`Local\BB8VisionObserverP1`、`Local\BB8VisionCollectorActive`、`Local\BB8CameraGate` 都在当前 Session 命名空间；**P1 与生产 Bridge 必须同 Session**。P1 在 `status.json`/共享帧头记录 `session_id`（`ProcessIdToSessionId`）；Bridge 启动与每次读取核对自身 `session_id`，不一致/无法确认 → fail closed（不 `/capture`、帧 `session_mismatch`、活跃 UNKNOWN→ACTIVE）；无法保证同 Session 必须改用 `Global\` 并设计 SDDL ACL（需权限与实测，另批）。
3. **互斥体线程所有权（新增 §4）**：Windows Mutex 为线程所有权；P1 主线程完成闸门 acquire/connect/release；Bridge 每个请求线程在同线程完成 acquire/`/capture`/release；禁止线程池/异步转交释放；Bridge 打开闸门权限必须 `MUTEX_MODIFY_STATE|SYNCHRONIZE`（仅 `SYNCHRONIZE` 无法 ReleaseMutex）；`ReleaseMutex` 返回值必须检查。
4. **WAIT_ABANDONED（取代 §6 的"视为获得并继续"）**：abandoned 仅表示持有**线程**终止，不保证进程退出、资源可能不一致。P1 启动遇 `WAIT_ABANDONED` → 启动失败退出、不连摄像头；Bridge `/capture` 遇 `WAIT_ABANDONED` → 本次失败不抓图 + `gate_degraded=True` 后续 `/capture` 全部失败直到 Bridge 重启/人工恢复；两侧同线程 `ReleaseMutex`+`CloseHandle` 后返回失败；记录错误。
5. **共享帧单快照（新增 §6）**：一次 `open(path,"rb")` 读取完整内容（上限）后关闭，从同一份 bytes 解析 header/JPEG/长度/sha256；禁止先读 header 再重开读 JPEG；`status.json` 同样单次读取。
6. **失败清理顺序反向（取代 §5.3 部分路径）**：P1 启动失败清理 = 状态/事件清理 → 释放 InstanceLock（单实例锁）→ 释放摄像头闸门；避免第二 P1 先拿闸门却因旧锁失败。正常成功/关闭顺序不变。
7. 矩阵/异常路径（E23–E34）/测试矩阵（W8、W16–W22）/语义分类同步更新；所有 Windows 运行时行为仍 **[必须实测]**，本轮未执行。

---

## 15. Review5.5 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md`。对 §5/§6/§8 的进一步修订：

1. **跨进程故障标记**：`G:\BB8\data\vision\CAMERA_FAULT` 存在即故障；`O_CREAT|O_EXCL` 原子创建；空/损坏仍故障；不依赖 CameraGate/Mutex 保护；跨进程/重启持久；仅受控恢复删除。
2. **WAIT_ABANDONED**：持 gate 先建/确认标记；成功可释放；失败/UNKNOWN 不释放 gate、不访问相机、terminal fail-closed；`gate_degraded` 仅进程内不足，被取代。
3. **每次取得 CameraGate 后、相机操作前重读**：CLEAR 才允许；FAULT 拒绝并释放；UNKNOWN 拒绝且不释放。
4. **恢复**：停 P1/Bridge、验证本机到摄像头 :80/:81 无 ESTABLISHED、持 gate、显式删除并验证；条件不满足拒绝；故障不因重启/退出自动清除。
5. **未解决**：持久存储完全不可用且进程退出/重启时无法保证；同权限删除/ACL、摄像头侧资源、文件单点；不得宣称绝对保证。
6. 状态机/E35–E51/W23–W30/O15–O25/R19 补充；全部 Windows 行为仍 **[必须实测]**，本轮未执行。
