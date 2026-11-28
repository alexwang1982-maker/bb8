param(
    [Parameter(Mandatory=$true)][string]$SpeakFile,
    [Parameter(Mandatory=$true)][string]$RecordFile,
    [Parameter(Mandatory=$true)][int]$Seconds
)
$ErrorActionPreference = 'Stop'
$ffmpeg = 'G:\openmuse\ffmpeg\ffmpeg.exe'
$mic = '@device_cm_{33D9A762-90C8-11D0-BD43-00A0C911CE86}\wave_{39150B91-56B0-47CF-8017-546D3FF0973A}'
$args = @('-hide_banner','-loglevel','error','-f','dshow','-i',('audio=' + $mic),'-t',[string]$Seconds,'-ar','16000','-ac','1','-c:a','pcm_s16le','-y',$RecordFile)
$proc = Start-Process -FilePath $ffmpeg -ArgumentList $args -PassThru -WindowStyle Hidden
Start-Sleep -Milliseconds 500
$player = New-Object System.Media.SoundPlayer
$player.SoundLocation = $SpeakFile
$player.PlaySync()
$proc.WaitForExit()
if (-not (Test-Path -LiteralPath $RecordFile)) { throw 'recording missing' }
Write-Output ('recorded=' + (Get-Item -LiteralPath $RecordFile).Length)
