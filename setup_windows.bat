@echo off
REM ============================================================
REM  Setup awal proyek di Windows (venv Python + npm frontend)
REM  Jalankan sekali: setup_windows.bat
REM ============================================================
setlocal
cd /d "%~dp0"

if not exist ".env" (
    echo [INFO] Menyalin .env.example menjadi .env ...
    copy /Y ".env.example" ".env" >nul
    echo [PERHATIAN] Silakan edit file .env dan isi koneksi CockroachDB Anda.
)

if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Membuat virtual environment .venv ...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Gagal membuat venv. Pastikan Python 3.11+ terpasang dan ada di PATH.
        exit /b 1
    )
)

echo [INFO] Menginstal dependensi Python ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

echo [INFO] Menginstal dependensi frontend (npm) ...
pushd frontend
call npm install
if errorlevel 1 ( popd & exit /b 1 )
popd

echo.
echo [SELESAI] Setup berhasil.
echo   1. Seed data      : run_windows.bat seed
echo   2. Jalankan ETL   : run_windows.bat etl
echo   3. Backend        : run_windows.bat backend
echo   4. Frontend       : run_windows.bat frontend
endlocal
