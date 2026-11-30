# BB-8 候选版本与历史开发成果清单（只读盘点，未验收）

生成时间：2026-11-30。所有条目标记为 **候选/待审核**，不得据此刷写、合并、推送或启动运动功能。

## 1. Git 仓库真实状态（原始输出摘要）

仓库：`G:\bb8-real-env-test`（`main` 未被本次操作修改）

```
* feat/bb8-privacy-task-closure 866ab2b94f8d8df0e81e84ea55ad2d183ea7d922  (当前检出)
  main / origin/main            563ff60472c8351b756b6563bfa36913bfe18c3e
  feat/autonomous-planning-loop e946cbc89f714e49c6ed82c0d107432fc524bae5
  fix/autonomous-planning-acceptance e946cbc89... (worktree G:/bb8-autonomous-planning)
  feat/bb8-real-env-continuous-tasks 5b4135e0fca033f0389eb5befbc76c433df00451
  feat/bb8-task-closure-round4 3e1ddc881cd6e1e7d9eaa765610dc1b314959e13
  review/xiaozhi-dialogue-20261127-20261130 a0fa2d28589a8ec900042334c954e3818a27817f
  (worktree D:/Temp/opencode/xiaozhi_dialogue_review)
```

- `git worktree list`：3 个工作树（主仓、规划验收、对话审核）。
- `git stash list`：空。
- 主仓 `git status --porcelain`：
  ```
   M evidence/PRIVACY_REMOTE_REFS_CLEANUP_REPORT.md
  ?? evidence/BB8_PRIVACY_RISK_CLASSIFICATION.md
  ```
- 规划工作树 `G:\bb8-autonomous-planning`：**4 个已跟踪修改 + 1714 个未跟踪条目**（共 1718 行）。已跟踪 diff：
  ```
   bridge/bridge.py             | 864 ++++++++++++++--
   bridge/planner.py            | 294 +++++-
   bridge/task_engine.py        | 154 ++-
   tests/planning_loop_cases.py | 2257 +++++++++++++++++++++++++++++++++++++-----
   4 files changed, 3241 insertions(+), 328 deletions(-)
  ```
  未跟踪包含 `_isolated/bridge_EXPERIMENTAL_1190lines.py`、`_isolated/bridge_EXP_before_bug1fix.py`、`_isolated/enroll_voice.py` 以及 `evidence/real-env-planning/accept_r19_l1/agnes-response-*.json` 等原始证据。这些一律作为候选保留，未删除。

## 2. 提交图（全部可达提交，按日期）

完整提交列表（SHA / 日期 / 主题）见原始 git 输出；关键分组如下：

| 组 | 提交 SHA | 日期 | 分类 |
|---|---|---|---|
| 接口提取 | 020ab71, 40df72a, 7042ad8, 563ff60 | 11-27 11:43–11:49 | 证据/交付 |
| 视觉入脑 | 38670a7 / 056f323, 17a090b / 83aefb4, e1dfe52 | 11-27 14:29–16:39 | 功能 + 部署证据 |
| 任务闭环 | 9aa8efe / 57a9406, d3cb669 / bc12910, f799804 / 0ea2ed6, a533398 / 1db8082, 6a3bc66 / 5b4135e, a0184e2 / 638a3b0, 7944937 / 3e1ddc8 | 11-27 16:53–19:47 | 功能 + 停止规则证据 |
| 隐私收尾 | 2de88ff, 610c3c5, c3e23c5, 866ab2b | 11-27 20:27–22:06 | 证据，**BLOCKED** 状态 |
| 语音安全 P0 | 8197bbb, 61a4ca1, 047ec38, 4cfb1ca, b520a22, 55942d1, 427e875, 4e9b98b | 11-27 22:48 – 11-28 12:49 | 生产快照 + 7 个修复 |
| 语义路由 | 0b850ce, f69a9f4 | 11-28 15:14 / 16:18 | 功能 |
| 长期记忆 | 763a53b, 53dec07, bb67cd4 | 11-28 21:35–22:29 | 功能 + 修复 |
| 自主规划 | e946cbc | 11-29 00:25 | 功能（验收未通过，见下） |
| 对话审核 | 7f34095, 62be595, a0fa2d2 | 11-30 08:52–09:08 | 证据包 |

注意：多条相同主题提交在两个独立 SHA 上并存（分支分叉后各自提交），不可混用；候选整合时须按 SHA 而非主题区分。

## 3. 服务端/桥梁候选版本目录（`G:\openmuse`，12 个 BB8* 目录）

