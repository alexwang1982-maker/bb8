# BB-8 P1 只读视觉观察器（0.1.1-p1）

> 状态：代码 + 配置 + 日志 + 离线测试已交付；**真机验收未做**（摄像头 `192.168.1.8` 与主控同时掉线，供电未验收）。
> 默认 `enabled=false`：用任何方式启动都不会连摄像头。
> 2026-12-16 完成 P1-fix1：修复审查报告的 D1–D7 七个缺陷，见 §9。

---

## 1. 边界（P1 只做这些）

做：
- 独占 `http://192.168.1.8:81/stream` 这一条 MJPEG 流（摄像头只允许 1 个流客户端）
- 有界环形帧缓冲 + 帧到达时间戳 + 帧龄
- 32×24 块级帧差变化检测（不识别物体，只报"哪里变了"）
- 事件去重 / 节流 / 总量上限，写 `events.jsonl` + 证据 JPG
- 看门狗：卡流超时、断线退避重连、连续失败到上限就退出

不做（硬约束，代码里没有对应调用）：
- 不调 Qwen / SiliconFlow / 任何 VL 模型
- 不调摄像头 `/capture`（避免与 bridge 抢那唯一的流/连接）
- 不触发语音、TTS、舵机、电机、任何设备工具
- 不修改、不读取 bridge 运行时状态；不改 `.config.yaml`
- 不自动随开机/服务启动

---

## 2. 文件清单

| 文件 | 作用 |
|---|---|
| `observer/__init__.py` | 版本号、包说明 |
| `observer/config.py` | 配置加载 + 全字段范围校验 + 环境变量覆盖 |
| `observer/config.json` | 默认配置（`enabled=false`） |
| `observer/frames.py` | `Frame` 模型、帧数/字节双上限环形缓冲 |
| `observer/imaging.py` | JPEG→灰度→32×24 块均值（cv2 优先，PIL 兜底，都没有就报错退出） |
| `observer/mjpeg.py` | MJPEG 客户端：HTTP 头解析 + 按 marker/段长遍历找真 EOI + stall 墙钟 + 超大帧保护 |
| `observer/detector.py` | 变化检测：块差、归一化 bbox、边沿触发 + 静默重臂 + 有界场景重基 |
| `observer/events.py` | 事件写盘、时间/区域去重（两条独立时钟）、每分钟限流、总量上限、证据双上限清理 |
| `observer/instance.py` | 单实例双保险：Windows 命名互斥体 + 锁文件（崩溃由 OS 自动释放） |
| `observer/supervisor.py` | 指数退避 + jitter + 连续 stall 上限 |
| `observer/observer.py` | 主循环：拉帧 → 缓冲 → 检测 → 事件 → 状态文件 |
| `observer/replay.py` | 离线回放源（`source="replay"`，绝不冒充真机） |
| `observer/run_observer.py` | CLI：`--check` / `--replay-dir` / `--show-status` |
| `tests/test_observer_offline.py` | 53 个离线测试（含本机回环假服务器、D1–D7 与 Review2 回归） |
| `tests/__init__.py` | 测试包 |
| `start_observer.ps1` | 手动启动，四道闸门（enabled / 锁 / 可达性） |
| `stop_observer.ps1` | 写停止标记优雅退出；超时强杀前用**已核验的进程句柄**（D6） |
| `stop_observer_native.ps1` | 句柄核验/等待/终止助手：失败路径关闭句柄，WAIT_FAILED 拒绝强杀 |
| `p1_new_files.diff` | 完整新增 diff（22 个文件，`git diff --no-index` 生成；不含 `evidence_*`） |
| `MANIFEST.sha256` | 每个文件的 sha256 + 字节数 |
| `FIXES_2026-12-16.md` | **历史版本**：P1-fix1（D1–D7）修复说明；当前状态见 REVIEW2 |
| `REVIEW2_2026-12-16.md` | 当前状态：Review2 四项修正、D6 句柄级终止、最终边界说明 |
| `fix_diff_20261216.diff` | 首轮修复（历史备份）→ 当前实现的逐行 diff |
| `review2_diff_20261216.diff` | Review2 本轮修正的逐行 diff（与当前文件逐项一致） |
| `evidence_2026-12-16/` | 首轮对照输出、D3 多进程竞争、D6 拒绝误杀、测试原始输出 |
| `evidence_2026-12-16-review2/` | Review2 证据：句柄释放、WAIT_FAILED、PID 复用、真实进程、53 项测试原始输出 |

