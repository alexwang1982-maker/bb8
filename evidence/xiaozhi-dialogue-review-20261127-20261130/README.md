# 用户与小智对话记录审查包（2026-11-27 至 2026-11-30）

用途：提供给独立 ChatGPT 做系统行为审查。对话原文与日志分开保存；原文未总结、未改写，仅做敏感信息脱敏。

## 时间范围与来源

- 时区：Asia/Shanghai（`+08:00`）。后端记录原始为 UTC，已换算为本地时间；原始 UTC 时间戳同时保留在 JSONL 的 `ts_utc` 字段。
- 小智服务端主日志：`G:\openmuse\xiaozhi-server\src\xiaozhi-esp32-server-main\main\xiaozhi-server\tmp\server.log`
  - 选中 10262 行；本地时间 `2026-11-27 07:23:36+08:00` 至 `2026-11-30 08:46:42+08:00`。
- OpenMuse 后端线程索引：`G:\openmuse\data\threads\index.json` 及对应 `t_*.json` / `t_*.session.json`
  - 选中 14 个线程；最早 `2026-11-27T16:37:45.164000+08:00`，最晚 `2026-11-30T08:24:29.766000+08:00`。
- 补充日志：`xiaozhi.log`、`xiaozhi.err.log`、`openmuse.log`、`bridge.err.log`、`bridge.log`，共 1029 行。

详细范围见 `SOURCE_RANGES.json`。

## 文件清单

### 对话原文（未改写，仅脱敏）

- `conversation/CONVERSATION_20261127-20261130.md`：按时间顺序的人类可读对话原文，共 3768 条。
- `conversation/CONVERSATION_20261127-20261130.jsonl`：同上的机器可读版本；包含 `ts_local`、`ts_utc`、来源文件、行号、原文文本和原始日志行。

对话条目包含以下原始层次（同一内容在不同层次的重复记录均保留，不做归并）：

- 唤醒事件（wake text / listen detect）
- 音频会话状态（listen start / mode）
- 语音识别结果（`识别文本`）
- 用户输入原话（`大模型收到用户消息`）
- 小智语音回复片段（`发送第一段语音`、`发送音频消息`）
- OpenMuse 后端用户消息与最终助手消息

### 日志（与对话原文分开）

- `logs/SERVER_LOG_RAW_REDACTED_20261127-20261130.txt`：小智服务端主日志 10262 行，按原始顺序。
- `logs/SERVER_LOG_STRUCTURED_20261127-20261130.jsonl`：同上，按 Timestamp/设备/模块/级别/消息结构化。
- `logs/WAKE_ASR_AUDIO_VISION_ERRORS_20261127-20261130.txt`：唤醒、ASR、音频会话、视觉请求、服务端错误/警告的聚焦日志，共 3450 行。
- `logs/OPENMUSE_BACKEND_TOOL_EVENTS_20261127-20261130.jsonl`：后端工具调用事件 115 条，保留原始参数、状态与输出。
- `logs/SUPPLEMENTAL_LOGS_20261127-20261130.txt`：补充服务日志 1029 行。

## 脱敏与验证

- 已脱敏：API Key（`sk-*` / `sk_*`）、Bearer Token、非空 token/client_id/secret 字段、测试口令、MAC 地址、UUID/会话 ID、设备标识、录音路径、IPv4 地址、Windows 用户目录、手机号、邮箱。
- 同一原始标识符在整个审查包中映射为同一占位符，便于关联但不暴露原值。
- 敏感信息复扫结果：**0 处命中**（见 `REDACTION_REPORT.json`）。
- 源文件中发现 3 处 Unicode 替换字符（原文件编码历史遗留），未由本审查包引入。
- 未包含任何音频文件；仅保留脱敏后的录音路径占位符。
- 所有输出文件 SHA256 见 `MANIFEST_SHA256.csv`。

## 变更边界

- 未部署、未重启、未修改生产代码。
- 未修改 `main` 分支。
- 本分支仅新增上述审查证据文件。
