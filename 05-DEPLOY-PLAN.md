# BB-8 待审核部署方案与回滚方案（**未执行**）

生成时间：2026-11-30  
状态：**PROPOSED / BLOCKED PENDING CHATGPT INDEPENDENT REVIEW**

本文件只描述审核通过后的候选流程。本次盘点没有执行以下任何动作：

- 没有刷写固件、没有串口写操作、没有电机/运动命令、没有解除安全锁。
- 没有改源码、没有改 main、没有 git commit/push/merge/checkout/reset/stash 变更。
- 没有重启服务、没有改生产配置、没有写生产 DB。
- 没有把任何候选标为“通过”。

---

## 1. 当前部署门禁结论

**部署门禁：BLOCKED。** 原因如下，任一未解除都不得进入实际部署：

1. **R19 最新真实生产验收失败**  
   - `G:\bb8-autonomous-planning\evidence\LIVE_R19_AFTER_FIX_RAW.txt`：`passed: 0`，`pass=False`
   - `G:\bb8-autonomous-planning\evidence\LIVE_R19_NONCE_FIX_RAW.txt`：同样失败
   - `G:\bb8-autonomous-planning\evidence\REPORT.json:1747`：`pass=false`
2. **旧 Task Engine 有假成功证据**  
   - `G:\bb8-real-env-test\evidence\FINAL_REPORT.md:23`：`exit_code=-99` 却写为 `succeeded`
3. **真实环境 run1–run4 未全通过**  
   - run1 1/7（严格 0/7）、run2 5/7、run3 2/7、run4 3/7
4. **摄像头外部链路失败**  
   - `192.168.1.9`、`192.168.4.1`、`192.168.1.5` 全部超时；run4 真实帧 0 字节
5. **电机/急停/IMPACT 无物理验收**  
   - `WAKEWORD_TEST_RESULT.md:50-55` 明确未执行电机/头部/estop/故障注入测试
6. **没有硬件安全互锁证据**  
   - 配置/守护脚本中 `estop|interlock|emergency stop|safety lock|安全锁` 搜索 0 命中
7. **硬编码密钥风险**  
   - `start_openmuse.ps1:15,21`、`start_bridge.ps1:12` 存在硬编码密钥字面量（证据中已脱敏）
8. **交付 ZIP/清单不一致**  
   - README 声明 ZIP SHA 与实测不符；解压清单 14 项中 3 项哈希不匹配
9. **隐私清理 BLOCKED**  
   - `G:\bb8-real-env-test\evidence\PRIVACY_REMOTE_REFS_CLEANUP_REPORT.md:3,225`
   - `G:\bb8-real-env-test\evidence\BB8_PRIVACY_RISK_CLASSIFICATION.md:3`

---

## 2. 当前候选选择（供审核，不代表批准）

### 2.1 固件

- **当前已部署且证据最强**：`18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79`
  - 两次刷写 `FLASH_EXIT=0`
  - 启动/WiFi/WakeNet 证据存在
  - 唤醒用户实测 5/5
  - 但无物理电机/急停验收
- **不推荐新刷写**：本次没有发现比 18717 更适合审核通过的固件候选。
  - R7 隔离重建 `5148A007...` 有 `CONFIG_WAKE_WORD_DISABLED=y`，未部署。
  - g2v3c freeze `A19BDDD6...` 早于 R7/18717，且明确未执行网络/功能测试。
  - 原 R7 目标 `35303B6A...AB96E59` 未在现有二进制中核验到。

### 2.2 服务端 / Bridge

- 当前部署镜像与工作树候选一致（semantic_router 仅 CRLF/LF 差异）：
  - `bridge.py` `F0A07DCE8A7D259AF4B3CCC16D09CF0D3FF72B321F1F0A02153B1702BFD5C2BD`
  - `task_engine.py` `C46BC4FD6ABE41050162A7F156B46E839596E0AEC01B3DBF4AD8F4A0A7AE8C4F`
  - `planner.py` `FDC1ABE8FF3224B27ED48B9758EB4204C61E9CCEBA12A647519A014A0897E488`
  - `fs_audit.py` `03EB1D5EDFD00DB45FEB85BD95B9D9B29C03DE4648D5927076A88109E4350554`
