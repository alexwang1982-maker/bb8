# BB-8 P2 Review5.2：修复 P1 活跃事件生命周期竞态

> 日期：2026-12-16　性质：**只读审查 + 文档修订**（未改任何程序代码、配置、固件、生产 Bridge；未启动 P1/P2；未连接摄像头；未做真机测试；未 commit/push/merge/PR；未删除/覆盖原始报告与历史证据）。
> 基线：`G:\BB8\vision_p2` 本地 `master` HEAD `c4e729ba8e851f72c8e3dad4e51b0aacf6e783b3`（对应 `p2-latest-frame`）；`REVIEW5_1_ARCHITECTURE_GAPS_2026-12-16.md` 41,024B（SHA-256 `8469267b…`）；`REVIEW5_IMPLEMENTATION_PLAN_2026-12-16.md` 52,712B（SHA-256 `4968a919…`）。
> 本文档修订 Review5.1 §3.2 的 `Local\BB8VisionCollectorActive` 方案。所有结论按三类标注：**[文档语义]**（Windows 公开文档描述、本机未复测）、**[设计推导]**（由代码/API 语义推导的设计决定）、**[必须实测]**（未运行验证，不得写成已验证）。
>
> **Review5.3 修订（2026-12-16）**：本报告 §2/§3/§4/§5/§6 已被 `REVIEW5_3_PROCESS_LIVENESS_AND_STARTUP_RACE_2026-12-16.md` 修订；冲突处以 Review5.3 为准（OpenEventW/OpenProcess 错误码分支、WaitForSingleObject 进程存活判定、启动顺序改为先写 status 新身份再 SetEvent、摄像头闸门互斥体解决启动前窗口、四状态矩阵/异常路径/测试矩阵更新）。修订摘要见文末 §11。
>
> **Review5.4 修订（2026-12-16）**：本报告 §2/§3/§4/§5/§6 进一步被 `REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md` 修订；冲突处以 Review5.4 为准（OpenProcess 87 不再作为"不存在"依据、W8 前 NULL 全按 UNKNOWN；Local\ Session 隔离与核对/Global 备选；互斥体线程所有权；WAIT_ABANDONED fail closed；共享帧单快照；失败清理先释放单实例锁再释放闸门）。修订摘要见文末 §12。
>
> **Review5.5 修订（2026-12-16）**：`WAIT_ABANDONED` 的跨进程故障隔离已被 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md` 修订；冲突处以 Review5.5 为准。修订摘要见文末 §13。

---

## 0. 结论摘要

1. **启动顺序改为**：`P1 进程启动 → 取得原有单实例锁（observer.lock + Local\BB8VisionObserverP1 互斥体）→ 创建/接管并 SetEvent 活跃事件 → 写 status(starting/pid/创建时间) → 连接摄像头 → 收帧/发布`。锁失败的第二实例在触碰事件之前退出；事件在摄像头连接之前置位，连接窗口内视觉入口看到 ACTIVE，不会 `/capture`。
2. **同名事件（`CreateEventW` 返回 `ERROR_ALREADY_EXISTS`）**：只有在**已持有 P1 单实例互斥体**的前提下才允许 `CreateEventW`；返回已存在时视为接管现有对象（`SetEvent` 确保置位，记录 `event_adopted=true`），不因"已存在"失败；`CreateEventW` 失败 → 释放互斥体、启动失败（fail closed）。
3. **清理权**：只有成功取得 P1 单实例互斥体并成功建立本次事件句柄（新建或接管）的进程才允许 `ResetEvent`。`ResetEvent` 必须在**释放单实例互斥体之前**执行（否则新 P1 可能已 SetEvent 后被旧 P1 清掉）。Windows 命名事件本身无"所有者"语义（同用户进程拿到 `EVENT_MODIFY_STATE` 句柄即可 Reset）——"只有 P1 可 Reset"是**应用层规则**，Bridge 只申请 `SYNCHRONIZE` 权限且代码中不调用 Reset/Set；同一用户恶意进程不在信任边界内。
4. **崩溃/重启竞态**：Bridge 可能持有 `OpenEventW` 句柄使事件对象在 P1 崩溃后仍存活且保持 signaled（手动复位事件不会因进程退出自动清零）——**不能声称事件在 P1 退出瞬间消失**。新增**进程存活校验**作为活跃判定与帧有效性的必要条件：
   - P1 在 `status.json` 与共享帧头写入 `pid` + `proc_start_filetime`（`GetProcessTimes` 创建时间 64 位 FILETIME）；
   - Bridge 判定 P1 活跃 = 事件 signaled **且** 该 pid 进程存在 **且** `GetProcessTimes` 创建时间精确匹配；事件 signaled 但进程已死/创建时间不符（PID 复用）→ INACTIVE；
   - 读取共享帧时再校验帧头 `pid/proc_start_filetime` 对应进程仍存活且创建时间匹配（失败原因 `publisher_dead`/`publisher_reused`），再校验 Boot ID/tick 帧龄——**已退出 P1 的旧帧立即拒绝，不依赖等 800ms 过期**；
   - 无法取得 pid/身份信息时 fail-safe：事件 signaled 且无身份可验 → 按 ACTIVE 处理（绝不 `/capture`；有界等待后失败）。
5. **四状态矩阵、事件生命周期图、异常路径、Windows 真实 API 测试矩阵**已按上述修订（§4–§6）。
6. 本轮只改文档，不自行宣布实施门禁通过；所有 Windows 运行时行为仍为 **[必须实测]**。

---

## 1. 基线证据（源码位置）

| 事实 | 源码/证据 |
|---|---|
| P1 单实例锁获取位置 | `G:\BB8\vision\observer\observer.py:88-114`：`setup()` 中 `:101` `self._lock = InstanceLock(...)`，`:103` `self._lock.acquire(...)`；失败抛 `InstanceBusy`（`instance.py:30-39,112-137`） |
| P1 互斥体创建 | `instance.py:26` 名称 `Local\BB8VisionObserverP1`；`:69-80` `CreateMutexW(None, True, name)`；`:77-79` `ERROR_ALREADY_EXISTS(183)` → `CloseHandle` + `InstanceBusy`；`InstanceLock.acquire` 先锁文件再拿互斥体（`:112-131`） |
| P1 释放位置 | `observer.py:121-130` `close()`：`:122` `_disconnect` → `:124` 写 status → `:127-129` `self._lock.release()`；`run_observer.py:169-187` `setup()`/`run()`/`finally close()` |
| P1 连接摄像头位置 | `observer.py:290-302` `_connect()`（`MjpegClient.open()` `mjpeg.py:127-146`）；`_run_stream()` `:162-238` |
| P1 状态写入 | `observer.py:318-366` `_write_status()`（原子 `os.replace` `:360-364`）；当前字段无 pid 创建时间/事件字段；`setup()` 目前不写 status（首帧 `_maybe_write_status` `:284-287` 才写） |
| Bridge 视觉入口 | `bridge.py:2926-3010` `vision_look`；`:3064-3083` `vision_watch`（循环 `capture_image()` `:3077`）；`:4581-4590` `remember_face`（`:4582 capture_image`，`:4585 vision_look`）；`:4593-4620` `recognize_face`（`:4597 capture_image`） |
| Bridge 现有 `capture_image` | `bridge.py:2888-2922` → `_fetch_jpeg_tolerant` `:2816-2876` |
| 生产 Bridge 位置 | `G:\openmuse\xiaozhi-server\bridge\bridge.py`（`start_bridge.ps1:43-46`；运行 PID 9380）；`G:\BB8\repo\bridge\bridge.py` 禁改 |
| Review5.1 原方案 | Review5.1 §3.2：P1 在 `run_observer.main` 最前创建/SetEvent，`finally` Reset/Close；未规定必须锁后创建；未处理 Bridge 持句柄导致事件对象存活；未做进程存活校验 |

---

## 2. 问题一、二、三：启动顺序、同名事件、清理权

### 2.1 最终生命周期顺序（[设计推导]）

```
P1 进程启动 (run_observer.main)
  │
  ├─ 1. Observer.setup()
  │      ├─ InstanceLock.acquire()：
  │      │     文件锁 observer.lock 第0字节 (msvcrt)  ← 失败 → InstanceBusy，直接退出，绝不触碰事件
  │      │     命名互斥体 Local\BB8VisionObserverP1 CreateMutexW(True) ← 183 → 关闭句柄、InstanceBusy，直接退出，绝不触碰事件
  │      │
  │      ├─ 2. 仅在锁成功后：CreateEventW(NULL, TRUE(manual reset), FALSE, L"Local\\BB8VisionCollectorActive")
  │      │      ├─ 返回 NULL → 记录错误 → 释放 InstanceLock → 启动失败退出（fail closed；无事件可置位）
  │      │      ├─ GetLastError()==ERROR_ALREADY_EXISTS → 接管已有事件：SetEvent(h)，event_adopted=True，event_owned=True
  │      │      └─ 新建成功 → SetEvent(h)，event_adopted=False，event_owned=True
  │      ├─ 3. 记录 event_handle/event_owned；写 status.json：state="starting", pid, proc_start_filetime, started_at, heartbeat_tick_ms
  │      └─ 4. 连接摄像头 _connect() / _run_stream()（事件已置位，连接窗口内 P2 看到 ACTIVE，不 /capture）
  │
  ├─ 5. 运行：每帧发布共享帧（share.enabled=true 时）；更新 status/心跳
  │
  └─ 6. Observer.close()（正常退出/异常退出 finally）
         ├─ a. _disconnect（关闭流）
         ├─ b. 停发布线程（join≤1s，share.enabled=true 时）
         ├─ c. 若 event_owned：ResetEvent(event_handle) → CloseHandle(event_handle)；event_owned=False
         │        ★ 必须在释放单实例互斥体之前执行（防止旧 P1 清掉新 P1 刚 Set 的信号）
         ├─ d. 写 status.json state="stopped"
         └─ e. InstanceLock.release()（释放互斥体+文件锁）→ 此后新 P1 才可获取锁
