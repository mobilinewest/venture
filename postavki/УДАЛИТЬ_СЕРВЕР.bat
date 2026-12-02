@echo off
chcp 65001 >nul
rem Отключение сервера учёта: убирает автозапуск и правила брандмауэра. База (baza.sqlite) НЕ удаляется.
net session >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
set "PS1=%~dp0tools\configure_server.ps1"
if not exist "%PS1%" set "PS1=%~dp0installer\configure_server.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" -Dir "%~dp0." -Remove
pause
