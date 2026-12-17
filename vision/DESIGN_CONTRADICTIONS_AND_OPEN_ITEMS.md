# Review5.5.1 设计矛盾、边界冲突与未决项（Review2 只读修订）

> 日期：2026-12-17（Review2 修订）　性质：只修改方案文档；未修改任何程序代码、配置、生产 Bridge、P1、P2；未启动服务、未连接摄像头、未刷机/上电；未进入 Phase 1。
> 方案基线：`alexwang1982-maker/bb8` commit `0d21a2c957309ce7301011ae5ffaba924cdebf79`（含上一版三份方案文档与 MANIFEST）；程序代码内容仍为 `G:\BB8\vision_p2` `review5.5` HEAD `72e18e8e734c89feb76e454b06493fc84aca8088`（`0d21a2c` 只新增文档/MANIFEST，未改程序）。证据：`evidence/baseline_snapshot.txt`。
> 修订依据：ChatGPT 对 `PLAN.md`、`DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md`、`REVIEW5_5_1_ACCEPTANCE_MATRIX.md` 的独立架构审查意见（本轮转化为 12 项明确修订要求）。
> 依据文档：`REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md`（下称 Review5.5）§14 D1–D7、`REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md`、`REVIEW5_1_ARCHITECTURE_GAPS_2026-12-16.md`、上轮 `G:\BB8\tmp\p2_readonly_review_20261217\REPORT.md` 及当前源码。

## 0. 处理原则（Review2 保持不变并强化）

