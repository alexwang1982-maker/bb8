# Review5.5.1 设计矛盾、边界冲突与未决项

> 日期：2026-12-17　性质：只读核对，未修改任何代码/配置/生产文件。
> 基线：`G:\BB8\vision_p2` 分支 `review5.5` HEAD `72e18e8e734c89feb76e454b06493fc84aca8088`，工作树 clean（证据：`evidence/baseline_snapshot.txt`）。
> 依据：`REVIEW5_5_ABANDONED_CROSS_PROCESS_FAIL_CLOSED_2026-12-16.md`（下称 Review5.5）§14 D1–D7、`REVIEW5_4_WINDOWS_SEMANTICS_AND_GATE_SAFETY_2026-12-16.md`、`REVIEW5_1_ARCHITECTURE_GAPS_2026-12-16.md`、上轮 `G:\BB8\tmp\p2_readonly_review_20261217\REPORT.md` 及当前源码。

## 0. 处理原则

- 下列条目不是要求本方案“顺手改设计”。凡 Review5.5.1 文字本身不能同时成立的，标为 **设计矛盾/未决**，方案只给影响与待审查决策，不把它们写成已解决。
- 凡只是“实施范围/审批边界”冲突，标为 **边界冲突**，方案给出保守实施边界，但仍需 ChatGPT 独立审查与用户批准。
- 凡 Review5.5.1 已明示的安全限制（如 SL-1、D7 已有流、本地 Session 限制），不伪装成可以靠普通单元测试证明的性质。

---

## DC-1（设计矛盾，阻断 D3 完整验收）：恢复删除 `CAMERA_RECOVERY_PENDING` 后、释放 gate 前存在重启/无接管窗口

**Review5.5.1 原文要求**

- §14.3.1 恢复顺序：创建 pending → 删除 fault → 验证 fault 不存在 → 删除 pending → 验证 pending 不存在 → 释放 gate。
- 同节：`任一步失败/异常/崩溃/系统重启：至少 CAMERA_FAULT 或 CAMERA_RECOVERY_PENDING 之一存在 → 新进程读为 FAULT/UNKNOWN → 不访问相机；不依赖恢复进程内存。`
- 同节：`若恢复在删除 pending 后、释放 gate 前崩溃：gate abandoned；下一取得者按 §4.1 建立 CAMERA_FAULT → 回到故障态。`

**矛盾点**

恢复脚本删除 pending 之后、调用 `ReleaseMutex` 之前，磁盘上两个标记文件都已经不存在。此时：

1. 若恢复进程在这条指令窗口内崩溃：同一 Windows 会话内，下一取得 gate 的进程会得到 `WAIT_ABANDONED`，按 §4.1 重建 `CAMERA_FAULT`；这一步成立，但依赖“**先有下一个取得者**”。
2. 若恢复进程崩溃/断电后没有新进程取得 gate，直接发生**系统重启**：命名 mutex 对象随会话/系统消失，两个标记文件都不存在；重启后的 P1/Bridge 启动检查看到父目录可访问、两个文件都不存在，会判为 CLEAR 并允许访问相机。这直接违反“任一步失败/异常/崩溃/系统重启，至少 fault 或 pending 之一存在”。
3. 即使不是系统重启，若恢复进程在删除 pending 后正常调用 `ReleaseMutex` 失败或句柄异常关闭，而之后系统重启，也落入同一窗口。

**结论**

以现有两个文件 + “先删 pending 再释放 gate”的顺序，**无法**证明该指令窗口内的系统重启 fail-closed。这是 Review5.5.1 自身两个陈述之间的真实缺口（不是实现失败，也不是普通测试能消除的 TOCTOU）。

**待审查决策**

- 是否接受该窗口为 SL-1 同类限制并明确写进验收边界；
- 或是否引入第三个持久提交标记/恢复完成记录（需要新设计、可能增加一份持久状态，超出“不新增架构”的当前设计）；
- 或要求恢复步骤改为不掉电场景才可声称 D3 满足，并单独验收重启场景。

**本方案处理**

