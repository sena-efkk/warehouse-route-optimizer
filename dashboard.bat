@echo off
chcp 65001 >nul
title Ozdilek Dashboard - BU PENCEREYI KAPATMA
cd /d "%~dp0"
rem Google Maps key'ini User ortam degiskeninden aktar (gercek yol rotalari)
for /f "tokens=2,*" %%a in ('reg query "HKCU\Environment" /v GOOGLE_MAPS_API_KEY 2^>nul') do set "GOOGLE_MAPS_API_KEY=%%b"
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
