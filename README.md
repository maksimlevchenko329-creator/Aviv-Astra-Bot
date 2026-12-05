# 🌌 Aviv Astra

**Version:** `0.1.0`  
**Stage:** 0 — pre-release  
**Module:** Logger (initial core)  
**Runtime:** Python 3.11+ / python-telegram-bot 22.8

Aviv Astra is a Telegram Business assistant. This repository starts with the Logger foundation: it stores messages received through an explicitly connected Telegram Business account, appends versions when a message is edited, and reports deletions when Telegram sends a deletion update.

## FadeHost deployment

1. Connect this GitHub repository to FadeHost as a **Telegram bot**.
2. Keep the start command as `python main.py` if FadeHost does not detect it automatically.
3. Add these environment variables in the FadeHost panel:
   - `BOT_TOKEN` — token from @BotFather.
   - `OWNER_USER_ID` — your numeric Telegram user ID.
   - `DB_PATH` — `/data/aviv_astra.sqlite3`
   - `LOG_LEVEL` — `INFO`
4. Deploy and open the live console. A successful start should show `Aviv Astra v0.1.0 starting`.
5. Open the bot in Telegram and send `/start`. The bot displays the numeric user ID needed for `OWNER_USER_ID`; set it in FadeHost and redeploy if you have not configured it yet.
6. In @BotFather, enable **Secretary Mode** for the bot. Then connect it from Telegram Business settings and grant only the rights needed for the features you intend to use.
7. Keep the bot connected to the selected chats. Logger only receives updates that Telegram makes available through that Business connection.

FadeHost's free bot plan supports a Python entry file and `requirements.txt`. The bot uses **long polling**, so it does not need a public web address or webhook. The database is stored under `/data`, which FadeHost documents as persistent across deploys and restarts.

## Commands

- `/start` — show the version and setup status.

More management commands will be added in later versions.

## Logger behavior in v0.1.0

- Saves received Business messages in SQLite.
- Stores the Telegram message JSON, text/caption, sender details, message type and media metadata/file identifiers.
- Adds a new version record for each distinct edited-message update.
- Marks a stored message as deleted when Telegram reports its deletion.
- Sends the owner a notice containing the archived text or a media-type placeholder.

### Important Telegram API limitations

- The bot cannot import the account's old chat history. Logging begins only after the Business connection is active and updates are delivered.
- Telegram's deletion update contains the chat and deleted message IDs, **not the identity of the person who deleted the message**. Therefore notices say that a message was deleted in a conversation, rather than claiming with certainty who deleted it.
- This starter stores media metadata and file identifiers, not a separate permanent copy of each media file. Downloading and re-sending media is a later implementation step.
- Only chats and message events made available by the Business connection and its permissions can be logged. The account owner controls which chats are connected.
- This project does not silently bypass Telegram permissions or access chats outside the connected Business scope.

## Data and privacy

Message contents can be sensitive. Use the logger only for chats you are authorized to archive, keep the repository private, never commit bot tokens, and protect access to the FadeHost account. The SQLite database is written to `/data/aviv_astra.sqlite3`; it is not committed to GitHub.

The free FadeHost tier does not include managed daily backups. Export the database periodically if you need an independent backup.

## Local development

Python 3.11+ is recommended.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Set the environment variables listed above, then run:

```bash
python main.py
```

On Windows PowerShell, activate the environment with:

```powershell
.venv\Scripts\Activate.ps1
```

## Versioning

Format: `STAGE.FEATURES.FIXES`

- `0.1.0` — stage 0, one planned/started feature, zero fixes.
- `0.2.0` — stage 0, two features.
- `0.2.1` — one fix after the `0.2.0` feature set.

A version is not considered production-ready merely because it has been committed.
