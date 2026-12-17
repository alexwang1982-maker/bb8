# Review5.5.1 安全要求逐项验收矩阵

> 说明：本矩阵中的“目标证据”均为**待实施后执行**的计划项；当前基线状态来自只读审查（`evidence/baseline_snapshot.txt` 与上轮 `REPORT.md`），除历史 15/15、65/65 离线测试外无新增执行证据。不得把文档、静态 grep、普通单测写成真实 Windows/真机验证。
> 状态定义：`未满足（基线）` / `未实施（计划）` / `部分计划（有未决）` / `未解决（安全限制/矛盾）` / `未执行`。

## 1. 总览（Review5.5.1 §14.0）

| 项 | Review5.5.1 状态 | 当前代码状态 | 本方案目标 | 验收阶段 | 关键测试 |
|---|---|---|---|---|---|
| D1 | 仍未解决（SL-1 安全限制；可证明范围 R1/R2 + 预检 + G1） | 未满足（无标记/无预检/WAIT_ABANDONED 继续连流） | 实现 R1/R2、预检、terminal；R3 标未解决；G1 门禁 | 1/2/4/6 | O15–O21/O24/O25、W23/W24/W26/W28/W30 |
| D2 | 已解决（设计，需 W31） | 未满足（无 Session 字段/记录/恢复） | 恢复脚本核验自身/P1/Bridge/marker 同 Session；不一致不删标记 | 2/4/6 | O28、W31、W16/W17 |
| D3 | 已解决（设计，需 W32） | 未满足（无 pending/两阶段恢复） | 实现两阶段删除；任一步失败/崩溃不 CLEAR；**DC-1 重启窗口未解决** | 1/4/6 | O26/O27、W32、W28 扩展 |
| D4 | 已解决（判据修订，需 W33） | 未满足（无 TCP 检查） | 仅允许 Closed/DeleteTCB/TimeWait；其余非终态 + Bound/Listen 拒绝；≥2×CAPTURE_TIMEOUT 复查 | 4/6 | O?（mock 状态表）、W33 |
| D5 | 已解决（设计，需 W31/W34） | 未满足（停止脚本漏 `run_observer.py`；无身份扫描） | 覆盖 `-m observer.run_observer` 与 `run_observer.py`；可执行路径/身份/Session；不确定即拒绝 | 4/6 | O28、W34、W31 |
| D6 | 已解决（层次明确，需 O29/W35） | 未满足（capture_image/_connect 无 gate/fault；无 read_latest_shared_frame） | 原语内部强制；所有入口统一；共享帧故障不返回旧帧（DC-5 待确认） | 1/2/3/5/6 | O29/O30–O40、W35 |
| D7 | 已明确目标/验收边界（需 R20） | 未满足（机制不存在） | 只禁新访问；不终止已有 P1 流；恢复需停 P1/全终态 TCP；不宣称零流量 | 4/6/7 | W24 扩展、R20、E61 |
| SL-1 | 未解决安全限制 | 未满足（无对应机制） | 不宣称解决；G1 + 人工/物理隔离；文档标注 | 0/6 | W23/W24/W26/W28/W30 证明范围 + 文档审查；不能软件证明 R3 |

## 2. D1 / SL-1 细项（标记、创建失败、跨重启）

| 编号 | 要求 | 目标验收证据（可执行） | 当前状态 |
|---|---|---|---|
| D1-1 | `CAMERA_FAULT` 存在即故障；内容空/半写/损坏仍 FAULT；`O_CREAT|O_EXCL` 原子创建 | O15/O16/O17/O25 离线 mock；W23/W25 真实文件/并发/中断；读取状态表 | 未实施 |
| D1-2 | `WAIT_ABANDONED` 且标记创建成功/确认存在 → 不访问相机、同线程释放、故障持续 | O19/W19/W24；调用序列断言；socket=0 | 未实施 |
| D1-3 | `WAIT_ABANDONED` 且创建失败/无法确认 → 不释放 gate、不访问、terminal、线程存活 | O19/O24 mock；W24 线程终止/进程强杀/只读目录；W30 权限 | 未实施 |
| D1-4 | 读取父目录缺失/权限/IO → UNKNOWN，不误判 CLEAR，不释放 gate，terminal | O15/O20/O24；W26 盘/目录不可用；W30 | 未实施 |
| D1-5 | 启动预检：父目录可访问、两标记明确不存在、可逆写探针失败/不确定 → 不启用相机 | O24/O26；W23/W26/W30；P1/Bridge 启动日志/退出行为 | 未实施 |
| D1-6 | 正常退出/停止/重启不删除/改名/清空标记；跨进程重启/系统重启后存在则拒绝 | O21/W28/W32；真实重启测试（需隔离环境） | 未实施 |
| D1-7 | R1：持久化成功后跨进程重启/系统重启拒绝相机 | W28/W32 + 新进程启动拒绝；真机 R19 复验 | 未执行 |
| D1-8 | R2：写入失败但持 gate 进程存活阻止其他合作进程取得 gate | O19/O20/W24；并发多进程等待超时；terminal 日志 | 未实施 |
| SL-1 | R3：写入失败后持 gate 线程/进程退出、强杀或系统重启 → **无法证明持续禁止**；不得宣称跨重启 fail-closed | 仅能记录 W24/W24 扩展行为；验收矩阵必须保留“未解决”，G1 环境/人工物理隔离证据 | **未解决（不得标通过）** |
| G1 | W23/W24/W26/W28/W30 证明存储异常可检测；可靠持久存储/监控；异常时停 P1/Bridge 并人工/物理断开摄像头 | 实测报告 + 部署检查表 + 监控/应急流程；未通过不得部署 | 未执行 |

