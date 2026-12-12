$ErrorActionPreference = 'Stop'
$state = Join-Path $PSScriptRoot '.localdb'
New-Item -ItemType Directory -Path $state -Force | Out-Null
New-Item -ItemType File -Path (Join-Path $state 'line-stop.request') -Force | Out-Null
Write-Host 'Stop requested for this folder. Its START window will show Stopped when the bot and tunnel exit.'
