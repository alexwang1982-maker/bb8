$ErrorActionPreference = 'Continue'
$procs = Get-CimInstance Win32_Process |
         Where-Object { $_.Name -in @('python.exe', 'python311-venv.exe') -and
                        $_.CommandLine -like '*bridge.py*' -and
                        $_.CommandLine -notlike '*restart*' }
if (-not $procs) {
    Write-Output "no bridge.py process running"
} else {
    foreach ($p in $procs) {
        Write-Output ("kill PID " + $p.ProcessId)
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
}
Start-Sleep -Seconds 2

# 等端口释放
$freed = $false
for ($i = 0; $i -lt 10; $i++) {
    $busy = Get-NetTCPConnection -LocalPort 8900 -State Listen -ErrorAction SilentlyContinue
    if (-not $busy) { $freed = $true; break }
    Start-Sleep -Seconds 1
}
Write-Output ("port 8900 free: " + $freed)

& "G:\openmuse\xiaozhi-server\bridge\start_bridge.ps1"
Start-Sleep -Seconds 3

$procs2 = Get-CimInstance Win32_Process |
          Where-Object { $_.Name -in @('python.exe', 'python311-venv.exe') -and
                         $_.CommandLine -like '*bridge.py*' }
Write-Output ("bridge.py processes now: " + ($procs2 | Measure-Object).Count)
try {
    $r = Invoke-WebRequest -Uri "http://127.0.0.1:8900/health" -TimeoutSec 10 -UseBasicParsing
    Write-Output ("health: " + $r.StatusCode + " " + $r.Content)
} catch {
    Write-Output ("health FAILED: " + $_.Exception.Message)
}
