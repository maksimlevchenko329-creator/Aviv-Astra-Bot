# 🌌 Aviv Astra

**Project version:** 3.36.108  
**Runtime:** Python 3.12 / python-telegram-bot 22.8  
**Hosting target:** Kerit Cloud

Aviv Astra is a Telegram assistant with registration approval, access moderation, a Chat Automation Secretary, an authenticated management API, and a companion Android application. The bot, Android app and Windows Desktop client always use one shared project version.

## Deployment

1. Use Python 3.12.
2. Upload the contents of the verified bot ZIP or deploy the repository. After the release branch is built, the stable package is published as `bot-v3.36.108` in GitHub Releases; upload that ZIP to Kerit Cloud.
3. Set the start command to `python -u main.py`.
4. Configure these environment variables in the hosting panel:
   - `BOT_TOKEN` - token from @BotFather.
   - `OWNER_USER_IDS` - comma-separated Telegram IDs of owners.
   - `PROJECT_VERSION` - shared version displayed by the bot and app; for this release: `3.36.108`.
   - `DB_PATH` - optional SQLite path; default `data/aviv_astra.sqlite3`.
   - `MEDIA_DIR` - temporary cloud media staging directory; default `data/media`.
   - `LOG_LEVEL` - optional logging level; default `INFO`.
   - `API_ENABLED` - enable the management API; default `1`.
   - `API_HOST` - API bind address; default `0.0.0.0`.
   - `API_PORT` - API port; default `8000`; hosting `PORT` takes precedence.
   - `CLOUDFLARE_TUNNEL_ENABLED` - enable the HTTPS Quick Tunnel; default `1`.
   - `SUPABASE_GATEWAY_API_URL` - permanent Supabase Edge Function gateway URL.
   - `SUPABASE_GATEWAY_UPDATE_TOKEN` - secret used by the bot to update the current origin. Set it only in the hosting environment; never commit its value.
5. Keep both the SQLite database and `MEDIA_DIR` on persistent storage. Back up the entire `data/` directory; it contains the message archive and downloaded media.
6. Start the bot and check its startup notification and hosting logs.

Do not overwrite the live `.env` or database when replacing application files. The bot uses Telegram long polling; a Telegram webhook is not required.

## Android app connection

At startup, the bot launches the management API and, when enabled, a Cloudflare Quick Tunnel. After DNS, TLS and `/v1/health` checks pass, the bot publishes the current tunnel origin to the Supabase Gateway. Android and Desktop connect through the permanent Supabase URL automatically; no temporary tunnel URL needs to be pasted. To pair Android, send `/linkapp` to the bot and enter the one-time code.

Pairing codes are single-use and expire after five minutes. App session tokens are stored hashed in the bot database; the Android app protects its session token with Android Keystore. API data endpoints require a valid bearer session.

Cloudflare Quick Tunnels are intended for testing and development. They have no uptime guarantee, and their hostname changes when a new tunnel is created. After a bot restart, the bot publishes the newly verified Quick Tunnel origin to the Supabase Gateway automatically. Android and Desktop clients use the permanent Supabase Edge Function URL; the gateway stores the current origin in the protected `gateway_config` table and proxies `/v1/*` requests. The gateway does not keep the bot online: the Kerit host and Quick Tunnel must still be running.

## Windows Desktop pairing

The Windows client requests a short-lived pairing challenge from `POST /v1/desktop/pairing`. Its QR code contains `https://t.me/AvivAstra_bot?start=UNIQUE_CODE`. Opening the link in the bot approves the pending PC for the Telegram account, after which the desktop client polls `POST /v1/desktop/pairing/poll` using a separate secret that is never placed in the QR code.

Manual fallback: open `https://t.me/AvivAstra_bot?start=link_pc` on the phone, enter the uppercase code shown by the PC, and the same pending challenge is approved. QR/manual codes are single-use and expire after five minutes. Only owners and approved accounts may approve a PC. Desktop sessions are tagged as `desktop`; existing Android pairing through `/linkapp` and `/v1/auth/exchange` remains supported.

## API endpoints