```

- **启动窗口保证**：第 2 步 `SetEvent` 在第 4 步 `MjpegClient.open()` 之前，因此 P1 开始连接摄像头后视觉入口看到 ACTIVE；`CreateEventW` 失败则 P1 不连接摄像头直接退出，不会出现"P1 在拉流但无活跃事件"的状态。
- **残余窗口（必须如实说明）**：P1 进程启动到第 1 步拿到锁之间，事件尚不存在，视觉入口可能判定 INACTIVE（P2 关闭时走 `/capture`）。此窗口 P1 尚未取得互斥体/尚未连接摄像头；若 `/capture` 与 P1 随后的连接短暂重叠，属于**启动前窗口残余竞态**。缓解：P2/P1 开启时运维先启 P1 并确认 status；测试中测量该窗口；若要求绝对零重叠，需要让 `start_observer.ps1` 在启动 python 前创建事件（但会引入"未持锁进程创建/修改事件"违反本任务第 2/3 条），不采用。标记 **[必须实测]**（启动窗口重叠行为/耗时）。
- **锁失败的第二实例**：`InstanceLock.acquire()` 抛 `InstanceBusy`（`observer.py:103-105`），`setup()` 异常向上，`run_observer.main` 返回 `EXIT_LOCKED`（`run_observer.py:172-176`），**不会执行第 2 步**，因此不会 `CreateEventW/OpenEventW/SetEvent/ResetEvent`，不影响第一实例。

### 2.2 同名事件（`CreateEventW` 返回 `ERROR_ALREADY_EXISTS`）

| 场景 | 行为 | 依据/分类 |
|---|---|---|
| 首次启动，事件不存在 | `CreateEventW` 新建（last error=0），`SetEvent`，`event_owned=True, event_adopted=False` | [文档语义] CreateEventW 新建返回句柄；[设计推导] 置位 |
| 已有同名事件（例：旧 P1 崩溃但 Bridge 仍持有句柄使对象存活；或上一实例未清理） | 只有**当前已持单实例互斥体**的 P1 才会走到这里；返回 `ERROR_ALREADY_EXISTS` 时**不视为失败**：复用该句柄，调用 `SetEvent` 确保 signaled，`event_owned=True, event_adopted=True`，日志 `active_event_adopted` | [文档语义] `ERROR_ALREADY_EXISTS=183`，事件对象已存在；[设计推导] 持锁者为唯一合法所有者，可接管并置位；旧句柄持有者（Bridge）与新 P1 指向同一对象 |
| 第二 P1 启动 | 在锁阶段即失败退出，**不调用** `CreateEventW/OpenEventW/SetEvent/ResetEvent` | [设计推导] 代码顺序保证；[必须实测] 多进程竞争测试 |
| 非 P1 进程预先创建同名事件 | 持锁 P1 会接管并 `SetEvent`；Bridge 只申请 `SYNCHRONIZE` 权限（不能 Reset/Set）；同一用户会话内恶意进程不在信任边界 | [文档语义] 命名对象默认 DACL 允许同用户访问；[设计推导] 信任边界声明；[必须实测] 权限/行为 |
| `CreateEventW` 失败（NULL） | 释放 `InstanceLock`（互斥体+文件锁），启动失败退出（`EXIT_INTERNAL`/明确错误），**不连接摄像头** | [设计推导] fail closed |
| 事件对象被外部进程 Reset/破坏 | 无法从 OS 层禁止同用户进程；P1 每帧/定期可重新 `SetEvent`（幂等）；Bridge 另有进程存活+共享帧校验，不单靠事件 | [设计推导]；[必须实测] 恢复行为 |

### 2.3 清理权（`ResetEvent` 规则）

- **应用层规则**：只有 `event_owned=True` 的 P1（成功取得 `InstanceLock` 且 `CreateEventW` 成功）在 `Observer.close()` 中调用 `ResetEvent`；`event_owned=False` 的失败路径不调用。
- **顺序规则**：`ResetEvent` + `CloseHandle` 必须在 `InstanceLock.release()` 之前；否则：
  1. 旧 P1 释放互斥体；
  2. 新 P1 拿锁、`CreateEventW` 接管同一对象、`SetEvent`；
  3. 旧 P1 才执行 `ResetEvent` → 把新 P1 的信号清掉 → P2 误判 INACTIVE。
  按 §2.1 第 6 步顺序可避免。
- **Windows 语义边界**：[文档语义] 命名事件没有"所有者线程/进程"概念，任何持有 `EVENT_MODIFY_STATE` 访问权限句柄的进程都可 `SetEvent/ResetEvent`；`CreateEventW` 默认安全描述符允许同用户/同会话访问。因此"只有 P1 可 Reset"靠**代码不申请修改权限、失败实例不触碰事件、Bridge 只申请 `SYNCHRONIZE`**保证，不是 OS 强制。**[必须实测]** 验证 Bridge 句柄无修改权限/调用失败，以及多进程竞争下无越权 Reset。
- **崩溃时**：进程被强杀不会执行 `ResetEvent`；OS 关闭其句柄（[文档语义] 进程终止时内核关闭句柄）。若对象仍有其他句柄（Bridge 持有的 `OpenEventW`），对象不销毁且**保持崩溃前的 signaled 状态**（手动复位事件状态不随进程退出自动改变）——见 §3。

---

## 3. 问题四：崩溃与重启竞态（Bridge 已持有事件句柄）

### 3.1 问题分析（[文档语义] + [设计推导]）

1. Bridge 查询活跃时 `OpenEventW(SYNCHRONIZE, FALSE, name)` 得到一个句柄；若恰在此时 P1 崩溃：
   - P1 进程终止 → OS 关闭 P1 的事件句柄；但 Bridge 手里还有句柄 → **事件对象不会销毁**；
   - 对象是手动复位事件且崩溃前已被 `SetEvent` → **保持 signaled**；
   - Bridge `WaitForSingleObject(h,0)` 仍返回 `WAIT_OBJECT_0` → 单靠事件会误判 P1 仍活跃。
2. 即使 Bridge 每次查询都 `OpenEventW+Wait(0)+CloseHandle`（推荐，不缓存句柄），也存在"打开句柄→P1 崩溃→Wait 读到 signaled"的竞态；P1 崩溃后的短时间内（帧龄 ≤800ms）旧共享帧仍可能被当作新鲜。
3. 若 Bridge 长期缓存句柄，问题更严重：事件对象永久存活且 signaled，直到 Bridge 关闭句柄。

### 3.2 解决方案：事件信号只是必要条件，必须叠加进程存活 + 帧发布者身份

**新增身份字段**：
- P1 在 `status.json` 写入：`pid`、`proc_start_filetime`（`GetProcessTimes(GetCurrentProcess(), ...)` 返回的创建时间 FILETIME 64 位，十进制字符串）、`heartbeat_tick_ms`、`state`（starting/running/stopped）。
- 共享帧头写入：`pid`、`proc_start_filetime`、`publisher_id = "<pid>:<proc_start_filetime>"`（替代/补充原 `pid:start_tick_ms`）；`boot_id` 仍按 Review5.1。

**Bridge 活跃判定 `query_p1_active()`（返回 ACTIVE / INACTIVE / UNKNOWN）**：

```
h = OpenEventW(SYNCHRONIZE, FALSE, "Local\\BB8VisionCollectorActive")
if h == NULL: return INACTIVE                      # 事件对象不存在（P1 从未启动或已退出且无句柄残留）
w = WaitForSingleObject(h, 0); CloseHandle(h)      # 手动复位事件，Wait(0) 不改状态（[必须实测]）
if w == WAIT_TIMEOUT: return INACTIVE              # 事件存在但未置位
if w == WAIT_FAILED:  return UNKNOWN               # fail-safe 按 ACTIVE
# w == WAIT_OBJECT_0：事件 signaled，但必须验证 P1 进程仍存活
ident = read_status_identity()                     # 原子读 status.json：pid + proc_start_filetime
if ident is None:
    ident = read_current_shared_frame_identity()   # 回退读共享帧头的 pid/proc_start_filetime
