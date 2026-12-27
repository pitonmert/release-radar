# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-28

### Added

- Introduce the SwiftUI app for iOS 18 and later with a searchable feed, source filters and links to official release notes.
- Verify app installations with Apple App Attest and deliver APNs notifications according to each device's source preferences.
- Import existing SQLite records without replaying notifications or generating new summaries.

### Changed

- Scan feeds hourly and share one Turkish summary across devices.
- Show the title and official link when a Turkish summary is unavailable. Retry delivery independently of summary generation.
- Limit Gemini attempts per release and model to three and pause generation after quota or availability errors.

### Fixed

- Skip dated announcements older than the previous two UTC calendar days before calling Gemini.
- Reject English prose in Turkish summaries and hide affected archived summaries.

### Removed

- Retire Telegram delivery and polling from the running service. The standalone replay tool remains available.

## [0.1.1] - 2026-10-23

### Added

- Support generic RSS feeds and track ChatGPT and Codex changelog announcements.
- Navigate long summaries with Previous/Next buttons that edit the same Telegram message.
- Persist release snapshots, summaries, pages, and navigation state in SQLite so pagination survives restarts and failed deliveries can reuse cached summaries.
- Provide isolated latest-release and interactive replay tests using temporary databases.
- Allow summary model selection through `GEMINI_MODEL`.
- Guard interactive polling with a local consumer lock, webhook checks, and Telegram conflict handling.

### Changed

- Render validated Gemini summaries as escaped Telegram HTML with categorized changes, inline code, source links, and publication dates when available.
- Display the official release URL as the link button label.
- Organize the service into the `release_radar` package and run it with `python -m release_radar`.

### Removed

- Remove the legacy JSON-state migration script; existing SQLite seen-entry history is preserved.

## [0.1.0] - 2026-10-23

### Added

- Monitor VS Code and GitHub release feeds, including Claude Code.
- Summarize release notes in Turkish with Gemini and send them to Telegram, splitting long summaries across messages.
- Track processed releases in SQLite and silently synchronize existing entries on first run.
- Run continuous scans in Docker with a configurable interval and persistent storage.
- Provide a migration script for legacy JSON state and automated lint, test, and Docker build checks.

[Unreleased]: https://github.com/pitonmert/release-radar/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/pitonmert/release-radar/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/pitonmert/release-radar/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/pitonmert/release-radar/tree/v0.1.0
