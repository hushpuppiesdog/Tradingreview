"""환경 설정. 비밀값은 .env 에서만 읽는다."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# drive: 구글 드라이브(기본) / local: 테스트용 로컬 폴더
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "drive").lower()
DRIVE_ROOT_FOLDER = os.getenv("DRIVE_ROOT_FOLDER", "TradingReview")
GOOGLE_CREDENTIALS_FILE = BASE_DIR / os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")
GOOGLE_TOKEN_FILE = BASE_DIR / os.getenv("GOOGLE_TOKEN_FILE", "token.json")
LOCAL_DATA_DIR = BASE_DIR / os.getenv("LOCAL_DATA_DIR", "local_data")

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.getenv("CLAUDE_EFFORT", "medium")

# 증권사·거래소 API 자동 수집 주기(분). 0이면 끔. 버튼으로 수동 동기화는 항상 가능
SYNC_INTERVAL_MIN = int(os.getenv("SYNC_INTERVAL_MIN", "0"))

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8765"))
TIMEZONE = os.getenv("TIMEZONE", "Asia/Seoul")