- `GET /v1/health` - public health check.
- `POST /v1/auth/exchange` - exchange a one-time Android pairing code.
- `POST /v1/desktop/pairing` and `POST /v1/desktop/pairing/poll` - create and complete a phone-approved Windows pairing.
- `POST /v1/desktop/files/send` - stores one file from an authenticated Desktop session (up to 20 MB) in temporary server storage for seven days.
- `GET /v1/desktop/files` - lists unexpired files belonging to the authenticated Telegram account.
- `GET /v1/desktop/files/{file_id}` - downloads a file only for a session belonging to its owner account. Expired files are removed by the hourly cleanup worker.
- `GET /v1/auth/me` - inspect the current app session.
- `POST /v1/auth/revoke` - revoke the current app session.
- `GET /v1/overview` - management summary.
- `GET /v1/events` - message, edit, and deletion journal.
- `GET /v1/conversations` and `GET /v1/conversations/{connection_id}/{chat_id}` - archived conversations.
- `GET /v1/media/{connection_id}/{chat_id}/{message_id}` - authenticated media endpoint for photos, stickers, videos, animations, audio, voice messages, video notes, and documents.
- `GET /v1/users`, `GET/POST /v1/moderation`, and `GET/PATCH /v1/connections` - owner management.
- `GET/PATCH /v1/profile` and profile-photo endpoints - Telegram profile management.

Never put the Telegram bot token in the Android app or expose the API over public plain HTTP.

## Registration and access

Registration collects name, age, gender, and Telegram username; Telegram ID is obtained automatically. Owners approve or reject submitted applications.

Access states:
- `owner` - owner access.
- `approved` - approved user.
- `unregistered` - may begin registration.
- `pending` - application awaiting review.
- `rejected` - application rejected.
- `pupi` - temporary restriction that expires automatically.
- `blacklisted` - indefinite restriction removed manually by an owner.

Blacklisted users receive a denial message at most once every five seconds. Pupi-listed users are not notified on ordinary messages; registration attempts are denied and logged for the owner.

## Commands

Owner commands:
- `/pending`, `/users`
- `/restrict blacklist USER_ID [reason]`
- `/restrict pupi USER_ID DAYS [reason]`
- `/unrestrict USER_ID`
- `/blacklist`, `/pupi`, `/connections`
- `/logger`, `/stats`

User commands:
- `/start`, `/menu`, `/profile`, `/help`, `/register`, `/status`, `/ping`, `/about`, `/secretary`, `/id`.

Manually typed commands prefixed with `!` are also parsed. Telegram's command menu itself supports slash commands only.

## Chat Automation Secretary

Connect the bot using Telegram Settings → Account → Chat Automation. The bot owner must enable Secretary Mode in @BotFather. The Secretary processes only the connected-account updates Telegram delivers for selected chats and granted rights.

The archive stores message text, metadata, edited versions, and deletion markers in SQLite. Media attachments are downloaded into `MEDIA_DIR` and indexed in the `media_files` table, including separate media versions after edits. Media files remain on the server until the Android app downloads them and confirms the local copy with SHA-256. The server then retains the cloud copy for 7 additional days before deleting the physical file; message metadata and event history remain in SQLite. Files without a verified app acknowledgement are never automatically deleted. Keep the data directory on persistent storage and monitor available disk space. Telegram Bot API cloud downloads are subject to Telegram file-size limits; if a file cannot be downloaded, the failure is recorded in the bot log. Telegram deletion updates do not identify who deleted a message.

## Project structure

- `main.py` - application assembly, startup notifications, error handling, and polling.
- `config.py` - configuration and `.env` loading.
- `functions/database.py` - SQLite schema and persistence.
- `functions/access.py` - access checks and moderation notices.
- `functions/registration.py` - registration flow.
- `functions/admin.py` - owner moderation panels and callbacks.
- `functions/user.py` - user-facing menus, profile, and help.
- `functions/router.py` - command routing and message handling.
- `functions/logger.py` - Secretary notifications and archive.
- `functions/api.py` - authenticated app API.
- `functions/app_auth.py` - pairing codes and app sessions.
- `functions/app_management.py` - app management routes and owner notifications.
- `functions/tunnel.py` - verified Cloudflare Quick Tunnel startup.

## Security and data

Never commit live `.env` files, bot tokens, or signing secrets. Restrict access to the SQLite database and `MEDIA_DIR`: they contain Telegram identifiers, registration details, message content, and potentially private attachments. Unacknowledged media remains on the server. After a verified local app download, its cloud copy is removed after 7 days; the local Android copy remains until app data is cleared or the app is uninstalled. Back up both the database and media directory together.


## Smart Media Archive (v2.15.49)

Медиа синхронизируется в локальный архив Android-приложения. Приложение подтверждает загрузку только после записи файла и проверки SHA-256. После подтверждения сервер хранит облачную копию ещё 7 дней, затем удаляет физический файл и оставляет метаданные события. Если приложение не подтвердило загрузку, файл не удаляется. Локальный архив хранится в приватной области приложения и доступен без сети; удаление приложения или очистка его данных удаляет локальные копии.


## Project version

The shared Aviv Astra project patch is **3.36.108**.
