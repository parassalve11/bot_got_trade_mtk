# One-shot setup of a fresh Windows Server (AWS EC2 / any VPS) for the BYTEFX bot.
#
# Run inside the server, in PowerShell **as Administrator**:
#   Set-ExecutionPolicy -Scope Process Bypass -Force
#   irm https://raw.githubusercontent.com/parassalve11/bot_got_trade_mtk/main/backend/scripts/setup-vps.ps1 -OutFile $env:TEMP\setup-vps.ps1
#   & $env:TEMP\setup-vps.ps1
#
# It installs Python 3.13, Node.js 22 LTS, Git and MetaTrader 5 (newest versions, official sites
# only), clones the repo to C:\bytefx, installs backend + dashboard and opens port 72 in the
# Windows firewall. Re-running is safe.
#
# Secrets are NOT in git: copy backend\.env and frontend\.env.local from the old PC, put the NEW
# MT5 account's MT5_LOGIN / MT5_PASSWORD / MT5_SERVER in backend\.env, then run again with -Start.
# Do not copy trading.db: the journal is bound to one MT5 account, so the server starts fresh.
param(
    [string]$Dir = 'C:\bytefx',
    [string]$Repo = 'https://github.com/parassalve11/bot_got_trade_mtk.git',
    [switch]$Start
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Update-PathFromRegistry {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

function Install-FromUrl([string]$Name, [string]$Url, [string]$InstallerArgs) {
    $file = Join-Path $env:TEMP ([IO.Path]::GetFileName($Url))
    Write-Host "Downloading $Name ..."
    Invoke-WebRequest -Uri $Url -OutFile $file -UseBasicParsing
    Write-Host "Installing $Name ..."
    $p = if ($file -like '*.msi') {
        Start-Process msiexec.exe -ArgumentList "/i `"$file`" $InstallerArgs" -Wait -PassThru
    } else {
        Start-Process -FilePath $file -ArgumentList $InstallerArgs -Wait -PassThru
    }
    if ($p.ExitCode -ne 0) { throw "$Name installer failed with exit code $($p.ExitCode)" }
    Update-PathFromRegistry
}

# --- 1. Tools -----------------------------------------------------------------------------
$py = 'C:\Program Files\Python313\python.exe'
if (-not (Test-Path $py)) {
    $links = (Invoke-WebRequest 'https://www.python.org/ftp/python/' -UseBasicParsing).Links.href
    # Late 3.13.x releases are source-only: take the newest one that has a Windows installer.
    $url = $null
    foreach ($ver in ($links | Where-Object { $_ -match '^3\.13\.\d+/$' } | ForEach-Object { [version]$_.TrimEnd('/') } | Sort-Object -Descending)) {
        $try = "https://www.python.org/ftp/python/$ver/python-$ver-amd64.exe"
        try { Invoke-WebRequest -Uri $try -Method Head -UseBasicParsing | Out-Null; $url = $try; break } catch { }
    }
    if (-not $url) { throw 'No Python 3.13 Windows installer found on python.org' }
    Install-FromUrl 'Python 3.13' $url '/quiet InstallAllUsers=1 PrependPath=1 Include_test=0'
}
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    $sums = (Invoke-WebRequest 'https://nodejs.org/dist/latest-v22.x/SHASUMS256.txt' -UseBasicParsing).Content
    $msi = [regex]::Match($sums, 'node-v[\d.]+-x64\.msi').Value
    Install-FromUrl 'Node.js 22 LTS' "https://nodejs.org/dist/latest-v22.x/$msi" '/quiet /norestart'
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    $rel = Invoke-RestMethod 'https://api.github.com/repos/git-for-windows/git/releases/latest'
    $asset = $rel.assets | Where-Object { $_.name -match '^Git-[\d.]+-64-bit\.exe$' } | Select-Object -First 1
    Install-FromUrl 'Git' $asset.browser_download_url '/VERYSILENT /NORESTART'
}
$mt5 = 'C:\Program Files\MetaTrader 5\terminal64.exe'
if (-not (Test-Path $mt5)) {
    # mt5setup exits 1 when run without a desktop (e.g. over SSH) even when it installed fine.
    try { Install-FromUrl 'MetaTrader 5' 'https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe' '/auto' } catch { }
    if (-not (Test-Path $mt5)) { throw 'MetaTrader 5 did not install - run mt5setup.exe by hand on the desktop.' }
}
Update-PathFromRegistry

# Native tools (git, npm, pip) write progress to stderr; Windows PowerShell 5.1 would treat
# that as a fatal error under 'Stop'. Exit codes are checked explicitly from here on.
$ErrorActionPreference = 'Continue'

# --- 2. Code ------------------------------------------------------------------------------
if (-not (Test-Path (Join-Path $Dir '.git'))) {
    git clone $Repo $Dir
    if ($LASTEXITCODE -ne 0) { throw 'git clone failed (private repo? sign in to GitHub when the window asks).' }
} else {
    git -C $Dir pull --ff-only
    if ($LASTEXITCODE -ne 0) { throw 'git pull failed' }
}

# --- 3. Backend + dashboard ---------------------------------------------------------------
& (Join-Path $Dir 'backend\scripts\setup.ps1') -Python $py
Push-Location (Join-Path $Dir 'frontend')
npm install --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw 'npm install failed' }
Pop-Location

# --- 4. Firewall: dashboard on port 72 (the AWS security group still limits who can reach it)
if (-not (Get-NetFirewallRule -DisplayName 'BYTEFX dashboard 72' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName 'BYTEFX dashboard 72' -Direction Inbound -Protocol TCP -LocalPort 72 -Action Allow | Out-Null
}

# --- 5. Start -----------------------------------------------------------------------------
$envFile = Join-Path $Dir 'backend\.env'
$webEnv = Join-Path $Dir 'frontend\.env.local'
if (-not $Start) {
    Write-Host ''
    Write-Host 'Installed. Next:' -ForegroundColor Green
    Write-Host '  1. Open MetaTrader 5, open the NEW demo account ($1000), turn on Algo Trading.'
    Write-Host "  2. Copy from the old PC:  backend\.env        ->  $envFile"
    Write-Host "                            frontend\.env.local ->  $webEnv"
    Write-Host "     then in $envFile set MT5_LOGIN, MT5_PASSWORD, MT5_SERVER to the NEW account"
    Write-Host "     and MT5_PATH=$mt5"
    Write-Host '  3. Run this script again with -Start'
    return
}
foreach ($f in @($envFile, $webEnv)) { if (-not (Test-Path $f)) { throw "Missing $f - copy it from the old PC first." } }
Push-Location (Join-Path $Dir 'frontend')
npm run build
if ($LASTEXITCODE -ne 0) { throw 'Dashboard build failed' }
Pop-Location
[Environment]::SetEnvironmentVariable('BYTEFX_WEB_HOST', '0.0.0.0', 'Machine')  # dashboard reachable from outside
& (Join-Path $Dir 'backend\scripts\register-tasks.ps1') -Roles api, worker, web
foreach ($t in 'BYTEFX-api', 'BYTEFX-worker', 'BYTEFX-web') { Start-ScheduledTask -TaskName $t }
Write-Host 'BYTEFX is running. Dashboard: http://<this server public IP>:72' -ForegroundColor Green
Write-Host 'Leave Remote Desktop by closing its window (disconnect). Do NOT sign out.'
