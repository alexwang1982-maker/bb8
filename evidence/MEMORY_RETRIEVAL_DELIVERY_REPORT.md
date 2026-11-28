# BB-8 长期记忆检索与使用 — 交付报告（最终）

## 分支与基线

- 分支：`feat/memory-retrieval`；未改动 `main`。
- 特性起点：`f69a9f41defadc6411a3c5f7ae19e5b8051ea3c9`；本阶段起点（已推送）：`763a53be26545124139ff4cf0cac9cf025b2389f`。
- 最终提交 SHA：以 `git log -1 --format=%H` 为准（提交内容无法包含自身 SHA）。

## 本阶段修复

1. **不可判定冲突进入当前对话并让 BB-8 发问**：`bb8_memory.py` 返回 `clarification`；
   `bridge/bridge.py` 的 `Handler._handle_chat()` 在调用 Brain/OpenMuse 之前 emits 问题并直接返回；
   server provider `openmuse.py` 将冲突问题随 `<bb8_memory>` 注入原生记忆提示槽。
   两种执行路径都不静默覆盖、不把冲突答案当作工具授权。
2. **server 导入失败修复**：`openmuse.py` 的 `_load_bb8_memory()` 从固定 `parents[5]` 改为向上逐级查找
   `bb8_memory.py`；部署后曾出现 `ModuleNotFoundError: No module named 'bb8_memory'`，修复并重新部署后
   8000/8003 正常，server.log 显示 `memory成功 openmuse`。
3. **不可信记忆边界**：`dialogue.py` 对 `<memory>` 注入做尖括号转义；记忆块显式声明非本轮指令、
   不构成工具授权、冲突先问用户；`prepare_agnes_tools()` 与视觉动作拦截逻辑未改。

## 验证（由内到外）

### 软件回归（原始输出见 evidence/）

| 项目 | 结果 |
| --- | --- |
| `tests.test_long_term_memory -v` | `Ran 15 tests` / `OK` |
| `test_semantic_route.py -v` | `Ran 16 tests` / `OK` |
| `tests.test_bb8_voice_safety_r1 -v` | `Ran 35 tests` / `OK` |

未运行全量 `unittest discover`：存在与本改动无关的预先失败与挂起用例。

### 真实 OpenMuse `/api/memory`（非 mock）

`evidence/MEMORY_REAL_API_EVIDENCE.txt`：22:16:27-22:16:28，写入 4 条带唯一标记的条目，
逐条回读真实服务端 `id/category/created_at/content`（baseline 12 → 16），相关查询注入目标事实，
无关查询上下文为空，真实 Handler 对同秒冲突对返回「…你想按哪一条？」，
全部 4 条 DELETE 清理，`cleanup_remaining=12 leaked=0`。

### 真实 WebSocket + 真实语音链路（非 mock）

`evidence/MEMORY_REAL_VOICE_CONSOLE.txt`（48 行完整原始输出）与 `evidence/MEMORY_REAL_VOICE_TEST.txt`：
22:12:50 起，Edge TTS 提示音经**真实 PC 扬声器播放 → 真实 PC 麦克风回采**（Opus 编码）
送入真实 `ws://192.168.1.7:8000/xiaozhi/v1/`；服务端真实 ASR/VAD、真实 bridge/OpenMuse LLM、
真实记忆检索与真实 Opus TTS 下行均被记录；下行 TTS 解码后再次经扬声器播放并由麦克风回采。
结果：`RESULT write=PASS recall=PASS irrelevant_filter=PASS conflict_voice=PASS`，`cleanup leaked=0`。

- 写入：ASR「蓝色机器人喜欢喝牛奶请记住」→ `[22:13:13] memory_write ... ok=True`，API 回读 2 条。
- 跨轮：首次 VAD 漏检后**真实重录重试**；ASR「蓝色机器人喜欢喝什么只回答饮料名称」→
  `[22:14:16] memory retrieval -> Brain context (236 chars)` → TTS「牛奶」。
- 无关过滤：ASR「你好请介绍一下你自己」→ 桥日志无记忆行，未注入「牛奶」。
- 冲突澄清：同秒冲突对 `created_at=2026-11-28T14:15:02+00:00`；ASR「我喜欢吃草莓吗」→
  TTS「我记得两条相互冲突的信息」「你想按哪一条？」，桥日志 `[22:15:18] memory conflict -> clarification`。

原始音频/文本：`evidence/voice_*_speak.wav`、`voice_*_mic.wav`、`voice_*_tts.opus`、
`voice_*_tts.wav`、`voice_*_replay_mic.wav`、`evidence/MEMORY_REAL_VOICE_CONSOLE.txt`。

**限制（不隐瞒）**：无法访问 ESP32 机器人本体的麦克风/扬声器；最后一台真实设备
`14:c1:9f:50:fc:ec` 于 21:47 上线，部署后未再连接。上述语音验收是宿主机真实声卡闭环 +
真实服务端链路，**不是机器人硬件声学验收**，不得据此宣称真机物理声学通过。

## 部署与回滚

- 备份：`G:\openmuse\BB8_MEMORY_BACKUP_20261128_214826\BACKUP_MANIFEST.csv`
  （BEFORE / AFTER / AFTER_RETRY SHA256，含回滚所需原文件哈希）。
- 部署目标：`bridge/bridge.py`、`bridge/semantic_router.py`、`bb8_memory.py`、
  `core/providers/memory/openmuse/openmuse.py`、`core/utils/dialogue.py`（生产运行时既定路径）。
- 工作区与生产文件 SHA256 逐一比对一致：
  `bb8_memory.py=28cfdb0d…`、`bridge.py=0f570131…`、`openmuse.py=c9383f28…`（AFTER_RETRY）、
  `dialogue.py=80b519bf…`。
- 重启后健康检查：`bridge=200 {"ok":true,"target":"http://127.0.0.1:8890"}`、`openmuse=200`、
  `ws_http8000=200`、`admin8003=404`（预期无根路由）；服务监听 8000/8003/8890/8900/18083。

## 边界声明

未刷写 ESP32；未调用任何电机/头部动作端点；未扩大范围；未部署到非既定运行时；
未以 mock 冒充真实设备验收；测试产生的记忆条目均已从实时存储清理（`leaked=0`）。

## 交付物

- 完整 diff：`evidence/MEMORY_RETRIEVAL_FULL_DIFF.patch`
- 哈希清单：`evidence/MEMORY_RETRIEVAL_SHA256.csv`
- 关键用例索引：`evidence/MEMORY_RETRIEVAL_KEY_CASES.txt`
- 本工具脚本：`tools/verify_real_memory_api.py`、`tools/verify_real_voice_memory.py`、
  `tools/sapi_tts.ps1`、`tools/acoustic_loopback.ps1`
