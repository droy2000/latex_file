from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/drive.file"]

flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
creds = flow.run_local_server(port=0)

with open("token.json", "w", encoding="utf-8") as f:
    f.write(creds.to_json())

service = build("drive", "v3", credentials=creds, cache_discovery=False)
folder = service.files().create(
    body={"name": "BMS_Report_App", "mimeType": "application/vnd.google-apps.folder"},
    fields="id",
).execute()

print("\n[OK] token.json saved (locked to app-created files ONLY)!")
print("Use this GDRIVE_FOLDER_ID =", folder["id"])