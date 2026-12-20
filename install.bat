@echo off
chcp 65001 >nul
echo ============================================================
echo   Installing Gold Spot ^& Thai Gold Analyzer Dependencies
echo   Credit: Suchat50 ^& AntiGravity คู่หูคู่ฮา เน้นมันไม่เน้นรวย
echo ============================================================
echo.
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] ไม่พบ Python ในเครื่อง กรุณาติดตั้ง Python 3.10+ จาก https://www.python.org ก่อนครับ
    pause
    exit /b 1
)
echo Installing required Python packages...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo.
echo [DONE] ติดตั้งเรียบร้อยแล้ว! สามารถดับเบิลคลิก start.bat เพื่อเปิดใช้งานได้ทันทีครับ
pause
