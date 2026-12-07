"""GitHub Private 데이터 리포 → 구글 드라이브 자동 증분 미러링.

GitHub Actions에서 헤드리스로 실행해 차트 이미지(`charts/*.png`, `*.svg`)와
복기 문서(`journal/*.md`, `ledger/trades.csv`, `chats/*.json`, `reports/summary.md`)를
구글 드라이브 `TradingReview/` 폴더로 자동 미러링한다.

인증 환경변수 (둘 중 하나):
1) GOOGLE_TOKEN_JSON: OAuth Refresh Token이 담긴 token.json 문자열 (개인 드라이브 권장)
2) GOOGLE_SERVICE_ACCOUNT_JSON (+ GOOGLE_DRIVE_FOLDER_ID): 서비스 계정 JSON + 공유 폴더 ID

사용 예:
  python -m app.drive_sync --data-dir ./data-repo
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Iterable

from .storage import FOLDER_MIME, SCOPES, _mime_for

SYNC_ROOTS = ("ledger", "charts", "journal", "chats", "executions", "reports")
SYNC_FILES = ("README.md",)


def collect_sync_files(data_dir: Path) -> list[tuple[str, Path]]:
    """동기화 대상 파일의 (상대경로, 절대경로) 목록을 반환한다."""
    out: list[tuple[str, Path]] = []
    for name in SYNC_FILES:
        p = data_dir / name
        if p.is_file():
            out.append((name, p))
    for folder in SYNC_ROOTS:
        root = data_dir / folder
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if p.is_file() and not p.name.startswith("."):
                rel = p.relative_to(data_dir).as_posix()
                out.append((rel, p))
    return out


def _md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _build_headless_drive_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google.oauth2.service_account import Credentials as SACredentials
    from googleapiclient.discovery import build

    token_raw = os.getenv("GOOGLE_TOKEN_JSON", "").strip()
    sa_raw = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()

    if token_raw:
        info = json.loads(token_raw)
        creds = Credentials.from_authorized_user_info(info, SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    if sa_raw:
        info = json.loads(sa_raw)
        creds = SACredentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/drive"])
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    return None


class DriveMirror:
    def __init__(self, service, root_name: str = "TradingReview", root_folder_id: str = ""):
        self.service = service
        self._folder_cache: dict[str, str] = {}
        self.root_id = root_folder_id or self._ensure_folder(root_name, "root")
        self._folder_cache[""] = self.root_id

    def _find(self, name: str, parent_id: str, folder: bool) -> dict | None:
        safe = name.replace("'", "\\'")
        mime_cmp = f"= '{FOLDER_MIME}'" if folder else f"!= '{FOLDER_MIME}'"
        q = f"name = '{safe}' and '{parent_id}' in parents and trashed = false and mimeType {mime_cmp}"
        res = self.service.files().list(
            q=q, spaces="drive", fields="files(id, md5Checksum)", pageSize=1
        ).execute()
        files = res.get("files", [])
        return files[0] if files else None

    def _ensure_folder(self, name: str, parent_id: str) -> str:
        found = self._find(name, parent_id, folder=True)
        if found:
            return found["id"]
        body = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
        return self.service.files().create(body=body, fields="id").execute()["id"]

    def _folder_id(self, folder_path: str) -> str:
        if folder_path in self._folder_cache:
            return self._folder_cache[folder_path]
        parent, _, name = folder_path.rpartition("/")
        fid = self._ensure_folder(name, self._folder_id(parent))
        self._folder_cache[folder_path] = fid
        return fid

    def sync_dir(self, data_dir: Path) -> dict[str, int]:
        from googleapiclient.http import MediaInMemoryUpload

        uploaded = updated = skipped = 0
        for rel, full in collect_sync_files(data_dir):
            folder, _, name = rel.rpartition("/")
            parent_id = self._folder_id(folder)
            existing = self._find(name, parent_id, folder=False)
            local_md5 = _md5_file(full)
            if existing and existing.get("md5Checksum") == local_md5:
                skipped += 1
                continue

            media = MediaInMemoryUpload(full.read_bytes(), mimetype=_mime_for(rel), resumable=False)
            if existing:
                self.service.files().update(fileId=existing["id"], media_body=media).execute()
                updated += 1
            else:
                body = {"name": name, "parents": [parent_id]}
                self.service.files().create(body=body, media_body=media, fields="id").execute()
                uploaded += 1
        return {"uploaded": uploaded, "updated": updated, "skipped": skipped}


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TradingReview 구글 드라이브 증분 미러링")
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--root-folder", default=os.getenv("DRIVE_ROOT_FOLDER", "TradingReview"))
    parser.add_argument("--root-folder-id", default=os.getenv("GOOGLE_DRIVE_FOLDER_ID", ""))
    args = parser.parse_args(list(argv) if argv is not None else None)

    service = _build_headless_drive_service()
    if service is None:
        print("Google Drive credentials not configured (GOOGLE_TOKEN_JSON / GOOGLE_SERVICE_ACCOUNT_JSON). Skipping mirror.")
        return 0

    mirror = DriveMirror(service, root_name=args.root_folder, root_folder_id=args.root_folder_id)
    res = mirror.sync_dir(args.data_dir)
    print(f"Google Drive sync done: uploaded={res['uploaded']}, updated={res['updated']}, skipped={res['skipped']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
