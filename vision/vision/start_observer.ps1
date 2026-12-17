# 启动 P1 只读视觉观察器（必须手动执行；不会有任何服务自动拉起它）
#
# 安全闸门（任一不满足就拒绝启动）：
#   1. config.json 里 enabled 必须为 true
#   2. 不能已有实例在跑
#   3. 摄像头必须可 ping 通（可选，用 -SkipPing 跳过）
#
# 用法：
#   powershell -NoProfile -File G:\BB8\vision\start_observer.ps1
#   powershell -NoProfile -File G:\BB8\vision\start_observer.ps1 -SkipPing
param(
    [switch]$SkipPing
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'

$root = 'G:\BB8\vision'
$python = 'C:\Users\[REDACTED_USER]\AppData\Local\Programs\Python\Python312\python.exe'
$cfgPath = if ($env:BB8VISION_CONFIG) { $env:BB8VISION_CONFIG } else { Join-Path $root 'observer\config.json' }

if (-not (Test-Path $python)) { Write-Host "PYTHON_MISSING: $python"; exit 2 }
if (-not (Test-Path $cfgPath)) { Write-Host "CONFIG_MISSING: $cfgPath"; exit 2 }

$cfg = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $cfg.enabled) {
    Write-Host "REFUSED: config.enabled=false。P1 阶段禁止自动/误启动连摄像头。"
    Write-Host "确认供电验收通过后，手动把 $cfgPath 里的 enabled 改成 true。"
    exit 3
}

Push-Location $root
try {
    $check = & $python -m observer.run_observer --check --json | ConvertFrom-Json
    if ($check.lock.held) {
        Write-Host "REFUSED: 已有观察器实例在运行：$($check.lock.owner | ConvertTo-Json -Compress)"
        exit 5
    }

    if (-not $SkipPing) {
        $host_ = $cfg.camera.host
        if (-not (Test-Connection -ComputerName $host_ -Count 2 -Quiet -ErrorAction SilentlyContinue)) {
            Write-Host "REFUSED: $host_ 不可达。先确认摄像头供电/网络，别在掉线状态硬拉流。"
            exit 6
        }
    }

    Write-Host "启动观察器（enabled=true, stream=$($cfg.camera.host):$($cfg.camera.port)$($cfg.camera.path)）"
    $p = Start-Process -FilePath $python `
        -ArgumentList '-m', 'observer.run_observer' `
        -WorkingDirectory $root -PassThru -WindowStyle Hidden `
        -RedirectStandardError (Join-Path $cfg.events.dir 'observer.console.log') `
        -RedirectStandardOutput (Join-Path $cfg.events.dir 'observer.console.out')
    Write-Host "PID=$($p.Id)，日志：$($cfg.log.file)，状态：$($cfg.runtime.status_file)"
} finally {
    Pop-Location
}
