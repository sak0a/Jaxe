@echo off
setlocal
python -B "%~dp0tools\build_windows.py" %*
exit /b %errorlevel%
