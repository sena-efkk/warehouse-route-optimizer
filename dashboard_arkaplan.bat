@echo off
chcp 65001 >nul
title Ozdilek Dashboard Baslatici
cd /d "%~dp0"
echo ============================================================
echo  OZDILEK DASHBOARD - ARKA PLANDA BASLATILIYOR
echo  Bu pencereyi kapatabilirsiniz, dashboard calismaya devam eder.
echo  Tarayiciniz 15 saniye sonra acilacak.
echo  Kapatmak icin: dashboard_kapat.bat dosyasina cift tiklayin.
echo ============================================================
echo.
taskkill /f /im pythonw.exe /fi "WINDOWTITLE eq OzdilekStreamlit*" >nul 2>&1
start "OzdilekStreamlit" /min cmd /c ""C:\Python314\pythonw.exe" -m streamlit run dashboard\app.py --server.headless true --server.port 8501 > data\outputs\dashboard_log.txt 2>&1"
start "" cmd /c "timeout /t 15 /nobreak >nul & start http://localhost:8501"
echo.
echo  Dashboard: http://localhost:8501
echo  Log: data\outputs\dashboard_log.txt
timeout /t 5 >nul
exit
