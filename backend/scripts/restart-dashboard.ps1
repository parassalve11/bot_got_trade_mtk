# Restarts the dashboard (Next.js) and the API so they load new code. With -Worker it also restarts
# the trading worker (needed for strategy/config changes); open trades stay in MT5 and the worker
# re-reads them on start. The BYTEFX task loops start everything again within ~10 s.
param([switch]$Worker)
$py = if ($Worker) { 'app\.cli\s+(api|worker)' } else { 'app\.cli\s+api' }
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -eq 'node.exe' -and $_.CommandLine -match 'next') -or
    ($_.Name -match 'python' -and $_.CommandLine -match $py)
} | ForEach-Object {
    Write-Output "Restarting $($_.Name) (pid $($_.ProcessId))"
    Stop-Process -Id $_.ProcessId -Force
}