数据目录 `G:\BB8\data\vision` 首次运行自动创建。

数据产物（运行时才生成，均在 G 盘）：
- `G:\BB8\data\vision\events.jsonl`
- `G:\BB8\data\vision\evidence\*.jpg`
- `G:\BB8\data\vision\status.json`
- `G:\BB8\data\vision\observer.log`（5MB × 4 轮转）
- `G:\BB8\data\vision\observer.lock`

---

## 3. 核心实现要点

**单实例（双保险，D3）**
第 1 层：Windows 命名互斥体 `Local\BB8VisionObserverP1`。内核对象，删不掉、改不了名，
进程无论怎么死（含 `Stop-Process -Force` / TerminateProcess）都由 OS 释放。
第 2 层：`observer.lock` 第 0 字节用 `msvcrt.locking` 独占锁，JSON 元信息从第 1 字节开始写，
冲突时能打印 `pid=… since=…`。
为什么需要两层：只靠锁文件时，锁文件一旦被外部删除（或数据目录被改，两个实例指向不同路径），
两个进程会锁到不同的内核文件对象上，双实例同时拉流 → 摄像头互相踢流。
早期版本把 JSON 写在第 0 字节，实测发现 Windows 的锁是强制的：别的进程连读都读不到，报错里 owner 永远是 `{}`。

**分帧（D7）**
不依赖 multipart 边界串（实测边界不固定、结束块常不发）。
按 JPEG marker 结构遍历：APPn 段按段长跳过（**所以 APP1 里的 EXIF 缩略图不会被误当帧尾**），
SOS 之后的熵编码数据跳过 `FF00`（转义）与 `FFD0–FFD7`（RST），只认真正的 `FFD9`。
单帧超过 `max_frame_bytes`（256KB）判定脏数据并重同步；`camera.min_frame_bytes` 默认 **0（不设下限）**，
只在显式配置时才拒收过小帧（实测合法 8×8 灰阶 JPEG 仅 331B，固定 512B 会误杀）；连续 10 个脏帧直接退出。

**变化检测（D1）**
灰度 → 32×24 块均值 → 与参考帧逐块比较，差值 >25 记变化块，变化块占比 ≥2% 为"有变化"。
连续 2 帧有变化才产生事件（滤掉单帧噪声）；触发后必须连续 2 帧平静才重新武装（一个人走过只报一次）。
平静时才缓慢更新参考帧（`reference_decay=0.05`），有变化时不更新，避免把动作"学"进背景。
**场景永久变化**（开灯、镜头被碰移位）：连续超阈值 `max_above_frames=30` 帧后判为场景变更，
进入有界重基——参考帧按 `rebase_decay=0.25` 向当前画面收敛，期间不再确认事件、计一次
`scene_rebase_total`，收敛到阈值以下后正常重新武装。这样既不永久锁死，也不会对同一场持续变化反复造事件。

**事件闸门（三层，按顺序，D2）**
1. `min_interval_s=3`：两条**真实写出**的事件至少隔 3 秒（只认 `_last_written_mono`）
2. `dedupe_window_s=10` + `dedupe_iou=0.5`：10 秒内、bbox 重叠 ≥0.5 视为同一动作延续
3. `max_per_minute=12`：每分钟上限
被挡下的次数分别计数（`suppressed_interval/dedupe/rate`），抑制时间单独记在
`_last_suppressed_mono` / `last_suppressed_ts`，**绝不刷新第 1 层闸门**（旧实现会顺带推迟真实事件）。

**看门狗与重连（D4/D5）**
`stall_timeout_s=10` 是墙钟判据：从"上一帧完整 JPEG"开始计时，即使对端一直滴字节但凑不出一帧，
到点也判 stall（旧实现只校验了配置、运行时没读，等于无效项）。
判 stall → 断开重连；连续 stall **达到** `max_consecutive_stalls=5` 次立即退出码 3（旧实现写成 `>`，会多等一次）。
连接失败/断流 → 指数退避 1s→2s→4s…封顶 30s，带 ±20% jitter，累计 20 次 → 退出码 3。
计数只在"成功收到一帧"后清零，因此连不上、连上即断、脏帧三种失败都收敛到同一个上限。