- Review5.5.1 原文自身不能同时成立的，标为 **设计矛盾/未决**；本轮只对**本方案**做澄清与修订，不擅自改写 Review5.5.1 设计，也不把矛盾写成已解决。
- 凡“实施范围/审批边界”冲突，标为 **边界冲突**；给出保守执行边界，仍需 ChatGPT 与用户批准。
- 凡 Review5.5.1 明示的安全限制（SL-1、D7 已有流、`Local\` Session 限制），不得靠降低验收标准消除；无法用可执行测试证明的性质必须标“未解决”。
- 本轮新增/修改的安全语义均属**方案层定义**，实施前须经独立架构审查；未获批准不得进入 Phase 1。

---

## DC-1（Review2 重定义提交点）：恢复事务提交点、提交前/后语义与重启窗口

**Review5.5.1 原文要求**

- §14.3.1 恢复顺序：创建 pending → 删除 fault → 验证 fault 不存在 → 删除 pending → 验证 pending 不存在 → 释放 gate。
- 同节：`任一步失败/异常/崩溃/系统重启：至少 CAMERA_FAULT 或 CAMERA_RECOVERY_PENDING 之一存在 → 新进程读为 FAULT/UNKNOWN → 不访问相机；不依赖恢复进程内存。`
- 同节：`若恢复在删除 pending 后、释放 gate 前崩溃：gate abandoned；下一取得者按 §4.1 建立 CAMERA_FAULT → 回到故障态。`

**原矛盾点（Review1 已识别）**

删除 `CAMERA_RECOVERY_PENDING` 之后、`ReleaseMutex` 之前，两个标记都不存在；同 Session 内下一取得者可由 `WAIT_ABANDONED` 重建 fault，但若直接系统重启，命名 mutex 消失且无下一取得者，启动检查看到“两标记均不存在”会误判 CLEAR。

**Review2 重新定义（本方案修订，待审查确认）**

1. **提交点（commit point）重新定义为**：在 pending 已删除并验证明确不存在之后，**成功追加且落盘 `recovery_committed` 审计记录**（须 `flush + fsync`，含与 `recovery_started` 匹配的 attempt_id、Session、标记摘要、操作员、结果），即“事务已提交”。`ReleaseMutex` 发生在提交点之后，**不是提交点本身**。
2. **审计记录在本方案中同时承担“事务提交记录”角色**（继续使用既有审计日志，不新增第三个标记文件）；恢复开始前必须先写 `recovery_started`（同样落盘），用于区分“恢复事务已启动但未提交”。
3. **提交点前失败**（任一前置/删除/验证失败，或 pending 已删但 `recovery_committed` 未成功落盘）：
   - 必须尽量重建 `CAMERA_RECOVERY_PENDING`（`O_CREAT|O_EXCL`，内容标 `incomplete`），恢复 PENDING 态；若重建失败或无法确认 → **不释放 gate**、terminal hold、进入 SL-1 人工/物理隔离；
   - 同一 Windows Session 内，下一取得 gate 者（含 P1/Bridge/恢复程序）若见 `WAIT_ABANDONED`，按 §4.3 先持久化 `CAMERA_FAULT`；持久化失败同样不释放 gate、terminal；
   - 系统重启场景：启动预检若发现存在 `recovery_started` 但无对应 `recovery_committed`，一律返回 **UNKNOWN/fail closed**，不得因两标记都不存在而判 CLEAR。
4. **提交点后失败/重启**：`recovery_committed` 已可靠落盘，表示故障已被授权解除；此时两标记缺失是预期 CLEAR，gate 是否成功释放不影响安全语义（若释放失败仍属运维异常，需记录）。
5. **因此**：
   - “提交前崩溃/重启 fail-closed”依赖两件事：审计日志确实可靠持久（flush+fsync 生效），且启动预检实现“started 无 committed → UNKNOWN”；
   - 这两件事在 Review5.5.1 原文中并未定义，属于本方案提出的修订；在 W28 扩展测试证明前，**DC-1 仍标“未解决（条件性修订待验证）”**，不得宣称通过。

**待审查决策**

- 是否接受把既有审计日志作为恢复事务提交记录，并增加启动预检的 `started/commit` 一致性检查；
- 若审查方拒绝该修订，则回退为原文语义并保留 DC-1 为未解决安全限制，不得降低 D3 验收标准。

---

## DC-2（安全限制，不得宣称已解决）：D1/SL-1 与“全局 fail-closed/默认拒绝”的表述冲突

**原文**

- §14.0：D1 `仍未解决（安全限制 SL-1）`。
- §14.1.1 R3：标记写入失败，且持 gate 线程/进程退出、被强杀或系统重启时，**无法证明**故障状态持续。
- §14.1.2 明确禁止“标记创建失败时仍跨重启 fail-closed”。
- §14.1.3 要求启动预检与 G1 门禁；存储异常时必须停止 P1/Bridge 并人工/物理断开摄像头。

**冲突/边界（Review2 强化）**

- 统一 CameraGate、持久标记、启动预检只能覆盖“标记可持久化”与“持 gate 进程存活”的范围；它们不能把 R3 变成跨重启保证。
- 本轮对 DC-1 的提交点修订**不解决 SL-1**：若审计日志/标记存储本身不可用，started/committed 记录同样不可靠，仍无法证明跨重启 fail-closed。
- 因此任何“打开开关就绝对禁止所有相机访问”“故障后零流量”“所有重启都 fail-closed”的验收表述都与 D1/D7/SL-1 直接冲突，**不得写入通过项**。

**本方案处理**

- 保留 SL-1 为未解决安全限制；验收只允许写“持久化成功/R2 进程存活期”的可证明范围。
- G1 作为 Phase 0/部署门禁，不通过不得把任何阶段带入运行环境；真实故障时要求物理隔离。
- Phase 6/7 的故障注入只能证明可观测分支，不得包装成 R3 跨重启保证；不得通过删除或放宽验收项“解决”。

---

## DC-3（Review2 重新评估，不自行决定解冻 P1）：P1 完全冻结 vs 允许最小安全加固

**证据**

1. §14.6.2 明确要求 P1 `observer._connect()` 内部先取 gate、检查 fault/pending，再 `MjpegClient.open()`；这是唯一 P1 相机连接原语。
2. 任务约束：P1 已交付功能不得为迁就 P2 修改；本方案不得自行决定解冻 P1。
3. 旧计划/Review5.1 的文件清单写 `G:\BB8\vision\observer\observer.py` 等；本轮程序基线在 `G:\BB8\vision_p2\vision\observer\observer.py`（两副本当前哈希相同，见 `evidence/baseline_snapshot.txt`）。
4. 当前 P1 没有 CameraGate/fault、`session_id`/`proc_start_filetime`、活跃事件、共享帧发布器；这些安全/协同能力要么改 P1，要么无法落地。

**两种架构能力差异（Review2 新增，供审查裁决，不自行选择）**

| 维度 | 架构 A：P1 完全冻结（不改 `observer.py`/`config.py`/`run_observer.py`） | 架构 B：允许最小安全加固（仅 D6/D1 强制层 + 身份字段/事件；共享帧发布另批） |
|---|---|---|
| CameraGate 覆盖范围 | 只覆盖 Bridge 侧入口 + 新增共享模块；P1 `_connect()` 不取 gate，**统一门禁证明不成立**；P1 侧 `WAIT_ABANDONED` 无法持久化 fault | P1 `_connect()` 与 Bridge `capture_image()` 均在同一 `Local\BB8CameraGate` 内强制检查，所有相机原语可统一证明 |
| P1 活跃判定 | 无 `BB8VisionCollectorActive`、无 status 身份；只能靠进程/TCP 扫描，启动窗口与身份不确定时一律按 ACTIVE → Bridge 视觉保守失败 | 手动复位事件 + pid/start_filetime/Session 身份校验；状态未知仍按 ACTIVE，但正常情况下可精确判定 |
| 故障锁存效果 | P1 不认识 `CAMERA_FAULT`，重连仍可发起 `:81/stream`；只能靠 Bridge 侧阻止新 `/capture`，无法阻止 P1 新连接（已有流见 D7） | P1 重连在 gate 内重读 fault/pending，FAULT/UNKNOWN 不建流；与 Bridge 一致的 fail-closed |
| 共享帧 / P2 协调 | 无共享帧发布器；P1 活跃时 Bridge 四入口只能全部失败，无替代帧源 | 可在另批 `share.enabled=true` 后发布共享帧，P1 活跃时四入口读共享帧而非 `/capture` |
| 功能损失 | P1 运行期间 `vision_look`/`vision_watch`/`remember_face`/`recognize_face` 基本不可用；只有 P1 停止后才可能使用 legacy `/capture`；P2 实际无法与 P1 共存 | 默认 `share.enabled=false` 时行为与 A 类似；获准开启共享帧后保留视觉功能；P1 检测/事件/回放/MJPEG 解析语义不变 |
| 主要风险 | 安全目标（D6、统一 gate、故障锁存）不可达；运维必须停 P1 才有视觉；跨会话/启动窗口误判风险高 | P1 回归风险（65 项测试）、启动租约与锁顺序竞态、发布线程阻塞主循环（若启用共享帧）；需分阶段测试与审批 |
| 验收影响 | Phase 2/3 不可实施；D6-2、P1 活跃矩阵、共享帧相关项标 **不可实施（非通过）**；不得降低门禁 | 经用户明确批准后可实施 Phase 2/3；未批准前同样不得实施 |

**本方案处理**

- **不自行决定解冻 P1**。当前阶段表（Phase 2/3）是“若审查方/用户选择架构 B”时的条件化路径；若选择架构 A，则Phase 2/3 及依赖它们的验收项标为“不可实施”，而不是把门禁降级后继续。
- 若选 B，P1 改动仍分两类分别批准：① P1 安全加固（`_connect()` 强制层、启动预检、status 身份、手动复位活跃事件）；② P1 共享帧/活跃事件发布（默认 false）。不改检测器、事件、回放、MJPEG 解析和已有输出语义。
- 唯一代码源与部署路径仍需裁决：本方案以 `G:\BB8\vision_p2\vision\**` 为基线；是否同步 `G:\BB8\vision\**` 为单独部署批准项。

---

## DC-4（覆盖缺口 → Review2 明确处理方式）：`bb8_context._camera_online()` 与多摄像头地址

**证据**

- `G:\openmuse\xiaozhi-server\bridge\bb8_context.py:26-34`：`_camera_online()` 直接请求 `http://192.168.1.8/status`，超时 0.3s；不经过 `capture_image()`，也不在 Review5.5.1 D6 列举的三个原语内。
- `bridge.py:2740-2741` 的 `CAM_URLS` 含 `192.168.1.8/capture` 与 `192.168.4.1/capture`（AP 热点），`capture_image()` 还会用 `_cam_ip_by_mac()` 动态插到列表前；D4 原文单 `<camera_ip>` 判据可能漏掉其他端点残留连接。
- 当前允许修改的生产代码文件仅 `bridge.py`；`bb8_context.py` 在边界外。

