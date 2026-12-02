@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  echo [설치] 가상환경을 만들고 패키지를 설치합니다...
  python -m venv .venv || goto :err
  .venv\Scripts\python -m pip install -q -r requirements.txt || goto :err
)
if not exist .env (
  copy .env.example .env >nul
  echo [안내] .env 파일을 만들었습니다. ANTHROPIC_API_KEY 를 채운 뒤 다시 실행하세요.
  notepad .env
  exit /b 1
)
.venv\Scripts\python -m app.server
pause
exit /b 0
:err
echo 설치 중 오류가 발생했습니다.
pause
exit /b 1
