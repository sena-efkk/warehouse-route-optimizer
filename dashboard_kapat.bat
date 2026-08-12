@echo off
chcp 65001 >nul
title Ozdilek Dashboard Durdur
echo Dashboard kapatiliyor...
taskkill /f /im pythonw.exe >nul 2>&1
taskkill /f /im streamlit.exe >nul 2>&1
echo Kapandi. Tekrar acmak icin dashboard_arkaplan.bat dosyasina cift tiklayin.
timeout /t 3 >nul
