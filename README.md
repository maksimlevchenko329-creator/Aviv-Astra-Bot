# 🌌 Aviv Astra

**Version:** 2.8.32  
**Release:** 2.0 generation - second major release  
**Runtime:** Python 3.11 / python-telegram-bot 22.8  
**Target hosting:** Kerit Cloud (Python 3.9–3.12)

Aviv Astra is a Telegram assistant with registration approval, access moderation and a Telegram Chat Automation Secretary (Logger). All bot-facing messages use a consistent HTML-based visual style, with structured headings, status markers and safely escaped user content. The inline navigation edits a single menu message, removes the persistent reply keyboard, and includes a profile view with the Telegram avatar plus Chat Automation setup guidance. All bot-facing messages use a consistent HTML-based visual style, with structured headings, status markers and safely escaped user content.

## Kerit Cloud deployment

Kerit Cloud's published free tier currently lists 256 MB RAM, 30% CPU, 2 GB NVMe storage, Python 3.9–3.12, persistent server storage, automatic restarts and no sleep mode. Free-tier renewal/eligibility rules may apply; check the current panel before deployment.

1. Select the Python 3.11 or 3.12 runtime.
2. Connect this repository through Git deployment, or upload the ZIP contents.
3. Set the start command to `python -u main.py`.
4. Add environment variables in the panel:
   - `BOT_TOKEN` — token from @BotFather.
   - `OWNER_USER_IDS` — comma-separated owner Telegram IDs (default owner: `8079498739`).
   - `DB_PATH` — optional database file path. Default: `data/aviv_astra.sqlite3`.
   - `LOG_LEVEL` — optional, default `INFO`.
   - `API_TOKEN` — long random secret required to enable the companion-app API.
   - `API_HOST` — API bind address, default `0.0.0.0`.
   - `API_PORT` — API port, default `8000`; the hosting platform's `PORT` takes precedence.
5. Ensure the project directory is on Kerit's persistent server storage. If Kerit provides a dedicated persistent mount path, set `DB_PATH` to a file inside that mount.
6. Deploy and inspect the console. The bot uses long polling, so no public webhook URL is needed.

The management API is disabled until `API_TOKEN` is configured. It exposes authenticated read-only endpoints: `/v1/health`, `/v1/overview`, `/v1/events`, and `/v1/users`. Put the service behind HTTPS before connecting the Android app; never embed the Telegram bot token in the app.

The database path is intentionally relative by default. Do not assume a `/data` mount exists unless the Kerit panel or support confirms it. Back up the SQLite file independently.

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

- `main.py` — application assembly, HTML message defaults, centralized error handling and polling (entry point).
- `config.py` — root configuration and `.env` loading.
- `functions/` — all application feature and service modules:
  - `database.py` — SQLite schema and persistence.
  - `access.py` — access checks, formatted access notices and blacklist cooldown.
  - `registration.py` — formatted registration flow and owner application cards.
  - `admin.py` — formatted owner moderation panels, commands and approval callbacks.
  - `user.py` — user-facing menus, colored button layouts, profile and HTML-formatted help.
  - `router.py` — command routing and message handling.
  - `logger.py` — formatted Chat Automation Secretary notifications with escaped message excerpts.
  - `api.py` — authenticated read-only management API for the companion Android app.
- `tests/` — automated tests.

## Security notes

Never commit bot tokens. Keep the repository private if it contains operational details. Registration data (including age and gender) is personal information: restrict access to the database, use it only for access administration, and delete records that are no longer needed.