if ident is None:
    return UNKNOWN                                 # 无可验证身份 → fail-safe 按 ACTIVE
p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, ident.pid)
if p == NULL: return INACTIVE                      # 进程已死（即使事件对象仍被 Bridge 旧句柄保活）
try:
    creation = GetProcessTimes(p)                  # 创建时间 FILETIME
    if creation != ident.proc_start_filetime: return INACTIVE   # PID 被复用 → 不是原 P1
    return ACTIVE
finally: CloseHandle(p)
```

- **不缓存事件句柄**：每次查询 `OpenEventW` → `Wait(0)` → `CloseHandle`，避免自己把旧事件对象保活；即使其他调用方持有句柄，进程存活校验仍能识别 P1 已死。
- **帧有效性叠加发布者存活**：`read_latest_shared_frame()` 在 Boot ID/valid/tick/sha256 校验之外，增加：
  1. 从帧头取 `pid`、`proc_start_filetime`；`OpenProcess` 失败 → 拒绝 `publisher_dead`；
  2. `GetProcessTimes` 创建时间与帧头不符 → 拒绝 `publisher_reused`；
  3. 进程存活 + Boot ID 相同 + tick 年龄 ≤ `max_age_ms` 才接受。
  → **P1 崩溃后旧帧立即被拒绝**（不依赖等 800ms），即使事件对象被 Bridge 句柄保活且仍 signaled。
- **P1 重启**：同一次开机 Boot ID 不变；新 P1 新 pid/新创建时间；旧帧 `publisher_dead`/`publisher_reused` 拒绝；新 P1 在锁后接管同名事件（§2.2）并 `SetEvent`；`publisher_id` 变化；`seq` 归 1 不影响判定。
- **PID 复用**：Windows 可能复用 PID；`proc_start_filetime` 精确到 100ns 且进程创建时间不同 → 拒绝 `publisher_reused`。**[必须实测]** 创建时间格式/精度、`GetProcessTimes` 对已退出进程失败行为、PID 复用模拟（可 mock 创建时间不匹配；真实 PID 复用需系统级测试）。
- **fail-safe 原则**：`UNKNOWN`（事件查询失败、status/帧身份不可读）按 ACTIVE 处理 → 不 `/capture`；P2 开启则等待后失败；P2 关闭也不冒险抓图（日志告警）。这与"宁可失败不抢摄像头"一致。
- **Bridge 句柄权限**：`OpenEventW` 只申请 `SYNCHRONIZE`（不申请 `EVENT_MODIFY_STATE`），代码中无 `ResetEvent/SetEvent` 调用（除 P1 自身）——保证 Bridge 不能修改事件状态（[必须实测] 无修改权限句柄调用 Reset 应失败）。

### 3.3 事件生命周期图（正常/异常/崩溃）

```
正常启动：
 P1进程启动 → InstanceLock.acquire(文件锁+互斥体) → CreateEventW(manual reset)
   → [new] SetEvent / [ERROR_ALREADY_EXISTS] 接管+SetEvent → status starting(pid,creation)
   → MjpegClient.open() → 收帧 → share发布 → status running/heartbeat
 Bridge查询：OpenEvent→Wait(0)=OBJECT_0 → status/frame pid+creation → OpenProcess+GetProcessTimes 匹配 → ACTIVE

