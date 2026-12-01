# Repairs the server's OpenSSH config and starts sshd (run in PowerShell as Administrator).
# Removes auth lines this Windows OpenSSH version does not accept, then starts the service.
$f = 'C:\ProgramData\ssh\sshd_config'
(Get-Content $f) |
    Where-Object { $_ -notmatch '^(KbdInteractiveAuthentication|ChallengeResponseAuthentication|PasswordAuthentication)\s' } |
    Set-Content $f -Encoding ascii
Start-Service sshd
Get-Service sshd
