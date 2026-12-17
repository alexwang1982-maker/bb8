# BB-8 P2 Review5.1：实施前最后四项架构缺口（审查与修订）

> 日期：2026-12-16　性质：**只读审查 + 方案修订**（本轮未修改任何程序代码、配置、固件、生产 Bridge；未启动 P1/P2；未连接摄像头；未执行真机测试；未 commit/push/merge/PR；未删除/覆盖原始报告与历史证据）。
> 基线：`G:\BB8\vision_p2` 本地分支 `master` HEAD `7b6326c5148dcfb14f8d3c8310533060f8509907`（对应远端 `p2-latest-frame` 分支内容），工作树 clean；`REVIEW5_IMPLEMENTATION_PLAN_2026-12-16.md` 48,356B（SHA-256 `0283f68fc7c58941dd9792cebcb2efd5b66e33967ed935a2ab4f5bb771053b0c`）。
> 本轮结论均标注来源；未在本轮实际运行验证的项目一律标记 **待测试 / 未确认**，不写成已验证。
>
> **Review5.2 修订（2026-12-16）**：本报告 §3.2/§3.3/§4/§5/§7 的事件生命周期部分已被 `REVIEW5_2_EVENT_LIFECYCLE_RACE_2026-12-16.md` 修订；冲突处以 Review5.2 为准（启动顺序改为锁后创建/置位事件、同名事件接管、Reset 清理权与顺序、进程存活校验解决 Bridge 持句柄崩溃竞态、四状态矩阵异常行、测试矩阵更新）。修订摘要见文末 §11。
>
> **Review5.3 修订（2026-12-16）**：§3.2/§3.3 的 `query_p1_active()`/帧存活判定/启动顺序已被 `REVIEW5_3_PROCESS_LIVENESS_AND_STARTUP_RACE_2026-12-16.md` 进一步修订；冲突处以 Review5.3 为准（OpenEventW/OpenProcess 错误码分支、SYNCHRONIZE+WaitForSingleObject 存活判定、先写 status 新身份再 SetEvent、摄像头闸门互斥体解决启动前窗口）。修订摘要见文末 §12。
>
> **Review5.4 修订（2026-12-16）**：已被 `REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md` 进一步修订；冲突处以 Review5.4 为准（OpenProcess 87 依据删除/W8 前 NULL→UNKNOWN、Local\ Session 隔离与核对/Global 备选、互斥体线程所有权、WAIT_ABANDONED fail closed、共享帧单快照、失败清理顺序）。修订摘要见文末 §13。
>
> **Review5.5 修订（2026-12-16）**：`WAIT_ABANDONED` 跨进程故障隔离已被 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md` 修订；冲突处以 Review5.5 为准。修订摘要见文末 §14。

---

## 0. 结论摘要

1. **`GetTickCount64` 单独不能判系统重启**（反例：旧启动周期在 uptime=1000ms 写帧，重启后新 uptime=1500ms，`now-ts=500ms < 800ms` 会被误收）。方案：共享帧头增加 **Windows Boot ID**（`NtQuerySystemInformation(SystemBootEnvironmentInformation=90)` 的 `BootIdentifier` GUID，P1/P2 同源读取并精确比对）；Boot ID 不匹配/缺失/查询失败 → **无条件拒绝**，不退化到仅 tick。
2. **所有视觉入口统一按"P1 活跃"选源**：新增只读、无所有权语义的 Windows 命名手动复位事件 `Local\BB8VisionCollectorActive` 作为 P1 活跃信号（P1 进程启动即 SetEvent，退出/崩溃由 OS 关闭对象）。P1 活跃 → `vision_look`/`vision_watch`/`remember_face`/`recognize_face` 全部读 P1 共享帧，无有效帧时有界等待 300ms 后失败，**不 `/capture`**；P1 不活跃 → 才看 `BB8_P2_LATEST_FRAME`（0=原 `/capture` 兼容，1=失败且不 `/capture`）。`BB8_P2_LATEST_FRAME` 不再是 P1 活跃时的帧源决定者。
3. **开关拆分**：P1 配置新增两个独立默认关闭的开关：`share.enabled`（共享帧发布，默认 `false`）与 `camera.dynamic_ip`（P1 动态 IP 发现，默认 `false`）；二者互不隐含。`BB8_P2_LATEST_FRAME` 重新定义为"P1 不活跃时的回退策略开关"（默认 `"0"`），不再单独决定帧源。
4. **四状态矩阵**（§4）逐项定义 P1/P2 开关组合下观察器、视觉问答、摄像头连接、共享帧、`/capture` 行为；**P2 开启但 P1 未运行 = 失败行为，不 `/capture`、不建流、不建第二采集器**。
5. **共享帧协议**：单文件原子替换 + 完整性校验 + Boot ID/tick 帧龄 + 发布线程异常隔离 + P1 退出清理已设计；其中 `os.replace` 与 Windows 读者共享冲突、命名事件语义、Boot ID API 可用性等**明确列为待测试**（§5）。
6. **人脸一致性**：`remember_face` 必须"取一帧 → 同一 JPEG 既保存又送 VL 校验"；`recognize_face` 取一帧用于当前图；禁止在函数内部再次抓帧/调用会重新取帧的 `vision_look()`；全部走统一取帧入口（§6）。
7. **测试矩阵**（§7）区分静态审查 / 离线测试 / Windows 真实 API 测试 / 真机测试，并列出本轮未执行项。
8. **不自行宣布门禁通过**：是否可进入代码实施仍由 ChatGPT 审查与用户批准决定（§8 决策项）。

---

## 1. 基线引用（本轮只读核对）

| 项 | 值 | 来源 |
|---|---|---|
| 生产 Bridge（唯一允许修改） | `G:\openmuse\xiaozhi-server\bridge\bridge.py` 235,674B，SHA-256 `788dce7359f26627a474859b9b3437fac07e080b0238231f450d733025be3340`；`start_bridge.ps1:43-46` 启动，当前运行 PID 9380 | Review5 报告 §1；本轮基线沿用（未改代码） |
| 非运行 repo Bridge（禁改） | `G:\BB8\repo\bridge\bridge.py` 170,314B，`f0a07dce…`，分支 `fix/autonomous-planning-acceptance` HEAD `e946cbc`，`M` +805/-59 | Review5 报告 §1 |
| P1 | `G:\BB8\vision` 非 git，`MANIFEST` 21/21 OK，`config.json:4` `enabled=false`，未运行 | Review5 报告 §1.3 |
| P2 | `vision_p2` 本地 `master` HEAD `7b6326c5148d…`，工作树 clean；`p2_frame_source.py` 17,803B `d9d505b7…`；`p2_vision.py` 3,091B `a1e0dc2b…` | 本轮 git 只读查询 |
| P1 关键行 | `observer.py:241-282`（`_handle_frame`，`:256 buffer.push`）；`:290-302` `_connect`；`:318-366` `_write_status`；`instance.py:26,69-94`；`frames.py:18-75`；`config.json:4,7-9,50,60` | 源码 |
| Bridge 关键行 | `bridge.py:26-27,2792-2793,2934-2956`（P2 分支）；`:2959,3077,4582,4597`（4 处 `capture_image()`）；`:2750-2781` `_cam_ip_by_mac`；`:2895` 调用；`guard-robot24.ps1:49-68`（只守 bridge） | 源码 |

---

## 2. 缺口一：跨系统重启的帧有效性（Boot ID 方案）

### 2.1 为什么 `GetTickCount64` 单独不可靠

`GetTickCount64` 是"本次开机以来毫秒数"，重启后归零；它**没有 boot 身份**。仅比较 `now_tick >= ts_tick` 与 `now_tick - ts_tick <= max_age_ms` 存在误接受：

- 反例（纯逻辑推演，不依赖真机）：旧启动周期 uptime=1000ms 时 P1 发布一帧（`ts_tick_ms=1000`）；系统重启；新启动周期 uptime=1500ms 时 P2 读到旧文件，`now_tick=1500 >= 1000`，`age=500ms <= 800ms` → **旧启动周期的帧被误判为新鲜**。
- 同理，旧文件残留 + 新周期 uptime 恰好大于旧 `ts_tick` 就会误收；`now_tick < ts_tick` 只能挡住一部分重启场景（旧 ts 较大、新 uptime 较小时）。

### 2.2 方案：Windows Boot ID（启动标识）

- **主方案**：调用 `ntdll!NtQuerySystemInformation(SystemBootEnvironmentInformation = 90, ...)`，结构体：
  ```c
  typedef struct _SYSTEM_BOOT_ENVIRONMENT_INFORMATION {
      GUID BootIdentifier;      // 每次启动由内核生成的 GUID
      FIRMWARE_TYPE FirmwareType;
      ULONGLONG BootFlags;
  } SYSTEM_BOOT_ENVIRONMENT_INFORMATION;
  ```
  通过 `ctypes` 调用（纯标准库），取 `BootIdentifier` 的 16 字节格式化为小写 hex 字符串（32 字符），作为 `boot_id`。
- **共享实现**：`G:\BB8\vision\latest_frame_io.py` 提供 `current_boot_id()`（进程内缓存：同一次开机内不变，避免每帧系统调用）；P1 发布线程与 P2 读取端调用**同一函数**。
- **共享帧头新增字段**：`"boot_id":"<32 hex>"`（必填）。
- **校验规则（全部满足才接受）**：
  1. `boot_id` 非空、长度/格式合法，且 **精确等于** P2 当前 `current_boot_id()`；不等 → 拒绝，原因 `boot_mismatch`（**无条件拒绝**，不比较 tick）；
  2. `0 <= now_tick_ms - ts_tick_ms <= max_age_ms`（默认 800ms）；`now_tick < ts_tick` → 拒绝 `tick_backwards`；
  3. 墙钟辅助安全：`wall_age > max_age_ms + 1000ms` → 拒绝 `wall_stale`；`wall_age < 0` 仅记诊断，不推翻 tick 判定；
  4. `valid is True`、`jpeg_len` 与剩余字节一致、`sha256` 匹配、JPEG `FFD8…FFD9`。
- **查询失败策略（fail closed）**：若 `NtQuerySystemInformation(90)` 失败/结构不符/返回全零 GUID → `current_boot_id()` 返回 `None`；**P1 不发布**（`publish_errors` 记 `boot_id_unavailable`），**P2 拒绝所有共享帧**（原因 `boot_id_unavailable`），不退化到仅 `GetTickCount64`。是否提供二级回退（如 `SYSTEM_TIMEOFDAY_INFORMATION.BootTime` 或注册表 BootId）需在 Windows 真实 API 测试确认后再定；**本方案不假设它们可用**。
- **重启/重启进程行为**：
  - 系统重启：新 `boot_id` ≠ 旧帧 `boot_id` → 旧文件无论 tick 如何都拒绝（满足"旧启动周期留下的共享帧无条件拒绝"）；
  - P1 进程重启（同一次开机）：`boot_id` 不变，`publisher_id`（`pid:start_tick_ms`）变化、`seq` 重置；旧帧若仍在 `max_age_ms` 内且 P1 活跃事件已重新置位，是否接受旧实例帧见 §5 待测试/决策（可选要求 `publisher_id` 与 `status.json` 当前值一致；默认按帧龄+Boot ID+活跃事件）。
- **待测试（不得写成已验证）**：当前 Windows 版本上 `NtQuerySystemInformation(90)` 的可用性、结构体对齐/大小、GUID 是否每次启动变化、是否非全零、管理员/普通用户权限是否可调用；跨真实重启（系统级，不能离线伪造）验证旧帧拒绝。离线测试只能用 mock `boot_id` 覆盖判定逻辑，不能替代真实 API 测试。

---

## 3. 缺口二：统一所有视觉入口的帧来源

### 3.1 现有问题（源码证据）

- `bridge.py:2959`（`vision_look`）、`:3077`（`vision_watch` 循环 2~4 次）、`:4582`（`remember_face`）、`:4597`（`recognize_face`）各自直接 `capture_image()` → `/capture`；
- 现有 P2 分支只在 `vision_look` 内由 `BB8_P2_LATEST_FRAME` 控制（`bridge.py:2934`），其他入口完全不看 P1 状态；P1 拉流时调用 `vision_watch`/face 会抓 `/capture` 与流抢摄像头（历史实测边拉流边抓 340–743ms，审查文档 :62-70）。
- `remember_face` 当前先 `capture_image()` 存图（`:4582`），再调用 `vision_look()`（`:4585`）——后者若走 P2 会再取一帧，导致"保存的脸"和"送模型的校验图"来自**不同帧**。

### 3.2 P1 活跃信号：只读命名事件（不探测互斥体）

- **名称**：`Local\BB8VisionCollectorActive`（与 P1 互斥体同会话级命名空间）。
- **类型**：Windows **手动复位事件**（`CreateEventW(NULL, TRUE /*manual reset*/, FALSE, name)`，bManualReset=TRUE）。
- **P1 行为**：P1 进程启动时（`run_observer.main` 最前面，`obs.setup()` 之前）创建/打开该事件并 `SetEvent`；`finally`（`obs.close()` 之后）`ResetEvent` + `CloseHandle`。若 P1 失败退出（锁冲突/配置错误/异常），`finally` 关闭句柄；进程被强杀时 OS 自动关闭句柄，无其他句柄时内核对象销毁。
- **P2/bridge 查询**（纯读取、无所有权、无副作用）：
  1. `OpenEventW(SYNCHRONIZE, FALSE, name)`：返回 NULL → **INACTIVE**（P1 未运行）；
  2. `WaitForSingleObject(handle, 0)`：`WAIT_OBJECT_0` → **ACTIVE**；`WAIT_TIMEOUT` → **INACTIVE**；`WAIT_FAILED` → **UNKNOWN**；
  3. 立即 `CloseHandle`。**手动复位事件被 Wait(0) 检查不会改变信号状态**（自动复位事件会清零，故禁用自动复位）；不取得任何所有权、无需 Release、不占锁、不影响 P1 启停。
  4. `UNKNOWN` 采用 fail-safe：按 **ACTIVE** 处理（绝不 `/capture`；P2 开启时等待后失败；P2 关闭时也不冒险抓图，日志告警），避免 API 异常导致抢摄像头。
- **为什么不用互斥体探测**：Review5 §4.2 已论证 `OpenMutexW+WaitForSingleObject(0)` 在空闲时会取得所有权，可能让 P1 `CreateMutexW(True)` 收到 183 拒绝启动；命名手动复位事件没有所有权语义，规避该竞态。
- **启动窗口**：P1 在连接摄像头/拿锁之前就 SetEvent → P2 从 P1 进程启动瞬间即视为 ACTIVE；即使共享帧尚未生成，P2 也只做有界等待/失败，不会 `/capture`。P1 启动失败/退出后事件关闭 → P2 转为 INACTIVE。
- **待测试**：手动复位事件 `WaitForSingleObject(0)` 是否确实不改状态（Windows 真实 API 测试）；P1 被强杀后事件对象是否按预期消失/变为无信号（真实进程测试）；跨会话（服务化）时 `Local\` 不共享的限制（当前均前台同会话，若服务化需 `Global\`，另议）。

### 3.3 统一取帧入口（所有视觉入口必须走它）

在 `bridge.py` 新增一个内部辅助函数（实施阶段），例如 `_acquire_vision_frame(purpose)`，返回 `(jpeg_bytes, meta)` 或 `(None, reason)`：

```
state = query_p1_active_event()          # ACTIVE / INACTIVE / UNKNOWN(按 ACTIVE)
if state == ACTIVE:
    # P1 活跃：所有视觉入口只用 P1 共享帧，不看 BB8_P2_LATEST_FRAME
    deadline = now + BB8_P2_FRAME_WAIT_MS (默认 300ms)
    loop:
        r = read_latest_shared_frame(max_age_ms=BB8_P2_FRAME_MAX_AGE_MS=800)
        if r.valid: return r.jpeg, meta
        if now >= deadline: break
        sleep 20ms
    return None, "shared_unavailable(<reason>)"   # 绝不 /capture