正常退出：
 Observer.close() → disconnect → stop publisher → ResetEvent → CloseHandle
   → status stopped → InstanceLock.release(互斥体+文件锁)
 （Reset 在释放互斥体之前，防止旧 P1 清掉新 P1 信号）

第二实例启动：
 P1#2 启动 → InstanceLock.acquire 失败(InstanceBusy) → 退出
   不执行 CreateEventW/OpenEventW/SetEvent/ResetEvent → 不影响 P1#1 的事件/互斥体

启动失败（锁成功后事件创建失败）：
 P1 → 持锁 → CreateEventW 返回 NULL → 释放 InstanceLock → 退出（不连摄像头，无事件）

P1 崩溃（强杀/异常）：
 P1 句柄由 OS 关闭；若 Bridge 未持句柄 → 事件对象销毁 → OpenEvent 失败 → INACTIVE
 若 Bridge 恰持有句柄 → 对象存活且保持 signaled → Wait(0)=OBJECT_0
   → 进程存活校验 OpenProcess(pid) 失败（或 creation 不符）→ INACTIVE
   → 帧读取时 publisher_dead → 拒绝旧帧（立即，不等 800ms）

P1 崩溃后重启：
 P1#new → InstanceLock.acquire 成功（旧 P1 锁已由 OS 释放）→ CreateEventW 返回 ERROR_ALREADY_EXISTS
   （若旧事件对象仍被 Bridge 句柄保活）→ 接管 + SetEvent → 新 pid/creation → 新帧
 旧帧 pid/creation 不匹配 → publisher_dead/reused 拒绝；新帧正常
