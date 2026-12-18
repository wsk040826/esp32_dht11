@echo off
chcp 65001 >nul
title cpolar 国内公网隧道 + 二维码
cd /d "%~dp0.."
set "PY=python"
if exist "upper_layer\.venv\Scripts\python.exe" set "PY=upper_layer\.venv\Scripts\python.exe"
"%PY%" "tools\cpolar_tunnel.py" %*
echo.
pause