else:  # P1 未运行
    if BB8_P2_LATEST_FRAME == "1":
        # P2 开启但 P1 未运行：失败行为，不 /capture、不建流
        return None, "p1_not_running"
    # P1 关闭且 P2 关闭：保留原有 /capture 兼容行为
    img = capture_image()
    return (img, {"source":"capture"}) if img else (None, "capture_failed")
```

各入口改造要求：

| 入口 | 取帧次数 | 使用同一帧的约束 |
|---|---|---|
| `vision_look(question)` | 1 次 `_acquire_vision_frame` | 返回的 jpeg 直接 base64 送 Qwen3-VL；不再自己调 `capture_image()` |
| `vision_watch(question, seconds, interval)` | 每个采样点 1 次 `_acquire_vision_frame`（共 2~4 次） | 每次采样用当次返回的 jpeg；单次失败跳过；全部失败返回 `VISION_FAIL_MSG`；P1 活跃时绝不 `/capture` |
| `remember_face(name)` | **1 次** `_acquire_vision_frame` | 同一 jpeg 既写入 `FACE_DIR` 又送 VL 校验（见 §6）；禁止调用会再次取帧的 `vision_look()` |
| `recognize_face(name)` | **1 次** `_acquire_vision_frame` | 同一 jpeg 作为"当前画面"送 VL 与登记照比较；不再单独 `capture_image()` |

- 失败返回：统一 `VISION_FAIL_MSG`（"我现在看不清，等一下再试"）或现有对应失败话术；日志区分 `p1_active_no_frame`/`shared_stale`/`boot_mismatch`/`shared_corrupt`/`p1_not_running`/`wait_timeout`。
- `BB8_P2_LATEST_FRAME` 语义修订：**不再是 P1 活跃时的帧源开关**；仅在 P1 不活跃时决定"原 `/capture` 兼容（0）"还是"失败且不抓图（1）"。默认 `"0"`，保持 P1 默认关闭时旧行为。

---

## 4. 缺口三：功能开关拆分与四状态矩阵

### 4.1 两个独立开关（P1 配置，默认关闭）

| 开关 | 配置位置 | 默认 | 作用范围 | 关闭时行为（兼容） | 开启时行为 |
|---|---|---|---|---|---|
| `share.enabled` | `G:\BB8\vision\observer\config.json` 新增 `"share": {"enabled": false, "latest_frame_file": "G:/BB8/data/vision/latest_frame.bin"}`；`config.py` 校验 | `false` | 仅 P1 共享帧发布：启动单槽发布线程、写 `latest_frame.bin`、`status.json` 增 `share` 统计/心跳/启动态 | P1 不写共享帧、不建发布线程、不改 status 字段；观察/检测/事件/流/锁与已验收版本一致 | P1 在 `_handle_frame` 的 `buffer.push` 后发布最新有效帧（解码失败发 `valid:false`），写原子文件 |
| `camera.dynamic_ip` | 同一 `config.json` 新增 `"camera": {"dynamic_ip": false}`；`config.py` 校验 | `false` | 仅 P1 的摄像头地址解析：`observer._connect()` 与 `start_observer.ps1` 的 ping 目标 | P1 完全按 `camera.host` 配置值连接（与现状一致，不调用 ARP） | P1 忽略 `camera.host` 的固定值，连接前调用共享模块 `cam_discovery.cam_ip_by_mac()`（30s 缓存）；返回 None 则本次连接失败走现有重连/退避，不写死 IP |

补充说明：
- **`cam_discovery.py` 本身**：生产 `bridge.py` 现有的 `_cam_ip_by_mac()` 行为**保持不变**（只是迁移到共享模块供 bridge 与 P1 共用），不因 P1 的 `camera.dynamic_ip=false` 而改变 bridge 现有逻辑；repo 版不修改。
- **P1 活跃事件** `Local\BB8VisionCollectorActive` 是源仲裁基座，不归 `share.enabled` 控制：即使 `share.enabled=false`，P1 运行时也创建/置位该只读事件（仅一个命名事件句柄，不写文件、不改观察输出）。这是"P1 活跃时所有视觉入口不得 `/capture`"的最小前提。**若要求 `share.enabled=false` 时绝对零新增内核对象**，替代方案只能是"P1 运行且 share=false 时禁止任何视觉入口/拒绝该配置"，需用户选择（见 §8 决策 3）。
- **`BB8_P2_LATEST_FRAME`**（bridge 环境变量，默认 `"0"`）：保留但重新定义为 P1 不活跃时的回退策略开关（见 §4.2），不再单独决定 P1 活跃时的帧源；不改变 Qwen3-VL 非流式协议。
- 两个开关互不隐含：开 `share.enabled` 不会触发 ARP 发现；开 `camera.dynamic_ip` 不会写共享帧/不启用 P2。

### 4.2 四状态运行矩阵（P1 = 观察器是否运行；P2 = `BB8_P2_LATEST_FRAME` 是否 `"1"`）

> 表中"P1 开启"包含 `share.enabled` 子情况；"视觉入口"指 `vision_look`/`vision_watch`/`remember_face`/`recognize_face` 全部四个。

| 状态 | 观察器（P1） | 视觉问答（4 入口） | 摄像头连接 | 共享帧 | `/capture` | 失败/备注 |
|---|---|---|---|---|---|---|
| **P1 关闭 / P2 关闭**（默认） | 未运行，无观察 | 全部走原 `capture_image()`；`vision_look` 原 Qwen3-VL 非流式；`vision_watch`/face 原逻辑 | 仅在提问时一条 `/capture` HTTP 单帧；无 `:81/stream` | 不读取/不生成 | **允许**（原兼容行为） | 原行为不变 |
| **P1 开启 / P2 关闭** | P1 运行，独占唯一 `:81/stream`；`share.enabled=true` 时发布共享帧，`false` 时仅事件活跃不发布 | **P1 活跃 → 全部读共享帧**（不受 P2 开关影响）；`vision_look` 用共享帧送 VL；`vision_watch` 每次采样读共享帧；face 同帧规则 | 仅 P1 一条 `:81/stream`；视觉入口不 `/capture`、不建第二流 | `share=true`：有效；`share=false`：无文件 | **禁止**（P1 活跃） | `share=false` 或帧缺失/过期/损坏/Boot ID 不符 → 有界等待 300ms 后 `VISION_FAIL_MSG`（日志 `shared_unavailable`），不 `/capture` |
| **P1 关闭 / P2 开启** | 未运行，无观察 | 全部失败：有界等待 300ms（或无文件立即）→ `VISION_FAIL_MSG`；不 `/capture`、不建流、不建第二采集器 | **无任何摄像头连接**（无 `:81`、无 `/capture`） | 无（不读取有效帧） | **禁止** | 日志 `p1_not_running`；不偷偷回退 `/capture`；提示先启动 P1（P2 开启前置条件） |
| **P1 开启 / P2 开启** | P1 运行，唯一 `:81/stream`；`share=true` 发布共享帧 | **全部读共享帧**（同 P1 开启/P2 关闭）；`BB8_P2_LATEST_FRAME` 此时不改变帧源 | 仅 P1 一条 `:81/stream`；P2/视觉入口零摄像头连接 | `share=true`：有效；`false`：无文件 | **禁止** | 帧无效/过期/Boot ID 不符 → 有界等待后失败，不 `/capture`；P1 崩溃 → 活跃事件消失 → 立即失败 |

补充：
- **P2 开启但 P1 未运行**的失败行为：`vision_look` 返回 `VISION_FAIL_MSG`（或明确"观察器未启动"话术，需产品确认）；不调用 `capture_image()`，不打开 `:81/stream`；`vision_watch`/face 同样失败话术；日志打印 `p1_not_running`。**不会产生任何摄像头连接**。
- **P1 关闭 / P2 关闭**保留 `/capture`：这是旧版唯一兼容路径；此时没有 P1 流，不存在抢流；一次 `/capture` 是单帧 HTTP 抓图，不是 MJPEG 客户端，不违反单客户端限制。
- **P1 开启 / P2 关闭**为何也读共享帧：Review5.1 要求"P1 活跃时所有视觉入口必须读共享帧，不能只由 `BB8_P2_LATEST_FRAME` 决定"；否则会与 P1 流抢摄像头。代价：P1 开启但 `share.enabled=false` 时视觉入口失败，这是安全侧行为，需在运维文档写明"启用 P1 且需要视觉问答时必须同时开 `share.enabled=true`"。

---

## 5. 缺口五：共享帧文件协议复核（已证 vs 待测试）

### 5.1 协议（最终版，Review5 基础上补 Boot ID）

```
magic 4B "B8F5" | format_version u16=1 | header_len u32 (BE) | header JSON UTF-8 | JPEG bytes
header = {
  "v":1,
  "boot_id":"<32 hex BootIdentifier>",         # 新增，必填，跨重启判据
  "publisher_id":"<pid>:<start_tick_ms>",       # P1 进程重启区分
  "seq":123,                                    # P1 内递增，重启归 1
  "ts_tick_ms":<GetTickCount64>,                # 同开机单调
  "ts_wall_ns":<time.time_ns>,                  # 仅日志/安全辅助
  "valid":true,                                 # 解码失败时 false（jpeg_len=0）
  "jpeg_len":16800,
  "sha256":"<64 hex>",                          # 对 JPEG bytes
  "source":"stream"
}
```

校验顺序：文件可读 → 长度足够 → magic/version/header_len 合法 → JSON 解析 → `boot_id == current_boot_id()`（不等/None → 拒绝）→ `valid is True` → `0 <= now_tick - ts_tick_ms <= max_age_ms`（`now_tick < ts_tick` 拒绝）→ 墙钟辅助安全 → `jpeg_len == len(剩余字节)` → `sha256` 匹配 → JPEG `FFD8…FFD9`。

### 5.2 逐项复核与状态

| 项 | 设计/结论 | 证据/状态 |
|---|---|---|
| Windows `os.replace` 原子性 | 同卷 `os.replace(tmp, latest_frame.bin)`：读者看到旧或新完整文件；临时文件命名 `latest_frame.bin.tmp.<pid>.<seq>`；崩溃在 replace 前旧文件完好，replace 后新文件完整 | 现有 P1 已用 `os.replace` 写 status/证据（`observer.py:360-364`、`events.py:172-180`）证明项目内可用；**并发读者下 `os.replace` 行为待 Windows 真实 API 测试** |
| 读者句柄共享 | Python `open()` 在 Windows 默认不带 `FILE_SHARE_DELETE`；读者持文件时写者 `os.replace` 可能 `PermissionError`（**待测试确认**）。设计：写线程有限重试（3 次×1–2ms）失败保留旧文件并计数；P2 一次 `read()` 后立刻 close；若冲突频繁改用 `CreateFileW(FILE_SHARE_READ|WRITE|DELETE)` 读取（ctypes，**待测试**） | 未实测；**待 Windows 真实 API 测试** |
| 写入中断/进程崩溃 | 崩溃在 replace 前：旧文件完整；tmp 残留由 P1 启动清理 `latest_frame.bin.tmp.*`；replace 后：新文件完整；断电极端可能损坏 → magic/len/sha256 校验拒绝（fail closed）；不每帧 `fsync`（避免阻塞，风险已知） | 逻辑设计；**断电/强杀待测试** |
| 发布线程异常隔离 | 单槽 daemon 线程：`offer(frame)` 仅加锁替换 pending+event；所有写/序列化/重试异常捕获，`publish_errors`/`last_error` 计数限频日志，绝不向 `_handle_frame` 抛；`share.enabled=false` 不建线程 | 设计；**待离线故障注入测试** |
| P1 退出清理 | 优雅退出：`Observer.close()` 先停发布线程（join≤1s）→ Reset/Close 活跃事件 → 删除 tmp（可选删除 `latest_frame.bin`，建议优雅退出删除；崩溃时残留靠 Boot ID/tick/活跃事件拒绝）；status 写 stopped | 设计；**待测试** |
| P1 退出后残留旧帧 | 崩溃：OS 关闭活跃事件 → P2 见 INACTIVE；P2 开启→失败（不 `/capture`），P2 关闭→旧 `/capture`。P1 优雅退出删文件或事件关闭同样立即失效；**不再依赖等 800ms 过期** | 设计依赖事件语义，**待 Windows 真实 API 测试** |
| P1 重启/序号重置 | 同一次开机 `boot_id` 不变；`publisher_id` 变、`seq` 归 1；P2 不以 seq 递增为有效性判据；旧帧若同 boot 且 <max_age 且事件已活跃可能被接受（相机同一画面）；如需严格禁止旧实例帧，可要求 `publisher_id` 与 `status.json` 当前值一致（待决策） | 设计；**待测试/决策** |
| 帧龄校验 | 主：`GetTickCount64` 差值；辅：墙钟安全拒绝（`wall_age > max_age+1000ms` 拒绝；`wall_age < 0` 仅诊断）；`now_tick < ts_tick` 拒绝；休眠/待机对 `GetTickCount64` 的影响**未确认**，故保留墙钟辅助 | **待 Windows 真机休眠/重启测试** |
| 跨系统重启 | `boot_id` 精确比对；不同/缺失/查询失败 → 无条件拒绝；不退化到仅 tick | 逻辑设计；`NtQuerySystemInformation(90)` 可用性与跨重启行为 **待 Windows 真实 API/系统级测试** |
| 活跃事件 | 手动复位命名事件；`WaitForSingleObject(0)` 不改状态（**待测试**）；P1 启动即置位；崩溃由 OS 关闭对象 | **待 Windows 真实 API 测试** |
| 文件权限/数据保护 | 文件仅 `G:\BB8\data\vision` 下，权限沿用数据目录；大小 ≤ `max_frame_bytes`+header；不写日志字节/不外传 | 设计；配置校验测试 |

**结论**：协议设计完整，但 `os.replace` 并发共享冲突、命名事件语义、Boot ID API、休眠/重启行为均未在本轮运行验证，**一律待测试**，不得视为已证明。

---

## 6. 缺口六：人脸功能的一致性

### 6.1 现有代码问题（源码证据）

- `remember_face`（`bridge.py:4581-4590`）：`:4582 img = capture_image()` → `:4585 vision_look("画面里有没有一个清晰的正脸人？...")`。`vision_look` 内部（`2934-2959`）在 P2 开启时会读取共享帧，或自行 `capture_image()`，**校验用的图与保存的 img 不是同一帧**（跨帧混用）；且两次取帧与 P1 流冲突。
- `recognize_face`（`bridge.py:4593-4620`）：`:4597 img = capture_image()`，同一 img 用于 `cur_b64` 与 VL 比较（本身同帧），但取帧入口与 P1 活跃/共享帧策略不统一，且 `capture_image()` 与 P1 流冲突。
- 要求："`remember_face` 保存的人脸图片与 `recognize_face` 送给模型的图片必须来自同一帧，禁止跨帧混用"——按两条语义落实：①`remember_face` 内"保存图"与"校验图"必须同一帧；②`recognize_face` 内"当前画面"只取一次、送模型与后续逻辑共用同一帧；③两者都走统一取帧入口，共享帧模式下不 `/capture`。

### 6.2 方案

- 新增 bridge 内部函数（实施阶段）：
  - `_acquire_vision_frame(purpose)`（§3.3）返回 `(jpeg, meta)`；
  - `_vision_look_on_frame(question, jpeg)`：对**传入的 jpeg** 调现有 Qwen3-VL 非流式请求（prompt/payload 与 `vision_look` 相同；`vision_look(question)` 本身改为 `jpeg, meta = _acquire_vision_frame("look"); if not jpeg: return fail; return _vision_look_on_frame(question, jpeg)`）。
- `remember_face` 改造：
  ```
  img, meta = _acquire_vision_frame("remember_face")
  if not img: return "我现在看不清，等摄像头好了再记。"（P1 活跃且共享帧不可用同样走此失败话术/或明确共享帧不可用）
  check = _vision_look_on_frame("画面里有没有一个清晰的正脸人？有就说有，没有就说没有。", img)
  ... 校验通过后 _face_path(name).write_bytes(img)   # 与校验完全同一 bytes
  ```
  禁止在 `remember_face` 内调用 `vision_look()`/`capture_image()` 第二次。
- `recognize_face` 改造：
  ```
  ref = _face_path(name)（登记照，来自 remember_face 的同一帧 bytes）
  img, meta = _acquire_vision_frame("recognize_face")
  if not img: return fail
  # 同一 img 用于 cur_b64，只编码一次
  ```
- 共享帧模式（P1 活跃）：`_acquire_vision_frame` 返回共享帧同一 bytes；`remember_face` 校验/保存同一帧；`recognize_face` 当前图同一帧。登记照与当前图是两次请求的两帧（时间不同），这是人脸比对的正常语义；**同一调用内禁止混帧**。
- 数据/安全：保存的脸图仍为 `G:\openmuse\data\faces\<name>.jpg`（现有路径不改）；共享帧仅内存/临时读取，不额外落盘；VL payload 仍非流式、`max_tokens` 保持（remember 校验复用 `vision_look` 300；recognize 保持 50）。
- 测试：mock 帧源每次调用返回不同字节；断言 `remember_face` 写盘 bytes == 送 VL 的 image bytes；断言取帧调用次数=1；`recognize_face` 取帧次数=1、`cur_b64` 解码 == 返回帧 bytes；P1 活跃时断言 `capture_image` 未被调用。

---

## 7. 缺口七：更新后的测试矩阵（区分四类，本轮均未执行）

> 本轮只做静态审查；以下为实施阶段必须执行的测试，**离线测试不能替代真机结论**；标"本轮状态"均为未执行。

### 7.1 静态审查（本轮已完成的部分）

| ID | 内容 | 本轮状态 |
|---|---|---|
| S1 | 基线/文件哈希/分支/运行进程核对 | 已完成（Review5 §1 + 本报告 §1） |
| S2 | 四个视觉入口 `capture_image()` 调用点与人脸跨帧问题定位 | 已完成（`bridge.py:2959,3077,4582,4597`、`:4585`） |
| S3 | 互斥体探测所有权风险/命名事件方案对比 | 已完成（Review5 §4.2 + 本报告 §3.2） |
| S4 | 开关/矩阵/协议/清理/回滚设计一致性 | 已完成（本报告 §4-§6） |
| S5 | Boot ID API/事件/`os.replace` 行为 | **静态不可证明，转 Windows 真实 API 测试** |

### 7.2 离线测试（Python 3.11.16 + 3.12.10，假数据/假服务器，不连真机）

| ID | 测试 | 期望 |
|---|---|---|
| O1 | Boot ID 不匹配（mock 旧帧 boot_id=A，当前=B） | 拒绝 `boot_mismatch`，即使 tick 差值在 max_age 内 |
| O2 | Boot ID 缺失/空/格式错/`current_boot_id()` 返回 None | 拒绝（fail closed），P1 不发布、P2 不接受 |
| O3 | tick 年龄边界：`age=799/800/801ms`、`now_tick<ts_tick`、`wall_age` 超限/负值 | 799/800 接受（≤max_age），801 拒绝，backwards 拒绝，墙钟安全拒绝/负值仅诊断 |
| O4 | 协议损坏：截断/缺尾/magic/版本/header_len/JSON/jpeg_len/sha256/JPEG 尾缺失/`valid=false` | 全部拒绝并给出原因 |
| O5 | 原子写：写 tmp 未 replace 读者看旧；replace 后看新；tmp 残留清理；并发 1 写 4 读 10s 无半帧/异常 | 通过 |
| O6 | 写失败隔离：monkeypatch `open`/`os.replace` 抛错/只读目录 | `publish_errors` 增、观察器检测/事件继续、主循环无异常 |
| O7 | P1 活跃事件 mock：ACTIVE/INACTIVE/UNKNOWN | ACTIVE→只用共享帧；INACTIVE+P2 开→失败不 `/capture`；INACTIVE+P2 关→原 `/capture`；UNKNOWN→按 ACTIVE 不 `/capture` |
| O8 | 四状态矩阵（O7 驱动，monkeypatch `capture_image`/`socket.create_connection` 计数） | 仅 P1关/P2关 允许 `/capture`；其余状态 `/capture` 调用 0、MJPEG 连接 0（P1 假流除外） |
| O9 | 四个视觉入口统一源：`vision_look`/`vision_watch`/`remember_face`/`recognize_face` | P1 活跃时全部读共享帧、`capture_image` 0 次；`vision_watch` 采样次数符合；P1 关/P2 关走原逻辑 |
| O10 | 人脸同帧：mock 帧源每次返回不同 bytes | `remember_face` 写盘 bytes == VL 校验图 bytes、取帧 1 次；`recognize_face` 取帧 1 次、当前图同一 bytes；无 `vision_look()` 二次取帧 |
| O11 | 首次请求：先无文件 100ms 后有效帧；300ms 内成功；始终无帧→300ms 后失败；无 `/capture` | 通过，耗时有界 |
| O12 | 开关拆分：`share.enabled=false` 不写文件/不建线程/status 无 share；`camera.dynamic_ip=false` 不调用 `cam_ip_by_mac`（mock 断言 0 次）；两开关互不触发 | 通过 |
| O13 | `camera.dynamic_ip=true`：mock `cam_ip_by_mac` 返回 IP/None | 返回 IP 时连接该 IP；None 时连接失败走重连，不落回写死 IP |
| O14 | 单连接集成：假 MJPEG 服务器 127.0.0.1 只接受 1 连接；P1（真实 observer 代码+假流）发布；P2 读共享文件 | 服务器 `connections==1`；P2 侧 socket 调用 0；P2 读到的 JPEG 与 P1 发布的同 seq 帧 sha256 一致 |
| O15 | 回归：P1 原 53 项 + P2 原 15 项（按改造适配）双 Python 3.11/3.12 | 全过，原始 UTF-8 输出归档 |
| O16 | 发布耗时/帧率：假流 4.14fps 节奏，`offer()` 主循环耗时、写线程单帧耗时、处理帧率 | 记录实测（离线值，不冒充真机） |
| O17 | 回滚：开关关/删新文件/恢复备份 | P1/P2 回到基线行为，现有 53/15 测试通过 |
| O18 | P1 优雅退出清理：停发布线程、删 tmp、事件关闭、status stopped | 通过；残留主文件被事件/Boot ID/年龄拒绝 |

### 7.3 Windows 真实 API 测试（本机真实 Windows，不连摄像头）

| ID | 测试 | 期望 | 本轮状态 |
|---|---|---|---|
| W1 | `current_boot_id()`：同进程/两个独立进程读取一致；格式 32 hex、非全零；权限普通用户可调用 | 一致且非零 | 未执行 |
| W2 | 真实系统重启前后 Boot ID 变化（系统级，需重启；不能离线伪造） | 重启后旧帧 `boot_mismatch` 无条件拒绝 | 未执行（需批准/安排） |
| W3 | 命名手动复位事件：P1 置位，P2 `OpenEvent+Wait(0)` 多次查询仍为 signaled；不取得所有权；关闭句柄无副作用；P1 进程强杀后对象消失/查询 INACTIVE；无句柄泄漏（`GetProcessHandleCount`） | 通过 | 未执行 |
| W4 | `os.replace` 并发：读者 `open` 持有目标文件时写者替换（复现 PermissionError 是否发生）；重试策略；`CreateFileW` 共享删除读取若采用 | 记录真实行为并按设计处理 | 未执行 |
| W5 | P1 进程强杀（TerminateProcess）在写 tmp/replace 各阶段：旧/新文件完整性与 tmp 残留 | 读者不会读到半帧；tmp 可清理 | 未执行 |
| W6 | 休眠/唤醒、墙钟前后跳：`GetTickCount64` 行为与帧龄判定 | 不误收旧帧；记录实际行为 | 未执行 |
| W7 | 句柄/线程泄漏：P1 发布线程启停 30 次、事件查询 1000 次 | 句柄增量有界 | 未执行 |

### 7.4 真机测试（电源稳定性门禁通过前禁止执行）

| ID | 测试 | 期望 |
|---|---|---|
| R1 | 电源门禁：摄像头+主控连续在线 ≥30 分钟不掉线（历史 20 分钟双掉线，共享 5V 未验收） | 通过后才允许后续真机项 |
| R2 | 单连接：P1 运行 + P2 开启，用第二客户端尝试 `:81/stream` 失败；netstat/日志确认无第二 `:81`/`/capture` 连接 | 摄像头连接始终 1 条 MJPEG |
| R3 | 同帧验证：提问日志 `seq/boot_id/ts_tick/age_ms` 与 P1 发布统计一致，P2 用的是 P1 发布的同一帧 | 一致 |
| R4 | 失效门禁：P1 活跃时删除/损坏/过期共享帧 → 失败话术，无 `/capture`/无新 `:81` | 通过 |
| R5 | P1 崩溃/强杀/重启：P2 立即失败（事件消失），P1 重启首帧恢复，seq 重置不误判 | 通过 |
| R6 | P1 关闭 / P2 开启：提问失败，无任何摄像头连接 | 通过 |
| R7 | P1 关闭 / P2 关闭：原 `/capture` 视觉问答正常 | 通过 |
| R8 | 人脸：`remember_face` 校验/保存同帧（日志/哈希）；`recognize_face` 单帧比对 | 通过 |
| R9 | 耗时分解（≥20 轮 avg/p90）：帧龄、base64/上传、Qwen3-VL 非流式完整响应、Brain、TTS 首音（需补时间戳埋点） | 记录真实值；1.5s 以实测判定 |
| R10 | 帧率/资源：开/关 `share.enabled` 各 10 分钟比较 P1 fps/CPU/RSS/`publish_errors`/`last_publish_ms` | 4.14fps 不明显下降、无持续发布失败 |
| R11 | IP 漂移：DHCP 变更后 `cam_ip_by_mac` 发现新 IP，P1/bridge 正常连接（需现场条件） | 通过 |
| R12 | 系统重启/断电：旧帧被 Boot ID 拒绝，新 P1 首帧恢复 | 通过 |

---

## 8. 修改文件（实施阶段，需批准；本轮未改代码）

在 Review5 §5.1 基础上按 5.1 修订：

| 文件 | 修订点 |
|---|---|
| 新增 `G:\BB8\vision\latest_frame_io.py` | 增加 `current_boot_id()`（`NtQuerySystemInformation(90)`）、header `boot_id` 字段、校验顺序（boot→valid→tick→wall→len→sha256→JPEG）；`GetTickCount64` + Boot ID 双判据 |
| 新增 `G:\BB8\vision\collector_event.py`（或并入 latest_frame_io） | `Local\BB8VisionCollectorActive` 手动复位事件：P1 `create_and_set()`/`close()`；P2 `query()` 返回 ACTIVE/INACTIVE/UNKNOWN（OpenEvent+Wait(0)+CloseHandle，无所有权） |
| 新增 `G:\BB8\vision\cam_discovery.py` | 原样迁移生产 `bridge.py:2747-2781` `_cam_ip_by_mac`（无第二套逻辑） |
| 改 `G:\BB8\vision\observer\observer.py` | `_handle_frame` 发布；`_connect` 按 `camera.dynamic_ip` 解析；`close` 停发布线程；status 增 `share`（仅 share.enabled）；P1 活跃事件在 `run_observer.main` 启动/关闭（或 observer setup/close） |
| 改 `G:\BB8\vision\observer\config.py` + `config.json` | 新增 `share.enabled=false`、`share.latest_frame_file`、`camera.dynamic_ip=false`；校验；`enabled=false` 不变 |
| 新增 `G:\BB8\vision\observer\frame_publisher.py` | 单槽发布线程、重试、异常隔离、统计、stop |
| 改 `G:\BB8\vision\start_observer.ps1` | `camera.dynamic_ip=true` 时用 `cam_discovery` 解析后再 ping；解析失败拒绝启动（不改 enabled 闸门） |
| 改 `G:\openmuse\xiaozhi-server\bridge\bridge.py` | 唯一允许改的生产 Bridge：①`cam_discovery` import 替换本地 `_cam_ip_by_mac`；②`_acquire_vision_frame` 统一入口（P1 活跃→共享帧；P1 不活跃+P2 开→失败；P1 不活跃+P2 关→原 `/capture`）；③替换 `2959/3077/4582/4597` 四处取帧；④`remember_face` 同帧保存+校验；⑤`recognize_face` 单帧；⑥新增 `BB8_P2_FRAME_WAIT_MS=300`；不改 Qwen3-VL 非流式协议 |
| 改 `G:\BB8\vision_p2\p2_frame_source.py` | 改为只读共享帧 + 活跃事件查询；删除自建 `_Client`/`_Mutex`/`FrameStore` 流路径（P2 不再建任何摄像头连接） |
| `G:\BB8\vision_p2\p2_vision.py` | **不改** |
| 改 `G:\BB8\vision\tests\*`、`G:\BB8\vision_p2\tests\*` | 覆盖 §7 离线项 |
| 可选 `guard-robot24.ps1` / `start_bridge.ps1` | 常驻/持久化开关，另行批准；默认不改 |

禁止修改：`G:\BB8\repo\**`、P1 `detector.py/events.py/instance.py/mjpeg.py/replay.py/supervisor.py`、Qwen3-VL 协议、密钥/用户数据/设备配置/固件、`config.json` 的 `enabled=false` 默认值、`capture_image()`/`_fetch_jpeg_tolerant()` 实现（仅调用点分流）。

---

## 9. 兼容性、回滚、数据保护（Review5.1 补充）

- **默认（P1 关闭/P2 关闭）**：原 `vision_look`/`vision_watch`/face 全走 `/capture`，行为不变；P1 `share.enabled=false` 不写共享帧/不建线程；`camera.dynamic_ip=false` 按 `camera.host` 连接（原行为）。
- **回滚**：关 `share.enabled`/`camera.dynamic_ip`/`BB8_P2_LATEST_FRAME=0` → 回到基线；恢复备份（实施前备份 bridge.py/P1 文件，记录 SHA-256）；删 `latest_frame.bin`/tmp；P2 git 回到 `7b6326c` 或实施前 commit；不改摄像头/固件/密钥。
- **数据保护**：`latest_frame.bin` 仅 `G:\BB8\data\vision`，权限沿用；≤`max_frame_bytes`+header；不写日志字节/不外传；人脸图仍 `G:\openmuse\data\faces`（现有路径/权限不变）；不覆盖现有 events/evidence/status 原字段。
- **兼容风险**：`BB8_P2_LATEST_FRAME` 语义变更（不再决定 P1 活跃时帧源）——原先把该开关当"关闭即走 /capture"的部署，在 P1 活跃时会改用共享帧/失败；因 P1 默认关闭且该开关默认 0，默认行为不变，但运维文档必须写明新语义。`camera.dynamic_ip` 默认 false 保证 P1 原连接行为不变；`share.enabled` 默认 false 保证 P1 原观察行为不变（除活跃事件这一必需基座，见 §4.1 决策项）。

---

## 10. 未确认事项 / 需要用户决策 / 门禁

| # | 事项 | 类型 | 说明 |
|---|---|---|---|
| 1 | `NtQuerySystemInformation(90)` 在本机 Windows 的可用性/结构/GUID 行为 | 未确认/待测试 | 若不可用，需确认 fail-closed 还是批准二级回退；不得用 tick 单独退化 |
| 2 | 命名手动复位事件 `Wait(0)` 无副作用、强杀后对象生命周期 | 待测试 | Windows 真实 API 测试 W3 |
| 3 | `share.enabled=false` 时 P1 是否允许创建活跃事件 | 决策 | 推荐允许（仅一个只读命名事件，观察行为不变）以保证 P1 活跃时不 `/capture`；若要求绝对零新增对象，则需禁止 P1 与视觉问答并用 |
| 4 | `BB8_P2_LATEST_FRAME` 新语义（P1 不活跃时的回退策略开关）是否接受 | 决策 | 默认 0：P1 关/P2 关保持原 `/capture`；P2 开/P1 关失败不 `/capture` |
| 5 | P1 活跃且 `share.enabled=false` 时视觉入口失败（不 `/capture`）是否接受 | 决策 | 安全侧行为；运维要求"用视觉时开 P1+share" |
| 6 | 同一次开机内 P1 重启后旧实例帧（<max_age、事件已活跃）是否接受 | 决策 | 可增加 `publisher_id == status.json.publisher_id` 校验严格拒绝；默认按 Boot ID+tick+事件 |
| 7 | 优雅退出是否删除 `latest_frame.bin` | 决策 | 建议删除；崩溃残留由事件/Boot ID/tick 拒绝 |
| 8 | `os.replace` 与读者共享冲突是否改用 `CreateFileW(FILE_SHARE_DELETE)` | 待测试后决定 | W4 实测后定 |
| 9 | 是否允许修改 `bridge.py`（唯一生产 Bridge）与 P1（解冻）、是否允许改 `start_bridge.ps1`/guard | 批准项 | 未批准不得实施 |
| 10 | 真机验收/电源门禁 | 门禁 | 电源稳定性未过前禁止连摄像头/启动观察器；R1 通过后再 R2-R12 |
| 11 | 1.5s 目标 | 未确认 | 历史数据非本轮实测；TTS 首音需埋点；不得宣称达标 |
| 12 | 人脸失败话术（P1 活跃但共享帧不可用时用 `VISION_FAIL_MSG` 还是专用提示） | 决策 | 待产品确认 |

**结论**：本报告只完成架构缺口审查与方案修订，**未执行任何代码修改或测试**；上述未确认/待测试/决策项未关闭前，不宣布实施门禁通过；等待 ChatGPT 独立审查与用户批准。

（本轮仅新增本报告、修订 `REVIEW5_IMPLEMENTATION_PLAN_2026-12-16.md` 与 `MANIFEST.sha256`；未改任何代码/配置/固件/生产 Bridge，未启动/连接/部署/提交。）

---

## 11. Review5.2 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_2_EVENT_LIFECYCLE_RACE_2026-12-16.md`。对 §3.2/§3.3 的修订/取代：

