# Review5.5.1 安全要求逐项验收矩阵（Review2 修订）

> 说明：本矩阵中的“目标证据”均为**待实施后执行**的计划项；当前基线状态来自只读审查（`evidence/baseline_snapshot.txt` 与上轮 `REPORT.md`），除历史 15/15、65/65 离线测试外无新增执行证据。不得把文档、静态 grep、普通单测写成真实 Windows/真机验证。
> Review2 基线：方案 `alexwang1982-maker/bb8` commit `0d21a2c957309ce7301011ae5ffaba924cdebf79`；程序代码仍为 `72e18e8e734c89feb76e454b06493fc84aca8088` 内容。本轮只修改方案文档，未执行任何测试。
> 状态定义：`未满足（基线）` / `未实施（计划）` / `部分计划（有未决）` / `未解决（安全限制/矛盾）` / `未执行` / `不可实施（架构 A 冻结 P1 时）` / `待审查确认`。

## 1. 总览（Review5.5.1 §14.0）

| 项 | Review5.5.1 状态 | 当前代码状态 | 本方案目标（Review2） | 验收阶段 | 关键测试 |
|---|---|---|---|---|---|
| D1 | 仍未解决（SL-1；可证明 R1/R2 + 预检 + G1） | 未满足 | 实现 R1/R2、预检、所有接管者（含恢复程序）WAIT_ABANDONED 持久化；R3 标未解决 | 1/2/4/6 | O15–O21/O24/O25/O41、W23/W24/W26/W28/W30 |
| D2 | 已解决（设计，需 W31） | 未满足 | 恢复核验自身/P1/Bridge/marker 同 Session；Bridge 记录原子写+身份；缺失/损坏拒绝 | 2/4/6 | O28/O42、W31、W16/W17 |
| D3 | 已解决（设计，需 W32） | 未满足 | 两阶段删除 + **审计提交点**；提交前/后语义区分；DC-1 未证明前标未解决 | 1/4/6 | O26/O27/O42、W32、W28 扩展 |
| D4 | 已解决（判据修订，需 W33） | 未满足 | 仅 Closed/DeleteTCB/TimeWait；其余拒绝；≥2×CAPTURE_TIMEOUT 复查；多端点待批 | 4/6 | mock 状态表、W33 |
| D5 | 已解决（设计，需 W31/W34） | 未满足 | 生产仅 `-m` 形式；脚本识别两种；未知解释器拒绝恢复；身份/Session 核验 | 4/6 | O28、W34、W31 |
| D6 | 已解决（层次明确，需 O29/W35） | 未满足 | 原语内部强制；全入口；`BB8_VISION_ENABLED` 仅 Bridge；事件手动复位；共享帧线性化 | 1/2/3/5/6 | O29–O40/O41、W35/W36/W37（架构 A 下 P1 相关项不可实施） |
| D7 | 已明确目标/验收边界（需 R20） | 未满足 | 只禁新访问；已有 P1 流不终止；在途 VL 不承诺即时取消；不宣称零流量 | 4/6/7 | W24 扩展、R20、E61/E66 |
| SL-1 | 未解决安全限制 | 未满足 | 不宣称解决；G1 + 人工/物理隔离；不得删验收项 | 0/6 | W23/W24/W26/W28/W30 证明范围；不能软件证明 R3 |

## 2. D1 / SL-1 细项（标记、创建失败、跨重启）

