@echo off
chcp 65001 >nul
title 数电 Agent 平台
cd /d "%~dp0"
python app.py %*
if errorlevel 1 pause
