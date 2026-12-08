@echo off
chcp 65001 >nul
title 数电 Agent 平台 - 全链条安装器
cd /d "%~dp0"
echo ============================================================
echo   数电 Agent 平台 · 全链条安装器
echo   Agent 本体 + Ollama 运行时 + 千问代码模型 + 环境探测
echo ============================================================
echo.
python installer\bootstrap.py %*
echo.
echo (退出码: %errorlevel%)
pause