1. **启动顺序（取代 §3.2 的"main 最前 SetEvent"）**：P1 必须先 `Observer.setup()` 成功取得原有单实例锁（`observer.lock` + `Local\BB8VisionObserverP1` 互斥体，`observer.py:101-105`、`instance.py:69-94`），**之后**才 `CreateEventW` 并 `SetEvent`，再写 status(starting) → 连接摄像头（`observer.py:290-302`）。锁失败的第二实例在触碰事件前退出；事件在摄像头连接前置位，连接窗口内视觉入口看到 ACTIVE 不 `/capture`。启动前（未拿锁）残余窗口如实保留并列为待测试 W14。
2. **同名事件**：`CreateEventW` 返回 `ERROR_ALREADY_EXISTS` 时，持锁 P1 **接管**现有对象并 `SetEvent`（`event_adopted=true`），不视为失败；`CreateEventW` 失败（NULL）→ 释放锁、启动失败、不连摄像头（fail closed）。禁止未取得互斥体的进程创建/修改/Reset 事件；Bridge 只以 `SYNCHRONIZE` 打开且不调用 Set/Reset。Windows 事件本身无"所有者"语义，该规则是应用层约束（需 W5/W6 实测）。
3. **清理权/顺序**：仅 `event_owned=True` 的 P1 可 `ResetEvent`；`Observer.close()` 顺序改为 disconnect → 停发布线程 → `ResetEvent`+`CloseHandle` → status stopped → `InstanceLock.release()`。Reset 必须在释放互斥体之前，防止旧 P1 清掉新 P1 刚 Set 的信号（W7 压测）。
4. **崩溃/重启竞态（修正 §3.2/§3.3 事件单独判活）**：Bridge 可能持有 `OpenEventW` 句柄使事件对象在 P1 崩溃后存活且保持 signaled，不能声称"事件随 P1 退出瞬间消失"。新增 `pid`+`proc_start_filetime`（`GetProcessTimes` 创建时间 FILETIME）写入 `status.json` 与共享帧头；`query_p1_active()` = 事件 signaled **且** 进程存活 **且** 创建时间匹配；帧校验增加 `publisher_dead`/`publisher_reused`（旧帧立即拒绝，不依赖 800ms 过期）；`UNKNOWN` fail-safe 按 ACTIVE；不缓存事件句柄；Bridge 仅 `SYNCHRONIZE`。
5. **四状态矩阵更新**：增加异常行——P1 崩溃但句柄保活（事件 signaled 但进程存活校验失败 → INACTIVE：P2 开→失败不 `/capture`；P2 关→旧 `/capture` 且无流；旧帧拒绝）、P1 启动中（已拿锁/事件已置位/未连摄像头 → ACTIVE 有界等待失败不 `/capture`）、P1 启动前窗口（残余待测）。
6. **测试矩阵更新**：新增 W3（句柄保活崩溃）、W5/W6（第二实例/权限）、W7（关闭顺序竞态）、W8（OpenProcess/GetProcessTimes）、W10（句柄泄漏）、W11（Boot ID）、W12（os.replace）、W13（强杀/休眠/墙钟）、W14（启动前窗口）；O2–O9 崩溃/同名/清理顺序/权限离线 mock；R13–R15 真机。所有 Windows 运行时行为仍为 **[必须实测]**，本轮未执行测试。
7. **语义分类**：Review5.2 §7 明确区分 Windows 文档语义（本机未复测）、设计推导、必须实测；实施前不得把文档语义或离线 mock 写成已验证。