Phase 4 可以按 §14.3 原文实现并测试 O26/O27/W32 的非重启分支，但 **不得把“系统重启窗口内也 fail-closed”写成已满足**；验收矩阵将该子项标为“未解决（DC-1）”，等待审查决策。

---

## DC-2（安全限制，不得宣称已解决）：D1/SL-1 与“全局 fail-closed/默认拒绝”的表述冲突

**原文**

- §14.0：D1 `仍未解决（安全限制 SL-1）`。
- §14.1.1 R3：标记写入失败，且持 gate 线程/进程退出、被强杀或系统重启时，**无法证明**故障状态持续。
- §14.1.2 明确禁止“标记创建失败时仍跨重启 fail-closed”。
- §14.1.3 要求启动预检与 G1 门禁；存储异常时必须停止 P1/Bridge 并人工/物理断开摄像头。

**冲突/边界**

- 统一 CameraGate、持久标记、启动预检只能覆盖“标记可持久化”与“持 gate 进程存活”的范围；它们不能把 R3 变成跨重启保证。
- 因此任何“打开开关就绝对禁止所有相机访问”“故障后零流量”的验收表述都与 D1/D7 直接冲突。

**本方案处理**

- 保留 SL-1 为未解决安全限制；验收只允许写“持久化成功/R2 进程存活期”的可证明范围。
- G1 作为 Phase 0/部署门禁，不通过不得把任何阶段带入运行环境；真实故障时要求物理隔离。
- Phase 6/7 的故障注入只能证明可观测分支，不得包装成 R3 跨重启保证。

---

## DC-3（边界冲突）：D6 强制修改 P1 `_connect()` 与“禁止为迁就 P2 修改 P1”冲突；且旧文档路径与当前基线路径不一致

**证据**

1. §14.6.2 明确要求：P1 `observer._connect()`（`observer.py:290-302`，唯一调用者 `_run_stream:178`）内部先取 gate、检查 fault/pending，再 `MjpegClient.open()`。
2. 本任务约束与既有交付约定：P1 已交付功能不得为迁就 P2 修改，禁止随意解冻 P1。
3. 旧计划/Review5.1 的文件清单写的是 `G:\BB8\vision\observer\observer.py` 等；本轮实际审查基线在 `G:\BB8\vision_p2\vision\observer\observer.py`（两者当前哈希相同，但这是两份副本；见 `evidence/baseline_snapshot.txt`）。
4. 当前 P1 还没有 Review5.5.1 假定的 `CAMERA_FAULT`/CameraGate、`session_id`/`proc_start_filetime`、活跃事件、共享帧发布器；这些都需要改 P1 或新增 P1 模块。

**判断**

这是“安全强制层要求修改 P1”与“P1 冻结/不为 P2 改动”的治理冲突，不是可以靠文档措辞消除的技术矛盾。并且如果不改 P1，D6 的 `_connect()` 原语门禁与 P1 活跃矩阵都无法落地。

**建议的审批边界（需批准，不自行实施）**

- 把 P1 改动分为两类分别审批：
  - **P1 安全加固（D6/D1）**：`_connect()` 内 CameraGate/fault/pending 强制层、WAIT_ABANDONED fail-closed、启动预检、status 的 session_id/proc_start_filetime；不改检测器、事件、回放、MJPEG 解析和已有输出语义。
  - **P1 共享帧/活跃事件（Review5.1/5.2/5.3）**：`share.enabled` 默认 false 的发布器、`Local\BB8VisionCollectorActive`、共享帧协议。这是为 P2 共存所需，但必须保持默认关闭且不改变 P1 交付行为。
- 明确唯一部署路径：本方案以 `G:\BB8\vision_p2\vision\**` 为代码源与审查基线；是否同步到 `G:\BB8\vision\**` 是单独部署批准项，不能两份路径各自演化。
- 若审查方拒绝任何 P1 修改，则 D6/P1 活跃矩阵应直接标为不可实施，而不是降低门禁后继续。

---

## DC-4（覆盖缺口）：`bb8_context._camera_online()` 与多摄像头地址未纳入 D6/D4

**证据**