```

---

## 4. 更新后的四状态矩阵（基于 Review5.1 §4.2，加入进程存活/崩溃语义）

> 定义：P1 活跃 = `query_p1_active()` 返回 ACTIVE（事件 signaled + 进程存活/创建时间匹配；UNKNOWN 按 ACTIVE fail-safe）。P1 不活跃 = INACTIVE（事件不存在/未置位，或事件仍 signaled 但进程已死/创建时间不符）。

| 状态 | 观察器（P1） | 视觉问答（4 入口） | 摄像头连接 | 共享帧 | `/capture` | 失败/备注 |
|---|---|---|---|---|---|---|
| **P1 关闭 / P2 关闭** | 未运行，无观察 | 全部原 `capture_image()`；原 Qwen3-VL 非流式 | 仅提问时一条 `/capture`；无 `:81/stream` | 不读/不生成 | **允许** | 原行为不变 |
| **P1 开启 / P2 关闭** | P1 运行，独占唯一 `:81/stream`；锁后事件置位；`share.enabled=true` 发布共享帧 | P1 活跃（ACTIVE）→ 4 入口全读共享帧（不受 P2 开关影响）；`share=false` 或无有效帧 → 有界等待 300ms 后失败 | 仅 P1 一条 `:81/stream`；视觉入口不 `/capture` | `share=true` 有效；`false` 无文件 | **禁止** | 共享帧校验含 Boot ID+tick+发布者进程存活；失败话术 |
| **P1 关闭 / P2 开启** | 未运行，无观察 | INACTIVE → 有界等待 300ms 后 `VISION_FAIL_MSG`；不 `/capture`、不建流/采集器 | **无任何摄像头连接** | 不读 | **禁止** | 日志 `p1_not_running`；不偷偷回退 |
| **P1 开启 / P2 开启** | P1 运行，唯一 `:81/stream`；锁后事件置位；共享帧 | ACTIVE → 4 入口全读共享帧；无效/过期/发布者已死 → 失败；不 `/capture` | 仅 P1 一条 `:81/stream` | 有效（`share=true`） | **禁止** | 同上 |
| **异常：P1 崩溃但 Bridge/其他句柄仍持有事件对象** | 进程已死；事件对象可能仍 signaled | 进程存活校验失败 → INACTIVE：P2 开启 → 失败（不 `/capture`）；P2 关闭 → 旧 `/capture`（P1 已无流）；旧帧 `publisher_dead` 立即拒绝 | 无 P1 流；P2 开启时无任何连接；P2 关闭时仅 `/capture` | 旧帧拒绝 | 见左 | 不把已退出 P1 旧帧当当前帧 |
| **异常：P1 启动中（已拿锁、事件已置位、摄像头未连）** | 运行启动中 | ACTIVE → 有界等待共享帧，超时失败；不 `/capture` | 仅 P1 即将建立的一条流 | 尚无有效帧 | **禁止** | 事件在连接前置位，覆盖连接窗口 |
| **异常：P1 启动前（进程已起、尚未拿锁/建事件）** | 尚未活跃 | 事件不存在 → INACTIVE（P2 关闭时可能 `/capture`；P2 开启时失败）；残余窗口，[必须实测] | 无 P1 流 | 无 | P2 关闭时可能 | 已如实记录残余窗口 |

---

## 5. 异常路径清单（更新）

| # | 路径 | 期望行为 | 分类 |
|---|---|---|---|
| E1 | 第二 P1 启动，锁被占 | `InstanceBusy` 退出；不触碰事件（无 Create/Open/Set/Reset） | [设计推导] + [必须实测] |
| E2 | 持锁后 `CreateEventW` 失败 | 释放锁，启动失败退出，不连摄像头 | [设计推导] |
| E3 | 持锁后事件已存在 | 接管 + `SetEvent`，记录 `event_adopted` | [文档语义] + [必须实测] |
| E4 | P1 正常关闭 | disconnect → stop publisher → `ResetEvent` → `CloseHandle` → status stopped → release lock（Reset 在 release 前） | [设计推导] + [必须实测] |
| E5 | P1 关闭/崩溃顺序竞态（旧 P1 释放锁后新 P1 Set，旧 P1 Reset） | 顺序规则禁止：Reset 必须在 release 前；压测验证 | [设计推导] + [必须实测] |
| E6 | P1 崩溃，无其他句柄 | OS 关闭句柄 → 对象销毁 → `OpenEventW` 失败 → INACTIVE | [文档语义] + [必须实测] |
| E7 | P1 崩溃，Bridge 持有事件句柄 | 对象存活且 signaled；`query_p1_active` 的进程存活校验 → INACTIVE；帧 `publisher_dead` 拒绝 | [文档语义] + [设计推导] + [必须实测] |
| E8 | Bridge 查询竞态（OpenEvent→P1 崩溃→Wait） | Wait 可能 signaled；进程存活校验失败 → INACTIVE；帧校验拒绝 | [设计推导] + [必须实测] |
| E9 | PID 复用 | 事件 signaled + 新进程同 PID；创建时间不匹配 → INACTIVE / 帧 `publisher_reused` | [设计推导] + [必须实测] |
| E10 | 事件对象被同用户外部进程 Reset | 无法 OS 禁止；P1 幂等 Set；Bridge 进程存活+帧校验兜底 | [文档语义] + [设计推导] + [必须实测] |
| E11 | 查询失败/身份不可读 | UNKNOWN → 按 ACTIVE fail-safe，不 `/capture` | [设计推导] |
| E12 | P1 启动前窗口（未拿锁） | 事件不存在 → INACTIVE；P2 关闭可能 `/capture`；残余窗口 | [必须实测] |
| E13 | 句柄泄漏 | 每次查询 Open/Close；P1 close 关闭事件句柄；`GetProcessHandleCount` 有界 | [必须实测] |
| E14 | Bridge 句柄权限 | 仅 `SYNCHRONIZE`；代码不调用 Reset/Set；测试无修改权限 | [文档语义] + [必须实测] |

---

## 6. 测试矩阵更新（区分：静态审查 / 离线 / Windows 真实 API / 真机）

### 6.1 静态审查（本轮已完成）
- S1：确认 P1 锁获取/释放位置（`observer.py:101-105,127-129`、`instance.py:69-94`）、事件插入点（锁后、连接前）、清理顺序（Reset 在 release 前）。
- S2：确认四视觉入口与人脸跨帧问题位置（`bridge.py:2959,3077,4582,4597`、`:4585`）。
- S3：区分 Windows 文档语义/设计推导/必须实测（本报告 §0、§2.3、§3）。
- 未运行任何程序测试。

### 6.2 离线测试（mock Windows API，Python 3.11/3.12；不连真机）
| ID | 测试 | 期望 |
|---|---|---|
| O1 | 事件状态机：OpenEvent 失败/WAIT_TIMEOUT/WAIT_OBJECT_0/WAIT_FAILED | INACTIVE/INACTIVE/需进程校验/UNKNOWN→ACTIVE |
| O2 | 事件 signaled + status pid 进程不存在（mock OpenProcess=NULL） | INACTIVE（崩溃+句柄残留场景） |
| O3 | 事件 signaled + 创建时间不匹配（PID 复用 mock） | INACTIVE / 帧 `publisher_reused` |
| O4 | 帧头 pid 进程已死 / 创建时间不符 | 帧拒绝 `publisher_dead`/`publisher_reused`（即使 tick 年龄 <800ms、Boot ID 相同） |
| O5 | 事件 signaled + 无 status/帧身份 | UNKNOWN→ACTIVE（fail-safe，不 `/capture`） |
| O6 | 同名事件已存在（CreateEventW 返回 ERROR_ALREADY_EXISTS） | 持锁 P1 接管+SetEvent；`event_adopted=True` |
| O7 | 第二实例锁失败 | 断言事件 API 调用次数 0（不 Create/Open/Set/Reset） |
| O8 | CreateEventW 返回 NULL（锁成功后） | 释放锁、启动失败、不连接摄像头、不发布 |
| O9 | 关闭顺序：Reset 在 InstanceLock.release 之前（记录调用顺序） | 顺序正确；模拟旧/新 P1 交叠无旧 Reset 清掉新信号 |
| O10 | 四状态矩阵（结合 mock 活跃判定/共享帧/`capture_image` 计数） | 仅 P1 关/P2 关允许 `/capture`；P2 关/P1 崩溃且进程死→INACTIVE→旧 `/capture`（无流）；P2 开任何非活跃→失败不 `/capture` |
| O11 | 四个视觉入口统一源 + 人脸同帧 | P1 活跃时 `capture_image` 0 次；remember_face 保存/校验同 bytes、取帧 1 次；recognize_face 取帧 1 次同 bytes |
| O12 | 首次请求/失效等待 300ms 有界 | 通过；无 `/capture` |
| O13 | Boot ID/协议/原子写/发布异常/回滚回归（Review5.1 O1–O18） | 全过；P1 53+P2 15 双 Python 回归 |
| O14 | 单连接集成假 MJPEG：P1 发布、P2 读取 | 假服务器 connections=1；P2 socket 调用 0；同 seq/sha256 一致 |

### 6.3 Windows 真实 API 测试（本机 Windows，不连摄像头；**本轮未执行**）
| ID | 测试 | 期望 |
|---|---|---|
| W1 | `CreateEventW` 新建 vs 同名 `ERROR_ALREADY_EXISTS`；`GetLastError` 读取正确 | 行为符合文档 |
| W2 | 手动复位事件 `WaitForSingleObject(0)` 多次调用状态不变（不自动清零） | 始终 signaled |
| W3 | 句柄保活：测试进程 `OpenEventW` 持有句柄 → 杀掉持有者 P1 进程 → 事件对象仍存在且仍 signaled；`query_p1_active` 进程存活校验返回 INACTIVE | 验证崩溃竞态方案 |
| W4 | 无句柄残留：P1 进程退出且无人持句柄 → `OpenEventW` 失败/对象销毁 | 通过 |
| W5 | 第二 P1 进程锁失败时不触碰事件（真实多进程 + 事件状态/句柄检查） | 事件状态不变、无 Reset |
| W6 | Reset/Set 权限：Bridge 以 `SYNCHRONIZE` 打开句柄调用 `ResetEvent` 应失败；`EVENT_MODIFY_STATE` 句柄可修改（文档语义验证） | 记录真实结果 |
| W7 | 关闭顺序竞态压测：多轮 P1 启停，无"新 P1 Set 被旧 P1 Reset"（事件状态最终 signaled 且新 P1 活跃） | 无竞态 |
| W8 | `OpenProcess`/`GetProcessTimes`：存活进程创建时间可读且稳定；退出后 `OpenProcess` 失败；自进程 `GetCurrentProcess` 创建时间与 `status`/帧头一致 | 通过 |
| W9 | PID 复用（系统级难以强制；可用 mock 创建时间不匹配 + 记录真实限制） | 逻辑验证；真实复用标记待系统级 |
| W10 | 事件查询 1000 次 + P1 启停 30 次句柄增量（`GetProcessHandleCount`） | 有界无泄漏 |
| W11 | `NtQuerySystemInformation(SystemBootEnvironmentInformation=90)` Boot ID 可用/同进程与跨进程一致/非全零；真实重启前后变化（需重启系统，另行批准） | 文档+实测记录 |
| W12 | `os.replace` 与读者持有文件冲突、重试、`CreateFileW(FILE_SHARE_DELETE)` 备选（Review5.1 遗留） | 记录真实行为 |
| W13 | P1 强杀时写 tmp/replace 阶段文件完整性；休眠/唤醒、墙钟跳变下 tick/wall 判定 | 不误收旧帧/半帧 |
| W14 | 启动前窗口残余竞态测量：P1 进程启动到事件 Set 的耗时；P2 在该窗口 `/capture` 与 P1 连接重叠情况 | 量化窗口；评估是否需要进一步限制 |

### 6.4 真机测试（电源稳定性门禁通过前禁止执行）
- 保留 Review5.1 §7.4 R1–R12，并补充：
  - R13：P1 运行中被强杀（模拟崩溃）时提问 → 立即失败（不 `/capture`）；P1 重启后恢复；验证旧帧未被接受。
  - R14：第二 P1 启动被拒且不影响第一 P1 的视觉/流。
  - R15：P1 关闭/P2 开启时提问失败且无任何摄像头连接；P1 关闭/P2 关闭时原 `/capture` 正常。

---

## 7. 语义分类汇总（文档语义 / 设计推导 / 必须实测）

### 7.1 Windows 官方文档语义（本机未复测，实施前以实测复核）
- `CreateEventW`：`bManualReset=TRUE` 创建手动复位事件；`bInitialState` 初始状态；同名对象已存在时返回句柄并置 last error=`ERROR_ALREADY_EXISTS(183)`；进程终止时系统关闭其所有句柄。
- 命名对象（`Local\`）在会话命名空间；对象在最后一个句柄关闭后销毁；对象存在期间信号状态由 Set/Reset 决定，不随创建进程退出自动清零。
- `WaitForSingleObject(h,0)` 查询信号状态；手动复位事件不自动清零；`WAIT_OBJECT_0/WAIT_TIMEOUT/WAIT_FAILED`。
- 事件无"所有者线程"；访问控制由安全描述符决定，默认允许同用户/同会话；句柄访问权限（`SYNCHRONIZE` vs `EVENT_MODIFY_STATE`）决定能否 Wait/Set/Reset。
- `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` + `GetProcessTimes` 读取进程创建时间 FILETIME；`QueryFullProcessImageNameW` 读映像路径；进程退出后进程对象可能因句柄存活但进程已终止（`OpenProcess` 可能失败/句柄状态需实测）。
- `NtQuerySystemInformation(SystemBootEnvironmentInformation=90)` 的 BootIdentifier 语义（Review5.1，仍待实测）。

### 7.2 设计推导（本报告的设计决定）
- 启动顺序：锁 → 事件 Create/接管 → SetEvent → status starting → 连接摄像头；事件在连接前。
- 锁失败第二实例不触碰事件；`CreateEventW` 失败 fail closed；同名事件由持锁 P1 接管并 SetEvent。
- 清理顺序：ResetEvent + CloseHandle 在 InstanceLock.release 之前；仅 `event_owned=True` 的 P1 执行 Reset。
- 活跃判定 = 事件 signaled + 进程存活 + 创建时间匹配；UNKNOWN fail-safe 按 ACTIVE；不缓存事件句柄；Bridge 只申请 SYNCHRONIZE。
- 帧有效性 = Boot ID 匹配 + valid + tick 年龄 ≤ max_age + 发布者进程存活/创建时间匹配 + 长度/sha256/JPEG 结构。
- P1 崩溃后旧帧立即拒绝（不依赖 800ms）；P1 重启接管同名事件；seq 重置不影响判定。
- P1 启动前（未拿锁）残余窗口如实保留并测量；不采用未持锁进程预建事件。

### 7.3 必须实测（未执行，不得写成已验证）
- W1–W14 全部；特别是 W3（句柄保活崩溃场景）、W5/W6（第二实例/权限）、W7（关闭顺序竞态）、W8（创建时间）、W10（句柄泄漏）、W11（Boot ID 跨重启）、W12（os.replace 共享冲突）、W13（强杀/休眠/墙钟）、W14（启动前窗口）；O1–O14 离线；R1–R15 真机（需电源门禁）。

---

## 8. 对 Review5.1/Review5 计划的修订点（同步更新）

1. Review5.1 §3.2：事件创建/置位从 `run_observer.main` 最前移到 `Observer.setup()` **取得 InstanceLock 之后、连接摄像头之前**；新增同名事件接管、清理权/顺序、进程存活校验、Bridge 句柄保活崩溃分析、fail-safe、四状态矩阵异常行、生命周期图与测试矩阵。
2. Review5.1 §3.3 `query_p1_active()`：事件 signaled 不再直接等于 ACTIVE，必须叠加 `status.json`/帧头的 pid+`proc_start_filetime` 进程存活与创建时间匹配；UNKNOWN fail-safe。
3. Review5.1 §4.1 开关/兼容：`share.enabled=false` 时 P1 仍按锁后创建活跃事件（源仲裁基座）；新增 status 字段 `proc_start_filetime`、`heartbeat_tick_ms`、`state`；共享帧头新增 `pid/proc_start_filetime`。
4. Review5.1 §5 协议复核：帧有效性增加 `publisher_dead/publisher_reused` 校验；事件对象生命周期依赖句柄的说明修正（不能声称崩溃即消失）。
5. Review5.1 §7 测试矩阵：增加 W3/W5/W6/W7/W8/W10/W14、O2–O9、R13–R15。
6. Review5 计划 §10：同步以上修订；`BB8_P2_LATEST_FRAME` 语义与四状态矩阵不变（P1 活跃时全部读共享帧；P1 不活跃时 P2 关 `/capture`、P2 开失败）。

---

## 9. 未确认/待决策（Review5.2 新增/更新）

| # | 事项 | 说明 |
|---|---|---|
| 1 | 事件对象生命周期/权限/同名接管行为 | 仅文档语义，W1–W7 实测前不得宣称已验证 |
| 2 | `GetProcessTimes` 创建时间格式/精度/已退出进程 `OpenProcess` 行为 | W8 实测 |
| 3 | PID 复用真实场景 | 只能 mock 创建时间不匹配；真实复用需系统级测试（W9） |
| 4 | Bridge 是否可接受每次查询 `OpenEventW/OpenProcess/GetProcessTimes` 的开销 | 需离线/真机测量（通常微秒-毫秒级，未测） |
| 5 | 启动前窗口（进程启动到拿锁）是否可接受残余 `/capture` 重叠 | W14 测量后决定；若不可接受需另议（可能违反"未持锁不得触碰事件"） |
| 6 | 是否保留 `publisher_id` 旧字段 `pid:start_tick_ms` 或改用 `pid:proc_start_filetime` | 建议统一为 `pid:proc_start_filetime`，需确认协议版本号升级（v2） |
| 7 | 是否把 `status.json` 的 `proc_start_filetime` 写入纳入兼容字段 | 新增字段向后兼容；需确认 P1 原有 status 消费者（目前无 bridge 读取） |
| 8 | 事件默认 DACL/跨用户访问 | 当前同用户前台运行；服务化/多用户需另议安全描述符 |
| 9 | 所有 Windows 真实 API 测试与真机测试 | 未执行；电源门禁未过前不得真机 |

---

## 10. 结论

- 本报告完成 Review5.2 四项事件生命周期问题（启动顺序、同名事件、清理权、崩溃/重启竞态）的方案修订，并同步更新四状态矩阵、事件生命周期图、异常路径、测试矩阵与语义分类。
- **本轮仅修订文档，未改任何代码/配置/固件/生产 Bridge，未启动/连接/部署/提交，未执行任何测试。**
- 所有 Windows 运行时行为仍为 **[必须实测]**；是否进入实施阶段由 ChatGPT 独立审查与用户批准决定，本报告不自行宣布实施门禁通过。

---

## 11. Review5.3 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_3_PROCESS_LIVENESS_AND_STARTUP_RACE_2026-12-16.md`。对 §2/§3/§4/§5/§6 的修订/取代：

