<# Отключение сервера учёта: убирает автозапуск и правило брандмауэра. Папка с базой и копиями остаётся. #>
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""; exit }
Stop-ScheduledTask -TaskName "MobilineUchet" -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName "MobilineUchet" -Confirm:$false -ErrorAction SilentlyContinue
Get-NetFirewallRule -DisplayName "Mobiline Uchet *" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Write-Host "Сервер отключён. Данные остались в папке C:\MobilineUchet (baza.sqlite)."
Read-Host "Нажмите Enter, чтобы закрыть"
