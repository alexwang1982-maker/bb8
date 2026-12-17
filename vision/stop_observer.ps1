# 停止 P1 只读视觉观察器（手动执行）
#
# 停止顺序：
#   1. 先核验并持有进程句柄 → 写停止标记文件 → 观察器在 0.2s 内自行退出（优雅，会 flush 状态文件）
#   2. 等不到退出 → 用**已核验的进程句柄**终止（D6-review2）
#      - OpenProcess 后句柄一直持有：Windows 不会在等待期间回收该 PID，
#        所以"PID 被别的进程复用"在这段窗口内不可能发生。
#      - 身份三证（进程名 / 启动路径 / 命令行含 observer.run_observer）全部从句柄
#         + 句柄持有期间的 WMI 信息读取；终止用同一个句柄 TerminateProcess。
#      - 不再用 Stop-Process -Id（它按 PID 重新解析一次，存在复用竞态）。
#   3. 任何一步无法可靠确认 → REFUSED + 退出码 1，绝不盲杀。
param(
    [int]$TimeoutSeconds = 10
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$root = 'G:\BB8\vision'
$pythonPath = 'C:\Users\王坚\AppData\Local\Programs\Python\Python312\python.exe'
$cfgPath = if ($env:BB8VISION_CONFIG) { $env:BB8VISION_CONFIG } else { Join-Path $root 'observer\config.json' }
$cfg = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
$stopFile = $cfg.runtime.stop_file -replace '/', '\'
$statusFile = $cfg.runtime.status_file -replace '/', '\'

function Write-BB8StopMarker {
    New-Item -ItemType File -Force -Path $stopFile | Out-Null
    Write-Host "已写停止标记：$stopFile"
}

$pid_ = $null
if (Test-Path $statusFile) {
    try {
        $st = Get-Content $statusFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($st.pid) { $pid_ = [int]$st.pid }
    } catch { }
}

if (-not $pid_) {
    Write-BB8StopMarker
    Write-Host "status.json 里没有 pid；如果确认进程还在，请手动结束 python 进程。"
    exit 0
}

$helper = Join-Path $PSScriptRoot 'stop_observer_native.ps1'
if (-not (Test-Path $helper)) {
    Write-BB8StopMarker
    Write-Host "REFUSED: 找不到同目录的进程句柄助手 $helper，拒绝强杀。"
    exit 1
}
. $helper

# ---- D6-review2：核验与终止共用同一个句柄 ----
# 先核验并持有句柄，再写停止标记：避免观察器收到标记后立即退出，
# 导致核验窗口读不到进程路径（首轮实机测试的竞态）。
$verified = Get-BB8VerifiedObserverHandle -ProcessId $pid_ -ExpectedPythonPath $pythonPath
if (-not $verified -or -not $verified.Ok) {
    $why = if ($verified -and $verified.Reason) { $verified.Reason } else { '未知原因' }
    Write-BB8StopMarker
    # 观察器可能在核验前已正常退出：仅当进程已不存在且 status.json 明确记录
    # 同一 pid 为 stopped 时才算成功；仍存在或状态不符一律 REFUSED，绝不强杀。
    $stillThere = Get-CimInstance Win32_Process -Filter "ProcessId=$pid_" -ErrorAction SilentlyContinue
    $st2 = $null
    if (Test-Path $statusFile) {
        try { $st2 = Get-Content $statusFile -Raw -Encoding UTF8 | ConvertFrom-Json } catch { }
    }
    if (-not $stillThere -and $st2 -and ($st2.pid -eq $pid_) -and ($st2.state -eq 'stopped')) {
        Write-Host "观察器已优雅退出（pid=$pid_；status.json state=stopped，未强杀任何进程）"
        exit 0
    }
    Write-Host "REFUSED: 无法确认 pid=$pid_ 是观察器（$why）。已写停止标记，但拒绝强杀。"
    exit 1
}

Write-BB8StopMarker
$handle = $verified.Handle
try {
    # 等待时用 WaitForSingleObject(句柄)，不再按 pid 反复 Get-Process。
    # 只有 TIMEOUT 能继续等待/进入强杀；FAILED/UNKNOWN 一律 REFUSED。
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $waitState = $null
    while ((Get-Date) -lt $deadline) {
        $w = Wait-BB8ProcessExit -Handle $handle -Milliseconds 300
        $waitState = $w.State
        if ($waitState -eq 'EXITED') {
            Write-Host "观察器已优雅退出（pid=$pid_；全程持有同一句柄，无 PID 复用窗口）"
            exit 0
        }
        if ($waitState -eq 'FAILED') {
            Write-Host "REFUSED: WaitForSingleObject 失败（Win32 错误 $($w.Error)），拒绝强杀 pid=$pid_。"
            exit 1
        }
        if ($waitState -eq 'UNKNOWN') {
            Write-Host "REFUSED: WaitForSingleObject 返回未知状态 $($w.WaitResult)，拒绝强杀 pid=$pid_。"
            exit 1
        }
    }

    if ($waitState -ne 'TIMEOUT') {
        Write-Host "REFUSED: 没有经过一次成功的超时等待（状态=$waitState），拒绝强杀 pid=$pid_。"
        exit 1
    }
    if (Stop-BB8ProcessHandle -Handle $handle) {
        Write-Host "优雅退出超时，已用核验句柄强制结束 pid=$pid_（命令行=$($verified.CommandLine)）"
        exit 0
    }
    Write-Host "REFUSED: TerminateProcess 失败（句柄仍指向 pid=$pid_，未触碰任何其它进程）。"
    exit 1
} finally {
    Close-BB8ProcessHandle -Handle $handle
}