**Review2 明确处理方式（需批准，不自行修改）**

1. 将 `_camera_online()` 正式列入“摄像头访问入口清单”（状态探测也访问摄像头 HTTP）。
2. **推荐处理**：批准对 `bb8_context.py` 做最小改动：
   - `BB8_VISION_ENABLED != 1`、`CAMERA_FAULT`/`CAMERA_RECOVERY_PENDING` 任一存在或状态 UNKNOWN → 返回“不可用/未探测”，**不打开 socket**；
   - 获准状态下仅允许 `/status` 状态探测，且经共享 gate + fault 检查；不得用于图像采集或绕过统一入口；
   - 不记录图像字节，失败原因写入结构化日志。
3. 若审查方**不批准**修改 `bb8_context.py`：明确把它标为“**未覆盖的门禁绕过**”，不得把“所有摄像头入口已统一门禁”写成已满足；验收矩阵 D6-7 保持未解决。
4. 恢复 TCP 判据建议覆盖 STA/AP/MAC 发现 IP/`BB8_CAM_URLS` 全部可解析端点；若只接受 D4 字面单 IP，则多端点覆盖缺口标未解决（不降低验收标准）。

---

## DC-5（Review2 定义线性化边界）：`read_latest_shared_frame()` 的 Gate、复制与在途帧