| 编号 | 要求 | 目标验收证据（可执行） | 当前状态 |
|---|---|---|---|
| D1-1 | `CAMERA_FAULT` 存在即故障；空/半写/损坏仍 FAULT；`O_CREAT|O_EXCL` 原子创建 | O15/O16/O17/O25；W23/W25 | 未实施 |
| D1-2 | `WAIT_ABANDONED` + 标记成功 → 不访问、同线程释放、故障持续（所有接管者） | O19/W19/W24；O41（恢复程序第一接管者） | 未实施 |
| D1-3 | `WAIT_ABANDONED` + 创建失败 → 不释放 gate、不访问、terminal、线程存活（含恢复程序） | O19/O24/O41；W24/W30 | 未实施 |
| D1-4 | 父目录缺失/权限/IO → UNKNOWN，不释放 gate，terminal | O15/O20/O24；W26/W30 | 未实施 |
| D1-5 | 启动预检：目录可访问、两标记明确不存在、写探针成功；失败禁相机 | O24/O26；W23/W26/W30 | 未实施 |
| D1-6 | 正常退出/停止/重启不删标记；重启后存在则拒绝 | O21/W28/W32 | 未实施 |
| D1-7 | R1：持久化成功后跨进程/系统重启拒绝相机 | W28/W32 + 新进程拒绝；R19 | 未执行 |
| D1-8 | R2：写入失败但持 gate 进程存活阻止其他合作进程 | O19/O20/W24；并发等待超时 | 未实施 |
| SL-1 | R3：写入失败后线程/进程退出、强杀或重启 → **无法证明持续禁止**；不得宣称跨重启 fail-closed | 仅行为记录；矩阵保留未解决；G1/人工物理隔离 | **未解决（不得标通过）** |
| G1 | 存储异常可检测；可靠存储/监控；异常时停 P1/Bridge 并物理隔离 | 实测报告 + 部署检查表；未通过不得部署 | 未执行 |

