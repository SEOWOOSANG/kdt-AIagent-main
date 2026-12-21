#!/usr/bin/env bash
PIDS=$(lsof -ti :8000 2>/dev/null || fuser 8000/tcp 2>/dev/null || true)
if [ -n "$PIDS" ]; then
  kill $PIDS 2>/dev/null || true
  echo "포트 8000 서버를 종료했습니다."
else
  echo "포트 8000에서 실행 중인 서버가 없습니다."
fi