## 3. D2 Session 与恢复前置

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D2-1 | 恢复程序用 `ProcessIdToSessionId` 取自身 `recovery_session_id` | O28 mock；W31 真实 Session | 未实施 |
| D2-2 | `CAMERA_FAULT` JSON 必须含 `session_id` 且等于恢复 Session；损坏/缺字段/不可读 → 拒绝且不删标记 | O28；W31 构造匹配/不匹配/缺失/损坏；拒绝后 marker 存在 | 未实施 |
| D2-3 | `detected_by=="p1"` 时 P1 `status.json` 必须存在且 session 匹配；其他情况下 status 存在也必须匹配 | O28；W31 组合矩阵 | 未实施 |
| D2-4 | 扫描所有 P1 进程并核对 Session；不同 Session 的 P1 存在 → 拒绝 | W31/W34；构造不同 Session（若环境允许，否则记录无法构造） | 未实施 |
| D2-5 | Bridge 必须停止/维护态；`bridge_session_id` 历史必须可得且等于恢复 Session；历史不可得 → 拒绝 | O28；W31；当前无 bridge_session 记录（DC-7） | 未实施（需新增记录格式/裁决） |
| D2-6 | 任一 Session 不一致/缺失/不可确认 → 不删除任何标记、退出非零、记录 `recovery_session_mismatch` | O28/W31 拒绝路径断言 fault/pending 仍在、exit≠0 | 未实施 |
| D2-7 | 不擅自改 `Global\`；跨 Session 必须返回审查批准 | 静态检查 gate 名 `Local\BB8CameraGate`；部署同 Session 证据 | 待批准/部署门禁 |

## 4. D3 两阶段恢复与状态转换

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D3-1 | 启动/每次取 gate 后检查：fault 或 pending 任一存在/不可读/不确定 → 禁止相机；两者明确不存在且父目录可访问才可能 CLEAR | O26 四组合（仅 fault/仅 pending/两者/都无）+ UNKNOWN；W32 真实文件 | 未实施 |
| D3-2 | 恢复顺序：创建 pending（`O_EXCL`）→ 删 fault → 验证 fault 不存在 → 删 pending → 验证 pending 不存在 → 写审计 → 释放 gate | O27 调用序列断言；W32 真实文件/进程 | 未实施 |
| D3-3 | pending 已存在（上次未完成）→ 重新核验全部前置后才允许继续；无法核验→拒绝 | O27；W32 预置 pending | 未实施 |
| D3-4 | pending 创建失败 → 不删除 fault；恢复失败；标记保持 | O27；W32 只读/权限拒绝 | 未实施 |
| D3-5 | 删除 fault 后验证失败/权限/IO → pending 保留，不 CLEAR | O27；W32 注入验证失败 | 未实施 |
| D3-6 | 删除 pending 失败 → pending 保留（或状态不确定），禁止相机 | O27；W32 | 未实施 |
| D3-7 | 恢复崩溃/强杀/系统重启 → 新进程读 FAULT/UNKNOWN，不自动 CLEAR | W32/W28；**DC-1 删除 pending 后释放前系统重启窗口无法保证，标未解决** | **部分未解决（DC-1）** |
| D3-8 | 仅有 pending（fault 不存在）→ 视为未完成恢复；禁止相机；重新核验全部前置后才删 pending | O26/O27；W32 | 未实施 |
| D3-9 | 恢复审计写失败语义 | DC-9 待审查；按裁决补 O27/W32 | 待裁决 |

## 5. D4 TCP 状态判据

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D4-1 | 使用 `Get-NetTCPConnection -RemoteAddress <camera_ip>` 过滤远端 80/81；远端 IP 解析失败 → 拒绝恢复 | O mock；W27/W33；W33 构造/观察 Windows 实际状态名 | 未实施 |
| D4-2 | 仅允许 `Closed`、`DeleteTCB`、`TimeWait`；拒绝 `Established`、`SynSent`、`SynReceived`、`FinWait1`、`FinWait2`、`CloseWait`、`Closing`、`LastAck`、`Bound`、`Listen` 及未知 | O 状态表逐项；W33 真实状态/回环；W27 脚本断言 | 未实施 |
| D4-3 | 等待 `≥2×CAPTURE_TIMEOUT`（当前至少 6s）后复查；仍存在拒绝状态 → 拒绝恢复 | O 假时钟；W33 计时；W27 | 未实施 |
| D4-4 | 检查失败/cmdlet 不可用/权限错误 → 拒绝，不得当作无连接 | O/W33 错误注入 | 未实施 |
| D4-5 | 多摄像头端点（STA/AP/`CAM_URLS`/MAC 发现 IP）覆盖 | DC-4 待批；若批准按全部端点逐项检查并测试；若按字面单 IP，标未解决覆盖缺口 | 待裁决 |

## 6. D5 P1 身份识别

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D5-1 | 识别 `python -m observer.run_observer` | O 命令行解析；W34 离线启动测试 P1（不连摄像头配置）识别 | 未实施 |
| D5-2 | 识别 `python run_observer.py`（直接脚本形式） | W34 实际启动/若源码不支持则记录 DC-8 裁决；停止/恢复脚本仍匹配 | 未实施（源码相对导入存疑） |
| D5-3 | `ExecutablePath` 必须为明确白名单解释器；其他 venv/路径需批准入表；不确定 → 视为存在 P1/拒绝 | O28/W34：Python312、venv、未知解释器、不可读路径 | 未实施 |
| D5-4 | `status.json` 存在时 `pid` + `proc_start_filetime` 必须与候选一致；任何不一致/无法确认 → 拒绝恢复 | O28；W31/W34 组合 | 未实施 |
| D5-5 | 候选进程 Session 必须与恢复一致；任何 P1 候选存在（含不同 Session）→ 拒绝 | W31/W34 | 未实施 |
| D5-6 | 同名无关 `run_observer.py` 误报时拒绝而非放行；宁可误报不可漏报 | W34 误报场景 | 未实施 |
| D5-7 | 当前停止脚本覆盖两种形式且保留原三证校验/不误杀 | 新增 P1 测试 + 旧 65 项；`stop_observer*.ps1` 断言 | 未实施 |

## 7. D6 原语内部强制门禁与共享帧

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D6-1 | Bridge `capture_image()` 内部完成 gate + fault/pending 检查 + HTTP + 释放；绕过 wrapper 直接调用也不得在故障态打开 socket | O29（mock `_fetch_jpeg_tolerant`/socket 计数 0）；W35 真实 Windows/桩 socket；静态枚举 `capture_image` 全部调用点 | 未实施 |
| D6-2 | P1 `observer._connect()` 内部取 gate、检查 fault/pending、再 `MjpegClient.open()`；覆盖启动与每次重连 | O29/W35；mock `MjpegClient.open`/socket；P1 65 回归 | 未实施 |
| D6-3 | 故障/UNKNOWN 时 `capture_image()` 返回 `None`、不打开 socket；释放/terminal 按 §4.3 | O19/O20/O24/O29/O30；W19/W24/W35 | 未实施 |
| D6-4 | `read_latest_shared_frame()` 故障/UNKNOWN 返回失败，不把旧帧送 VL；校验 boot/publisher/session/完整性/过期 | O29/O32；VL mock 调用 0；共享帧单快照 O10/O11/W20 | 未实施（DC-5 是否持 gate 待确认） |
| D6-5 | 四个 Bridge 入口（`vision_look`/`vision_watch`/`remember_face`/`recognize_face`）及 `vision_observe` 全走统一入口 | O30–O40；静态调用图；四入口故障态 socket/_fetch 0；`remember_face` 同帧保存/校验 | 未实施 |
| D6-6 | `vision_watch` 每采样独立 gate，不跨 sleep 持 gate | O31 时间/调用序列；W35 | 未实施 |
| D6-7 | `bb8_context._camera_online()` 不绕过门禁 | DC-4 批准后 O/W 测试；否则标“未覆盖/未解决” | 待批准 |
| D6-8 | 门禁导入/初始化失败不静默降级为旧 `/capture` | O30 故障注入 import 失败；Bridge 非相机请求仍可服务 | 未实施 |

## 8. D7 已有流与验收边界

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D7-1 | `CAMERA_FAULT` 只禁止新访问，不终止已有 P1 `:81/stream`；不宣称零流量 | 代码审查/Socket 语义；R20 观察已有流可能继续；文档验收边界审查 | 未实施 |
| D7-2 | 故障后恢复前置检查因非终态 TCP 拒绝，直到 P1 停止/流关闭 | W24 扩展/W33/R20；恢复拒绝证据 | 未实施 |
| D7-3 | 若 P1 持锁线程终止但进程/其他线程仍有流：必须停 P1 进程；不得仅凭 marker 清除 | W24 扩展/R20；停进程后 TCP 终态恢复 | 未实施 |
| D7-4 | 若产品要求零流量，必须另批停进程/断电机制 | 本方案不提供；验收记录明确排除 | 未解决（范围外） |

## 9. 现有功能回归与边界

| 项 | 验收要求 | 证据 | 状态 |
|---|---|---|---|
| P1 已交付功能 | 65 项 P1 测试通过；`enabled=false` 默认不创建 Observer/不连相机；replay 不取 gate；检测/事件/回放/解析语义不变 | 实施后 Python312 + venv2 `-B` 运行；diff 审查；无 `__pycache__`/repo clean | 未实施 |
| P2 旧测试 | 旧 15 项不得被当作新安全验收；与旧流实现绑定的测试按 Phase 5 替换/归档并记录 | 测试变更清单；p2_vision 非流式协议测试保留 | 计划 |
| Bridge 非视觉功能 | 修改仅限视觉/策略块；导入失败/相机故障不阻塞语音、任务引擎、运动接口 | 静态审查 + 离线导入/健康检查；无生产运行 | 未实施 |
| 默认关闭 | P1 `enabled=false`、`share.enabled=false`、`BB8_P2_LATEST_FRAME=0`；`BB8_VISION_ENABLED=0` 时四入口+原语失败 | O30 开关矩阵；静态配置检查 | 未实施（DC-6 待批） |
| 无 C 盘写入 | 新持久文件仅 `G:\BB8\data\vision\*`；日志/审计不含图像 | 代码/配置审查；写入路径测试；静态扫描 | 未实施 |

## 10. 异常路径覆盖索引

| 路径 | 目标行为 | 对应测试 | 状态 |
|---|---|---|---|
| E35 WAIT_ABANDONED + 标记成功 | 不访问、释放、持续故障 | O19/W19 | 未实施 |
| E36 WAIT_ABANDONED + 创建失败 | 不释放、不访问、terminal、跨重启见 SL-1 | O19/O24/W24/W30 | 未实施 |
| E37 空/半写/损坏标记 | 仍 FAULT，不自动删 | O17/W25 | 未实施 |
| E38 读取权限/IO/父目录/卷 | UNKNOWN，不释放、terminal | O15/O20/O24/W26/W30 | 未实施 |
| E39 明确不存在 | CLEAR | O15 | 未实施 |
| E40 两等待者一 ABANDONED 一 OBJECT_0 | 后者读 FAULT 拒绝释放 | O19/O16 | 未实施 |
| E41 并发创建 | O_EXCL 一成功/EEXIST 确认；不确定 terminal | O16/W23 | 未实施 |
| E42 创建后写中断 | 文件存在即 FAULT | O17/W25 | 未实施 |
| E43 标记失败后进程退出/强杀 | SL-1 无持久证据；人工隔离 | W24/W30 + 风险记录 | 未解决 |
| E44 系统重启标记仍在 | 启动拒绝，不自动清 | W28/W32 | 未实施 |
| E45 恢复条件不满足 | 拒绝删除、保留、非零 | O27/W31–W33 | 未实施 |
| E46 删除后/释放前崩溃 | 下一取得者重建 fault；**重启窗口 DC-1 未解决** | O27/W32 部分 | 部分未解决 |
| E47 恢复期间新 P1/Bridge 启动 | 等 gate；仅 CLEAR 后可访问；旧访问必须已停 | O/W29（W29 沿用） | 未实施 |
| E48 同权限外部进程删除/ACL | 信任边界；软件无法阻止 | 文档/ACL 部署（W30） | 未解决（边界） |
| E49 G: 盘/目录不可用 | UNKNOWN；不判 CLEAR | O15/O24/W26 | 未实施 |
| E50 只读属性设置失败 | 存在仍 FAULT；记录 | O17/W23/W24 | 未实施 |
| E51 Bridge 请求线程 terminal 持 gate | 其他相机请求超时；非相机服务继续；人工处理 | W19/W24 扩展 | 未实施 |
| E52–E61（§14.9） | 分别对应 D2/D3/D4/D5/D6/D7 | 见各节 O26–O29/W31–W35/R20 | 未实施 |

> 结论：当前基线对所有 D1–D7/SL-1 均为未满足或未实施；即使全部离线 mock 通过，也只能证明分支逻辑，不能替代 Windows 真实 API（W）与真机（R），更不能证明 SL-1/DC-1 已解决。