1. **OpenEventW 失败分支（取代 §3.2 `if h == NULL: return INACTIVE`）**：`SetLastError(0)` 后 `OpenEventW` 返回 NULL，立即 `GetLastError()`：仅 `ERROR_FILE_NOT_FOUND(2)` → INACTIVE；`ERROR_ACCESS_DENIED(5)` 及其他错误 → **UNKNOWN → 按 ACTIVE fail-safe**，不 `/capture`，记录错误码。`WAIT_TIMEOUT` 事件分支结合 status/进程存活判定。
2. **OpenProcess 失败分支（取代 §3.2/§3.3 的 NULL→INACTIVE/publisher_dead）**：仅明确进程不存在错误码（文档语义 `ERROR_INVALID_PARAMETER(87)`，需 W8 实测）→ INACTIVE/publisher_dead；`ERROR_ACCESS_DENIED(5)` 及其他错误 → **UNKNOWN**：活跃判定按 ACTIVE fail-safe，帧校验拒绝 `publisher_unverified`（fail closed），均不 `/capture`。
3. **进程存活判定（取代 §3.2 用 GetProcessTimes 证明存活）**：`OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE)` → `GetProcessTimes` 仅身份匹配 → `WaitForSingleObject(process_handle,0)`：`WAIT_TIMEOUT` 存活、`WAIT_OBJECT_0` 已终止、`WAIT_FAILED` UNKNOWN。读帧期间**保持进程句柄不关**，读前/读后两次 Wait 复核；读后 signaled → 拒绝 `publisher_exited_during_read`；句柄保持同时防 PID 复用。
4. **启动顺序（取代 §2.1 的 SetEvent→status）**：`摄像头闸门 → InstanceLock → 写 status.json（state=starting, pid, proc_start_filetime, boot_id）→ CreateEventW(initial signaled)/接管+SetEvent → 连接摄像头 → 释放闸门`；旧 status 残留不会在新 P1 SetEvent 后被读成旧身份。失败清理顺序见 Review5.3 §5.3（status 写失败/事件创建失败/SetEvent 失败均不连摄像头、不误 Reset）。
5. **启动前窗口（取代仅 W14 测量）**：新增独立命名互斥体 `Local\BB8CameraGate` 作为摄像头闸门：P1 进程最早阶段拿闸门直到首次连接摄像头完成；Bridge 所有 `/capture` 路径先拿闸门（200ms 超时）再复核活跃，活跃则跳过、非活跃才持闸抓图。两侧串行化，启动前窗口内也不会与 `/capture` 重叠；代价/风险/备选见 Review5.3 §6。
6. **矩阵/图/异常/测试**：四状态矩阵增加启动中/权限拒绝/闸门 abandoned/旧 status 残留等行；异常路径 E1–E22；测试矩阵 W1–W15、O1–O13、R16–R18；语义分类补充错误码/进程句柄/闸门文档语义与必须实测项（均未执行）。

