# Release Radar

Release Radar monitors VS Code, Claude Code and ChatGPT & Codex. The Python service
stores Turkish summaries in SQLite and delivers iPhone notifications through APNs.
The SwiftUI client in `ios/` targets iOS 18 and later.

## Local development

Install Python 3.11+ dependencies with `pip install -r requirements.txt -r requirements-dev.txt`.
Run `pytest` and `ruff check .`. Tests use temporary databases and do not send notifications.
Open `ios/ReleaseRadar.xcodeproj` in Xcode. The app needs a physical iPhone for App Attest.

## Server setup

Copy `.env.example` to `.env`. Set the Gemini key, Apple team and bundle identifiers,
APNs key ID and absolute host path to the APNs signing key (`APNS_KEY_FILE`).
Mount the key read-only at `APNS_KEY_PATH`. Keep credentials outside the repository.
Use `APP_ATTEST_ENV=development` for Debug and `production` for TestFlight.
Run `docker compose up -d --build`. The service listens on container port 8080.
Route HTTPS to it through a reverse proxy and set `RADAR_API` in Xcode to the actual
HTTPS base URL. The default example URL is a placeholder. Keep the challenge endpoint
uncached and rate limited. The server uses the [Apple App Attestation root certificate](https://www.apple.com/certificateauthority/Apple_App_Attestation_Root_CA.pem).

## TestFlight and migration

Enable Push Notifications and App Attest for the explicit bundle ID in Apple Developer.
Use automatic signing with the correct team. Archive the Release configuration and
validate it before uploading to App Store Connect. Start with an isolated server and
sample data. Verify mobile data access, notification opt-in, source selection and
deep links on physical devices before switching production.

The first mobile startup imports existing releases into the feed without replaying
notifications or requesting Gemini summaries. Old English summaries are hidden.
New releases are scanned hourly by default. The existing date filter and three-attempt
limit apply. Missing summaries fall back to the title and official link. Device delivery
retries reuse the same summary. Keep one scanner active per database.

Before switching, back up SQLite and confirm the new server can read the archive.
Publisher deployments need an HTTPS route, a read-only APNs key mount and a health
check against `/health` instead of the former Telegram startup log. Avoid restoring
stale data after new notifications have been sent.

## Legacy Telegram replay

The standalone replay script below still requires Telegram credentials and sends real
messages. It is separate from the iOS service.

### Manually test the latest Claude Code release

From the repository root, with dependencies installed and `.env` configured:

```bash
.venv/bin/python scripts/test_latest_release.py
```

The test default model is `gemini-3.5-flash-lite`. To select a specific model for this test only:

```bash
.venv/bin/python scripts/test_latest_release.py --model gemini-3.8-flash
```

The requested model is logged. This option does not change the production model or persist
any configuration, and does not automatically fall back to another model on failure.

This sends a **real notification** to the configured Telegram chat and uses Gemini quota.
It fetches only Claude Code, freezes the feed, and selects the newest eligible entry by
publication time (update time as fallback). If dates are incomplete, it uses the first
eligible entry in GitHub's newest-first feed and logs a warning. Insiders entries are excluded.

The first scan silently records the feed in a temporary SQLite database. The script removes
the selected entry, then runs the normal summary/delivery pipeline for that entry alone.
Other sources and announcements arriving during the test are not processed. A long summary
may produce several Telegram messages. Running the script again sends the release again.

The temporary database is removed on success, failure, or Ctrl+C. Exit status is 0 on success,
1 on failure, or 130 on Ctrl+C; there is no recurring scan or next-cycle retry. Forced process
termination or a machine crash can leave temporary files behind. The normal local database,
`DB_PATH` setting, and server data are not changed. No server sync is needed.

The script and its automated tests belong in the repository, but are not copied into the
production Docker image or run by the service. Automated tests mock external services and
never send real messages.