**帧龄**
每帧记录到达时刻（`time.monotonic()`），事件里带 `age_ms`；缓冲只保留最近 N 帧，供 P2 取"流里最新一帧"。

---

## 4. 资源上限

| 项目 | 上限 | 说明 |
|---|---|---|
| 帧缓冲 | 8 帧 / 4 MiB | 谁先到谁生效，超了丢最老 |
| 单帧 | 256 KiB | 超了拒收（实测正常帧 9–18 KB） |
| 事件总数 | 100 条 | 写满停写，观察继续、只计数 |
| 事件频率 | 12 条/分钟 | 超出计入 `suppressed_rate` |
| 证据文件 | 120 个 / 60 MB | 双上限，超了按 mtime 删最老 |
| 日志 | 5 MB × (3+1) | RotatingFileHandler |
| 重连 | 20 次 | 到上限退出，不无限重试 |
| 连续 stall | 5 次 | 达到上限立即退出 |
| stall 判据 | 10s 无完整帧 | 墙钟，含"对端滴字节"场景 |
| 场景重基 | 30 帧超阈值触发一次 | 同一段持续变化只计一次 `scene_rebase_total` |
| 运行时长 | 默认 0=不限 | `max_seconds` 可设硬上限 |

实测内存（回放 24 帧，含 cv2）：**RSS 36.4 MB**，缓冲峰值 336 KB。

---

## 5. 启动 / 停止

前置：Python 用 `C:\Users\[REDACTED_USER]\AppData\Local\Programs\Python\Python312\python.exe`（有 cv2 5.0.0）。
生产 venv2（python311）没有 cv2/Pillow，`imaging.py` 会直接报错退出，不会静默跑。

```powershell
# 0) 只检查，不联网
cd G:\BB8\vision
& $py -m observer.run_observer --check

# 1) 把 observer\config.json 的 "enabled" 改成 true（供电验收通过后再做）

# 2) 启动（会先校验 enabled / 单实例锁 / 摄像头可达）
powershell -NoProfile -File G:\BB8\vision\start_observer.ps1
# 摄像头暂时不 ping（你自己确认已通电）：
powershell -NoProfile -File G:\BB8\vision\start_observer.ps1 -SkipPing

# 3) 停止（写停止标记，0.2s 内优雅退出；10s 不退才走强杀，且强杀前必须验明身份）
powershell -NoProfile -File G:\BB8\vision\stop_observer.ps1

# 4) 看状态
& $py -m observer.run_observer --show-status
```

离线回放（不联网，事件 `source` 固定为 `replay`）：

```powershell
$env:BB8VISION_DATA_DIR = "G:/BB8/tmp/replay_demo"   # 别写进真实样本目录
& $py -m observer.run_observer --replay-dir G:\BB8\archive\media --max-events 5
```

退出码：`0` 正常 / `2` 配置错 / `3` 摄像头不可用 / `4` 内部错 / `5` 已有实例。

`stop_observer.ps1` + 同目录 `stop_observer_native.ps1` 的终止条件（D6，Review2 最终版）：
pid 来自 `status.json`；`OpenProcess` 打开**一次**句柄并全程持有（持有期间 Windows 不回收该 PID，
等待窗口内不可能发生 PID 复用），三证从句柄与句柄持有期间的 WMI 读取：
`GetProcessId == pid`、`QueryFullProcessImageNameW == Python312\python.exe`、
`CommandLine` 含 `observer\.run_observer`。

等待用 `WaitForSingleObject(同一句柄)`，结果分为 `EXITED / TIMEOUT / FAILED / UNKNOWN`：
只有 `TIMEOUT` 允许继续等待并在超时后 `TerminateProcess(同一句柄)`；
`FAILED`（含 Win32 错误码）/ `UNKNOWN` / 身份不可确认一律打印 `REFUSED` + 退出码 1，**不杀**。
`Get-BB8VerifiedObserverHandle` 在所有失败/异常路径都会关闭句柄，只有成功返回时才转移所有权。

---

## 6. 测试与证据

```
python -m unittest discover -s G:\BB8\vision\tests -t G:\BB8\vision -v
Ran 53 tests — OK（约 2.7s）
```

