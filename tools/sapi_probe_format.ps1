$ErrorActionPreference = 'Stop'
$v = New-Object -ComObject SAPI.SpVoice
$s = New-Object -ComObject SAPI.SpMemoryStream
Write-Output ('type=' + $s.Format.Type + ' channels=' + $s.Format.ChannelCount + ' rate=' + $s.Format.SamplesPerSecond + ' bits=' + $s.Format.BitsPerSample + ' bytes=' + $s.Format.BytesPerSample + ' align=' + $s.Format.BlockAlign)
$v.Voice = ($v.GetVoices() | Where-Object { $_.GetDescription() -like 'Microsoft Huihui*' } | Select-Object -First 1)
Write-Output ('voice=' + $v.Voice.GetDescription())