| 候选目录 | 关键文件与大小 | 是否含清单 | 状态 |
|---|---|---|---|
| `BB8_MEMORY_BACKUP_20261128_214826` | bridge/root/server 子目录 | BACKUP_MANIFEST.csv (1402 B) | 记忆改动前快照 |
| `BB8_MEMORY_BACKUP_20261128_222642` | bridge/root/server 子目录 | BACKUP_MANIFEST.csv (865 B) | 记忆改动前快照（重试后） |
| `BB8_PLANNING_BACKUP_20261128_225400` | bridge.py 105910, task_engine.py 71673, semantic_router.py 22029, bb8_memory.py 17170 | 有 | 规划前快照 |
| `BB8_PLANNING_BACKUP_20261129_110014` | bridge.py 134733, planner.py 18772, task_engine.py 80184 | 有 | 早期规划快照 |
| `BB8_PLANNING_PRE_ACCEPT_PROD_R3_20261129_113052` | bridge.py 139505, planner.py 25005, task_engine.py 80184 | 有 | 验收前 Prod R3 |
| `BB8_PLANNING_R17_PRE_DEPLOY_20261129_155112` | bridge.py 139672, planner.py 26410, task_engine.py 80184 | 有 | R17 预部署 |
| `BB8_PLANNING_R18_PRE_DEPLOY_20261129_173642` | bridge.py 144765, planner.py 29374, fs_audit.py 4748, task_engine.py 80184 | 有 | R18 预部署（第一版） |
| `BB8_PLANNING_R18_PRE_DEPLOY_20261129_180457` | bridge.py 157452, planner.py 29873, fs_audit.py 11579, task_engine.py 80184 | 有 | R18 预部署（第二版） |
| `BB8_PLANNING_R19_PRE_DEPLOY_20261129_205838` | bridge.py 160507, planner.py 29873, fs_audit.py 11579, task_engine.py 80184 | 无 | R19 预部署 |
| `BB8_PLANNING_R19_PRE_DEPLOY_20261129_210549` | bridge.py 170314, planner.py 33098, task_engine.py 85047, no_write_isolation.py 16979, hermes_direct.py 1085 | 无 | R19 预部署 + 隔离器 |
| `BB8_PLANNING_R19_PRE_DEPLOY_20261129_213830` | 同上，no_write_isolation.py 17292 | 无 | R19 预部署（隔离器更新） |
| `BB8_PLANNING_R19_PRE_DEPLOY_20261130_082058` | bridge.py 170314, planner.py 33098, task_engine.py 85157, no_write_isolation.py 18155 | 无 | **最新候选**；未提交 |

### 3.1 生产快照 CSV 校验结果（原始输出）

```
PROD_COUNT=284  WORK_COUNT=286  PROD_ONLY=0  WORK_ONLY=2
WORK_ONLY_PATHS = PRODUCTION_BRIDGE_SHA256.csv, PRODUCTION_SERVER_SHA256.csv
SHARED_HASH_DIFFERENCES=0
WORKCOPY_ROWS=286  MATCHING_NOW=71  MISMATCH_COUNT=215
```

关键差异（CSV 记录 → 当前文件）：

```
bridge/bridge.py       CSV 98558 B  942b7ebf…e933e60  → NOW 170314 B f0a07dce…2bfd5c2bd
bridge/task_engine.py  CSV ec36df26…0096f            → NOW c46bc4fd…7ae8c4f
server/app.py          CSV 6337 B  52eeb09f…f870c63  → NOW 6521 B 04030a2a…a265e
bb8_memory.py          NOW 17616 B 32bbd894…8257bf
```

结论：生产基线 CSV 与工作副本 CSV 在 284 个共享路径上完全一致；但当前磁盘仅 71/286 与工作副本 CSV 相符，215 项已漂移。**不能把 CSV 当作当前部署状态的证明**。

## 4. 固件候选目录与补丁（`G:\chatgpt\esp32-小机器人`，按通配路径访问）

目录（6 个）：

| 候选 | 文件数 | 最后修改 | 备注 |
|---|---|---|---|
| `BB8-18717-重新刷写-2026-11-27` | 16 | 11-27 09:47 | 刷写相关 |
| `BB8-R7-唤醒词配置修复-2026-11-26` | 90 | 11-26 17:25 | 含 6 个增量 patch；多次启动/服务阻断 |
| `BB8-安全锁排查-2026-11-27` | 12 | 11-27 10:23 | 安全锁排查 |
| `BB8-安全修复R7-隔离构建证据-2026-11-26` | 29 | 11-26 10:52 | 隔离构建；`git-diff-tracked.patch` |
| `BB8-功能1-Brain核心入口实施准备-2026-11-25` | 8 | 11-25 23:20 | 实施准备 |
| `BB8-架构事实核验-2026-11-25` | 6 | 11-25 22:05 | 架构核验 |

补丁/差异共 41 件，包括 R1–R7 的 `bb8_board.cc` / `bb8_motor.h` / `config.h` / `mcp_server.*` 逐轮 patch、`BB8-G2v3*.diff`、TaskEngine P0P1 各轮 diff、WebSocket 重连 diff、唤醒词修复 patch 等。完整文件名与字节数见 `06-RAW-EVIDENCE-INDEX.md`（由构建/证据审计补充）。

## 5. 明确“未通过/停止”的证据（必须纳入候选，不得宣称通过）

