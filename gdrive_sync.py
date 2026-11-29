import os
import sys
import json
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

SCOPES = ["https://www.googleapis.com/auth/drive.file"]

BASE_DIR = (
    os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)
TOKEN_FILE = os.path.join(BASE_DIR, "token.json")
CONFIG_FILE = os.path.join(BASE_DIR, "gdrive_config.json")


def get_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_config(folder_id, enabled=True):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump({"folder_id": (folder_id or "").strip(), "enabled": enabled}, f, indent=2)


def get_folder_id():
    env_id = (os.environ.get("GDRIVE_FOLDER_ID") or "").strip()
    return env_id or (get_config().get("folder_id") or "").strip()


def is_enabled():
    cfg = get_config()
    if cfg.get("enabled") is False and not os.environ.get("GDRIVE_FOLDER_ID"):
        return False
    return bool(get_folder_id() and (os.environ.get("GDRIVE_TOKEN_JSON") or os.path.exists(TOKEN_FILE)))


def _get_service():
    token_raw = os.environ.get("GDRIVE_TOKEN_JSON")
    if token_raw:
        creds = Credentials.from_authorized_user_info(json.loads(token_raw), SCOPES)
    else:
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _find_child(service, parent_id, name, mime_type=None):
    safe = name.replace("'", "\\'")
    q = f"'{parent_id}' in parents and name = '{safe}' and trashed = false"
    if mime_type:
        q += f" and mimeType = '{mime_type}'"
    res = service.files().list(q=q, fields="files(id, name)", pageSize=10).execute()
    files = res.get("files", [])
    return files[0]["id"] if files else None


def _get_or_create_images_folder(service, root_folder_id):
    folder_mime = "application/vnd.google-apps.folder"
    fid = _find_child(service, root_folder_id, "images", folder_mime)
    if fid:
        return fid
    meta = {"name": "images", "mimeType": folder_mime, "parents": [root_folder_id]}
    created = service.files().create(body=meta, fields="id").execute()
    return created["id"]


def _download_file(service, file_id, dest_path):
    req = service.files().get_media(fileId=file_id)
    with open(dest_path, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, req)
        done = False
        while not done:
            _, done = downloader.next_chunk()


def upload_or_update(local_path, drive_name, parent_id=None):
    if not is_enabled() or not os.path.exists(local_path):
        return
    service = _get_service()
    root_id = get_folder_id()
    target_parent = parent_id or root_id

    existing_id = _find_child(service, target_parent, drive_name)
    media = MediaFileUpload(local_path, resumable=True)
    if existing_id:
        service.files().update(fileId=existing_id, media_body=media).execute()
    else:
        meta = {"name": drive_name, "parents": [target_parent]}
        service.files().create(body=meta, media_body=media, fields="id").execute()
    print(f"[GDRIVE OK] Uploaded {drive_name}")


def upload_image(local_path, filename):
    if not is_enabled() or not os.path.exists(local_path):
        return
    service = _get_service()
    img_folder_id = _get_or_create_images_folder(service, get_folder_id())
    upload_or_update(local_path, filename, parent_id=img_folder_id)


def sync_down(db_path, img_dir):
    if not is_enabled():
        return False, "Google Drive sync not enabled."
    try:
        service = _get_service()
        root_id = get_folder_id()

        # Safely download bms_data.db to .tmp first, clear old WAL files, then swap
        db_id = _find_child(service, root_id, "bms_data.db")
        if db_id:
            tmp_path = db_path + ".tmp"
            _download_file(service, db_id, tmp_path)
            for suffix in ("-wal", "-shm"):
                side_file = db_path + suffix
                if os.path.exists(side_file):
                    os.remove(side_file)
            os.replace(tmp_path, db_path)
            print("[GDRIVE OK] Loaded bms_data.db from Google Drive.")

        # Download any missing images into images/
        img_folder_id = _get_or_create_images_folder(service, root_id)
        res = service.files().list(
            q=f"'{img_folder_id}' in parents and trashed = false",
            fields="files(id, name)",
            pageSize=1000,
        ).execute()
        for f in res.get("files", []):
            dest = os.path.join(img_dir, f["name"])
            if not os.path.exists(dest):
                _download_file(service, f["id"], dest)

        return True, f"Synced DB and {len(res.get('files', []))} images from Google Drive."
    except Exception as e:
        print(f"[GDRIVE WARN] Sync failed: {e}")
        return False, str(e)


def sync_down_on_startup(db_path, img_dir):
    return sync_down(db_path, img_dir)