**证据**

- §14.6.2：`read_latest_shared_frame()` 返回前检查 fault/pending；故障/UNKNOWN → 失败，不把旧帧送 VL（不建 socket）。
- §4.2 的 check-then-act 证明依赖持 gate 读标记再操作；共享帧无 socket，但“读到 CLEAR → 返回帧 → 送 VL”之间仍有故障建立窗口。

**Review2 线性化边界定义（本方案，待审查确认）**

1. 读取端在同一线程取 gate → 重读 fault/pending → 单次 open+完整 read+校验（magic/version/header_len/boot_id/valid/tick/长度/sha256/JPEG/publisher 身份/Session）→ 把字节复制为不可变 `bytes` 快照 → 同线程释放 gate。
2. **线性化点 = 持有 gate 期间完成校验并复制出不可变快照、释放 gate 之前的那一刻**。
3. Gate 释放后，已复制的快照属于**在途请求（in-flight）**：允许继续送给 VL，即使此后另一进程写入 `CAMERA_FAULT`；本方案**不承诺故障发生后立即取消已在途的 VL 调用**，也不把它算作“故障后新访问”。
4. 若在复制完成前发现 fault/pending/UNKNOWN → 丢弃该帧并返回失败， gate 按 §4.3 处理（FAULT/PENDING 可释放；UNKNOWN 不释放并 terminal）。
5. VL 调用不得在持 gate 期间执行；若产品要求“故障瞬间取消所有在途 VL”，需另批取消机制，本方案不提供、不宣称。

**状态**：边界已定义；仍属待审查确认项，未确认前不宣称“零竞态/零在途”。

---

## DC-6（Review2 澄清作用范围）：`BB8_VISION_ENABLED` 不是覆盖 P1 的全局开关

**证据**

- Review5.1 §4.2 四状态矩阵：`P1 关闭 / P2 关闭` 保留旧 `/capture`；`P1 关闭 / P2 开启` 失败且不 `/capture`。
- 任务要求“默认关闭时所有视觉入口关闭”；上轮 F4 指出 `BB8_P2_LATEST_FRAME=0` 只控制 `vision_look` 的 P2 分支。

**Review2 明确定义**

