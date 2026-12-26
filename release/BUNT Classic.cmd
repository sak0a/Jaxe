@echo off
rem Opens the earlier launcher window, also when BUNT.exe is here.
start "" powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0jaxe.ps1" -Classic
