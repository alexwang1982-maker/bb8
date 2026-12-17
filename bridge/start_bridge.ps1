$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
# 机器人直接用主 OpenMuse（8890）：共享记忆、全部工具、全部技能
$env:OPENMUSE_BRIDGE_TARGET = "http://127.0.0.1:8890"
$env:OPENMUSE_BRIDGE_TOKEN_FILE = "G:\openmuse\data\server_token"
# 轮询间隔从默认 0.8s 降到 0.2s：少等最多 0.6 秒
$env:OPENMUSE_BRIDGE_POLL = "0.2"
# ===== LLM 选择开关：改这一行就能切 magpie / agnes / deepseek =====
$env:BRIDGE_LLM = "magpie"

    $env:BRIDGE_DEEPSEEK_KEY = "[REDACTED_API_KEY]"
if ($env:BRIDGE_LLM -eq "magpie") {
    # 主通道：本机 MAGPIE 路由组 group/bb8-voice（组内自己换模型/账号）
    # 兜底：组和 MAGPIE 都不可用时，直连 AGNES
    $env:OPENMUSE_BRIDGE_LLM_BASE = "http://127.0.0.1:3425/v1"
    $env:OPENMUSE_BRIDGE_LLM_MODEL = "group/bb8-voice"
    $env:BRIDGE_LLM_KEY = [Environment]::GetEnvironmentVariable("MAGPIE_GATEWAY_KEY", "User")
    $cfg = Get-Content 'G:\openmuse\config\config.toml' -Raw
    $env:BRIDGE_FALLBACK_KEY = ([regex]::Match($cfg, '(?m)^\s*api_key\s*=\s*"([^"]+)"').Groups[1].Value)
    $env:BRIDGE_FALLBACK_BASE = "https://api.agnes-ai.cn/v1"
    $env:BRIDGE_FALLBACK_MODEL = "agnes-3.0-flash"
} elseif ($env:BRIDGE_LLM -eq "deepseek") {
    $env:OPENMUSE_BRIDGE_LLM_BASE = "https://api.deepseek.com/v1"
    $env:OPENMUSE_BRIDGE_LLM_MODEL = "deepseek-chat"
    $env:BRIDGE_LLM_KEY = $env:BRIDGE_DEEPSEEK_KEY
    $env:BRIDGE_FALLBACK_BASE = "https://api.agnes-ai.cn/v1"
    $env:BRIDGE_FALLBACK_MODEL = "agnes-3.0-flash"
} else {
    $env:BRIDGE_AGNES_KEY = [Environment]::GetEnvironmentVariable("AGNES_API_KEY", "User")
    $env:OPENMUSE_BRIDGE_LLM_BASE = "https://api.agnes-ai.cn/v1"
    $env:OPENMUSE_BRIDGE_LLM_MODEL = "agnes-3.0-flash"
    $cfg = Get-Content 'G:\openmuse\config\config.toml' -Raw
    $env:BRIDGE_LLM_KEY = ([regex]::Match($cfg, '(?m)^\s*api_key\s*=\s*"([^"]+)"').Groups[1].Value)
    $env:BRIDGE_FALLBACK_KEY = $env:BRIDGE_DEEPSEEK_KEY
    $env:BRIDGE_FALLBACK_BASE = "https://api.deepseek.com/v1"
    $env:BRIDGE_FALLBACK_MODEL = "deepseek-chat"
}
$env:OPENMUSE_BRIDGE_LLM_TIMEOUT = "60"
$env:OPENMUSE_TASK_RESULT_RECEIVER = "http://127.0.0.1:8900/tasks/result/receiver"
# C 方案电量估算提醒阈值（轮）；默认 25。测试时可临时改小。
$env:POWER_REMINDER_ENABLED = "0"
$env:POWER_REMINDER_TURNS = "25"
$py = "G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe"
$log = "G:\openmuse\xiaozhi-server\bridge\bridge.log"
$err = "G:\openmuse\xiaozhi-server\bridge\bridge.err.log"
Start-Process -FilePath $py -ArgumentList "bridge.py" -WorkingDirectory "G:\openmuse\xiaozhi-server\bridge" -RedirectStandardOutput $log -RedirectStandardError $err -WindowStyle Hidden
Start-Process -FilePath $py -ArgumentList "bb8_context.py" -WorkingDirectory "G:\openmuse\xiaozhi-server\bridge" -RedirectStandardOutput "G:\openmuse\xiaozhi-server\bridge\bb8_context.log" -RedirectStandardError "G:\openmuse\xiaozhi-server\bridge\bb8_context.err.log" -WindowStyle Hidden