- `BB8_VISION_ENABLED` 在本方案中**仅命名为“Bridge 视觉总开关”**，作用范围严格限于 Bridge 侧全部视觉入口：`capture_image()` 内部、四个 wrapper（`vision_look`/`vision_watch`/`remember_face`/`recognize_face`）、`vision_observe`/`self_camera_look` 分发路径，以及**若获准修改后**的 `bb8_context._camera_online()` 状态探测。
- **P1 不受 `BB8_VISION_ENABLED` 控制**：P1 只受自身 `config.enabled`、`share.enabled`、CameraGate 与 fault/pending 约束。因此不得把该变量称为覆盖 P1/P2/Bridge 的“全局视觉开关”。
- 若产品要求“一个开关同时关闭 P1 与 Bridge”，属于新增全局开关设计，必须作为 P1 最小加固的额外审批项（架构 B）；本方案不自行决定，也不把现状包装成全局覆盖。

**待审查决策**：是否新增默认 `0` 的 Bridge 视觉总开关；旧 `/capture` 兼容矩阵与本要求的冲突仍需裁决（方案 A/B 见 PLAN §7.2）。

---

## DC-7（Review2 完善 Bridge Session 记录）：原子写、身份、校验与缺失/损坏处理

**证据**

- §14.2.1 第 6 条：Bridge 启动时记录的 `bridge_session_id` 必须等于 `recovery_session_id`；历史不可得 → 拒绝。
- 当前 `bridge.py` 无 `bridge_session_id`、无诊断文件、无启动校验（全仓无匹配）；P1 `status.json` 也无 `session_id`。
- `Local\BB8CameraGate` / `Local\BB8VisionObserverP1` 只在同 Session 可见；跨 Session 可各起一个 P1 绕过单实例。

**Review2 完整记录方案（需批准，不自行修改）**

1. **文件**：`G:\BB8\data\vision\bridge_session.json`，字段至少 `{version, session_id, pid, proc_start_filetime, boot_id, started_at}`；`session_id` 由 `ProcessIdToSessionId` 获取。
2. **原子写**：写同目录临时文件（唯一名）→ `flush + fsync` → `os.replace` 到目标名 → 复查目标可读；任一步失败 → 禁用 Bridge 视觉子路径、写日志，不阻塞非视觉服务。不使用 C 盘临时文件。
3. **进程身份校验**：写入时与启动时用 `OpenProcess/GetProcessTimes` 核验 `pid + proc_start_filetime` 与自身一致；恢复时也用同样规则核验历史记录对应的 Bridge 已停止（或维护态），身份不可确认 → 拒绝恢复。
4. **Session 校验**：恢复脚本用自身 `recovery_session_id` 与记录、marker、P1 status、候选进程逐项比对；不一致/缺失/不可读 → 拒绝且不删标记。
5. **历史记录缺失/损坏**：
   - 从未运行过 Bridge / 文件缺失 → D2 字面**拒绝恢复**，不得自动放行；运行手册要求人工核验、物理隔离，或经审批后重建基线；
   - JSON 损坏、字段缺失、`proc_start_filetime` 不匹配、权限不可读 → 同样拒绝，不删标记；
   - 禁止“找不到记录就当作同 Session”的默认放行。
