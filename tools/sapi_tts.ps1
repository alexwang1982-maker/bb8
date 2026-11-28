param(
    [Parameter(Mandatory=$true)][string]$Text,
    [Parameter(Mandatory=$true)][string]$OutFile
)
$ErrorActionPreference = 'Stop'
$voice = New-Object -ComObject SAPI.SpVoice
$voice.Volume = 100
$voice.Rate = 0
$voice.Voice = ($voice.GetVoices() | Where-Object { $_.GetDescription() -like 'Microsoft Huihui*' } | Select-Object -First 1)
$stream = New-Object -ComObject SAPI.SpFileStream
$stream.Open($OutFile, 3, $true)
$voice.AudioOutputStream = $stream
$voice.Speak($Text, 0) | Out-Null
$stream.Close()
Write-Output ('wav=' + $OutFile)
