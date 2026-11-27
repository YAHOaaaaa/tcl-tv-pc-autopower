# Installs the Kindle calendar server for the current user and starts it:
#   - copies kindlecal\ to %LOCALAPPDATA%\kindle-calendar\app and creates a Python venv next to it
#   - allows TCP $Port in Windows Firewall from the local subnet only (home Wi-Fi)
#   - registers the scheduled task "Kindle-Calendar": runs as you (not elevated) at startup,
#     without needing a logon; falls back to "at logon" if that cannot be registered
# Run from an elevated PowerShell (the firewall rule and the startup task need it):
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
# Run it again after updating the files; the saved iCal URL is kept.
param([int]$Port = 8760)
$ErrorActionPreference = 'Stop'
$TaskName = 'Kindle-Calendar'
$RuleName = 'Kindle Calendar'

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw 'Run this from an elevated (Administrator) PowerShell.'
}

$base = Join-Path $env:LOCALAPPDATA 'kindle-calendar'
$app = Join-Path $base 'app'
$venv = Join-Path $base 'venv'
$data = Join-Path $base 'data'

function Find-Python {
  foreach ($c in @(@('py', '-3'), @('python'))) {
    $cmd = Get-Command $c[0] -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $cmd) { continue }
    $pre = @($c | Select-Object -Skip 1)
    # The Microsoft Store "python.exe" alias fails here (and prints to stderr), so it is skipped.
    try { $out = & $cmd.Source @pre -c 'import sys;print(sys.version_info[0]*100+sys.version_info[1])' 2>$null } catch { continue }
    if ($LASTEXITCODE -eq 0 -and "$out" -match '^\d+$' -and [int]"$out" -ge 310) { return , (@($cmd.Source) + $pre) }
  }
  throw 'Python 3.10 or later was not found. Install it (for example: winget install -e --id Python.Python.3.12), open a new PowerShell and run this again.'
}

function Test-OwnServer {
  try {
    $r = Invoke-WebRequest "http://127.0.0.1:$Port/version" -UseBasicParsing -TimeoutSec 3
    return ("$($r.Headers['Server'])" -like 'kindle-calendar/*')
  } catch { return $false }
}

function Stop-Server {
  if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  }
  # The venv's pythonw.exe runs the real interpreter as a child process (same arguments): stop both.
  # Only "-m kindlecal" processes, so another Python server on the same port is never touched.
  Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match '-m\s+kindlecal\b' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 1
  $other = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($other) {
    # The startup task runs in another logon session, so its command line may be unreadable:
    # our own server is recognised by its "Server: kindle-calendar/..." header instead.
    if (Test-OwnServer) {
      Stop-Process -Id $other.OwningProcess -Force -ErrorAction SilentlyContinue
      Start-Sleep -Seconds 1
    } else {
      $name = (Get-Process -Id $other.OwningProcess -ErrorAction SilentlyContinue).ProcessName
      throw "Port $Port is already used by another program ($name, PID $($other.OwningProcess)). Run again with another port, for example: .\install.ps1 -Port 8770"
    }
  }
}

$py = Find-Python
"Python: $($py -join ' ')"
Stop-Server

New-Item -ItemType Directory -Force $base, $app, $data | Out-Null
$pkg = Join-Path $app 'kindlecal'
if (Test-Path $pkg) { Remove-Item -Recurse -Force $pkg }
Copy-Item (Join-Path $PSScriptRoot 'kindlecal') $app -Recurse
Get-ChildItem $pkg -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
Copy-Item (Join-Path $PSScriptRoot 'requirements.txt') $app -Force

$pyArgs = @($py | Select-Object -Skip 1)
& $py[0] @pyArgs -m venv --clear $venv
if ($LASTEXITCODE) { throw 'Creating the Python venv failed.' }
$venvPython = Join-Path $venv 'Scripts\python.exe'
& $venvPython -m pip install --disable-pip-version-check --upgrade -r (Join-Path $app 'requirements.txt')
if ($LASTEXITCODE) { throw 'pip install failed (is the PC online?).' }

# Render once now: checks the libraries and a Japanese font before the task is registered.
Push-Location $app
try {
  & $venvPython -m kindlecal --port $Port --data $data --once (Join-Path $data 'install-test.png')
  if ($LASTEXITCODE) { throw "Test render failed. See $data\kindle-calendar.log" }
} finally { Pop-Location }
Remove-Item (Join-Path $data 'install-test.png') -ErrorAction SilentlyContinue

Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $RuleName -Description 'Kindle calendar page (kindle-calendar\install.ps1)' `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet -Profile Any | Out-Null

$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m kindlecal --port $Port --data `"$data`"" -WorkingDirectory $app
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
  -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$description = "Serves the Google Calendar image for the Kindle on port $Port ($app)"
try {
  # S4U: runs as you from startup, without a logon and without storing your password.
  $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
  $triggers = @((New-ScheduledTaskTrigger -AtStartup), (New-ScheduledTaskTrigger -AtLogOn -User $user))
  Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Description $description -Force | Out-Null
  $when = 'at startup'
} catch {
  Write-Warning "Could not register a startup task ($($_.Exception.Message)). It will run when you log on instead."
  $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
  Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $user) -Principal $principal -Settings $settings -Description $description -Force | Out-Null
  $when = 'at logon'
}
Start-ScheduledTask -TaskName $TaskName

$ok = $false
for ($i = 0; $i -lt 20 -and -not $ok; $i++) {
  Start-Sleep -Seconds 1
  try { Invoke-WebRequest "http://127.0.0.1:$Port/version" -UseBasicParsing -TimeoutSec 2 | Out-Null; $ok = $true } catch {}
}
if (-not $ok) { Write-Warning "The server is not answering on port $Port. See $data\kindle-calendar.log" }

$ips = @(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } |
  ForEach-Object { $_.IPv4Address } | ForEach-Object { $_.IPAddress })
''
"Installed to $base (task '$TaskName' runs $when)."
"Setup page (this PC only):  http://localhost:$Port/setup"
if ($ips) { foreach ($ip in $ips) { "Open on the Kindle:         http://${ip}:$Port/" } }
else { Write-Warning 'No network address found for this PC.' }
# Through Explorer so the browser does not start elevated.
Start-Process explorer.exe "http://localhost:$Port/setup"