6. **部署门禁**：P1/Bridge/恢复脚本必须同 Windows 登录 Session（G2）；不同 Session 时 Bridge 视觉与恢复均 fail closed，不擅自改 `Global\`+ACL（需另批）。

---

## DC-8（Review2 定稿启动形式与解释器白名单）

**定稿口径（本方案，待审查确认）**

- **生产 P1 唯一支持形式**：`python -m observer.run_observer`（`start_observer.ps1:19,49-50` 实际使用该形式；源码 `run_observer.py:23-28` 使用相对导入，直接顶层脚本形式存疑，不作为生产形式）。
- **恢复/停止脚本仍必须识别两种形式**：`-m observer.run_observer` 与路径/文件名 `run_observer.py`（D5、W34），以防误报/漏报；这不是把直接脚本形式提升为生产支持形式。
- **解释器白名单**：生产以 `Python312\python.exe` 为基准；其他 venv/路径必须明确列入批准白名单后才能被视为“已知解释器”。命令行匹配 P1 但 `ExecutablePath` 不在白名单、无法读取、或身份不确定 → **一律拒绝恢复**（不忽略、不放行）。
- 若未来确需支持 `python run_observer.py` 直接形式而源码不兼容，属于额外 P1 入口改动，需单独审批；本方案不为迁就 P2 自行修改 P1 入口。

---

## DC-9（Review2 定稿审计失败语义）：审计写入失败必须保留标记与事务状态

**定稿语义（本方案，待审查确认）**

- 审计写入不是“仅记日志警告”：它是 DC-1 定义的**事务提交记录**（`recovery_started`/`recovery_committed`），必须落盘（flush+fsync）。
- **提交点前审计写失败**（包括 `recovery_started` 写失败、提交记录写失败）：
  - 不得删除或保持已删除而不补偿：尽量重建/保留 `CAMERA_RECOVERY_PENDING`（`O_EXCL`，`incomplete`），fault 按原状态保留；
  - 若 pending 已删且无法重建 → **不释放 gate**、terminal hold、按 SL-1 人工/物理隔离；
  - 退出非零，记录 `recovery_audit_write_failed`；不得把“删除已完成”当作恢复成功。
- **提交点后**不存在“审计写失败导致状态不明”的情况，因为提交点定义为审计记录成功落盘；之后仅可能记录运维审计追加失败，不改变安全状态。
- 故障注入预期：FI-审计失败路径必须断言退出非零、fault/pending 至少一个存在（或 terminal 持 gate），新进程/启动预检不判 CLEAR。

---

## DC-10（验收边界，非隐藏矛盾）：D7 明确故障不终止已有 P1 流，不能宣称“故障后零摄像头访问”

**证据**

- §14.7.1：`CAMERA_FAULT` 是新访问门禁；不终止已经建立的 P1 `:81/stream` 或已进入内核/HTTP 栈的 `/capture` 连接；没有跨进程强制关闭另一个进程 socket 的机制；不保证零摄像头访问。
- §14.7.2：恢复前置检查会因非终态 TCP 拒绝清除，直到 P1 停止/流关闭；操作员需停止 P1/Bridge。
- 现有 P1 运行期间只在 `_connect` 持 gate，正常读流不持 gate（Review5.4 §4.3）。

**结论（Review2 保留，不降低标准）**

- 任何“故障后没有摄像头流量”“所有视觉入口禁止后摄像头就完全停流”的验收项都必须改写为“合作组件不发起新连接；已有流可能继续；必须通过停进程/物理断电实现零流量”。
- 共享帧在途请求（DC-5）同样受此边界约束：不承诺故障瞬间取消已在途的 VL 调用。
- 若产品要求故障后零流量或在途取消，需要另批停进程/断电/取消机制；当前设计未提供，不得用本方案冒充已解决。

---

## 0.1 需要审查回复明确的问题（Review2 更新）

1. DC-1：是否接受“审计日志作为提交记录 + started/committed 启动核验”的修订；若不接受，是否确认 DC-1 保留未解决？
2. DC-2/SL-1：是否接受 G1 + 人工/物理隔离作为唯一环境门禁，且不得以验收删项“解决”？
3. DC-3：选择架构 A（P1 完全冻结，D6/P1 活跃矩阵不可实施）还是架构 B（批准最小安全加固，共享帧另批）；唯一部署路径如何定？
4. DC-4：是否批准修改 `bb8_context.py`；恢复 TCP 检查是否扩展到全部摄像头端点？
5. DC-5：是否确认共享帧线性化边界与“在途请求不承诺即时取消”？
6. DC-6：是否新增默认 `0` 的 **Bridge** 视觉总开关（明确不覆盖 P1）；是否需要真正覆盖 P1 的全局开关（另批）？
7. DC-7：是否确认 `bridge_session.json` 原子写/身份/Session 校验及缺失/损坏一律拒绝恢复？
8. DC-8：是否确认生产形式仅 `-m observer.run_observer`、脚本仍识别两种形式、未知解释器一律拒绝？
9. DC-9：是否确认审计写失败保留标记/terminal hold，而非仅警告？
10. DC-10：D7 已有流/不承诺零流量与在途请求边界是否被产品接受？
