# BB-8 CameraGate 受控人工恢复包装器（不启动服务、不连接摄像头）
# 用法：
#   powershell -NoProfile -File recover_camera_fault.ps1 -SessionId <sid> -P1Pid <pid> -P1StartFiletime <ft> -Phase begin|recover
param(
    [Parameter(Mandatory=$true)][int]$SessionId,
    [Parameter(Mandatory=$true)][int]$P1Pid,
    [long]$P1StartFiletime = 0,
    [ValidateSet('begin','recover')][string]$Phase = 'begin',
    [string]$Python = 'C:\Users\王坚\AppData\Local\Programs\Python\Python312\python.exe',
    [string]$Root = 'G:\BB8\vision_p2\vision'
)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
if (-not (Test-Path -LiteralPath $Python)) { Write-Host "PYTHON_MISSING: $Python"; exit 2 }
Push-Location $Root
try {
    if ($Phase -eq 'begin') {
        & $Python -m observer.camera_gate begin --p1-pid $P1Pid --p1-start-filetime $P1StartFiletime
    } else {
        & $Python -m observer.camera_gate recover --session-id $SessionId --p1-pid $P1Pid --p1-start-filetime $P1StartFiletime
    }
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
