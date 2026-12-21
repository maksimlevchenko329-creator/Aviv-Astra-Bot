# Changelog

## 3.36.108 - Supabase permanent gateway

- Switched Android, Desktop and bot API routing to the permanent Supabase Edge Function gateway.
- The bot publishes only a verified Quick Tunnel origin to Supabase; the legacy Worker publisher is removed.
- Added strict origin validation and automated tests for the Supabase publisher.
- Synchronized the shared project version to 3.36.108.


## 3.35.107 - Unified version recalculation

- Recalculated MINOR from all functional Kotlin and Python source files across Android, Desktop and the Telegram bot.
- Synchronized the shared project version across Android, Desktop and bot configuration.
- Android versionCode: 336108.


## 3.19.105 - Restore conversation export API

- Restored authenticated paginated export for archived conversations.
- Export pages include every retained message revision, deletion state, Telegram message JSON and archived media metadata.
- Preserved Desktop pairing, file transfer and seven-day retention endpoints.
