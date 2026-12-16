# BB-8 P2 风险清单（2026-12-16）

| # | 风险 | 等级 | 现状 / 处置 |
|---|---|---|---|
| 1 | 真实"提问→语音首音"耗时未测 | 高 | 本轮禁止连真机/API/服务；TIMING.md 明确区分实测/历史/预算，未把任何推测值写成实测 |
| 2 | VL 非流式，无法得到首 token 时间 | 高 | 生产 `vision_look` 源码确认无 `stream=True`；P2 按非流式实现，日志只记完整 `vl=<ms>`，不假设流式 |
| 3 | VL 长尾可能超过 1.5s 目标 | 高 | 历史 p90 2968ms；需现场 20 轮统计，本轮不承诺达标 |
| 4 | 摄像头单客户端 + 供电掉压 | 高 | P1 与 P2 共用 `Local\BB8VisionObserverP1` 互斥体，不会双连接；真机掉电问题仍未验收，与 P2 无关但会同时阻断两者 |
| 5 | P1 正在运行时 P2 不拉流 | 中（设计取舍） | 互斥体被占 → `mutex_busy` → 回退 `/capture` 原链路；此时并非"最新视频帧"，日志可查，符合不产生第二条连接 |
| 6 | `Local\` 互斥体为会话级 | 中 | 跨登录会话不共享；P1/P2 均为前台手动运行，不触发。若将来服务化需改 `Global\` 并申请权限 |
| 7 | IP 漂移 | 中 | P2 地址取 `BB8_P2_CAM_HOST` → `BB8_CAM_URL` 主机 → `192.168.1.8`；失败即回退原链路，原链路有 MAC 发现 + 多地址 |
| 8 | 帧过期 | 中 | `max_age_ms=800`（可配），超时 `get()` 返回 None 并回退；默认保守，可能误拒 p95 399ms 之外的慢帧，这是刻意选择 |
| 9 | 生产 bridge.py 被修改 | 中 | 已备份 `backup/bridge.py.pre_p2_20261216`（SHA256 `81033790…c818`）；回滚=恢复备份。改动仅在开关打开时生效 |
| 10 | `G:\BB8\repo` 旧快照与工作树未提交改动 | 中 | 完全未触碰；其 bridge.py 与生产不同，不能拿来当 P2 基线 |
| 11 | 静态集成测试而非动态 | 低 | `test_default_off_and_fallback_preserved` 只读核验开关默认关闭、P2 分支先于 `capture_image()`、回退仍在；动态验证需启动服务，本轮禁止 |
| 12 | 无真实 API 调用测试 | 低 | 仅 mock `urlopen` 验证 payload/非流式/usage；不触碰密钥、不产生外部费用 |
| 13 | 密钥硬编码沿用现有源码 | 低 | P2 从调用方接收 key，不新增/不改任何密钥；`SF_VISION_KEY` 仍是 bridge 原有环境变量/默认值 |
| 14 | P1 目录是否被改 | 低 | 未改；已用 P1 `MANIFEST.sha256` 逐项复核（见交付记录） |
| 15 | 互斥体跨线程释放（Review3 已修） | 低 | `_run` 线程自己 `CreateMutexW(False)+WaitForSingleObject(0)` 取得并在同一线程 `ReleaseMutex`+`CloseHandle`；跨线程释放抛 `MutexOwnerError`，`ReleaseMutex` 失败抛 `MutexError`；真实 Windows 多线程+跨进程+句柄泄漏测试全过 |
| 16 | 握手成功即清零重试计数（Review3 已修） | 低 | 只有完整有效帧清零；`connect/no_frame/corrupt/valid_frames` 分类计数；HTTP 200+multipart 但无完整帧的模拟服务器在 max_attempts 内 failed（实测 3 次尝试、1515ms） |

## 明确未执行

- 未连接摄像头、未启动 P1 观察器、未启动 bridge/服务、未部署、未刷固件。
- 未调用电机、头部、运动或其他控制工具。
- 未修改密钥、用户数据、设备配置；未执行 git commit/push/merge，未删分支。
