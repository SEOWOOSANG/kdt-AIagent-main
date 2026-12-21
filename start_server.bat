@echo off
chcp 65001 > nul
cd /d "%~dp0"

echo ============================================
echo  오늘 뭐로 결제할까? AI 에이전트 서버 시작
echo ============================================

set "UVICORN_CMD="
if exist "..\.venv\Scripts\uvicorn.exe" set "UVICORN_CMD=..\.venv\Scripts\uvicorn.exe"
if "%UVICORN_CMD%"=="" if exist ".venv\Scripts\uvicorn.exe" set "UVICORN_CMD=.venv\Scripts\uvicorn.exe"
if "%UVICORN_CMD%"=="" set "UVICORN_CMD=uvicorn"

echo [1/2] 사용 실행 파일: %UVICORN_CMD%
echo [2/2] 서버 주소: http://localhost:8000
echo       종료하려면 이 창을 닫거나 stop_server.bat 을 실행하세요.
echo.

start "" http://localhost:8000
"%UVICORN_CMD%" backend.main:app --host 0.0.0.0 --port 8000

pause
