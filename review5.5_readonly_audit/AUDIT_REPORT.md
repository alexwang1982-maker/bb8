# Review5.5 最终只读证据核查报告

> 审查对象：`G:\BB8\tmp\review5.5_review_package.zip` 及其解压目录（目标提交 `3305d716ee5a88b689e84ad5c5292078b6ce2c76`，前序 `ea7f85e081211c37dbd1979015a6868ca74da12c`）。
> 审查方式：只读；未修改任何源文档/代码/配置/固件/生产 Bridge；未启动 P1/P2；未连接摄像头；未执行真机测试；未创建 Review5.6；未提交/push/建 PR。
> 证据文件：`G:\BB8\tmp\review5.5_readonly_audit\`（原始命令输出、原文行号摘录、哈希校验）。
> 所有引用的 `REVIEW5_*.md` 若未写绝对路径，均指审查包内同名文件（内容已与目标提交 blob 校验一致）。行号为该文件当前版本行号。

---

## 0. 基线与材料完整性

### 0.1 基线核对（原始输出见 `01_baseline.txt`）

- 本地分支 `review5.5`，HEAD `3305d716ee5a88b689e84ad5c5292078b6ce2c76`，工作树 clean。
- 前序基线 `ea7f85e081211c37dbd1979015a6868ca74da12c` 存在。
- 远端 `p2-latest-frame` = `3305d716ee5a88b689e84ad5c5292078b6ce2c76`。
- ZIP：`G:\BB8\tmp\review5.5_review_package.zip`，146,050B，SHA-256 `0eb4118d328862a45543e04ed96bf349e84d0c011de9b28208a67246c21c00a8`。

### 0.2 包内文件校验（原始输出见 `02_package_hash_verify.txt`、`03_package_files.txt`）

- `PACKAGE_SHA256.txt` 逐项验证：12 OK / 0 BAD。
- 7 个导出文档的 Git blob 与目标提交逐一匹配（`VALIDATION.txt`）：全部 `match=True`。
- 新/旧 diff：新 `review5.5_full.diff`（53,361B，UTF-8/LF，SHA-256 `1deea719…`）与旧 `review5.5_full.existing.diff`（62,242B，UTF-16LE/CRLF，SHA-256 `7d1b200f…`）字节不同，但文本规范化后相同；两份均保留，未覆盖。

### 0.3 测试证据检查（原始输出见 `06_test_evidence_scan.txt`）

- 包内**没有任何 Windows 原始测试输出/日志**（无 MEASURE、无 unittest/pytest 运行输出、无 Windows API 实测记录）；只有文档中的测试计划表。
- 因此本文中所有 W/O/R 测试编号均为**计划项**，不构成通过证据；凡涉及运行时行为，一律属于“尚未实测/无证据”，不得写成已验证。

---

## ① 已闭环事项（设计逻辑层面；运行时证据仍缺）

> “闭环”仅指文档逻辑上已给出明确处理规则，不代表 Windows 实测通过；对应测试均未执行。

### C1. 跨进程故障状态不再依赖 Bridge 进程内变量

- 原文：`REVIEW5_5…md` §0 行 11–13；§3.1 行 61–83；§3.4 行 111–117；§4.1 行 123–143。
- 关键规定：故障标记 `G:\BB8\data\vision\CAMERA_FAULT` 存在即故障；`O_CREAT|O_EXCL` 原子创建；内容仅诊断；跨进程/跨重启持久；不依赖 CameraGate 或已 abandoned 的 Mutex 保护（行 12、167）。
- 触发条件：Bridge 或 P1 遇到 `WAIT_ABANDONED`；或任一进程在取得 gate 后读取故障标记。
- 处理路径：写入/读取文件标记；P1/Bridge 均可读；不依赖 `gate_degraded` 进程内变量。
- 后续章节：§4.1/§4.2/§6 未推翻；Review5.4 顶部及 §14 已声明 `gate_degraded` 被 Review5.5 取代（`REVIEW5_4…md` 行 7、321–326）。
- 测试：O15/O16/O21/O25、W23/W28（计划）；实际证据：无。
- 结论：**设计闭环（正常文件系统路径）；证据待测**。

### C2. `WAIT_ABANDONED` 先持久化故障标记，再决定是否释放 gate

- 原文：`REVIEW5_5…md` §4.1 行 123–143；E35/E36 行 278–279；异常路径 E36 明确“不释放 gate”。
- 触发条件：P1 启动或 Bridge `/capture` 等待 CameraGate 返回 `WAIT_ABANDONED`（行 126）。
- 处理路径：持 gate 创建/确认标记；成功则释放 gate、本次操作失败；失败/无法确认则不释放 gate、不访问相机、terminal fail-closed（行 130–138）。
- 后续章节：§4.3 行 172–173 规定“只有 CLEAR 或 FAULT（已持久）才允许释放”；§13 行 375–378 承认存储不可用时跨重启未解决。
- 测试：O19、W24（计划）；实际证据：无。
- 结论：**正常持久化路径闭环；持久化失败路径见 ② D1**。

### C3. 每次取得 CameraGate 后、相机操作前重读故障标记；P1 重连也覆盖

- 原文：`REVIEW5_5…md` §4.2 行 149–167；行 160 明确“P1 启动连接前、P1 重连每次 `_connect` 前、Bridge 每个 `/capture` 请求前”；行 173 明确 P1 正常运行不持 gate，后续重连每次拿 gate 并重新检查。
- 触发条件：P1 首次连接、P1 断流重连、Bridge 任意 `/capture`、vision_watch/face 每次取帧。
- 处理路径：CLEAR（父目录可访问+标记明确不存在）→ 允许；FAULT→拒绝并释放（已知故障）；UNKNOWN→拒绝且不释放 gate。
- 后续章节：§4.3 行 172–173；§8 行 265–268；未发现后续推翻。
- 测试：O18/O20/O25、W27（计划）；实际证据：无。
- 结论：**设计闭环；但“每次”依赖实现把所有入口都接到该检查，见 ② D6**。

### C4. Mutex 线程所有权、获取/释放顺序与 P1 失败清理顺序

- 原文：`REVIEW5_4…md` §4 行 99–126；§7 行 184–198；Review5.3 行 19（启动闸门）。
- 关键规定：P1 主线程完成 acquire/connect/release；Bridge 请求线程完成 acquire/`/capture`/release；禁止线程池/异步转交；闸门权限 `MUTEX_MODIFY_STATE|SYNCHRONIZE`；P1 启动失败清理顺序“状态/事件 → InstanceLock → gate”（行 184–198）。
- 触发条件：正常启动、启动失败、第二 P1 竞争、Bridge 多请求线程。
- 后续章节：`REVIEW5_5…md` 行 173/190/194 未推翻；Review5.5 顶部 §7 引用。
- 测试：W18/W21（计划）；实际证据：无。
- 结论：**文档闭环；线程级行为待实测**。

### C5. 故障态优先级与四状态矩阵

- 原文：`REVIEW5_5…md` §8 行 265–268；`REVIEW5_IMPLEMENTATION_PLAN…md` 行 538–543（Review5.5 摘要）。
- 关键规定：FAULT PERSISTED/FAULT_UNPERSISTED 优先于 P1/P2 四状态；故障态下 P1 不连流、Bridge 不 `/capture`、视觉失败。
- 后续章节：§8 行 267–268 恢复中/CLEAR；§9 E35–E51 行 278–293。
- 测试：O25（计划）；实际证据：无。
- 结论：**矩阵逻辑闭环；异常状态见 ② D1/D2/D7**。

### C6. PID 复用/进程存活判定沿用 Review5.3/5.4，未被 Review5.5 削弱

- 原文：`REVIEW5_4…md` 行 13–16、45–58；`REVIEW5_3…md` 行 17、61–68；`REVIEW5_5…md` 行 12/167（故障标记存在性与 PID 无关）。
- 关键规定：`GetProcessTimes` 仅身份匹配；`OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION|SYNCHRONIZE)`+`Wait(0)` 判存活；OpenProcess NULL 在 W8 前一律 UNKNOWN（Review5.4 行 48）。
- 后续章节：Review5.5 没有改写进程存活规则，仅以文件存在性判故障；无冲突。
- 测试：W8/W10/W19（计划）；实际证据：无。
- 结论：**跨文档一致；Windows 行为仍待实测**。

---

## ② 真实设计缺陷（含条件性必然失效路径）

> 分类说明：D1 是**触发条件明确的条件性必然失效**（持久存储不可用时，退出/重启后必失去故障状态）；D2–D7 是**文档未封闭/未强制/未覆盖的路径**，触发条件明确，但未被证明会在所有部署中发生，不能称为“已确认的运行时缺陷”。保守审查下，它们都应在实施前关闭或由用户明确接受。

### D1. `FAULT_UNPERSISTED` 与“故障不得因进程退出/重启自动清除”直接矛盾

- 原文：`REVIEW5_5…md` 行 138（创建失败“不退出/不释放；若线程/进程最终死亡，跨重启保证见 §6 未解决项”）；行 220–222（存储不可用时“不能保证进程死亡/重启后仍阻止”）；行 266（FAULT_UNPERSISTED “跨重启未解决”）；行 279（E36）；行 388（结论）。
- 触发条件：`WAIT_ABANDONED` 后故障标记创建失败/无法确认（权限、磁盘、IO、ACL），且持有 gate 的线程/进程最终退出（异常、被强杀、系统重启）。
- 完整失效路径：
  1. `WaitForSingleObject(CameraGate)` 返回 `WAIT_ABANDONED`（行 126）；
  2. 创建 `CAMERA_FAULT` 失败（行 128–138）；
  3. 不释放 gate，terminal fail-closed（行 138）；
  4. 线程/进程退出或系统重启：OS 关闭 gate 句柄；若无其他句柄，gate 对象销毁；**没有持久标记**；
  5. 新 P1/Bridge 创建新 gate、正常获得，读取故障标记：父目录可访问 + 文件不存在 → CLEAR（行 89–93）；
  6. 新进程连接摄像头/执行 `/capture`。
- 后续章节是否处理：§6 行 220–222、§13 行 375–378 只**承认**无法保证，未给出封闭方案；没有后续机制（文件/注册表/协调器）强制阻断第 5 步。
- 对应测试：O19/O20/O24/W24/W26/W28（计划）；**实际证据：无**。无测试能证明“进程退出/重启后仍 fail-closed”。
- 判定：**真实设计缺陷（条件性但确定性）**。在“持久存储不可用”这一明确触发条件下，要求 4（不得因退出/重启自动清除）必然被违反；不能以“已记录未解决”替代 fail-closed 保证。若要把该条件列为可接受限制，必须由用户明确降低安全要求并禁止宣称 unbounded fail-closed。

### D2. 恢复流程没有强制“恢复进程与 P1/Bridge 同 Session”，`Local\` gate 可能不是同一对象

- 原文：`REVIEW5_5…md` §5.1 行 188–196（仅写“恢复脚本持有 CameraGate”，未提 Session）；`REVIEW5_4…md` 行 66–83（`Local\` 三个对象受 Session 隔离；闸门本身无法跨 Session 检测；Session 不一致按部署错误 fail closed）。
- 触发条件：恢复脚本从另一个 Windows 登录 Session（RDP、管理员会话、服务会话）运行，而 P1/Bridge 在用户 Session；或恢复检查后另一个 Session 新起 P1/Bridge。
- 完整失效路径：
  1. 恢复脚本在 Session B 打开/创建 `Local\BB8CameraGate`，与 Session A 的 P1/Bridge gate 不是同一内核对象（Review5.4 行 66–68/82）；
  2. 恢复脚本在 Session B 检查“无 P1/Bridge 进程”（行 190）通过（或检查后新进程启动）；
  3. 删除 `CAMERA_FAULT`（行 196）；其持有的“gate”并不阻塞 Session A 的 P1/Bridge；
  4. Session A 的进程正常取得自己的 gate，读到 CLEAR（标记已删），连接摄像头/`/capture`。
- 后续章节是否处理：Review5.4 规定 P1/Bridge 必须同 Session（行 72–83），但 Review5.5 **恢复流程未继承/未记录恢复进程的 Session 核对**；无后续修订。
- 对应测试：W16/W17/W27/W29（计划），其中 W27 只写“进程/连接检查、gate 获取”，**没有恢复 Session 专项**；实际证据：无。
- 判定：**真实设计缺陷**。除非明确限定“恢复脚本必须与 P1/Bridge 同 Session 并在脚本中校验”，或改用 `Global\`+ACL（Review5.4 行 85–95，需另批），否则恢复删除窗口不安全。

### D3. 恢复删除后校验失败时，没有持久状态阻止新进程读成 CLEAR

- 原文：`REVIEW5_5…md` 行 196（删除 → `os.stat` 确认不存在 → 审计 → 释放 gate；任一步失败“标记保持/恢复失败”）；行 201（“删除后验证失败/无法确认不存在 → 按 UNKNOWN，禁止相机；若标记可能已删但无法确认，必须人工检查（不得自动放行）”）；O22/O23 行 315–316；W27 行 327。
- 触发条件：删除 `CAMERA_FAULT` 成功，但随后 `os.stat` 校验因权限/IO/瞬时错误失败；或恢复脚本在删除后、确认前异常退出并释放 gate。
- 完整失效路径：
  1. 恢复脚本删除标记（行 196）；
  2. 校验失败（行 201），设计说“按 UNKNOWN、禁止相机、人工检查”，但**没有写入任何持久“恢复未确认”状态**，也没有规定继续持有 gate；
  3. 恢复脚本按失败流程释放 gate 退出（行 200–201 未禁止释放；仅说“标记可能已删但无法确认”）；
  4. 新 P1/Bridge 正常取得 gate，读标记：父目录可访问、文件不存在 → CLEAR（行 89–93）；
  5. 新进程连接摄像头/`/capture`。
- 后续章节是否处理：E46（行 289）只覆盖“删除后、释放 gate 前崩溃 → gate abandoned → 下次重建故障”；**不覆盖“删除成功、校验失败、正常释放 gate”**；无后续机制。
- 对应测试：O22/O23/W27（计划）；无“删除后校验失败并正常释放”用例；实际证据：无。
- 判定：**真实设计缺陷**。需要在删除前建立独立的“恢复未确认”持久标记，或校验失败时保持 gate/进程 terminal（与 D1 同类）；当前文本只用“必须人工检查”无法阻止自动启动。

### D4. 恢复的“旧连接已关闭”只检查 `ESTABLISHED`，遗漏 CLOSE_WAIT/FIN_WAIT/SYN_SENT 等状态

- 原文：`REVIEW5_5…md` 行 192：仅 `Get-NetTCPConnection -RemoteAddress <cam_ip> -State Established` 为空；W27 行 327 只写“进程/连接检查”。
- 触发条件：旧 `/capture` 或 P1 流线程异常终止/对端关闭，连接处于 `CLOSE_WAIT`、`FIN_WAIT1/2`、`CLOSING`、`LAST_ACK` 或 `SYN_SENT`（尚未 ESTABLISHED）；恢复时没有 ESTABLISHED 记录。
- 完整失效路径：
  1. 旧请求线程死亡/对端关闭，socket 进入 CLOSE_WAIT/FIN_WAIT 等；
  2. 恢复按行 192 检查 ESTABLISHED → 为空，误判“旧连接已关闭”；
  3. 删除故障标记、释放 gate；
  4. 新进程访问摄像头，而旧 socket/摄像头会话可能未完全释放（行为依赖 TCP 栈/摄像头，未验证）。
- 后续章节是否处理：无；W27 没有状态矩阵；§6 行 222 只承认“摄像头侧资源不可枚举”，但本机 TCP 状态检查不足是另一个可检查项。
- 对应测试：W27（计划）；无 CLOSE_WAIT/FIN_WAIT 用例；实际证据：无。
- 判定：**真实设计缺陷/覆盖不足**。至少应覆盖所有非终态 TCP 状态（或明确等待到仅 TIME_WAIT/CLOSED），并记录未确认项。

### D5. 恢复的 P1 进程身份匹配未定义，可能漏掉 `python run_observer.py` 启动形式

- 原文：`REVIEW5_5…md` 行 190：“无 `observer.run_observer` 进程（按命令行/可执行路径身份校验，不只 PID）”；`REVIEW5_IMPLEMENTATION_PLAN…md` 行 182 使用“命令行含 `observer.run_observer`”；`G:\BB8\vision\observer\run_observer.py` 行 4–8 明确支持 `python run_observer.py`；`G:\BB8\vision\start_observer.ps1` 行 49–50 使用 `-m observer.run_observer`。
- 触发条件：P1 通过直接脚本路径启动（`python run_observer.py`），命令行不含 `observer.run_observer`；或通过其他兼容入口启动。
- 完整失效路径：
  1. 恢复按“命令行含 observer.run_observer”检查 → 直接脚本启动的 P1 不被识别；
  2. 若该 P1 尚未建立 TCP 流（启动窗口），行 192 的 ESTABLISHED 检查也为空；
  3. 恢复删除标记、释放 gate；
  4. 该 P1 继续启动/连接摄像头，绕过故障锁存。
- 后续章节是否处理：Review5.5 只写“按命令行/可执行路径身份校验”，**没有给出精确匹配规则/覆盖所有支持启动形式**；无后续修订。
- 对应测试：W27（计划），没有“直接脚本启动 P1”的身份矩阵；实际证据：无。
- 判定：**真实设计缺陷/未闭环**。必须固定唯一启动入口，或身份匹配同时覆盖 `run_observer.py`/`observer.run_observer`，并加入测试。

### D6. 故障检查/闸门没有封装进唯一的相机原语，依赖调用点纪律

- 原文：`REVIEW5_5…md` 行 160（“每次”包括 P1 连接/重连、Bridge `/capture`、vision_watch/face）；`REVIEW5_4…md` 行 114–118（Bridge 所有 `/capture` 路径必须走 gate）；但生产 `capture_image()` 本身（`G:\openmuse\xiaozhi-server\bridge\bridge.py:2888-2922`）没有 gate/fault 参数或强制检查；计划修改只是替换现有 4 个调用点（`REVIEW5_IMPLEMENTATION_PLAN…md` 行 280 等）。
- 触发条件：任何现有/未来代码直接调用 `capture_image()`（包括测试、脚本、插件、异常回退路径），或 P1 `_connect()` 被非受控路径调用。
- 完整失效路径：绕过 `_acquire_vision_frame`/gate 包装 → 直接 `/capture` 或 `_connect` → 未读故障标记 → 故障状态下访问摄像头。
- 后续章节是否处理：Review5.5 只要求“每次”，没有要求把检查放进 `capture_image()`/`_connect()` 本身，也没有运行期断言；无后续修订。
- 对应测试：O25/W27（计划）仅检查当前入口，不能证明未来/异常调用；实际证据：无。
- 判定：**真实机制缺口**。设计应在唯一 camera primitive 内部强制 gate+故障检查（或 assert 调用者持锁），否则“任何一方都无法在故障状态未知时访问摄像头”的证明依赖人工纪律。

### D7. 故障标记不会终止已建立的 P1 流；旧连接语义未定义

- 原文：`REVIEW5_5…md` 行 51（P1 持锁线程终止而进程存活时“旧 P1 流是否关闭未确认”）；行 160/173（P1 仅在启动/重连前检查；运行中不持 gate）；行 190–192（恢复要求 P1 停止、检查 TCP）。
- 触发条件：P1 主线程/持锁线程异常终止但进程仍有其他线程/流 socket 存活；或 P1 正在运行时另一路径设置故障标记。
- 完整失效路径：故障标记写入 → P1 现有流不被主动关闭（无 kill/close 机制）→ 摄像头持续传输；Bridge/P2 不新建连接，但“故障状态下无摄像头访问”不成立；恢复检查到 ESTABLISHED 会拒绝清除（安全侧），但故障期间仍有旧流量。
- 后续章节是否处理：§5 恢复要求停止 P1，但没有定义故障态下“现有流是否必须关闭/如何强制关闭”；R19/W24 未覆盖“现有流继续”的断言。
- 对应测试：W24/R19（计划）；实际证据：无。
- 判定：**未封闭/语义未定**。若安全目标是“故障后零摄像头访问”，这是缺陷；若仅要求“禁止新访问”，应明确写成已知限制并禁止宣称零访问。

---

## ③ 尚待实测事项（全部无实际证据）

> 审查包无任何 Windows 原始测试输出（`06_test_evidence_scan.txt`）；以下均为计划，不得视为通过。

1. **W23/W30**：`O_CREAT|O_EXCL` 并发原子性、`EEXIST`、只读属性、ACL 拒绝/允许删除、权限拒绝；未实测。
2. **W24/W19**：真实 `WAIT_ABANDONED`（线程终止但进程存活/进程强杀）；P1/Bridge 同线程释放；terminal hold；未实测。
3. **W25/W26**：文件写入中断（空/半写）、磁盘/目录不可用、父目录 stat、读取 PermissionError/IO；未实测。
4. **W27**：恢复脚本进程/连接检查、gate 获取（含 WAIT_ABANDONED 拒绝）、删除/验证/审计；**未覆盖 D3/D4/D5 的专项场景**；未实测。
5. **W28**：进程重启/系统重启后标记持久、启动拒绝相机、恢复后允许；未实测。
6. **W29**：恢复与新 P1/Bridge 竞争；未实测。
7. **W1–W22（Review5.1–5.4）**：Boot ID、Session/ACL、线程所有权、OpenProcess 错误码、Wait 进程存活、单快照、os.replace 等；未实测。
8. **O15–O25**：离线 mock 仅验证逻辑分支；不能替代真实 Windows API；未执行。
9. **R19 及 R1–R18**：真机/电源门禁；未执行（且电源门禁未过，禁止执行）。
10. **缺失的测试设计**：恢复 Session 不一致（D2）、删除后校验失败并正常释放（D3）、CLOSE_WAIT/FIN_WAIT/SYN_SENT（D4）、P1 直接脚本启动身份（D5）、`capture_image` 绕过 gate 的强制检查（D6）、P1 现有流在故障态下是否继续（D7）。这些缺口即使执行现有 W/O 矩阵也覆盖不到。

---

## ④ 可接受的已知限制（仅限已被文档明确披露的部分）

1. **同权限外部进程可删除标记/改 ACL**：`REVIEW5_5…md` 行 100–105、221 明确信任边界；软件无法阻止；若用户接受，可作为部署限制，但不能宣称绝对 fail-closed。
2. **摄像头侧内部连接/资源不可枚举**：行 222；恢复只能验证本机进程与活动 TCP，不能证明摄像头端完全释放。
3. **故障标记是 G: 单点**：行 212、220；磁盘损坏/目录清理可能丢失状态；文档已列为未解决/单点。
4. **恢复需要人工确认、故障跨重启保留**：行 20、117、195；属于设计意图。
5. **`Local\` 要求 P1/Bridge 同 Session**：`REVIEW5_4…md` 行 72–83；若严格实施，可作为部署限制；但恢复流程未继承（D2），不能算已闭环。
6. **P1 正常运行不持 gate**：`REVIEW5_5…md` 行 173；故障标记是“新访问门禁”，不是已建立流的 kill switch；若接受“禁止新访问”而非“零流量”，可作为已知限制（但需在文档明确，当前未明确，见 D7）。
7. **Bridge 请求线程 terminal 长期持有 gate**：行 138；需要人工处理/进程终止；其跨重启后果与 D1 相同，不能作为通过依据。

---

## ⑤ 是否具备进入代码实施的条件及理由

**不具备进入代码实施的条件。**

理由（阻断项）：

1. **D1（阻断）**：`FAULT_UNPERSISTED` 在持久化存储不可用且进程退出/重启时无法保持故障状态，直接违反“故障状态不得因进程退出或重启自动清除”的要求；文档只承认未解决，未提供封闭机制。不能带着这个缺口进入实现并宣称 fail-closed。
2. **D2（阻断）**：恢复流程未强制恢复进程与 P1/Bridge 同 Session；`Local\` gate 不是跨 Session 全局对象，恢复可能在 gate 不共享的情况下删除标记并放行其他 Session 的进程。
3. **D3（阻断）**：删除标记后校验失败时没有持久“恢复未确认”状态，也没有规定必须继续持有 gate；新进程可读成 CLEAR 并访问摄像头。
4. **D4（阻断）**：恢复只检查 ESTABLISHED，无法证明 CLOSE_WAIT/FIN_WAIT/SYN_SENT 等旧连接已关闭，可能提前清除故障。
5. **D5（阻断）**：P1 身份匹配未覆盖 `python run_observer.py` 等受支持启动形式，恢复可能漏掉仍在启动/运行的 P1。
6. **D6（阻断）**：故障检查依赖调用点纪律，`capture_image()`/`_connect()` 本身没有强制 gate+故障检查；无法从机制上证明“任何一方都无法在故障未知时访问摄像头”。
7. **D7（需定义）**：故障标记不终止已建立 P1 流；若安全目标包含“故障后零摄像头访问”，当前设计不成立；若只要求禁止新访问，必须在文档中明确降级语义并加入对应测试/验收。
8. **证据缺口**：所有 Windows API 测试（W23–W30、W1–W22）和真机测试均未执行，包内无原始输出；测试矩阵也不能覆盖 D2–D7 的关键场景。没有实测证据不能批准实施。

**结论**：Review5.5 在“正常文件系统 + 同 Session + 无并发恢复异常”的理想路径上逻辑较完整，但存在上述条件性必然失效路径与恢复/证据缺口；必须先修订设计（不新增架构，只补齐语义与测试）并取得 Windows 真实 API 证据，才可能进入实施审查。当前不得进入代码实施，P1/P2 继续保持关闭。

---

## 附：审查证据文件

- `01_baseline.txt`：本地/远端基线、ZIP 哈希
- `02_package_hash_verify.txt`：`PACKAGE_SHA256.txt` 逐项校验
- `03_package_files.txt`：包内文件清单
- `04_document_evidence.txt`：本报告引用段落的原文行号摘录（来自审查包）
- `05_source_evidence.txt`：P1 启动形式/快门/源码行号摘录
- `06_test_evidence_scan.txt`：测试原始输出存在性扫描（结论：无）
- `AUDIT_SHA256.txt`：本报告与证据文件的 SHA-256（生成后附）
