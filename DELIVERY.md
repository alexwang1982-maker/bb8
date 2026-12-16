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
