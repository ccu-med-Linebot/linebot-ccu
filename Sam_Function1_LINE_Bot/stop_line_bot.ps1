$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$state = Join-Path $root '.localdb'
$python = Join-Path $root '.venv\Scripts\python.exe'
$tunnel = Join-Path $state 'cloudflared.exe'
New-Item -ItemType Directory -Path $state -Force | Out-Null
New-Item -ItemType File -Path (Join-Path $state 'line-stop.request') -Force | Out-Null
$rows = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'cloudflared.exe'")
$botRows = @($rows | Where-Object {
    $candidate = $_
    $_.Name -eq 'python.exe' -and $_.CommandLine -match 'uvicorn\s+line_bot:app\s' -and
    $_.CommandLine -match '--port\s+8001(?:\s|$)' -and (
        $_.ExecutablePath -eq $python -or
        ($_.CommandLine -and $_.CommandLine.Contains($root + '"')) -or
        ($rows | Where-Object { $_.ProcessId -eq $candidate.ParentProcessId -and $_.ExecutablePath -eq $python })
    )
})
$tunnelRows = @($rows | Where-Object {
    $_.ExecutablePath -eq $tunnel -and $_.CommandLine -like '*tunnel --url http://127.0.0.1:8001*'
})
foreach ($process in @($tunnelRows + $botRows)) {
    if (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue) {
        Stop-Process -Id $process.ProcessId -ErrorAction SilentlyContinue
    }
}
$remaining = @($tunnelRows + $botRows | Where-Object {
    Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue
})
if ($remaining.Count) { throw 'A LINE service did not stop. Try STOP again.' }
if (Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 8001 is still in use. STOP did not close an unrecognized process.'
}
Write-Host 'LINE Bot and its tunnel are stopped. Double-click START-LINE-BOT.cmd to run them again.'