- `G:\openmuse\xiaozhi-server\bridge\bb8_context.py:26-34`：`_camera_online()` 直接请求 `http://192.168.1.8/status`，超时 0.3s；它不经过 `capture_image()`，也不在 Review5.5.1 D6 列举的 `capture_image()` / `_connect()` / `read_latest_shared_frame()` 中。
- 生产 `bridge.py:2740-2741` 的 `CAM_URLS` 包含 `192.168.1.8/capture` 与 `192.168.4.1/capture`（摄像头 AP 热点）；`capture_image()` 还会用 `_cam_ip_by_mac()` 动态插到列表前面。D4 的恢复判据只写“`Get-NetTCPConnection -RemoteAddress <camera_ip>`”，并规定摄像头 IP 用 `_cam_ip_by_mac()` 解析；若历史连接落在另一个配置地址/AP 地址上，仅查一个 `<camera_ip>` 会漏。
- 本机当前允许修改的生产 Bridge 代码文件仅 `G:\openmuse\xiaozhi-server\bridge\bridge.py`；`bb8_context.py` 不在该边界内。

**结论**

- 若“全部入口”包含摄像头状态 HTTP，则 `bb8_context._camera_online()` 是门禁绕过，当前 D6 覆盖不完整。
- 若只用 D4 的单个 MAC 解析 IP 检查 TCP，无法覆盖 `CAM_URLS` 的多地址/故障转移历史连接。

**待审查决策**

1. 是否批准对 `bb8_context.py` 做最小改动：默认关闭/fault/unknown 时返回“未探测/不可用”且不打开 socket；或明确把“仅 `/status` 状态探测”排除出视觉门禁并记录风险（不推荐）。
2. 恢复 TCP 判据是否扩展到所有配置/可解析的摄像头端点（STA、AP、MAC 发现 IP、`BB8_CAM_URLS`），任一端点存在非终态连接都拒绝恢复。

**本方案处理**

入口清单中列入 `bb8_context._camera_online()` 并标为“待批准边界外修改”；不把它写成已覆盖。Phase 4 恢复计划建议检查全部可解析端点；若审查方只接受 D4 字面单 IP，则 `bb8_context` 与多端点均保持未解决。

---

## DC-5（D6 竞态/语义未定义）：`read_latest_shared_frame()` 只要求检查 fault/pending，未要求取得 CameraGate

**证据**

- §14.6.2：`read_latest_shared_frame()` 在返回前检查 fault/pending；故障/UNKNOWN → 返回失败，不把旧帧送入 VL（不建立 socket）。
- §4.2 的 check-then-act 证明依赖“持有 gate 并读标记 → 执行操作”；共享帧读取没有 socket，但同样存在“读到 CLEAR 后、返回帧前另一进程 WAIT_ABANDONED 写入 fault”的窗口。
- 如果读者不持 gate，一个已经存在的旧帧在故障建立后仍可能被送入 VL，除非读者恰好在返回前完成检查；而检查与 VL 发送之间仍可能有时间差。

**待审查决策**

- 是否要求 `read_latest_shared_frame()` 也在同一调用线程取得 CameraGate（短超时）、持 gate 后重读 fault/pending、单快照读取并复制 bytes、释放 gate 后再调用 VL；若 WAIT_ABANDONED/UNKNOWN 则按 §4.1 扮演故障发现者（写 marker/terminal）。
- 或明确接受“共享帧无新 socket，仅在返回前检查，故障刚建立瞬间存在旧帧竞态”，并把该窗口列进验收边界。

**本方案处理**

为满足“故障/UNKNOWN 不把旧帧送入 VL”的最强解释，PLAN 采用“共享帧读取也走 gate 租约 + 返回前重读 + bytes 复制后释放再送 VL”的保守设计，但把它标为 **待审查确认项**；若审查方认为 D6 不要求 gate，可简化为返回前双重检查，但不能宣称零竞态。

---

## DC-6（需求/兼容冲突）：“默认关闭时所有视觉入口都关闭”与旧矩阵“P1/P2 都关时保留 `/capture`”冲突

**证据**

