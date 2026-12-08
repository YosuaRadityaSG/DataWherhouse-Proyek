@echo off
REM ============================================================
REM  Perintah-perintah proyek untuk Windows
REM  Pemakaian: run_windows.bat <perintah> [argumen tambahan]
REM ============================================================
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
set "PYTHONUTF8=1"

if not exist "%PY%" (
    echo [ERROR] .venv belum ada. Jalankan setup_windows.bat terlebih dahulu.
    exit /b 1
)

set "CMD=%~1"
if "%CMD%"=="" goto :help
shift

if /I "%CMD%"=="cluster"   ( "%PY%" scripts\cluster_manage.py %1 %2 %3 %4 & goto :eof )
if /I "%CMD%"=="seed"      ( "%PY%" scripts\seed_oltp.py --reset %1 %2 %3 & goto :eof )
if /I "%CMD%"=="etl"       ( "%PY%" -m etl.run_pipeline %1 %2 %3 & goto :eof )
if /I "%CMD%"=="simulate"  ( "%PY%" scripts\simulate_changes.py %1 %2 %3 & goto :eof )
if /I "%CMD%"=="demo"      ( "%PY%" scripts\demo_concurrent_booking.py --cleanup %1 %2 %3 & goto :eof )
if /I "%CMD%"=="verify"    ( "%PY%" scripts\verify_all.py %1 %2 %3 & goto :eof )
if /I "%CMD%"=="test"      ( "%PY%" -m pytest -v %1 %2 %3 & goto :eof )
if /I "%CMD%"=="backend"   ( "%PY%" -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload & goto :eof )
if /I "%CMD%"=="frontend"  ( pushd frontend & call npm run dev & popd & goto :eof )
if /I "%CMD%"=="all" (
    start "Backend FastAPI" cmd /k ""%PY%" -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload"
    start "Frontend Vite" cmd /k "cd /d frontend && npm run dev"
    goto :eof
)

:help
echo Pemakaian: run_windows.bat ^<perintah^>
echo.
echo   cluster    Kelola cluster 3-node secure (setup / serve / status / stop / start)
echo   seed       Seed master + transaksi (>= 1 juta baris) ke CockroachDB (reset)
echo   etl        Jalankan pipeline ETL (CockroachDB -^> Lake -^> DW)
echo   simulate   Simulasi perubahan master (SCD 2/6) + transaksi baru
echo   demo       Demo konkurensi 2 user booking (backend harus jalan)
echo   verify     Jalankan scripts\verify_all.py
echo   test       Jalankan pytest
echo   backend    Jalankan FastAPI di port 8000
echo   frontend   Jalankan Vite dev server di port 5173
echo   all        Buka backend + frontend di 2 jendela terpisah
endlocal