---

## 12. Review5.3 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_3_PROCESS_LIVENESS_AND_STARTUP_RACE_2026-12-16.md`。对 §3.2/§3.3 的修订/取代：

1. **OpenEventW 失败**：不再一律 INACTIVE；`GetLastError()` 仅 `ERROR_FILE_NOT_FOUND(2)` → INACTIVE；`ERROR_ACCESS_DENIED(5)`/其他 → UNKNOWN 按 ACTIVE fail-safe，不 `/capture`，记录错误码。
2. **OpenProcess 失败**：不再一律 publisher_dead；仅明确进程不存在（文档语义 87，需实测）→ INACTIVE/publisher_dead；权限拒绝(5)/其他 → UNKNOWN（活跃 ACTIVE；帧 `publisher_unverified` 拒绝），不 `/capture`。
3. **进程存活**：`GetProcessTimes` 仅身份匹配；`OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE)` + `WaitForSingleObject(handle,0)`：TIMEOUT 存活、OBJECT_0 终止、FAILED UNKNOWN；读帧期间保持进程句柄并在读后复核，拒绝 `publisher_exited_during_read`。
4. **启动顺序**：闸门 → InstanceLock → 写 status 新身份(starting/pid/proc_start_filetime) → CreateEventW(initial signaled)/SetEvent → 连接摄像头 → 释放闸门；失败清理表见 Review5.3 §5.3；旧 status 残留不再造成新事件+旧身份窗口。
5. **启动前窗口确定性方案**：新增摄像头闸门互斥体 `Local\BB8CameraGate`；P1 启动最早拿闸门直到首次连接摄像头完成；Bridge 所有 `/capture` 先拿闸门（200ms 超时）再复核活跃，活跃跳过、非活跃才持闸抓图；两侧串行化，消除启动前 `/capture` 与流重叠；代价/备选见 Review5.3 §6。
6. **矩阵/异常/测试**：四状态矩阵增加启动中/权限拒绝/闸门 abandoned/旧 status 残留；异常路径 E1–E22；W1–W15、O1–O13、R16–R18；所有 Windows 运行时行为仍 **[必须实测]**，本轮未执行。

