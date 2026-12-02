# Restarts the dashboard (Next.js) and the API so they load new code.
# The trading worker is NOT touched. The BYTEFX task loops start both again within ~10 s.
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -eq 'node.exe' -and $_.CommandLine -match 'next') -or
    ($_.Name -match 'python' -and $_.CommandLine -match 'app\.cli\s+api')
} | ForEach-Object {
    Write-Output "Restarting $($_.Name) (pid $($_.ProcessId))"
    Stop-Process -Id $_.ProcessId -Force
}
