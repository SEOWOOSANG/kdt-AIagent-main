@echo off
chcp 65001 > nul
cd /d "%~dp0"

echo ============================================
echo  오늘 뭐로 결제할까? AI 에이전트 서버 시작
echo ============================================

set "PYTHON_CMD="
if exist ".venv\Scripts\python.exe" set "PYTHON_CMD=.venv\Scripts\python.exe"
if "%PYTHON_CMD%"=="" if exist "..\.venv\Scripts\python.exe" set "PYTHON_CMD=..\.venv\Scripts\python.exe"
if "%PYTHON_CMD%"=="" if exist "..\..\.venv\Scripts\python.exe" set "PYTHON_CMD=..\..\.venv\Scripts\python.exe"
if "%PYTHON_CMD%"=="" set "PYTHON_CMD=python"

echo [1/2] 사용 실행 파일: %PYTHON_CMD%
echo [2/2] 서버 주소: http://localhost:8000
echo       종료하려면 이 창을 닫거나 stop_server.bat 을 실행하세요.
echo.

start "" /b powershell.exe -NoProfile -WindowStyle Hidden -Command "for ($i = 0; $i -lt 120; $i++) { try { $r = Invoke-WebRequest -Uri 'http://localhost:8000' -UseBasicParsing -TimeoutSec 1; if ($r.StatusCode -eq 200) { Start-Process chrome.exe 'http://localhost:8000'; exit } } catch {}; Start-Sleep -Seconds 1 }"
"%PYTHON_CMD%" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

pause
