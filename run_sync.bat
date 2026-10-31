@echo off
title ChatGPT to Obsidian Incremental Exporter
echo ========================================================
echo  ChatGPT to Desktop ^& Obsidian Incremental Exporter
echo ========================================================
echo.
cd /d "%~dp0"
python export_to_obsidian.py --web %*
echo.
pause