- Review5.1 §4.2 四状态矩阵：`P1 关闭 / P2 关闭` 保留原 `/capture` 兼容路径；`P1 关闭 / P2 开启` 才失败且不 `/capture`。
- 本轮任务要求“默认关闭机制（关闭时所有视觉入口）”；上轮 F4 指出 `BB8_P2_LATEST_FRAME=0` 只控制 `vision_look` 的 P2 分支，不是全局门禁。
- 当前生产默认未设置 `BB8_P2_LATEST_FRAME`（即 0），旧 `/capture` 是既有可用视觉链路；若新增默认关闭的全局视觉总开关，必须显式开启才能保留旧视觉功能，否则生产视觉默认不可用。

**待审查决策**

- 方案 A（安全优先，本方案采用为目标）：新增 `BB8_VISION_ENABLED` 总开关，默认 `0`；所有 Bridge 视觉入口（`capture_image()` 内部与四个 wrapper）在总开关非 `1` 时直接失败，不取 gate、不打开 socket。旧 `/capture` 兼容需部署时明确 `BB8_VISION_ENABLED=1` 且处于 P1 不活跃/legacy 允许状态。P1 自带 `config.enabled=false` 不变。
- 方案 B：不新增总开关，只把 `BB8_P2_LATEST_FRAME=0` 解释为“P2 路径关闭、其他入口按矩阵继续 legacy `/capture`”；这与“关闭时所有视觉入口”字面不一致，需审查方确认接受。

本方案不静默选择改变生产默认值；如采用方案 A，生产环境变量调整作为单独部署批准项。`P1/P2 都关时 /capture` 的旧矩阵与本要求冲突，必须由审查方裁决。

---

## DC-7（恢复前提缺口）：D2 要求历史 Bridge Session，但当前代码没有对应记录；`Local\` 限制依赖部署

**证据**

- §14.2.1 第 6 条：Bridge 启动时记录的 `bridge_session_id`（日志/诊断字段）必须等于 `recovery_session_id`；`若历史值不可得 → 拒绝（无法确认同 Session）`。
- 当前 `bridge.py` 没有 `bridge_session_id` 字段、诊断文件或启动校验（全仓 grep 无匹配）；也没有 P1 `status.session_id`。
- 实现前若 Bridge 从未写过历史记录，恢复脚本会被 D2 永久拒绝；另外 `Local\BB8CameraGate` 只在同一 Session 可见，跨 Session 时即使文件标记全局，也可能出现两个 Session 各拿自己的 gate 分别访问摄像头。D2 只保证恢复程序拒绝，不代替 P1/Bridge 运行期 Session 强制。
- 当前 P1 单实例互斥体也是 `Local\BB8VisionObserverP1`；不同 Session 可各起一个 P1 绕过单实例。

**待审查决策**

