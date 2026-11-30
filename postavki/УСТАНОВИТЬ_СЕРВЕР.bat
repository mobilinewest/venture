@echo off
rem Install accounting server on this computer
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_server.ps1"
