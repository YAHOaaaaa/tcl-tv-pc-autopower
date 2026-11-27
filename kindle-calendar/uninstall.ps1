# Removes the "Kindle-Calendar" task, its firewall rule and %LOCALAPPDATA%\kindle-calendar
# (program, venv, saved iCal URL, cache and log). Run from an elevated PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
param([int]$Port = 8760)
$TaskName = 'Kindle-Calendar'
$RuleName = 'Kindle Calendar'

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw 'Run this from an elevated (Administrator) PowerShell.'
}

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
  Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
# Only "-m kindlecal" processes (the venv launcher and its child), never another Python server.
Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -match '-m\s+kindlecal\b' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
# If its command line could not be read, recognise the server by its "Server: kindle-calendar/..." header.
$conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($conn) {
  try {
    $r = Invoke-WebRequest "http://127.0.0.1:$Port/version" -UseBasicParsing -TimeoutSec 3
    if ("$($r.Headers['Server'])" -like 'kindle-calendar/*') { Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 1 }
  } catch {}
}
Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Remove-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA 'kindle-calendar') -ErrorAction SilentlyContinue
'Uninstalled.'