- **不得宣称 R19 通过**：单测/隔离/哈希一致性通过，但 live 验收失败。
- 审核应把 R16 失败、R17/R18 局部通过、R18 保留失败单测、R19 live 失败作为同一候选包整体审阅。

---

## 3. 审核后候选部署流程（仅计划，未执行）

### 3.1 前置门禁

必须由 ChatGPT 独立审核明确：

- 指定固件候选（或明确维持当前固件不刷写）。
- 指定服务端候选 SHA。
- 确认是否允许处理硬编码密钥（建议改为环境变量/密钥文件，不在本次自动执行）。
- 确认是否允许维护窗口重启服务。
- 明确禁止任何物理运动测试，除非另行单独授权。

### 3.2 冻结与复核

1. 对本审核包计算 SHA-256，生成 `PACKAGE_SHA256.csv`。
2. 对 `04-VERSION-MANIFEST.csv` 中 `DEPLOYED_MIRROR_UNCOMMITTED` 项重新计算当前文件哈希。
3. 验证服务端候选哈希与部署目录一致：
   - `G:\bb8-autonomous-planning\bridge\*.py`
   - `G:\openmuse\xiaozhi-server\bridge\*.py`
4. 验证固件 BIN 哈希：
   - `G:\chatgpt\esp32-小机器人\BB8-R7-唤醒词配置修复-2026-11-26\flash-staging\xiaozhi.bin`
5. 复核 ZIP 不一致项，决定是修复清单还是重新生成脱敏包。

### 3.3 回滚预备（必须先完成）

在审核批准后的维护窗口开始时，先创建新的回滚目录，例如：

```text
G:\bb8-deploy-pending-review-20261130\ROLLBACK_<timestamp>\
  bridge\
  server\
  config\
  db\
  evidence\
  ROLLBACK_MANIFEST.csv
```

需备份：

- `G:\openmuse\xiaozhi-server\bridge\bridge.py`
- `G:\openmuse\xiaozhi-server\bridge\task_engine.py`
- `G:\openmuse\xiaozhi-server\bridge\planner.py`
- `G:\openmuse\xiaozhi-server\bridge\semantic_router.py`
- `G:\openmuse\xiaozhi-server\bridge\fs_audit.py`
- `G:\openmuse\xiaozhi-server\bridge\hermes_direct.py`
- `G:\openmuse\xiaozhi-server\bridge\no_write_isolation.py`
- `G:\openmuse\xiaozhi-server\bridge\no_write_launcher.py`
- `G:\openmuse\xiaozhi-server\bridge\tasks.db`
- 相关 `.config.yaml` / `config.toml` / 启动脚本（密钥值不得写入报告）
- 当前 `G:\robot24\guard\state.json` 与 guard 日志快照

并生成 `ROLLBACK_MANIFEST.csv`：路径、字节数、SHA-256、备份时间、恢复命令。

### 3.4 服务端部署步骤（审核通过后由授权人执行）

