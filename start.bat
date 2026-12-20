@echo off
chcp 65001 >nul
echo ============================================================
echo   Gold Spot & Thai Gold Analyzer + Auto Paper-Trading
echo   Credit: Suchat50 ^& AntiGravity คู่หูคู่ฮา เน้นมันไม่เน้นรวย
echo ============================================================
echo.
echo Starting server on http://127.0.0.1:8899 ...
start "" http://127.0.0.1:8899
python app.py
pause
