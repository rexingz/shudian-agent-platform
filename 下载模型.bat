@echo off
chcp 65001 >nul
title 数电 Agent 平台 - 模型下载器
cd /d "%~dp0"
echo ============================================================
echo   数电 Agent 平台 · 一键下载器
echo   - 自动下载/安装 Ollama（缺失时）
echo   - 下载千问代码模型并导入 Ollama
echo   - 断点续传 + SHA256 校验 + 冒烟验证
echo ============================================================
echo.
python tools\setup_model.py %*
echo.
echo (退出码: %errorlevel%)
pause
