# BB-8 部署执行记录（2026-11-30，脱敏版）

来源：`G:\bb8-deploy-execution-20261130\`（本地目录，非 Git 仓库）。

## 内容

- `DEPLOY_LOG.md`：部署执行日志与最终逐项报告（通过/失败/版本/回滚）。
- `BACKUP_20261130_110739\BACKUP_MANIFEST.csv`：部署前备份清单。
- `DEPLOY_MANIFEST.csv` / `POST_OVERWRITE_MANIFEST.csv`：服务端覆盖前后 SHA-256。
- `VALIDATION_20261130\BASELINE_MANIFEST.csv`：真机验证基线哈希。
- `FIRMWARE_NEW_20261130\FIRMWARE_MANIFEST.csv`：已刷写固件清单。
- `firmware-flash-COM4.log` / `startup-after-flash.txt` / `usb-reset-COM4.log`：刷写、启动、USB 复位证据。
- `VALIDATION_20261130\`：服务端健康、MCP ready、真机状态、摄像头失败、R18/R19 失败诊断证据。
- `VALIDATION_20261130\R8_20261130_155436\`：R8 安全互锁与固定低功率轮式/头部运动全部原始响应。

## 脱敏说明

以下值已替换为占位符，原始值只保留在本地执行目录：

- 设备 MAC / AP BSSID → `<redacted-mac>`
- Board UUID / 会话 UUID → `<redacted-uuid>`
- Wi-Fi SSID → `<redacted-wifi-ssid>`
- 本地 Windows 用户名 → `<redacted-local-user>`
- AppContainer SID → `<redacted-appcontainer-sid>`

未包含任何明文 key、token、`post.token` 内容或私钥。SHA-256 哈希、文件路径、时间戳、命令与结果原文保留。

## 重要说明

- 本分支只包含执行记录与证据，不包含部署代码；`main` 未改动，无 merge。
- 失败项（摄像头链路、R18/R19 live、历史 run1–run4）按原始证据记录，未伪造通过。
