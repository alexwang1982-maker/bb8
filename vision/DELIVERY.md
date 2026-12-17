# BB-8 P2 最新帧视觉问答 — 交付记录（2026-12-16）

## 结论

P2 已实现为**独立、默认关闭**的模块；`vision_look` 仅在开关打开时优先取 `:81/stream` 最新有效帧，
失败/过期/断流/超时一律回退原有 `/capture` 链路。10 项离线测试全过；未连真机、未启动服务、未部署。
**1.5s 目标未做真机实测**，不宣称达成。

## 交付物

| 项 | 路径 | SHA-256 |
|---|---|---|
| 完整 diff（8 文件头） | `G:\BB8\vision_p2\p2_full_diff_20261216.diff` | `316e83a42bcdef46a5674cb57eda86ce569cea177b27b13f2192c810f2b5e7d5` |
| 原始测试输出（UTF-8） | `G:\BB8\vision_p2\unittest_final.txt` | 见 `MANIFEST.sha256` |
| 清单 | `G:\BB8\vision_p2\MANIFEST.sha256` | — |
| 架构说明 | `G:\BB8\vision_p2\ARCHITECTURE.md` | 见清单 |
| 耗时分解 | `G:\BB8\vision_p2\TIMING.md` | 见清单 |
| 风险清单 | `G:\BB8\vision_p2\RISKS.md` | 见清单 |
| 测试代码 | `G:\BB8\vision_p2\tests\test_p2_offline.py` | 见清单 |

## 修改文件清单

**修改（1 个）**

| 文件 | 改动 |
|---|---|
| `G:\openmuse\xiaozhi-server\bridge\bridge.py` | 3 处最小侵入：①开关打开时才把 P2 目录加入 `sys.path`；②新增 `P2_LATEST_FRAME`（默认 `"0"`）与 `P2_FRAME_MAX_AGE_MS`（默认 800）常量；③`vision_look()` 开头受保护的 P2 分支，之后原函数体一字未改 |

**新增（7 个）**

```
G:\BB8\vision_p2\p2_frame_source.py        # 单连接帧源 + 互斥体 + FrameStore + 有界重连
G:\BB8\vision_p2\p2_vision.py              # 现有 Qwen3-VL 非流式接口调用（只读画面）
G:\BB8\vision_p2\tests\__init__.py
G:\BB8\vision_p2\tests\test_p2_offline.py  # 10 项离线测试（模拟 MJPEG 流）
G:\BB8\vision_p2\ARCHITECTURE.md
G:\BB8\vision_p2\TIMING.md
G:\BB8\vision_p2\RISKS.md
```

## 验证

- Python 3.12 离线：`Ran 10 tests in 2.647s / OK`
- Python 3.11（生产 venv2）与 3.12 均通过 `ast.parse(bridge.py)` 语法检查
- diff 可还原：`git -c core.autocrlf=false apply --check rc=0`，apply rc=0，**8/8 文件还原字节一致**
- P1 已验收目录：`MANIFEST.sha256` **21/21 OK / 0 BAD**，未改一行
- 互斥体冲突测试：持锁期间假服务器连接数 = 0，确认不产生第二条视频连接
- 断流测试：2 次有界重连后 `status=failed`，`get()` 返回 None → 回退

## 回滚

生产 `bridge.py` 修改前完整备份：
`G:\BB8\vision_p2\backup\bridge.py.pre_p2_20261216`
SHA-256 `81033790f66b9b7624bdbf2423026b3f47830f81a7ab0e8df89a918a9296c818`，233,440B。
回滚只需把备份复制回 `G:\openmuse\xiaozhi-server\bridge\bridge.py`；P2 目录可直接删除。

## 边界

未连接真实摄像头、未启动 P1/P2 服务、未部署、未重启服务、未刷固件；不调用电机/头部/运动工具；
不修改密钥、用户数据、设备配置；未执行 git commit/push/merge，未删分支。
`G:\BB8\repo`（旧快照且工作树有未提交改动）完全未触碰。

按任务要求停止，等待独立代码审查。

