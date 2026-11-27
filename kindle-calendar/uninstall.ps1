# Removes the "Kindle-Calendar" task, its firewall rule and %LOCALAPPDATA%\kindle-calendar
# (program, venv, saved iCal URL, cache and log). Run from an elevated PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
param([int]$Port = 8765)
$TaskName = 'Kindle-Calendar'
$RuleName = 'Kindle Calendar'

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw 'Run this from an elevated (Administrator) PowerShell.'
}

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
  Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
  $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue
  if ($p -and $p.ProcessName -like 'python*') { Stop-Process -Id $p.Id -Force }
}
Start-Sleep -Seconds 1
Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Remove-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA 'kindle-calendar') -ErrorAction SilentlyContinue
'Uninstalled.'
