# 🌌 Aviv Astra

**Version:** `0.3.0`  
**Stage:** 0 — pre-release  
**Module:** Logger  
**Runtime:** Python 3.11+ / python-telegram-bot 22.8

Aviv Astra is a Telegram Business assistant. The Logger stores messages delivered through an explicitly connected Telegram Business account, preserves distinct edited versions, and reports deletions when Telegram sends a deletion update.

## Access control

The control panel is restricted by numeric Telegram user ID.

- `OWNER_USER_IDS` is a comma-separated allowlist of owner IDs.
- The default owner ID in `.env.example` is `8079498739`.
- Only IDs in this allowlist can use bot commands and the control panel.
- There is no password, one-time setup code, or public owner-registration command.
- If the allowlist is empty or malformed, the application refuses to start.

To add another owner, append their numeric Telegram ID to `OWNER_USER_IDS`, separated by a comma. Keep this configuration private.

## Configuration

Set these environment variables in the hosting platform:

| Variable | Required | Description |
|---|---|---|
| `BOT_TOKEN` | Yes | Token from @BotFather |
| `OWNER_USER_IDS` | Yes | Comma-separated Telegram user IDs allowed to control the bot |
| `DB_PATH` | No | SQLite path; default: `/data/aviv_astra.sqlite3` |
| `LOG_LEVEL` | No | Logging level; default: `INFO` |

Start command:

```bash
python main.py
```

The bot uses long polling and does not require a public webhook URL. The selected hosting platform must provide persistent storage if the SQLite archive is expected to survive restarts and redeployments.

## Telegram Business setup

1. Create the bot through @BotFather and set `BOT_TOKEN`.
2. Configure `OWNER_USER_IDS` with the owner's numeric Telegram ID.
3. Deploy the application.
4. Connect the bot through Telegram Business settings and grant only the rights required by the intended features.
5. Keep the bot connected to the chats it is authorized to process.

Logger only receives updates that Telegram makes available through the active Business connection and its permissions.

## Commands

- `/start` — owner welcome screen.
- `/menu` — show the reply-keyboard menu.
- `/help` — command reference.
- `/id` — show the current Telegram user ID.
- `/ping` — test bot response.
- `/about` — project information.
- `/logger` — archive counters.
- `/connections` — list Business connections.
- `/status` — runtime/database overview.
- `/stats` — archive statistics.
- `/owners` — list configured owner IDs.

All commands and menu actions require an authorized Telegram user ID. Unauthorized users receive the same access-denied response.

## Logger behavior

- Saves received Business messages in SQLite.
- Stores Telegram message JSON, text/caption, sender details, message type and media metadata/file identifiers.
- Adds a version record for each distinct edited-message update.
- Marks a stored message as deleted when Telegram reports its deletion.
- Sends the owner a notice containing archived text or a media-type placeholder.

### Telegram API limitations

- The bot cannot import old chat history. Logging begins only after the Business connection is active and updates are delivered.
- Telegram's deletion update contains the chat and deleted message IDs, **not the identity of the person who deleted the message**. Notices therefore report that a message was deleted without claiming who deleted it.
- This version stores media metadata and file identifiers, not a separate permanent copy of each media file.
- Only chats and message events made available by the Business connection and its permissions can be logged.
- The project does not bypass Telegram permissions or access chats outside the connected Business scope.

## Data and privacy

Message contents can be sensitive. Use Logger only for chats you are authorized to archive. Keep the repository private, never commit bot tokens, and protect the hosting account and database.

The SQLite database is not committed to GitHub. Its durability depends on the hosting platform's storage configuration. Set up independent backups if the archive is important.

## Local development

Python 3.11+ is recommended.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

On Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
python main.py
```

## Versioning

Format: `STAGE.FEATURES.FIXES`

- `0.1.0` — initial Logger foundation.
- `0.2.0` — command panel and owner tools.
- `0.2.1` — access-control and command-handling fixes.
- `0.3.0` — fixed Telegram-ID allowlist; removed one-time code registration.

A commit does not by itself mean the application has been deployed or verified in production.
