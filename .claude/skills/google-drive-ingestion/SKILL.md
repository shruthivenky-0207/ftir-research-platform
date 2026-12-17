---
name: google-drive-ingestion
description: Migrate real lab files from Google Drive to S3 Bronze - Drive API OAuth (desktop client), recursive folder discovery including shared drives, byte-exact original downloads, Google-native export, source metadata preservation (ids, paths, md5, owners, times) and resumable, idempotent transfers. Use for any Drive-to-cloud ingestion task.
---

# Google Drive Ingestion

## Source
Root folder id: `1SxpDtnnNDOHAfX95ot5bYo2_Td3KAJeq` (env `GDRIVE_SOURCE_FOLDER_ID`). Use the **real files only**. Never generate synthetic stand-ins.

## Auth
- Use `google-auth-oauthlib` `InstalledAppFlow` with a **Desktop OAuth client** JSON at `config/secrets/gdrive_client_secret.json`. The user creates it in Google Cloud Console and downloads it themselves; never paste it into chat.
- Scope: `https://www.googleapis.com/auth/drive.readonly` (least privilege).
- Token cache: `config/secrets/gdrive_token.json`. It is git-ignored, so refresh it rather than re-prompting.
- The claude.ai Google Drive connector (MCP) is fine for *browsing and inventory*. Use the Drive API for bulk byte-exact downloads.

## Discovery
- `files.list(q="'<id>' in parents and trashed=false", supportsAllDrives=True, includeItemsFromAllDrives=True, pageSize=1000, fields="nextPageToken, files(id,name,mimeType,size,md5Checksum,sha256Checksum,modifiedTime,createdTime,owners(emailAddress),parents,shortcutDetails)")`
- Recurse with BFS into `application/vnd.google-apps.folder` and carry the relative path. Resolve shortcuts via `shortcutDetails.targetId` and record that a shortcut was followed. Guard against cycles with a visited set.
- Write the inventory to `reports/` (CSV/JSONL) **before** any transfer, and have the user review the counts and sizes.

## Download
- Binary files: `files.get_media` + `MediaIoBaseDownload` (chunked, 8-32 MB) to `data/staging/` or stream to S3. The bytes must be unmodified.
- Google-native docs and sheets have no original bytes. Export them (Sheets -> xlsx/csv, Docs -> docx/pdf) and flag them `exported=true` with the export mime type.
- Verify the Drive `md5Checksum` after download, then compute SHA-256 locally, which becomes the platform's canonical hash.
- Sanitize nothing in content. For S3 keys, keep original names but replace `/` in names, and record the original name in the manifest.

## Resumable / idempotent
- Keep a JSONL state file of the form `{drive_id, md5, status, s3_key, sha256}`. Skip entries already `uploaded` with matching md5.
- Retry 429/5xx with exponential backoff. Handle `downloadQuotaExceeded` / `cannotDownloadAbusiveFile` by logging and continuing.

## Preserved metadata (manifest row)
drive_file_id, drive_path, name, mime_type, size, md5, sha256, created/modified time, owner emails, exported flag, s3_bucket/key/version_id, ingest batch, ingest timestamp (UTC), tool version.

## Lessons (Phase 2, 2026-11-09)
- Riverbed source = 21,265 files / 139.9 GB: `.npz`, FPA `.hdf5` (up to 8.9 GB), Bruker OPUS `.0`, and many prediction `.csv`/`.png` files.
- The Drive OAuth client lives in GCP project `ftir-lab-514206` (tamu.edu org). The authorized account is shruthi._.venky@tamu.edu.
- A home or Wi-Fi uplink (~1-3 MB/s) can't move 100+ GB in a session. Run bulk transfers from inside AWS, or on a wired campus network.
- `migrate_drive_to_s3.py` resumes from S3 itself (metadata sha256 + stored checksum), so re-runs skip verified objects without re-downloading.