原始输出（UTF-8）：`evidence_2026-12-16-review2/unittest_final.txt`（首轮输出仍在 `evidence_2026-12-16/`）。
覆盖：配置校验 10 项、检测 11 项、MJPEG 分帧 12 项、单实例锁 7 项、事件记录 6 项、环形缓冲 4 项、回放端到端 1 项、重连/看门狗 2 项。
另有 PowerShell 侧：句柄失败路径释放 4 项、PID 复用/超时/身份失败/WAIT_FAILED 模拟 4 项、真实进程 5 项，
原始输出见 `evidence_2026-12-16-review2/D6_*.txt`。

其中"重连/看门狗"用 **127.0.0.1 假服务器**验证（连上即断、给头不发帧、只滴字节三种），
只证明"到上限会退出"，**不是摄像头测试**。

修复前后对照用同一段脚本分别跑备份包与当前包：`evidence_2026-12-16/evidence_before.txt` / `evidence_after.txt`。
Windows 单实例多进程竞争、停止脚本拒绝误杀的实测输出也在同一目录。

真实摄像头相关信息一律来自 `archive/docs/BB8-摄像头连续视频可行性审查-2026-12-16.md` 的历史实测，本轮未做任何摄像头探测。

---

## 7. 回滚

观察器是**新增目录**，不改任何现有文件：
1. 停止进程：`stop_observer.ps1`（或直接结束 python 进程）
2. 可选清理数据：删 `G:\BB8\data\vision`（事件/证据/日志/锁）
3. 删除代码：删 `G:\BB8\vision` 整个目录
4. 无需回滚 bridge / xiaozhi-server / 固件：本轮未触碰