- 历史记录格式：建议 Bridge 启动即在 `G:\BB8\data\vision\bridge_session.json` 写 `{session_id,pid,proc_start_filetime,started_at}`（或等价诊断文件），并保留启动日志；写入失败时禁用视觉路径。若文件缺失且从未运行过 Bridge，恢复如何处理需明确（D2 字面是拒绝）。
- 是否把“P1/Bridge 必须同 Session”作为部署硬门禁（G2），不同 Session 时 Bridge 视觉与恢复均 fail closed，且禁止两台 P1 跨 Session；否则需另批 `Global\`+ACL 方案（当前不采用）。

---

## DC-8（身份/启动形式缺口）：D5 将 `python run_observer.py` 视为支持形式，但源码相对导入使直接脚本启动存疑；Python 白名单未定稿

**证据**

- Review5.5 §14.5.1 表列 `python -m observer.run_observer` 与 `python run_observer.py` 两种启动形式，W34 要求二者都能识别。
- 当前 `G:\BB8\vision_p2\vision\observer\run_observer.py:23-28` 使用 `from . import OBSERVER_VERSION`、`from .config ...` 等相对导入；直接以顶层脚本方式执行 `python run_observer.py` 通常会因无包上下文失败（是否需要 `-m` 或设置 `PYTHONPATH` 需 W34 实测）。`start_observer.ps1:19,49-50` 实际使用 Python312 + `-m observer.run_observer`。
- D5 §14.5.2 第 1 条写“至少 `Python312\python.exe`；若支持 venv/其他需列入明确白名单，[待确认]”；生产 Bridge 使用 `.venv2\python311-venv.exe`，P1 测试环境另有 3.11 venv。若扫描只认 Python312，任何其他解释器启动的 P1 都会漏报。

**待审查决策**

- 身份扫描白名单应明确为“生产 P1 允许的 Python312 路径 + 其他已批准路径”；对命令行匹配 P1 但解释器不在白名单/无法读取 ExecutablePath 的候选，必须按“不确定”拒绝恢复，而不是忽略。
- 是否接受 `python run_observer.py` 作为支持形式：若实际不可运行，应在部署文档中明确 `-m` 为唯一生产形式，但停止/恢复脚本仍按 D5 保留匹配以防误报；若要求支持直接形式，则 P1 入口的包导入兼容属于额外 P1 改动，需单独批准。

---

## DC-9（D3 恢复审计顺序未定义）：审计写失败发生在 pending 已删除之后时，两个要求不能同时成立

**证据**

- §14.3.1 恢复顺序第 6 步：验证 pending 明确不存在 → 写审计 → 释放 gate。
- 同节：任一步失败/异常/崩溃 → 至少 `CAMERA_FAULT` 或 `CAMERA_RECOVERY_PENDING` 之一存在 → 新进程不访问相机。
- 如果 pending 已删除且审计文件写入失败（磁盘/权限/IO），无法同时“审计失败算恢复失败”和“至少一个标记存在”（此时 fault 也已删）。若把审计写在删除 pending 之前，则可能留下“审计成功但恢复未完成”的记录，但安全状态仍由 pending 表达。

**待审查决策**

- 明确“审计写失败”是否只记日志警告（安全删除已完成），或把审计写入前移到最终删除 pending 之前，并把最终 pending 删除作为提交点；需给出故障注入验收预期。

---

## DC-10（验收边界，非隐藏矛盾）：D7 明确故障不终止已有 P1 流，不能宣称“故障后零摄像头访问”

**证据**

- §14.7.1：`CAMERA_FAULT` 是新访问门禁；不终止已经建立的 P1 `:81/stream` 或已进入内核/HTTP 栈的 `/capture` 连接；没有跨进程强制关闭另一个进程 socket 的机制；不保证零摄像头访问。
- §14.7.2：恢复前置检查会因非终态 TCP 拒绝清除，直到 P1 停止/流关闭；操作员需停止 P1/Bridge。
- 现有 P1 运行期间只在 `_connect` 持 gate，正常读流不持 gate（Review5.4 §4.3）。

**结论**

- 任何“故障后没有摄像头流量”“所有视觉入口禁止后摄像头就完全停流”的验收项都必须改写为“合作组件不发起新连接；已有流可能继续；必须通过停进程/物理断电实现零流量”。
- 若产品要求故障后零流量，需要增加强制终止进程/断电的系统机制（当前设计未提供，不得用本方案冒充已解决）。

---

## 0.1 需要在审查回复中明确回答的问题（汇总）

1. DC-1 的两阶段恢复重启窗口是否补设计，或接受为未解决限制？
2. DC-2/SL-1 是否接受 G1 + 人工/物理隔离作为唯一环境门禁？
3. DC-3 是否批准 P1 安全加固 + 共享帧/活跃事件的最小改动，以及唯一部署路径是 `G:\BB8\vision_p2\vision` 还是同步 `G:\BB8\vision`？
4. DC-4 是否批准修改 `bb8_context.py`；恢复 TCP 检查是否扩展到全部摄像头端点？
5. DC-5 共享帧读取是否强制持 CameraGate（本方案按保守方案设计）？
6. DC-6 是否新增默认 `0` 的全局视觉总开关（会改变旧 `/capture` 默认可用性）？
7. DC-7 Bridge 历史 Session 记录文件格式，以及历史缺失时的恢复策略？
8. DC-8 P1 身份白名单与 `python run_observer.py` 支持口径？
9. DC-9 恢复审计失败的安全语义？
10. DC-10 D7 是否被产品接受为验收边界？
