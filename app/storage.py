"""저장소 백엔드.

경로 문자열("ledger/trades.csv")로 텍스트 파일을 읽고 쓴다.
- DriveStorage: 구글 드라이브 `TradingReview/` 폴더 아래에 같은 경로 구조로 저장 (기본)
- LocalStorage: 테스트·오프라인 점검용
"""
from __future__ import annotations

import threading
from pathlib import Path

from . import config

FOLDER_MIME = "application/vnd.google-apps.folder"
SCOPES = ["https://www.googleapis.com/auth/drive.file"]  # 앱이 만든 파일만 접근


def _mime_for(path: str) -> str:
    low = path.lower()
    if low.endswith(".csv"):
        return "text/csv"
    if low.endswith(".json"):
        return "application/json"
    if low.endswith(".md"):
        return "text/markdown"
    if low.endswith(".png"):
        return "image/png"
    if low.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if low.endswith(".webp"):
        return "image/webp"
    if low.endswith(".svg"):
        return "image/svg+xml"
    return "text/plain"


class LocalStorage:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def read_text(self, path: str) -> str | None:
        p = self.root / path
        return p.read_text(encoding="utf-8") if p.exists() else None

    def write_text(self, path: str, text: str) -> None:
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    def read_bytes(self, path: str) -> bytes | None:
        p = self.root / path
        return p.read_bytes() if p.exists() else None

    def write_bytes(self, path: str, data: bytes) -> None:
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def location(self) -> str:
        return str(self.root)


class DriveStorage:
    def __init__(self, root_name: str = config.DRIVE_ROOT_FOLDER):
        from googleapiclient.discovery import build

        self.service = build("drive", "v3", credentials=self._credentials(), cache_discovery=False)
        self._ids: dict[str, str] = {}  # 경로 -> 파일/폴더 ID 캐시
        self._lock = threading.Lock()
        self.root_name = root_name
        self.root_id = self._ensure_folder(root_name, "root")
        self._ids[""] = self.root_id

    @staticmethod
    def _credentials():
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow

        creds = None
        if config.GOOGLE_TOKEN_FILE.exists():
            creds = Credentials.from_authorized_user_file(str(config.GOOGLE_TOKEN_FILE), SCOPES)
        if creds and creds.valid:
            return creds
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not config.GOOGLE_CREDENTIALS_FILE.exists():
                raise FileNotFoundError(
                    f"{config.GOOGLE_CREDENTIALS_FILE.name} 가 없습니다. README의 '구글 드라이브 연결' 절차를 따라 주세요."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(config.GOOGLE_CREDENTIALS_FILE), SCOPES)
            creds = flow.run_local_server(port=0)
        config.GOOGLE_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        return creds

    def _find(self, name: str, parent_id: str, folder: bool | None = None) -> str | None:
        q = f"name = '{name}' and '{parent_id}' in parents and trashed = false"
        if folder is True:
            q += f" and mimeType = '{FOLDER_MIME}'"
        elif folder is False:
            q += f" and mimeType != '{FOLDER_MIME}'"
        res = self.service.files().list(q=q, spaces="drive", fields="files(id)", pageSize=1).execute()
        files = res.get("files", [])
        return files[0]["id"] if files else None

    def _ensure_folder(self, name: str, parent_id: str) -> str:
        fid = self._find(name, parent_id, folder=True)
        if fid:
            return fid
        body = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
        return self.service.files().create(body=body, fields="id").execute()["id"]

    def _folder_id(self, folder_path: str) -> str:
        if folder_path in self._ids:
            return self._ids[folder_path]
        parent, _, name = folder_path.rpartition("/")
        fid = self._ensure_folder(name, self._folder_id(parent))
        self._ids[folder_path] = fid
        return fid

    def _file_id(self, path: str) -> str | None:
        if path in self._ids:
            return self._ids[path]
        folder, _, name = path.rpartition("/")
        fid = self._find(name, self._folder_id(folder), folder=False)
        if fid:
            self._ids[path] = fid
        return fid

    def read_bytes(self, path: str) -> bytes | None:
        with self._lock:
            fid = self._file_id(path)
            if not fid:
                return None
            return self.service.files().get_media(fileId=fid).execute()

    def write_bytes(self, path: str, data: bytes) -> None:
        from googleapiclient.http import MediaInMemoryUpload

        media = MediaInMemoryUpload(data, mimetype=_mime_for(path), resumable=False)
        with self._lock:
            fid = self._file_id(path)
            if fid:
                self.service.files().update(fileId=fid, media_body=media).execute()
            else:
                folder, _, name = path.rpartition("/")
                body = {"name": name, "parents": [self._folder_id(folder)]}
                fid = self.service.files().create(body=body, media_body=media, fields="id").execute()["id"]
                self._ids[path] = fid

    def read_text(self, path: str) -> str | None:
        data = self.read_bytes(path)
        return data.decode("utf-8") if data is not None else None

    def write_text(self, path: str, text: str) -> None:
        self.write_bytes(path, text.encode("utf-8"))

    def location(self) -> str:
        return f"Google Drive / {self.root_name}"


def get_storage():
    if config.STORAGE_BACKEND == "local":
        return LocalStorage(config.LOCAL_DATA_DIR)
    return DriveStorage()