本轮修复前的原始代码保留在 `G:\BB8\vision_backup_pre_fix_20261216\`（20 个文件，含旧版 `p1_new_files.diff`）。
想退回 P1 初版：删 `G:\BB8\vision`，把备份目录改名回去即可。逐行改动见 `fix_diff_20261216.diff`。

确认未改动：`G:\openmuse\xiaozhi-server\bridge\bridge.py` 的 mtime 仍为 `2026-12-13 11:30:35`，大小 233440 字节。
（注意：`PRODUCTION_BRIDGE_SHA256.csv` 里记录的是 98558 字节的旧版本，与实际 233440 字节不一致，是历史遗留，不是本轮造成的。）

---

## 8. 未完成的真机验收（必须现场做）

1. 供电：摄像头 + 主控同时在线 ≥30 分钟不掉线（上次 20 分钟双掉，疑似共享 5V 掉压）
2. 单客户端：确认没有浏览器/其它程序占着 `:81/stream`，观察器能拿到首帧
3. 实际帧率与帧龄：连续拉流 10 分钟，看 `status.json` 的 `fps_recent`、`last_age_ms`
4. 卡流恢复：手动断摄像头电源 5s 再上电，确认走完退避重连并恢复（或按上限退出）
5. 检测阈值标定：真实场景下看事件是否过密（`suppressed_rate`）或漏报
6. 采集 100 条事件样本后，人工抽查证据图与 `bbox` 是否对得上

在 1 未通过前，不要在 `enabled=true` 状态下长期运行。

---

## 9. P1-fix1：审查缺陷修复记录（2026-12-16，**历史版本**）

> 本节记录首轮 D1–D7 修复。Review2 对 D1 边界、D7 下限、dedupe 校验、D6 终止方式做了进一步修正，
> 当前状态以 `REVIEW2_2026-12-16.md` 和上面的实现说明为准。

### 9.1 逐项

| 编号 | 缺陷（审查结论） | 根因 | 修复 | 回归测试 |
|---|---|---|---|---|
| D1 | 场景永久变化后检测器永久锁死，再也不报事件 | 参考帧只在"未超阈值"分支更新，持续超阈值 → 永不重基、永不重新武装 | `max_above_frames=30` + `rebase_decay=0.25` 有界重基；重基期间不确认事件、`scene_rebase_total` 每次持续变化只 +1 | 4 项（重基不再锁死 / 持续运动不刷事件 / 每段只计一次 / 计数有界） |
| D2 | 去重命中顺带刷新最小事件间隔闸门，挡住后续不同事件 | 抑制分支写了 `_last_mono = now` | 两条独立时钟：`_last_written_mono`（只认真实写盘）+ `_last_suppressed_mono`（仅诊断）；三层闸门全改读前者 | 2 项（去重不推迟闸门 / 两时钟独立） |
| D3 | 锁文件被外部删除/换路径后可双实例 | 只靠文件锁；不同路径 = 不同内核对象 | 增加 Windows 命名互斥体 `Local\BB8VisionObserverP1`（内核对象，删不掉）；互斥体创建失败**失败关闭**，不降级 | 2 项 + 多进程实测 4 场景 |
| D4 | 连续 stall 边界写成 `>`，要多等一次 | `consecutive_stalls > max` | 改 `>=`，达到配置上限立即退出 | 断言"恰好 2 次连接即退出" |
| D5 | `stall_timeout_s` 配了但运行时没读，是无效配置 | 只在配置校验里出现 | `MjpegClient` 按墙钟判定：从上一完整帧起算，超时 → `StreamStalled`；配置随之真正生效 | 2 项（滴字节也超时 / 收帧重置计时） |
| D6 | 停止脚本只看 pid，pid 复用会误杀别的进程 | `Stop-Process -Id $pid_` 无身份校验 | 强杀前三证：进程名 `python.exe`、`ExecutablePath == Python312\python.exe`、`CommandLine` 含 `observer.run_observer`；任一不符 → `REFUSED` + 退出码 1 | 4 项实测（非观察器 python / 非 python / pid 不存在 / 仍写停止标记） |
| D7 | 盲搜首个 `FFD9`，遇 APP1 内嵌 EXIF 缩略图会截断 | 按 `buf.find(EOI)` 切帧 | 按 marker 结构遍历：段长跳过 APPn（含缩略图），SOS 后跳过 `FF00`/`RST`，只认真 EOI；新增 `scan_jpeg_end()`；`min_frame_bytes=512` 兜底 | 4 项（缩略图不截断 / FF00+RST / 多 SOS / 真实样本帧逐字节相等） |

### 9.2 修复前后对照（同一脚本，分别跑备份包与当前包）

| 场景 | 修复前 | 修复后 |
|---|---|---|
| D1 连续 400 帧新场景 | `confirmed_total=1`，`consecutive=398`，永不重基 | `scene_rebase_total=1`，末帧 `ratio=0.000`，重新武装 |
| D2 去重后 0.25s 出现不同 bbox | 新事件被挡（闸门被推后） | 新事件正常写出（`events_written=2`） |
| D4 `max_consecutive_stalls=2` | 连接 3 次才退出 | 连接 2 次立即退出 |
| D5 对端只滴字节 | 6s 内无超时（无上限等待） | 0.50s 抛 `StreamStalled` |
| D7 含 EXIF 缩略图的帧（566B） | 截断成 85B | 完整 566B |

原始输出：`evidence_2026-12-16/evidence_before.txt`、`evidence_after.txt`、`evidence_d4_before.txt`、`evidence_d4_after.txt`。

### 9.3 Windows 单实例实测（`evidence_d3.txt`）

| 场景 | 结果 |
|---|---|
| 8 进程同一毫秒起跑抢锁 | WIN=1 / LOSE=7 |
| 持有者被 TerminateProcess 强杀后重启 | 新实例立刻拿到锁（无僵尸锁） |
| 持有期间外部删锁文件 | `PermissionError`（Windows 强制共享冲突），删不掉 |
| 换锁文件路径（等价"删了再建"） | 被命名互斥体拒绝，报原因 |
| 删除锁文件后重建 | 正常拿到锁 |

### 9.4 已知残留风险（未修，等你判断）

1. `Local\` 互斥体是**会话级**命名空间：若将来把观察器装成服务、跑在另一个登录会话，
   跨会话的互斥体不共享；同路径仍由文件锁兜住，不同路径才会漏。P1 是手动前台运行，暂不触发。
2. 真实摄像头的 MJPEG 帧是否带 EXIF 缩略图，**本轮无法验证**（摄像头掉线）。D7 修的是"即使带也不会截断"，
   但没有真机样本证明它带或不带。
3. 检测阈值（25 / 2% / 30 帧 / 0.25）全是离线推演值，**未用真实画面标定**，属于 §8 的现场工作。
4. D1 重基期间如果画面再次剧变，不会补报事件（直到收敛后重新武装）；这是"宁少报不刷屏"的取舍。

