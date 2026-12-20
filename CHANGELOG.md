# Changelog

## 3.35.107 - Unified version recalculation

- Recalculated MINOR from all functional Kotlin and Python source files across Android, Desktop and the Telegram bot.
- Synchronized the shared project version across Android, Desktop and bot configuration.
- Android versionCode: 335107.


## 3.19.105 - Restore conversation export API

- Restored authenticated paginated export for archived conversations.
- Export pages include every retained message revision, deletion state, Telegram message JSON and archived media metadata.
- Preserved Desktop pairing, file transfer and seven-day retention endpoints.
