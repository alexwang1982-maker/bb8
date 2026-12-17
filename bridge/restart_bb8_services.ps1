# BB-8 服务重启（普通权限即可，不需要管理员）
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File 'G:\openmuse\xiaozhi-server\bridge\restart_bb8_services.ps1'
#
# 行为：
#   1) 停掉所有属于 BB-8 的进程：app.py、bridge.py、bb8_context.py、voiceprint_server.py
#      （以前只停 app.py，bridge/context/voiceprint 每次重启都多留一份，越堆越多）
#   2) 反复确认端口真的空出来才启动，避免新旧抢端口导致"新代码不生效"
#   3) 启动后确认端口在监听，并记录 PID
# 注意：声纹服务（8010）是授权闸的前提，必须一起起来，否则物理动作会一律被拒。
$ErrorActionPreference = "Continue"

$bridgeDir = "G:\openmuse\xiaozhi-server\bridge"
$pidFile = Join-Path $bridgeDir "bb8_service_pids.txt"
$ports = @(8000, 8003, 18083, 8900, 8905, 8010)

function Get-ListeningPids {
    $result = @()
    foreach ($port in $ports) {
        try {
            $result += Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
                Select-Object -ExpandProperty OwningProcess -Unique
        } catch { }
    }
    return @($result | Where-Object { $_ } | Select-Object -Unique)
}

function Get-Bb8Pids {
    try {
        return @(Get-CimInstance Win32_Process |
            Where-Object {
                $_.Name -eq 'python.exe' -and $_.CommandLine -and (
                    $_.CommandLine -like '*app.py*' -or
                    $_.CommandLine -like '*bridge.py*' -or
                    $_.CommandLine -like '*bb8_context.py*' -or
                    $_.CommandLine -like '*voiceprint_server.py*')
            } |
            Select-Object -ExpandProperty ProcessId)
    } catch {
        return @()
    }
}

# 1) 停旧进程，直到端口和进程都清空
for ($round = 1; $round -le 3; $round++) {
    $targets = @(Get-ListeningPids) + @(Get-Bb8Pids)
    $targets = @($targets | Where-Object { $_ } | Select-Object -Unique)
    if ($targets.Count -eq 0) { break }

    foreach ($procId in $targets) {
        try {
            Stop-Process -Id $procId -Force -ErrorAction Stop
            Write-Host "[restart] stopped $procId"
        } catch {
            # 进程可能已自己退出，或权限不足（管理员起的）——最后再报
        }
    }
    Start-Sleep -Seconds 3

    $still = @(Get-ListeningPids)
    $apps = @(Get-Bb8Pids)
    if ($still.Count -eq 0 -and $apps.Count -eq 0) { break }
    Write-Host "[restart] round $round still busy: ports=$($still -join ',') apps=$($apps -join ',')"
}

$busy = @(Get-ListeningPids)
$apps = @(Get-Bb8Pids)
if ($busy.Count -gt 0 -or $apps.Count -gt 0) {
    Write-Host "[restart] ABORT: ports=$($busy -join ',') apps=$($apps -join ',')"
    Write-Host "[restart] 需要管理员权限才能清掉残留进程"
    exit 1
}

# 2) 启动（普通权限）
#    声纹服务先起：授权闸依赖它识别"谁在说话"
$py = "G:\openmuse\xiaozhi-server\.venv2\Scripts\python311-venv.exe"
Start-Process -FilePath $py -ArgumentList "voiceprint_server.py" -WorkingDirectory $bridgeDir `
    -RedirectStandardOutput "$bridgeDir\voiceprint.log" `
    -RedirectStandardError "$bridgeDir\voiceprint.err.log" -WindowStyle Hidden
Start-Sleep -Seconds 3

& (Join-Path $bridgeDir "start_xiaozhi.ps1")
Start-Sleep -Seconds 4
& (Join-Path $bridgeDir "start_bridge.ps1")
Start-Sleep -Seconds 4

# 3) 确认监听并记录 PID
$newPids = @()
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 2
    $newPids = @(Get-ListeningPids)
    if ($newPids.Count -gt 0) { break }
}
if ($newPids.Count -eq 0) {
    Write-Host "[restart] WARNING: ports not listening yet"
} else {
    $newPids | Set-Content -LiteralPath $pidFile -Encoding ASCII
    $joined = [string]::Join(",", $newPids)
    Write-Host "[restart] new pids: $joined"
}

# 4) 声纹服务必须健康，否则物理动作会被一律拒绝
try {
    $vp = Invoke-WebRequest -UseBasicParsing `
        'http://127.0.0.1:8010/voiceprint/health?key=vp-local-key' -TimeoutSec 5
    Write-Host "[restart] voiceprint healthy: $($vp.Content)"
} catch {
    Write-Host "[restart] WARNING: voiceprint(8010) not healthy - physical actions will be refused"
}