---

## 12. Review5.4 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md`。对 §2/§3/§6 的进一步修订/取代：

1. **OpenProcess 87**：删除"87=进程不存在"依据；W8 实测前所有 OpenProcess NULL（含 87）→ UNKNOWN：活跃 ACTIVE fail-safe、帧 `publisher_unverified` 拒绝；W8 实测有效/已退出/不存在/无效 PID/受保护/受限 token 后才允许白名单。
2. **Local\ Session 隔离**：单实例互斥体、活跃事件、摄像头闸门均为 Session 级；P1 与生产 Bridge 必须同 Session；P1 status/帧头记录 `session_id`，Bridge 核对；不一致 fail closed；跨 Session 需 `Global\`+SDDL ACL（另批）。
3. **互斥体线程所有权**：P1 主线程、Bridge 请求线程各自同线程 acquire/release；禁止线程池/异步转交；闸门句柄权限 `MUTEX_MODIFY_STATE|SYNCHRONIZE`。
4. **WAIT_ABANDONED**：不再视为可继续；P1 启动失败不连流；Bridge 本次失败 + `gate_degraded` 持续拒绝；同线程释放；线程终止≠进程退出。
5. **共享帧单快照**：一次 open+完整 read 同一 bytes 解析；禁止二次打开；status.json 同。
6. **失败清理顺序**：状态/事件 → InstanceLock.release → gate release（同线程）；正常成功/关闭顺序不变。
7. 矩阵/异常 E23–E34/测试 W8、W16–W22/语义分类更新；全部 Windows 行为仍 **[必须实测]**，本轮未执行。

---

## 13. Review5.5 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md`：

1. 新增跨进程持久故障标记 `G:\BB8\data\vision\CAMERA_FAULT`（存在即故障；O_EXCL 原子创建；空/损坏仍故障；跨重启持久；仅受控恢复删除）。
2. `WAIT_ABANDONED`：持 CameraGate 先建/确认标记；成功可释放；失败/UNKNOWN 不释放 gate、不访问相机、terminal fail-closed；`gate_degraded` 进程内标记被取代。
3. 每次取得 CameraGate 后、相机操作前重读标记：CLEAR 才允许；FAULT 拒绝并释放；UNKNOWN 拒绝且不释放。
4. 恢复：停 P1/Bridge、验证到摄像头 :80/:81 无 ESTABLISHED、持 gate、显式删除并验证；不自动清除。
5. 未解决：持久存储完全不可用且进程退出/重启时无法保证；同权限删除/ACL、摄像头侧资源、文件单点；不得宣称绝对保证。
6. E35–E51/W23–W30/O15–O25/R19 补充；全部 Windows 行为仍 **[必须实测]**，本轮未执行。
