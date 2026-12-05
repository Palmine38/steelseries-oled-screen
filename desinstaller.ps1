# Retire le lancement automatique d'OLED Dash et arrête l'appli.
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}
Unregister-ScheduledTask -TaskName 'OLED Dash' -Confirm:$false -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" |
    Where-Object { $_.CommandLine -like '*oled_dash.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Write-Host 'OLED Dash désinstallé.'