---

## 13. Review5.4 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md`。对 §3.2/§3.3 的进一步修订：

1. **OpenProcess 87**：删除"87=进程不存在"依据；W8 前所有 NULL→UNKNOWN：活跃 ACTIVE fail-safe、帧 `publisher_unverified` 拒绝；W8 目标 Windows 实测有效/已退出/不存在/PID 0/4/受保护/受限 token 后才允许白名单。
2. **Local\ Session 隔离**：单实例互斥体、活跃事件、摄像头闸门受 Session 隔离；P1 与 Bridge 必须同 Session；P1 status/帧头记录 `session_id`，Bridge 核对；不一致 fail closed；跨 Session 需 `Global\`+SDDL ACL（另批）。
3. **互斥体线程所有权**：P1 主线程、Bridge 请求线程同线程 acquire/connect/capture/release；禁止异步/线程池转交；权限 `MUTEX_MODIFY_STATE|SYNCHRONIZE`。
4. **WAIT_ABANDONED**：不视为可继续；P1 启动失败不连流；Bridge 本次失败 + `gate_degraded` 持续拒绝；同线程释放；线程终止≠进程退出。
5. **共享帧单快照**：一次 open+完整 read 同一 bytes 解析 header/JPEG/sha256；禁止二次打开；status.json 同。
6. **失败清理顺序**：状态/事件 → InstanceLock.release → gate release（同线程）；正常成功/关闭顺序不变。
7. **矩阵/异常/测试**：E23–E34、W8/W16–W22、R 系列补充；全部 Windows 行为仍 **[必须实测]**，本轮未执行。

---

## 14. Review5.5 修订摘要（2026-12-16，冲突处以此为准）

详见 `REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md`：

1. 跨进程持久故障标记 `G:\BB8\data\vision\CAMERA_FAULT`（存在即故障；O_EXCL 原子创建；空/损坏仍故障；跨重启持久；仅受控恢复删除）。
2. `WAIT_ABANDONED`：持 gate 先建/确认标记；成功可释放；失败/UNKNOWN 不释放 gate、不访问相机、terminal fail-closed；进程内 `gate_degraded` 不足。
3. 每次取得 CameraGate 后、相机操作前重读标记：CLEAR 才允许；FAULT 拒绝并释放；UNKNOWN 拒绝且不释放；禁止缓存进程内状态。
4. 恢复：停 P1/Bridge、验证到摄像头 :80/:81 无 ESTABLISHED、持 gate、显式删除并验证、审计；条件不满足拒绝；故障不因释放/退出/重启自动清除。
5. check-then-act 安全证明：合法故障写入只在 abandoned 持有者、且释放前完成；否则持有不释放。
6. 未解决：持久存储完全不可用且进程退出/重启时无法保证；同权限删除/ACL、摄像头侧资源、文件单点；不得宣称绝对保证。
7. E35–E51/W23–W30/O15–O25/R19 补充；全部 Windows 行为仍 **[必须实测]**，本轮未执行。
