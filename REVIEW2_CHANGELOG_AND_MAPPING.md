# Review2 修改记录与变更映射（只读修订）

> 日期：2026-12-17
> 任务：BB-8 P2 安全修复方案 Review2（依据 ChatGPT 对上一版三份方案文档的独立架构审查）
> 基线：方案 commit `0d21a2c957309ce7301011ae5ffaba924cdebf79`；程序代码内容仍为 `72e18e8e734c89feb76e454b06493fc84aca8088`。
> 约束：本轮只修改方案文档；未改程序代码/配置/生产 Bridge/P1/P2；未启动服务、未连接摄像头、未刷机/上电；未创建代码补丁；未进入 Phase 1；完成后仅上传文档等待 ChatGPT 再次审查。

## 1. 交付文件

| 文件 | 动作 | 说明 |
|---|---|---|
| `PLAN.md` | 修订 | Review2 只读修订版；条件化架构路径、提交点、线性化、事件生命周期、总开关范围等 |
| `DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md` | 修订 | DC-1/3/4/5/6/7/8/9 重定义与定稿；保留 DC-2/DC-10；新增两架构对比 |
| `REVIEW5_5_1_ACCEPTANCE_MATRIX.md` | 修订 | 新增 D2-8/9、D3-10/11、D6-9/10、D7-5、E62–E68；更新状态与边界 |
| `REVIEW2_CHANGELOG_AND_MAPPING.md` | 新增 | 本记录：12 项要求 → 修订位置 → 状态映射 |

> 其余 4 份方案文件（`F1_F8_ROOT_CAUSE_MAP.md`、`PHASE_FILE_CHANGES.md`、`TEST_AND_FAULT_INJECTION_PLAN.md`、`RISKS_AND_ROLLBACK.md`）与 `evidence/baseline_snapshot.txt` 本轮未修改；其中与新语义不一致处，以本轮三份修订文档为准（后续实施前需同步，本轮不改）。

## 2. 12 项修订要求 → 落点映射

| # | ChatGPT 修订要求 | 修订落点 | 本轮处理 | 状态 |
|---|---|---|---|---|
| 1 | 修复恢复程序 WAIT_ABANDONED 接管漏洞：任何接管者先持久化 fault；写/确认失败不释放 Gate，terminal/SL-1；增加恢复程序作为第一接管者的故障注入 | `PLAN.md` §4.3、§5.2 步骤 6；`DESIGN…` DC-1/§0；`MATRIX` D1-2/3、D3-11、E62、O41/FI-17 | 明确恢复程序不豁免，按故障发现者协议；新增 O41/FI-17 与 D3-11/E62 | 方案已定义，测试未执行 |
| 2 | 重定义 DC-1 恢复事务提交点：审计、pending 删除、Gate 释放顺序；提交前失败 vs 提交后重启；不能证明则保留未解决 | `PLAN.md` §5.2 步骤 7/8；`DESIGN…` DC-1；`MATRIX` D3-2/7/8、E63/E64、O42 | 提交点 = `recovery_committed` 审计 fsync；pending 删除不是提交点；释放 Gate 在提交后；提交前/后语义分开；依赖审计持久性与启动核验，未证明前保留未解决 | 条件性修订，待审查/验证 |
| 3 | BB8VisionCollectorActive 手动复位事件：创建/置位/复位/关闭/身份校验；不存在或未知按 ACTIVE | `PLAN.md` §5.4、§7.2；`DESIGN…` 新增 §5.4 同主题；`MATRIX` D6-9、E65、W36 | 明确 `bManualReset=TRUE`、初始非信号；P1 独占写，Bridge 只读；未知/不存在/身份不可确认 → ACTIVE | 方案已定义，待审查；架构 A 下不可实施 |
| 4 | 共享帧读取线性化边界：Gate 释放后帧是否继续送 VL；若允许，说明是在途请求，不承诺故障后立即取消 | `PLAN.md` §5.5；`DESIGN…` DC-5；`MATRIX` D6-4、E66、W37 | 线性化点定义为持 gate 复制不可变快照后、释放前；释放后属在途，可继续送 VL，不承诺即时取消；产品若要即时取消需另批 | 方案已定义，待审查；在途边界标未解决 |
| 5 | `bb8_context._camera_online()` 纳入入口审查并提出明确处理 | `PLAN.md` §7.1 表格；`DESIGN…` DC-4；`MATRIX` D6-7、D4-5 | 列入入口清单；推荐批准最小改动（关/fault/unknown 不打开 socket，获准时仅 `/status`）；未批准则标未覆盖绕过，不宣称全入口覆盖 | 待批准；未批准即未解决 |
| 6 | 明确 `BB8_VISION_ENABLED` 作用范围，不能叫全局开关却不覆盖 P1 | `PLAN.md` §0、§1.3、§7.2、§8.2；`DESIGN…` DC-6；`MATRIX` D6-10、默认关闭行 | 重命名为 Bridge 视觉总开关；仅覆盖 Bridge 侧入口；P1 不受控；真正覆盖 P1 的全局开关需另批 P1 改动 | 方案已定义，待审查 |
| 7 | 完善 Bridge Session 记录：原子写、进程身份、Session 校验、缺失/损坏处理 | `PLAN.md` §5.2 前置 2、§8.2；`DESIGN…` DC-7；`MATRIX` D2-5/8/9 | 定义 `bridge_session.json` 临时文件+fsync+`os.replace`、pid/start_filetime/boot_id/session；缺失/损坏/权限不足一律拒绝恢复，无默认放行；写入失败禁 Bridge 视觉 | 方案已定义，待审查 |
| 8 | DC-8：生产 P1 用 `python -m observer.run_observer`；恢复/停止脚本仍识别两种形式；未知解释器拒绝恢复 | `PLAN.md` §7.2、§1.3；`DESIGN…` DC-8；`MATRIX` D5-1/2/3、E68 | 生产形式定稿为 `-m`；脚本仍识别两种；直接脚本形式不提升为生产支持；未知解释器/不可读一律拒绝 | 方案已定稿，待审查 |
| 9 | DC-9：审计写失败时标记保留与事务状态 | `PLAN.md` §5.2 步骤 7/8；`DESIGN…` DC-9；`MATRIX` D3-10、E67 | 审计为提交记录；写失败 → 保留/重建 pending 或 terminal hold，非零退出，不判成功 | 方案已定稿，待审查 |
| 10 | 保留 SL-1 和 D7 残余风险，不得降低验收标准 | `PLAN.md` §0、§11、§12；`DESIGN…` DC-2/DC-10；`MATRIX` SL-1、D7-1..5 | 明确保留未解决状态；在途帧纳入 D7 边界；禁止删验收项或降标准 | 已保留 |
| 11 | 重新评估 DC-3：P1 完全冻结 vs 最小安全加固，能力差异/风险/功能损失，不自行决定 | `DESIGN…` DC-3 对比表；`PLAN.md` §0、§8.1、§9 | 给出两架构对照；本方案不自行解冻；架构 A 下 Phase 2/3 与 D6-2/D6-9 标不可实施（非通过） | 待审查裁决 |
| 12 | 只交方案与证据，等待 ChatGPT 再审查；不得进入 Phase 1；完成后上传 GIT | 本文件、`PLAN.md` 头/§12 | 本轮未改代码/未启动服务/未进入 Phase 1；修订后文档上传 `p2-latest-frame` | 本轮完成上传 |