## 3. D2 Session 与恢复前置（Review2 完善记录）

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D2-1 | 恢复用 `ProcessIdToSessionId` 取自身 Session | O28；W31 | 未实施 |
| D2-2 | fault JSON 含 `session_id` 且等于恢复 Session；损坏/缺字段/不可读 → 拒绝且不删标记 | O28；W31 | 未实施 |
| D2-3 | `detected_by=="p1"` 时 status 必须存在且 session 匹配；其他情况存在也须匹配 | O28；W31 | 未实施 |
| D2-4 | 扫描所有 P1 进程核 Session；不同 Session 的 P1 存在 → 拒绝 | W31/W34 | 未实施 |
| D2-5 | Bridge 停止/维护态；`bridge_session.json` 历史可得且等于恢复 Session；缺失/损坏/不可确认 → 拒绝 | O28/O42；W31；当前无记录（DC-7） | 未实施（需新增记录格式/裁决） |
| D2-6 | 任一 Session 不一致/缺失/不可确认 → 不删标记、非零退出、记录 `recovery_session_mismatch` | O28/W31 拒绝路径断言 | 未实施 |
| D2-7 | 不改 `Global\`；跨 Session 返回审查批准 | 静态检查；部署同 Session 证据 | 待批准/部署门禁 |
| D2-8（Review2 新增） | `bridge_session.json` 原子写（临时文件+fsync+`os.replace`），含 `session_id/pid/proc_start_filetime/boot_id/started_at/version`；写入/身份校验失败禁 Bridge 视觉 | O42 mock 原子写/失败；W31/W16 真实身份 | 未实施 |
| D2-9（Review2 新增） | 历史记录缺失/损坏/字段缺失/权限不可读 → **一律拒绝恢复**，无默认放行；首次缺失按运行手册人工处理 | O42；W31 组合矩阵 | 未实施 |

## 4. D3 两阶段恢复与事务提交点（Review2 重定义）

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D3-1 | 取 gate 后检查：fault/pending 任一存在或不可读/不确定 → 禁相机；明确均不存在且目录可访问才可能 CLEAR | O26 四组合+UNKNOWN；W32 | 未实施 |
| D3-2 | 顺序：创建 pending+写 `recovery_started`(fsync) → 删 fault → 验证 → 删 pending → 验证 → **写 `recovery_committed`(fsync)=提交点** → 释放 gate | O27/O42 调用序列与 fsync 断言；W32 | 未实施 |
| D3-3 | pending 已存在 → 重新核验全部前置；无法核验 → 拒绝 | O27；W32 预置 pending | 未实施 |
| D3-4 | pending 创建失败 → 不删 fault，非零退出 | O27；W32 只读/权限拒绝 | 未实施 |
| D3-5 | 删 fault 后验证失败 → pending 保留，不 CLEAR | O27；W32 注入验证失败 | 未实施 |
| D3-6 | 删 pending 失败 → pending 保留/状态不确定，禁相机 | O27；W32 | 未实施 |
| D3-7 | **提交点前**崩溃/强杀/重启：重建/保留 pending；同 Session 下一取得者 ABANDONED 写 fault；系统重启时 `started` 无 `committed` → 启动预检 UNKNOWN/fail closed | O42；W32/W28 扩展；**依赖审计持久性证明，未证明前 DC-1 未解决** | **部分未解决（DC-1）** |
| D3-8 | **提交点后**失败/重启：`recovery_committed` 已落盘，故障已授权解除，标记缺失为预期 CLEAR；gate 释放异常仅运维记录 | O42；W28 扩展 | 未实施（待审查确认提交点定义） |
| D3-9 | 仅 pending（fault 不存在）→ 未完成恢复；禁相机；重新核验前置后才删 pending | O26/O27；W32 | 未实施 |
| D3-10 | 审计写失败 → 保留/重建 pending 或 terminal hold；非零退出；**不得仅记警告当成功** | O42；W32 审计失败注入；见 D3-7 | 未实施（DC-9 定稿待审查） |
| D3-11 | **恢复程序作为第一接管者遇 `WAIT_ABANDONED`**：先持久化 fault；成功→不删标记/释放后退出非零；失败→不释放 gate/terminal/SL-1 | O41（新增）；FI-17；W19/W32 扩展 | 未实施（新增） |

## 5. D4 TCP 状态判据

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D4-1 | `Get-NetTCPConnection -RemoteAddress <ip>` 过滤远端 80/81；解析失败 → 拒绝 | mock；W27/W33 | 未实施 |
| D4-2 | 仅允许 `Closed/DeleteTCB/TimeWait`；拒绝 `Established/SynSent/SynReceived/FinWait1/FinWait2/CloseWait/Closing/LastAck/Bound/Listen` 及未知 | 状态表逐项；W33 | 未实施 |
| D4-3 | 等待 `≥2×CAPTURE_TIMEOUT`（≥6s）复查；仍拒绝 → 拒绝恢复 | 假时钟；W33 | 未实施 |
| D4-4 | 查询失败/cmdlet 不可用/权限错误 → 拒绝，不视为无连接 | 错误注入；W33 | 未实施 |
| D4-5 | 多端点（STA/AP/`CAM_URLS`/MAC 发现 IP）覆盖 | DC-4 待批；若只按单 IP，标覆盖缺口未解决 | 待裁决 |

## 6. D5 P1 身份识别（Review2 定稿）

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D5-1 | 生产 P1 唯一形式 `python -m observer.run_observer` | 部署文档 + W34 | 待审查确认 |
| D5-2 | 停止/恢复脚本仍识别 `-m observer.run_observer` 与 `python run_observer.py`（两种形式），后者不提升为生产支持 | W34；脚本断言 | 未实施 |
| D5-3 | `ExecutablePath` 白名单；**未知解释器/不可读 → 拒绝恢复**，不忽略 | O28/W34：Python312、venv、未知、不可读 | 未实施 |
| D5-4 | status 存在时 `pid`+`proc_start_filetime` 必须与候选一致；不一致/无法确认 → 拒绝 | O28；W31/W34 | 未实施 |
| D5-5 | 候选 Session 与恢复一致；任何 P1 候选（含不同 Session）→ 拒绝 | W31/W34 | 未实施 |
| D5-6 | 同名无关 `run_observer.py` 误报时拒绝而非放行 | W34 | 未实施 |
| D5-7 | 停止脚本覆盖两种形式且保留原校验/不误杀 | 新增 P1 测试 + 旧 65 项 | 未实施 |

## 7. D6 原语内部强制门禁、事件与共享帧（Review2 更新）

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D6-1 | `capture_image()` 内部 gate+fault/pending+HTTP+释放；绕过 wrapper 也无效 | O29；W35；静态枚举 | 未实施 |
| D6-2 | 架构 B 获批时 P1 `_connect()` 内部 gate+检查再 `MjpegClient.open()`；覆盖启动/重连 | O29/W35；P1 65 回归 | 未实施；架构 A 下 **不可实施（非通过）** |
| D6-3 | 故障/UNKNOWN 时 `capture_image()` 返回失败、不打开 socket；terminal 按 §4.3 | O19/O20/O24/O29/O30；W19/W24/W35 | 未实施 |
| D6-4 | 共享帧读取：**线性化点=持 gate 复制不可变快照后释放前**；gate 释放后已复制帧属在途，允许送 VL，不承诺故障后立即取消；复制前发现故障则丢弃 | O29/O32/W37；VL mock；单快照 O10/O11/W20 | 未实施（DC-5 边界待审查确认） |
| D6-5 | 四入口 + `vision_observe` 全走统一入口；face 同帧 | O30–O40；静态调用图；socket/_fetch 0 | 未实施 |
| D6-6 | `vision_watch` 每采样独立 gate，不跨 sleep | O31；W35 | 未实施 |
| D6-7 | `bb8_context._camera_online()` 纳入入口：推荐批准最小改动（关/fault/unknown 不打开 socket）；未批准则标“未覆盖绕过” | DC-4 批准后 O/W；否则矩阵保留未解决 | 待批准/未解决 |
| D6-8 | 门禁导入/初始化失败不静默降级为旧 `/capture` | O34；非相机请求仍服务 | 未实施 |
| D6-9（Review2 新增） | `BB8VisionCollectorActive` 为**手动复位事件**：P1 创建/置位/复位/关闭；Bridge 只读查询；不存在/WAIT_TIMEOUT/WAIT_FAILED/身份不可确认 → **按 ACTIVE**，禁 `/capture` 与共享帧 | W36；O26/O30 状态矩阵 | 未实施；架构 A 下 **不可实施（非通过）** |
| D6-10（Review2 新增） | `BB8_VISION_ENABLED` 仅覆盖 Bridge 侧入口，**不覆盖 P1**；关闭时 Bridge 入口失败且不建 socket | O30 开关矩阵；静态配置检查 | 未实施（DC-6 待批） |

## 8. D7 已有流、在途请求与验收边界（保留不降低）

| 编号 | 要求 | 目标验收证据 | 当前状态 |
|---|---|---|---|
| D7-1 | fault 只禁新访问，不终止已有 P1 `:81/stream`；不宣称零流量 | 代码审查；R20 | 未实施 |
| D7-2 | 恢复前置因非终态 TCP 拒绝，直到 P1 停止/流关闭 | W24 扩展/W33/R20 | 未实施 |
| D7-3 | P1 持锁线程终止但进程仍有流 → 必须停 P1 进程，不凭 marker 清除 | W24 扩展/R20 | 未实施 |
| D7-4 | 若产品要求零流量，另批停进程/断电机制；本方案不提供 | 验收记录明确排除 | 未解决（范围外） |
| D7-5（Review2 新增） | 共享帧在途 VL 不承诺故障后立即取消；不得写成“故障瞬间零 VL” | W37/R20 观察；文档边界审查 | 未解决（在途边界） |

## 9. 现有功能回归与边界

| 项 | 验收要求 | 证据 | 状态 |
|---|---|---|---|
| P1 已交付功能 | 65 项通过；`enabled=false` 不建 Observer/不连相机；replay 不取 gate；检测/事件/回放/解析不变；架构 A 下不实施 P1 改动 | 双 Python `-B`；diff 审查；clean | 未实施；架构 A 下保持原状即满足冻结 |
| P2 旧测试 | 旧 15 项不作新安全验收；按 Phase 5 替换/归档 | 测试变更清单 | 计划 |
| Bridge 非视觉功能 | 仅改视觉/策略块；导入失败不阻塞语音/任务/运动 | 静态审查 + 离线健康检查 | 未实施 |
| 默认关闭 | P1 `enabled=false`/`share.enabled=false`；`BB8_P2_LATEST_FRAME=0`；`BB8_VISION_ENABLED=0` 时 **Bridge** 入口失败（P1 不受此变量控制） | O30；静态配置检查 | 未实施（DC-6 待批） |
| 无 C 盘写入 | 新持久文件仅 `G:\BB8\data\vision\*`；审计/日志不含图像 | 代码/配置审查；写入路径测试 | 未实施 |

## 10. 异常路径覆盖索引（Review2 新增 E62–E68）

| 路径 | 目标行为 | 对应测试 | 状态 |
|---|---|---|---|
| E35 ABANDONED + 标记成功 | 不访问、释放、持续故障（所有接管者） | O19/W19/O41 | 未实施 |
| E36 ABANDONED + 创建失败 | 不释放、不访问、terminal；跨重启见 SL-1 | O19/O24/O41/W24/W30 | 未实施 |
| E37 空/半写/损坏标记 | 仍 FAULT，不自动删 | O17/W25 | 未实施 |
| E38 权限/IO/父目录/卷 | UNKNOWN，不释放，terminal | O15/O20/O24/W26/W30 | 未实施 |
| E39 明确不存在 | CLEAR | O15 | 未实施 |
| E40 两等待者一 ABANDONED 一 OBJECT_0 | 后者读 FAULT 拒绝 | O19/O16 | 未实施 |
| E41 并发创建 | O_EXCL 一成功/EEXIST 确认；不确定 terminal | O16/W23 | 未实施 |
| E42 创建后写中断 | 文件存在即 FAULT | O17/W25 | 未实施 |
| E43 标记失败后进程退出/强杀 | SL-1 无持久证据；人工隔离 | W24/W30 | 未解决 |
| E44 系统重启标记仍在 | 启动拒绝，不自动清 | W28/W32 | 未实施 |
| E45 恢复条件不满足 | 拒绝删除、保留、非零 | O27/W31–W33 | 未实施 |
| E46 提交点前删除后/释放前崩溃 | 重建/保留 pending；下一取得者 ABANDONED 写 fault；**重启窗口 DC-1 未解决** | O42/W32 部分 | 部分未解决 |
| E47 恢复期间新 P1/Bridge 启动 | 等 gate；CLEAR 后才可访问 | W29 | 未实施 |
| E48 同权限外部删 marker/ACL | 信任边界；软件无法阻止 | W30 | 未解决（边界） |
| E49 G: 盘/目录不可用 | UNKNOWN，不判 CLEAR | O15/O24/W26 | 未实施 |
| E50 只读属性设置失败 | 存在仍 FAULT；记录 | O17/W23/W24 | 未实施 |
| E51 Bridge 请求线程 terminal 持 gate | 其他相机请求超时；非相机服务继续 | W19/W24 扩展 | 未实施 |
| E52–E61（§14.9） | D2/D3/D4/D5/D6/D7 各异常 | O26–O29/W31–W35/R20 | 未实施 |
| E62（新增）恢复程序第一接管者 ABANDONED | 先持久化 fault；失败不释放 gate/terminal | O41/FI-17/W19 扩展 | 未实施 |
| E63（新增）提交点前 pending 已删+系统重启 | started 无 committed → 启动预检 UNKNOWN，不 CLEAR | O42/W28 扩展 | 未实施（DC-1 条件性） |
| E64（新增）提交点后重启 | committed 已落盘 → 预期 CLEAR，记录提交 | O42/W28 扩展 | 未实施（待审查确认） |
| E65（新增）CollectorActive 不存在/未知身份 | 一律按 ACTIVE，禁 `/capture` 与共享帧 | W36/O30 | 未实施 |
| E66（新增）故障发生在共享帧复制完成后 | 在途帧可继续送 VL；不承诺即时取消 | W37/O32 | 未解决（在途边界） |
| E67（新增）审计写失败 | 保留/重建 pending 或 terminal hold；非零；不判成功 | O42/W32 审计注入 | 未实施 |
| E68（新增）未知解释器候选 P1 | 拒绝恢复，不忽略 | O28/W34 | 未实施 |

> 结论：当前基线对所有 D1–D7/SL-1 均为未满足/未实施；本轮 Review2 只修订方案语义与验收项，**未执行任何新增测试**。即使全部离线 mock 通过，也只能证明分支逻辑，不能替代 Windows 真实 API（W）与真机（R），更不能证明 SL-1、DC-1（未证明前）、D7 零流量/即时取消已解决。