---

## Review3 退回修复（2026-12-16，只修两个问题）

### 问题一：Windows 命名互斥体线程所有权

**修复前**：`ensure_started()` 所在线程用 `CreateMutexW(None, True, ...)` 取得所有权，后台 `_run` 线程调用 `ReleaseMutex` —— Windows 要求释放线程必须是取得线程，属于真实缺陷。

**修复后**（`p2_frame_source.py`）：
- `FrameSource.ensure_started()` 只启动线程，不碰互斥体；
- `_run` 线程自己 `CreateMutexW(None, False, name)` + `WaitForSingleObject(0)` 取得所有权：
  `WAIT_OBJECT_0` 正常取得；`WAIT_ABANDONED` 视为前持有者异常退出后的接管并记录；
  `WAIT_TIMEOUT` → `mutex_busy`；`WAIT_FAILED` / 未知状态 → `mutex_error`；所有失败路径关闭句柄；
- `_run` 的 `finally` 中由**同一线程** `ReleaseMutex` + `CloseHandle`；
- `release_owned()` 校验 `threading.get_ident() == owner_thread`，不符抛 `MutexOwnerError`；
  `ReleaseMutex` 返回 `False` 抛 `MutexError`（错误码），绝不静默忽略；
- 与 P1 仍共用 `Local\BB8VisionObserverP1`，契约一致（持锁期间不建第二条流连接）。

### 问题二：断流重试上限失效

**修复前**：`client.open()` 成功就 `attempts = 0`，摄像头持续回 HTTP 200 + multipart 但无完整 JPEG 时会无限重连。

**修复后**：
- 只有收到**完整有效帧**才 `attempts = 0`；握手成功只置 `status="handshake_ok"`，不清零；
- 错误分类 `connect` / `no_frame` / `corrupt`，`stats().failures` 分别计数，有效帧计 `valid_frames`；
- `max_attempts` 次后 `status="failed"` 并停止，回退 `/capture`。

### 测试与证据

- Python 3.12.10：`Ran 15 tests in 3.678s / OK`，原始输出 `evidence_review3/unittest_py312.txt`
- Python 3.11.16（生产 venv2）：`Ran 15 tests in 3.686s / OK`，原始输出 `evidence_review3/unittest_py311.txt`
- 真实 Windows 互斥体测试（4 项）：同线程取得/释放 + 跨线程释放被拒；`ReleaseMutex` 失败抛错；30 次循环句柄增量 **0**；跨进程持锁时 BUSY、释放后 OK
- 断流上限：HTTP 200+multipart 但无帧 → 3 次尝试后 failed（1515ms / 1468ms，py312/py311）
- 恢复清零：首次无帧失败后第二次连接收到完整帧 → `attempts=0`

### 修改前后 SHA-256

| 文件 | 修复前 | 修复后 |
|---|---|---|
| `p2_frame_source.py` | `d06f952e18d4c38a7bf4abef74514dd71bf729ee7910721360df618b75798ee6` | `d9d505b78859934a96651f127ecaae51e5954cb1e8c01c8797107051eb5a9a0d` |
| `tests/test_p2_offline.py` | `4b8ed3d24adc60655a8f4cd294c5104b4557910550c69372224d9f594e97f887` | `15e0e1323dac76b32fb3114c020da746102a17a97e9eab40429fd9b99447557c` |
| 新增 `tests/mutex_probe_child.py` | — | 见 `MANIFEST.sha256` |

Review3 diff：`p2_review3_diff_20261216.diff`，SHA-256
`9f363f084765b1c9b947e7cae6f121769eb276687f78a00e83f1b40befa16cf9`
（31,210B / 774 行 / 3 文件头）；`git -c core.autocrlf=false apply --check rc=0`、apply rc=0、**3/3 还原字节一致**。

备份：`backup_pre_review3/`（修复前两个文件）；生产 `bridge.py`、P1 目录、Qwen3-VL 接口、默认关闭与 `/capture` 回退均未改。

到此停止，等待 ChatGPT 再次独立复审。
