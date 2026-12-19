# 停止 P1 只读视觉观察器（手动执行）
#
# 停止顺序：
#   1. 先核验并持有进程句柄 → 写停止标记文件 → 观察器在 0.2s 内自行退出（优雅，会 flush 状态文件）
#   2. 等不到退出 → 用**已核验的进程句柄**终止（D6-review2）
#      - OpenProcess 后句柄一直持有：Windows 不会在等待期间回收该 PID，
#        所以"PID 被别的进程复用"在这段窗口内不可能发生。
#      - 身份三证（进程名 / 启动路径 / 命令行含 observer.run_observer 或 run_observer.py）全部从句柄
#         + 句柄持有期间的 WMI 信息读取；终止用同一个句柄 TerminateProcess。
#      - 不再用 Stop-Process -Id（它按 PID 重新解析一次，存在复用竞态）。
#   3. 任何一步无法可靠确认 → REFUSED + 退出码 1，绝不盲杀。
param(
    [int]$TimeoutSeconds = 10
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$root = 'G:\BB8\vision_p2\vision'
$pythonPath = 'C:\Users\王坚\AppData\Local\Programs\Python\Python312\python.exe'
$cfgPath = if ($env:BB8VISION_CONFIG) { $env:BB8VISION_CONFIG } else { Join-Path $root 'observer\config.json' }
$cfg = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
$stopFile = $cfg.runtime.stop_file -replace '/', '\'
$statusFile = $cfg.runtime.status_file -replace '/', '\'

# 命令行身份必须包含正式代码目录的完整路径，禁止仅凭 run_observer.py 文件名匹配。
function Test-BB8ObserverCommandLine {
    param([string]$CommandLine, [string]$Root)
    if (-not $CommandLine) { return $false }
    $cl = ($CommandLine -replace '/', '\').ToLowerInvariant()
    $expected = ((($Root -replace '/', '\').TrimEnd('\')) + '\').ToLowerInvariant()
    if (-not $cl.Contains($expected)) { return $false }
    if ($cl -match 'observer\.run_observer|run_observer\.py') { return $true }
    return $false
}

function Write-BB8StopMarker {
    New-Item -ItemType File -Force -Path $stopFile | Out-Null
    Write-Host "已写停止标记：$stopFile"
}

function Get-BB8LiveObserverProcesses {
    param([string]$ExpectedPythonPath, [string]$Root)
    # 只用于确认"还有没有观察器在跑"；命中条件与身份核验保持一致：
    # 同一解释器 + 命令行包含正式目录完整路径 + 两种受支持形式之一。
    try {
        $procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction Stop
        $live = @($procs | Where-Object {
            $_.ExecutablePath -and ($_.ExecutablePath -ieq $ExpectedPythonPath) -and
            (Test-BB8ObserverCommandLine -CommandLine $_.CommandLine -Root $Root)
        })
        return @{ Ok = $true; Processes = $live }
    } catch {
        return @{ Ok = $false; Reason = $_.Exception.Message; Processes = @() }
    }
}

$pid_ = $null
if (Test-Path $statusFile) {
    try {
        $st = Get-Content $statusFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($st.pid) { $pid_ = [int]$st.pid }
    } catch { }
}

if (-not $pid_) {
    # status.json 没有 pid 时无法核验目标；只有确认当前没有观察器进程在跑，
    # 才能把这次停止请求判定为已完成。旧 stopped 状态本身不能作为成功依据。
    $live = Get-BB8LiveObserverProcesses -ExpectedPythonPath $pythonPath -Root $root
    if (-not $live.Ok) {
        Write-BB8StopMarker
        Write-Host "REFUSED: status.json 里没有 pid，且无法枚举观察器进程（$($live.Reason)）；拒绝报告停止成功。"
        exit 1
    }
    $liveIds = @($live.Processes | ForEach-Object { [int]$_.ProcessId })
    if ($liveIds.Count -gt 0) {
        Write-BB8StopMarker
        Write-Host "REFUSED: status.json 里没有 pid，但检测到运行中的观察器进程（pid=$($liveIds -join ',')）；无法核验目标，拒绝强杀。"
        exit 1
    }
    Write-BB8StopMarker
    Write-Host "status.json 里没有 pid，且未检测到运行中的观察器进程；当前停止请求已确认（无观察器在运行）。"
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
$verified = Get-BB8VerifiedObserverHandle -ProcessId $pid_ -ExpectedPythonPath $pythonPath -Root $root
if (-not $verified -or -not $verified.Ok) {
    $why = if ($verified -and $verified.Reason) { $verified.Reason } else { '未知原因' }
    # 观察器可能在核验前已正常退出。成功判定必须同时满足：
    # 目标 pid 已不存在、status.json 记录同一 pid 为 stopped、且当前没有任何观察器进程在跑。
    # 旧 stopped 状态 + 新观察器进程并存时一律 REFUSED，绝不强杀。
    $live = Get-BB8LiveObserverProcesses -ExpectedPythonPath $pythonPath -Root $root
    $liveIds = @()
    if ($live.Ok) {
        $liveIds = @($live.Processes | ForEach-Object { [int]$_.ProcessId })
    }
    $stillThere = $null
    $targetQueryOk = $true
    try {
        $stillThere = Get-CimInstance Win32_Process -Filter "ProcessId=$pid_" -ErrorAction Stop
    } catch {
        $targetQueryOk = $false
    }
    $st2 = $null
    if (Test-Path $statusFile) {
        try { $st2 = Get-Content $statusFile -Raw -Encoding UTF8 | ConvertFrom-Json } catch { }
    }
    if ($targetQueryOk -and -not $stillThere -and $live.Ok -and ($liveIds.Count -eq 0) -and
            $st2 -and ($st2.pid -eq $pid_) -and ($st2.state -eq 'stopped')) {
        Write-BB8StopMarker
        Write-Host "观察器已优雅退出（pid=$pid_；status.json state=stopped，且当前无观察器进程）"
        exit 0
    }
    Write-BB8StopMarker
    if (-not $live.Ok) {
        Write-Host "REFUSED: 无法确认 pid=$pid_ 是观察器（$why），且无法枚举观察器进程（$($live.Reason)）；已写停止标记，但拒绝强杀。"
        exit 1
    }
    if ($liveIds.Count -gt 0) {
        Write-Host "REFUSED: 无法确认 pid=$pid_ 是观察器（$why）；status.json 可能是旧状态，当前仍有观察器进程在运行（pid=$($liveIds -join ',')）。已写停止标记，但拒绝强杀。"
        exit 1
    }
    if (-not $targetQueryOk) {
        Write-Host "REFUSED: 无法确认 pid=$pid_ 是否已退出（WMI 查询失败）；已写停止标记，但拒绝报告成功或强杀。"
        exit 1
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
