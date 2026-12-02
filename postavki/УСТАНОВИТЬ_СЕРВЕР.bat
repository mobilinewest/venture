@echo off
chcp 65001 >nul
rem Установка сервера учёта на этот компьютер (из распакованного архива Uchet_programma.zip)
net session >nul 2>&1
if errorlevel 1 (
  echo Нужны права администратора — подтвердите запрос Windows...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
cd /d "%~dp0"
set "PS1=%~dp0tools\configure_server.ps1"
if not exist "%PS1%" set "PS1=%~dp0installer\configure_server.ps1"
if not exist "%PS1%" (
  echo Не найден файл tools\configure_server.ps1 — распакуйте архив полностью.
  pause & exit /b 1
)
echo Папка программы: %~dp0
echo База и программа останутся в ЭТОЙ папке. Лучше заранее перенести папку, например в C:\MobilineUchet
echo (не запускайте из «Загрузок» или прямо из архива).
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" -Dir "%~dp0." -Port 8090
echo.
if errorlevel 1 (echo Установка не завершена — см. сообщение выше.) else (echo Готово. Сервер запускается сам при включении компьютера.)
pause
