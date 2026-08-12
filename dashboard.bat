@echo off
chcp 65001 >nul
title Ozdilek Dashboard - BU PENCEREYI KAPATMA
cd /d "%~dp0"
echo ============================================================
echo  OZDILEK LOJISTIK DASHBOARD
echo  Tarayici 10 saniye sonra otomatik acilacak.
echo  Acilmazsa: tarayiciya localhost:8501 yazin.
echo  ONEMLI: Bu pencere acik kaldikca site acik kalir.
echo  Kapatmak icin: bu pencerede CTRL+C, sonra pencereyi kapat.
echo ============================================================
echo.
start "" cmd /c "timeout /t 10 /nobreak >nul & start http://localhost:8501"
streamlit run dashboard\app.py --server.headless true
pause
