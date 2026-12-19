# stop_observer.ps1 的 Windows 进程句柄助手（由 stop_observer.ps1 从同目录点源加载）
#
# D6-review2-final：
#   1) OpenProcess 打开句柄后，所有失败/异常路径都在返回前 CloseHandle；
#      只有 Ok=$true 时把句柄所有权交给调用方。
#   2) Wait-BB8ProcessExit 返回结构化状态：EXITED / TIMEOUT / FAILED / UNKNOWN。
#      只有 TIMEOUT 允许继续等待或进入超时强杀；FAILED/UNKNOWN 一律 REFUSED。
# 句柄持有期间 Windows 不回收该 PID，等待窗口内不存在 PID 复用。
if (-not ('BB8VisionNative' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class BB8VisionNative {
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern IntPtr OpenProcess(uint dwDesiredAccess, bool bInheritHandle, uint dwProcessId);
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool CloseHandle(IntPtr hObject);
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern uint GetProcessId(IntPtr hProcess);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    public static extern bool QueryFullProcessImageNameW(IntPtr hProcess, uint dwFlags, StringBuilder lpExeName, ref uint lpdwSize);
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern uint WaitForSingleObject(IntPtr hHandle, uint dwMilliseconds);
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool TerminateProcess(IntPtr hProcess, uint uExitCode);
}
'@
}

$script:WAIT_OBJECT_0 = 0
$script:WAIT_TIMEOUT = 258
$script:WAIT_FAILED = 4294967295          # 0xFFFFFFFF
# PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE | SYNCHRONIZE
$script:BB8_PROCESS_ACCESS = 0x1000 -bor 0x0001 -bor 0x00100000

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

function Close-BB8ProcessHandle {
    param([IntPtr]$Handle)
    if ($Handle -ne [IntPtr]::Zero) {
        try { [void][BB8VisionNative]::CloseHandle($Handle) } catch { }
    }
}

function Get-BB8VerifiedObserverHandle {
    param(
        [int]$ProcessId,
        [string]$ExpectedPythonPath,
        [string]$Root
    )
    $handle = [BB8VisionNative]::OpenProcess($script:BB8_PROCESS_ACCESS, $false, [uint32]$ProcessId)
    if ($handle -eq [IntPtr]::Zero) {
        # 没有拿到句柄，没有需要释放的资源
        return @{ Ok = $false; Reason = 'OpenProcess 失败（进程已退出或无权限）' }
    }

    # 从这里开始任何退出都必须先释放句柄；只有 $verified 非 null 时才转移所有权。
    $verified = $null
    $reason = $null
    try {
        # 1) 句柄本身必须指向最初读到的 pid
        $actualPid = [int][BB8VisionNative]::GetProcessId($handle)
        if ($actualPid -ne $ProcessId) {
            $reason = "句柄指向 pid=$actualPid，与 status.json 的 $ProcessId 不符"
        }

        # 2) 从句柄读启动路径（不经过 WMI，避免把别的进程信息张冠李戴）
        $imagePath = $null
        $procName = $null
        if (-not $reason) {
            $sb = New-Object System.Text.StringBuilder 1024
            $size = [uint32]$sb.Capacity
            if (-not [BB8VisionNative]::QueryFullProcessImageNameW($handle, 0, $sb, [ref]$size)) {
                $reason = 'QueryFullProcessImageNameW 失败，读不到句柄对应进程的启动路径'
            } else {
                $imagePath = $sb.ToString()
                $procName = Split-Path $imagePath -Leaf
            }
        }

        # 3) 句柄仍被持有 → 同一 pid 不可能被复用，此时 WMI 查到的必然是同一进程。
        #    命令行只能从 WMI 拿；拿不到就失败关闭（不猜）。
        $proc = $null
        if (-not $reason) {
            $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction SilentlyContinue
            if (-not $proc) {
                $reason = 'WMI 读不到该 pid 的进程信息'
            } elseif ($proc.Name -ne 'python.exe' -or $procName -ne 'python.exe') {
                $reason = "进程名是 $procName / $($proc.Name)，不是 python.exe"
            } elseif (-not $proc.ExecutablePath -or
                     $imagePath -ine $ExpectedPythonPath -or
                     $proc.ExecutablePath -ine $ExpectedPythonPath) {
                $reason = "句柄路径=$imagePath；WMI 路径=$($proc.ExecutablePath)；期望=$ExpectedPythonPath"
            } elseif (-not (Test-BB8ObserverCommandLine -CommandLine $proc.CommandLine -Root $Root)) {
                $reason = '命令行未包含 G:\BB8\vision_p2\vision 下的 observer.run_observer / run_observer.py 完整路径'
            }
        }

        if (-not $reason) {
            $verified = @{
                Ok           = $true
                Handle       = $handle
                ProcessId    = $ProcessId
                ImagePath    = $imagePath
                CommandLine  = $proc.CommandLine
                CreationDate = $proc.CreationDate
            }
        }
    } catch {
        $reason = "身份核验异常：$($_.Exception.Message)"
    }

    if ($verified) {
        # 成功：句柄所有权转移给调用方，调用方负责在 finally 里关闭
        return $verified
    }

    # 所有失败 / 异常路径：先关闭句柄，再把失败原因交回调用方
    Close-BB8ProcessHandle -Handle $handle
    return @{ Ok = $false; Reason = $reason }
}

function Wait-BB8ProcessExit {
    param([IntPtr]$Handle, [int]$Milliseconds)
    $r = [BB8VisionNative]::WaitForSingleObject($Handle, [uint32]$Milliseconds)
    if ($r -eq $script:WAIT_OBJECT_0) {
        return @{ State = 'EXITED'; WaitResult = $r }
    }
    if ($r -eq $script:WAIT_TIMEOUT) {
        return @{ State = 'TIMEOUT'; WaitResult = $r }
    }
    if ($r -eq $script:WAIT_FAILED) {
        $err = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
        return @{ State = 'FAILED'; WaitResult = $r; Error = $err }
    }
    return @{ State = 'UNKNOWN'; WaitResult = $r }
}

function Stop-BB8ProcessHandle {
    param([IntPtr]$Handle)
    return [BB8VisionNative]::TerminateProcess($Handle, [uint32]1)
}
