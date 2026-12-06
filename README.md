# 🌌 Aviv Astra

**Version:** 2.11.37  
**Release:** 2.0 generation - second major release  
**Runtime:** Python 3.12 / python-telegram-bot 22.8  
**Target hosting:** Kerit Cloud (Python 3.9–3.12)

Aviv Astra is a Telegram assistant with registration approval, access moderation and a Telegram Chat Automation Secretary (Logger). The project also includes a companion Android app connected through an authenticated management API.

## Kerit Cloud deployment

1. Select the Python 3.12 runtime.
2. Connect this repository through Git deployment, or upload the verified release ZIP contents.
3. Set the start command to `python -u main.py`.
4. Add environment variables in the panel:
   - `BOT_TOKEN` — token from @BotFather.
   - `OWNER_USER_IDS` — comma-separated owner Telegram IDs (default owner: `8079498739`).
   - `DB_PATH` — optional database file path. Default: `data/aviv_astra.sqlite3`.
   - `LOG_LEVEL` — optional, default `INFO`.
   - `API_ENABLED` — enable management API; default `1`.
   - `API_HOST` — API bind address; default `0.0.0.0`.
   - `API_PORT` — API port; default `8000`. The hosting platform's `PORT` takes precedence.
   - `CLOUDFLARE_TUNNEL_ENABLED` — enable the HTTPS Quick Tunnel; default `1`.
5. Keep the project directory and SQLite database on persistent storage.
6. Deploy and inspect the console. The bot uses Telegram long polling; no Telegram webhook is needed.

### Companion app HTTPS connection

When the bot starts, it starts the management API and (unless disabled) launches a Cloudflare Quick Tunnel to the local API port. The Cloudflare connector is downloaded from a version-pinned official release and verified with SHA-256 before execution. The bot sends the current HTTPS `trycloudflare.com` address to the owner in its startup notification.

Paste that address into the Aviv Astra Android app's HTTPS API field, then send `/linkapp` to the bot and enter the one-time code. Pairing codes expire after five minutes and are single-use. App sessions are stored hashed in the bot database; the Android app stores its session token using Android Keystore.

Quick Tunnels are intended for testing and development, have no uptime guarantee, and their hostname changes when a new tunnel is created. If the bot restarts, use the new HTTPS address in the app. The public URL is not itself an authorization secret: API data endpoints require a valid bearer session.

The API exposes:
- `GET /v1/health` — public health check.
- `POST /v1/auth/exchange` — exchange a one-time pairing code for an app session.
- `GET /v1/auth/me` — current app session.
- `POST /v1/auth/revoke` — revoke the current app session.
- `GET /v1/overview` — management summary.
- `GET /v1/events` — event journal.
- `GET /v1/users` — owner-only user list.

Do not put the Telegram bot token in the Android app. Never expose the API over plain HTTP to the public internet.

## Registration

A user must complete a four-field application:
- Name
- Age
- Gender
- Telegram username

Telegram ID is collected automatically. The user reviews the form and confirms submission. Owners receive an approval card with Approve/Reject buttons. Pending users cannot use protected bot features.

## Access statuses

- `owner` — full owner access.
- `approved` — approved user.
- `unregistered` — can begin registration.
- `pending` — application awaiting review.
- `rejected` — application rejected.
- `pupi` — temporary access restriction; expires automatically.
- `blacklisted` — indefinite restriction, manually removed by an owner.

Blacklisted users receive a denial message at most once every five seconds. Pupi-listed users are not notified on ordinary messages; when they attempt registration, the bot denies it and logs/notifies the owner.

## Owner commands

- `/pending` — pending applications.
- `/users` — user status counts.
- `/restrict blacklist USER_ID [reason]` — add to indefinite blacklist.
- `/restrict pupi USER_ID DAYS [reason]` — temporary restriction.
- `/unrestrict USER_ID` — remove restriction and return user to unregistered state.
- `/blacklist` — list blacklist.
- `/pupi` — list temporary restrictions.
- `/connections` — connected accounts using Chat Automation.
- `/logger` or `/stats` — Secretary archive counters.

## User commands

- `/start`, `/menu` — main menu with inline colored buttons; navigation edits the same menu message.
- `/profile` — profile and current Telegram avatar.
- `/help` — command reference.
- `/register` — start registration.
- `/status` — access status.
- `/ping` — response check.
- `/about` — project information.
- `/secretary` — Secretary overview.
- `/id` — Telegram ID.

Commands beginning with `!` are also parsed when typed manually (for example `!help`). Telegram's command menu itself supports slash commands, not custom exclamation commands. Unknown slash/exclamation commands return a help hint for authorized users.

## Chat Automation Secretary

Users connect the bot through Telegram's built-in Chat Automation screen: Settings → Account → Chat Automation. A Telegram Premium subscription or paid Telegram Business plan is not required for connected bots. Before users can connect it, the bot owner must enable Secretary Mode for the bot in @BotFather. The bot processes only the connected-account updates Telegram delivers for the selected chats and granted rights. It stores messages, edited versions and deletion markers in SQLite. Telegram deletion updates do not identify who deleted a message. The current module stores message text and metadata; it does not download permanent copies of media files.

## Project structure

- `main.py` — application assembly, startup notifications, error handling and polling.
- `config.py` — root configuration and `.env` loading.
- `functions/` — application feature and service modules:
  - `database.py` — SQLite schema and persistence.
  - `access.py` — access checks and moderation notices.
  - `registration.py` — registration flow and owner application cards.
  - `admin.py` — owner moderation panels and callbacks.
  - `user.py` — user-facing menus, profile and help.
  - `router.py` — command routing and message handling.
  - `logger.py` — Chat Automation Secretary notifications and archive.
  - `api.py` — authenticated management API for the Android app.
  - `app_auth.py` — one-time pairing codes and app sessions.
  - `tunnel.py` — verified Cloudflare Quick Tunnel startup.

## Security notes

Never commit bot tokens or live `.env` files. Keep the repository private if it contains operational details. Registration data is personal information: restrict database access, use it only for access administration, and delete records that are no longer needed.
