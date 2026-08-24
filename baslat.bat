@echo off
chcp 65001 >nul
title Ozdilek Logistics - Simulasyon
cd /d "%~dp0"
rem Google Maps key'ini User ortam degiskeninden aktar (gercek yol rotalari)
for /f "tokens=2,*" %%a in ('reg query "HKCU\Environment" /v GOOGLE_MAPS_API_KEY 2^>nul') do set "GOOGLE_MAPS_API_KEY=%%b"
echo ============================================
echo  OZDILEK LOJISTIK SIMULASYONU BASLIYOR...
echo  (5000 siparis, yaklasik 2-3 dakika surer)
echo ============================================
echo.
python scripts\run_simulation.py --orders 5000
echo.
echo ============================================
echo  ISLEM TAMAMLANDI!
echo  Sonuclar: data\outputs klasorunde
echo  - strateji karsilastirmasi: yukarida
echo  - CSV dosyalari + grafikler + haritalar
echo  Dashboard'u acmak istersen: dashboard.bat
echo ============================================
pause