1. 停止或暂停受影响的 bridge/服务，记录 PID 与端口。
2. 用回滚目录中的备份完成可恢复性校验。
3. 按审核指定候选复制文件到 `G:\openmuse\xiaozhi-server\bridge\`。
4. 校验复制后 SHA-256 与 `04-VERSION-MANIFEST.csv` 一致。
5. 密钥处理：只使用环境变量或受保护 token 文件；不得把密钥写入新报告。
6. 先在隔离端口 `127.0.0.1:8910` 与独立 DB（如 `_isolated\tasks.db`）启动只读健康检查。
7. 只允许非运动验证：
   - `/health`
   - `/tasks/health`
   - 工具 schema 存在
   - outbox/review 路由存在
   - `physical_tool_leak` 必须为空
   - `fs_audit=clean`
8. 不得执行：
   - `self.motor.*`
   - `self.head.*`
   - `self.nav.*`
   - estop/解锁/故障注入
   - 真实摄像头动作指令
9. 若隔离验证通过且审核明确批准，再切换生产 `8900` 服务；否则保持原状。
10. 记录部署日志、哈希、PID、端口、健康检查结果，写入审核证据目录。

### 3.5 固件部署步骤

**当前建议：不刷写，维持 18717。**

若审核明确要求刷写，仅允许使用审核指定的 BIN，且必须：

1. 先验证 BIN SHA-256 与本清单一致。
2. 记录当前设备指纹（BIN hash、分区、MAC、ClientID）并保存到证据目录。
3. 确认有可读回/验签流程。
4. 禁止 erase、禁止自动重试、禁止任何 motor command。
5. 刷写后仅做启动/WiFi/WakeNet/状态读取类只读验证。
6. 不执行电机/头部/急停物理测试，除非单独授权。

本次盘点未执行上述任何步骤。

---

## 4. 回滚方案

### 4.1 回滚触发条件

出现任一情况立即停止部署并回滚：

- `/health` 或 `/tasks/health` 失败。
- 部署后哈希与审核指定候选不一致。
- `physical_tool_leak` 非空。
- 视觉轮次出现设备运动工具泄漏。
- outbox 注入日志缺失但报告声称通过。
- `fs_audit != clean`。
- guard 连续重启或 `CIRCUIT_OPEN`。
- 出现任何未经授权的电机/头部/estop 动作迹象。
- 隐私标记/密钥扫描出现新违规。

### 4.2 服务端回滚

1. 停止受影响 bridge/服务（仅授权维护窗口内）。
2. 从 `ROLLBACK_<timestamp>\bridge\` 恢复原始文件。
3. 从 `ROLLBACK_<timestamp>\db\` 恢复 `tasks.db`。
4. 从 `ROLLBACK_<timestamp>\config\` 恢复配置；密钥值不写报告。
5. 校验恢复后哈希与 `ROLLBACK_MANIFEST.csv` 一致。
6. 重启服务，确认 `8000/8003/8890/8900` 状态恢复。
7. 保存回滚日志和哈希到证据目录。

### 4.3 固件回滚

若完成过刷写且需回滚：

1. 使用审核指定的 known-good BIN。
2. 当前 evidence 中 known-good 优先级：
   - 第一优先：`18717EDF34DDA5EB8CA0F2DB82DAB17AB579183F501ADD3EC59D59CF82CABF79`（当前已部署）
   - 历史冻结：`A19BDDD6AC2F193D454A75656CE417DEB434581425DAAA4CE856E51D3F193321`（g2v3c，早于 R7，无功能测试）
3. 刷写前后都记录分区、BIN hash、MAC、ClientID。
4. 禁止 erase、禁止电机命令、禁止解除安全锁。
5. 回滚后只做启动/连接只读验证。

### 4.4 Git 回滚边界

- 本次审核包不依赖 git checkout 部署。
- 不得修改 `main`。
- 不得 push / merge / reset / force checkout。
- 规划工作树的 4 项修改与 1714 项未跟踪文件必须原样保留。

---

## 5. 建议审核结论模板

审核人可在下面勾选：

```text
[ ] 仅接受盘点证据，不部署、不刷写。
[ ] 接受固件维持 18717，不刷写新固件。
[ ] 接受服务端候选文件哈希：__________
[ ] 接受在隔离端口 8910 做非运动验证。
[ ] 接受维护窗口切换生产 8900。
[ ] 拒绝 R19 作为已验收版本。
[ ] 要求先修复 ZIP/清单不一致。
[ ] 要求先处理硬编码密钥。
[ ] 要求先完成电机/急停物理验收。
[ ] 其他：__________
```

在未勾选并签字/明确授权前，本包只作为证据材料。
