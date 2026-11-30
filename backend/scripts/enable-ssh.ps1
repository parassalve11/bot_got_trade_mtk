# Turns on the built-in OpenSSH server on a Windows VPS and allows ONE admin key (public key only).
# Run in PowerShell as Administrator:  irm https://raw.githubusercontent.com/parassalve11/bot_got_trade_mtk/main/backend/scripts/enable-ssh.ps1 | iex
# Remove access later: delete C:\ProgramData\ssh\administrators_authorized_keys
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 | Out-Null
Set-Service sshd -StartupType Automatic
Start-Service sshd
New-ItemProperty -Path "HKLM:\SOFTWARE\OpenSSH" -Name DefaultShell -Value "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -PropertyType String -Force | Out-Null
$k = "C:\ProgramData\ssh\administrators_authorized_keys"
Set-Content -Path $k -Value "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHAwGGNq1zNoiGtOXrabqPnkt98TUr4Dc0lzxPfOpDja bytefx-vps-admin" -Encoding ascii
icacls $k /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F" | Out-Null
if (-not (Get-NetFirewallRule -Name sshd -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name sshd -DisplayName "OpenSSH Server" -Protocol TCP -LocalPort 22 -Action Allow -Direction Inbound | Out-Null
}
Write-Host "SSH READY" -ForegroundColor Green