```
G:\bb8-real-env-test\evidence\FINAL_REPORT.md:23-24
| C3 任务拆解 | 失败（连续 2 次，已停止） | ... error.exit_code=-99 ... 判定时刻仍 running，任务后来被标记 succeeded 且带 error |
| C4 连续技能调度 | 失败（连续 2 次，已停止） | ... 第二个标记 BB8-SKILL-TWO 从未出现 ... |

G:\bb8-real-env-test\evidence\FINAL_REPORT.md:40-44
## 未修复断点（3 轮修复上限，按规则停止）
2. 任务引擎假成功：error 含 exit_code=-99 ... 但状态被写成 succeeded ... 本轮未改。
3. 多步编排不等待 ... 本轮未改。
4. 真实技能写笔记不稳定 ... 本轮未改。

G:\bb8-real-env-test\evidence\ROUND4_FINAL_REPORT.md:13,47,64,71
T6 专项复测脚本两次因夹具时序失败，已按“同一场景连续失败 2 次即停”规则停止 ... 它不是产品代码回归失败。
... 若按字面理解“连续两次失败即停”，这里如实披露本轮继续到了第 3 轮。
补充 T6 独立用例后连续两次失败，按规则停止该场景，未做第 3 次尝试 ...

G:\bb8-real-env-test\evidence\PRIVACY_REMOTE_REFS_CLEANUP_REPORT.md:3,225
状态：BLOCKED（按停止条件中止，未执行任何破坏性远端操作）
... main 存在 3 处命中，且旧污染分支仍在远端可见 ...

G:\bb8-real-env-test\evidence\BB8_PRIVACY_RISK_CLASSIFICATION.md:3
状态：BLOCKED（发现真实个人隐私，按停止条件未执行任何撤销、删除、改写或远端变更）

G:\bb8-autonomous-planning\evidence\autonomous-acceptance-accept_prod_r16\FAILURE_NOTE.md:5-7,47,54
R16 生产六场景结果：5/6 通过。未通过场景：L6-real-success-determination。
按任务停止条件：保存失败证据并停止，未继续重试 ... 未 commit / 未 push、未合并 main。
... 没有可用的真实 stdout 证明 files were not written，真实 review 工具据此拒绝完成。

G:\bb8-autonomous-planning\evidence\autonomous-acceptance-accept_r17_l6\VALIDATION_REPORT.md:3,5
分支：fix/autonomous-planning-acceptance（HEAD e946cbc...，未提交、未推送、未合并）
结论：通过。专项单测 25/25，隔离真实生产 L6 1/1，文件系统审计 clean，review 接受完成，证据脱敏无违规。

G:\bb8-autonomous-planning\evidence\autonomous-acceptance-accept_r18_l6\VALIDATION_REPORT.md:3
all_checks_passed=true

G:\bb8-autonomous-planning\evidence\R1_DEPLOYMENT_ROLLBACK_PLAN.md:11-12
密钥明确 BLOCKED（三路密钥无生产注入配置）；实例确认 BLOCKED（两个 bridge 实例 8900/8910 目标端口与启动来源未最终确认）

G:\bb8-autonomous-planning\evidence\R1_KEY_INJECTION_AUDIT.md:42
因此：R1 不执行任何密钥移除/轮换/迁移，部署门禁维持 BLOCKED。

G:\bb8-autonomous-planning\evidence\R1_DELIVERY_REPORT.md:145
部署仍 BLOCKED：密钥注入未明确、bridge 实例归属未最终确认、真人声学验收未执行。等待独立复审通过后，由获批人员在维护窗口内按 R1_DEPLOYMENT_ROLLBACK_PLAN.md 执行。

G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\14-service-start-blocked-report-2026-11-26.md:4
结论：服务部分启动但安全测试入口未就绪，按硬性限制立即停止。未执行 GET/POST、未调用 MCP、未执行任何电机动作。等待独立验收。

...\13-service-restart-blocked-report-2026-11-26.md:4
结论：服务重启失败，按硬性限制立即停止 ... 等待 ChatGPT 验收。

...\28-startup-device-not-ready-report-2026-11-26.md:4
结论：服务启动成功，但设备未在观察窗内重连，MCP ready 无法确认。按规则立即停止测试流程 ...
```

## 6. 候选整合原则（供审核）

1. 所有上述分支、工作树修改、未跟踪文件、备份目录一律保留为候选；不得因为未验收而删除。
2. 服务端最近候选按 SHA `e946cbc` + 工作树 4 项修改 + 1714 未跟踪证据为“最新未提交候选”；`BB8_PLANNING_R19_PRE_DEPLOY_20261130_082058` 为其磁盘快照候选。
3. 语音安全 P0 分支链（8197bbb → 4e9b98b）与自主规划/记忆链属不同分叉，合并需人工审核，本次不执行。
4. R16 失败记录、R17/R18 通过记录、R1 部署 BLOCKED 记录必须同时提交审核，不可只取“通过”部分。
