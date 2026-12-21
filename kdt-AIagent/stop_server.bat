@echo off
chcp 65001 > nul
echo ============================================
echo  AI 에이전트 서버(포트 8000) 종료 중...
echo ============================================

set "FOUND=0"
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000 " ^| findstr "LISTENING"') do (
    echo PID %%a 종료...
    taskkill /F /PID %%a > nul 2>&1
    set "FOUND=1"
)

if "%FOUND%"=="1" (
    echo 서버가 정상적으로 종료되었습니다.
) else (
    echo 포트 8000에서 실행 중인 서버가 없습니다.
)

timeout /t 2 > nul