## 3. 新增测试编号（均为计划项，未执行）

| 编号 | 内容 | 层级 |
|---|---|---|
| O41 | 恢复程序作为第一接管者遇 `WAIT_ABANDONED`：持久化成功/失败两条分支；失败不释放 gate、terminal | 离线 mock |
| O42 | 提交点前后失败/重启：`started` 无 `committed` → UNKNOWN；`committed` 后重启 → 预期 CLEAR；审计写失败保留标记；Bridge session 原子写/缺失/损坏 | 离线 mock |
| W36 | 手动复位事件创建/置位/复位/关闭/身份校验；事件不存在或未知 → ACTIVE | Windows 真实 API（不连摄像头） |
| W37 | 共享帧线性化与在途请求：gate 释放后故障写入，已复制帧仍可送 VL；复制前故障则丢弃 | Windows 真实 API + 模拟 VL |
| FI-17 | 同 O41 的故障注入：强杀持 gate 进程后由恢复程序先接管 | 故障注入（隔离环境） |

> 这些编号已写入验收矩阵；`TEST_AND_FAULT_INJECTION_PLAN.md` 本轮未修改，实施前需把 O41/O42/W36/W37/FI-17 合并进测试清单（本轮不改该文件）。

## 4. 未解决/边界项清单（Review2 后仍保留）

1. **SL-1 / R3**：标记写失败后持 gate 线程/进程退出、强杀或重启，跨重启 fail-closed 无法证明；G1 + 人工/物理隔离；不删验收项。
2. **DC-1**：提交点修订依赖审计日志可靠 fsync 与启动预检核验；未由 W28 扩展证明前保留未解决，不宣称通过。
3. **D7**：已有 P1 流不终止；在途 VL 不承诺故障后立即取消；零流量需另批停进程/断电机制。
4. **DC-3**：P1 完全冻结时 D6/P1 活跃/共享帧相关项“不可实施（非通过）”；本方案不自行解冻。
5. **DC-4**：`bb8_context.py` 未获批准修改时，属未覆盖门禁绕过；多端点 TCP 判据未批则保持覆盖缺口。
6. **同权限信任边界**：可删 marker/改 ACL 的同权限进程无法由软件阻止。
7. **W/R 系列未执行**：本轮未执行任何新增离线、Windows API、故障注入或真机测试。

## 5. 修订文件哈希（上传前）

| 文件 | SHA-256 | 大小 |
|---|---|---|
| `PLAN.md` | `7bdbd7afbf17be57b074398b13a733e8a1bbe9aa3108b238ee538732616667c9` | 28958 B |
| `DESIGN_CONTRADICTIONS_AND_OPEN_ITEMS.md` | `b0e7ee7331257a01eb6fdf0f00c74923c9784d64952e3e75fe400ae37d6dba25` | 22176 B |
| `REVIEW5_5_1_ACCEPTANCE_MATRIX.md` | `69a47a5c54cb1c9d7056ddd224bd9c72856450675218a6d1f823526e0492f98f` | 16962 B |
| `REVIEW2_CHANGELOG_AND_MAPPING.md` | 自引用文件，以仓库 `MANIFEST.sha256` 与 git blob 为准 | 8850 B |

> 上述为上传前源目录哈希；上传后以仓库 `MANIFEST.sha256` 与 git blob 复核字节一致。

## 6. 结论

Review2 已完成 12 项方案修订与映射；未产生代码补丁、未进入 Phase 1、未启动任何服务或硬件。当前状态：**等待 ChatGPT 再次独立架构审查；批准前不得实施。**
