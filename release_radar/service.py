"""Coordinate release scans and start the mobile service."""

import logging
import sys

from . import config as settings, database as db, feeds, summarizer as summaries, telegram
from .messages import build_messages

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)


def run_scan_cycle(
    *, config=None, db_path=None, feed_loader=None, initialize_empty=True, summarizer=None,
    publisher=None,
):
    """Scan once; explicit inputs also support isolated, deterministic replay tests."""
    logging.info("release-radar scan process started.")

    if config is None:
        config = settings.load_json_file(settings.CONFIG_FILE, {})
    if feed_loader is None:
        feed_loader = feeds.fetch_feed_with_retry
    if summarizer is None:
        summarizer = summaries.process_ai
    if not config:
        logging.error("config.json is empty or unreadable; skipping this scan cycle.")
        return

    conn = db.get_connection(db_path=db_path)
    try:
        if initialize_empty:
            for source_name in config:
                db.ensure_source_started(conn, source_name)
        if publisher is not None:
            publisher.sources = set(config)
            publisher.retry_pending()
        for source_name, source_config in config.items():
            rss_url = source_config.get("rss")
            source_type = source_config.get("type")

            if not rss_url or not source_type:
                logging.error(f"{source_name}: 'rss' or 'type' missing in config, skipping.")
                continue

            try:
                feed = feed_loader(rss_url, source_name)
                if not feed or not feed.entries:
                    logging.warning(f"{source_name}: Feed empty or unreachable, skipping.")
                    continue

                seen_guids = db.get_seen_guids(conn, source_name)

                if not seen_guids and initialize_empty:
                    logging.info(f"Initial setup for {source_name}, syncing data...")
                    initial_guids = []
                    for entry in feed.entries:
                        guid = entry.get("id") or entry.get("guid") or entry.get("link")
                        if not guid:
                            continue
                        entry_link = entry.get("link", "")
                        if source_type == "vscode_github" and "/updates/" not in entry_link:
                            continue
                        initial_guids.append(guid)
                    db.mark_seen(conn, source_name, initial_guids)
                    continue

                def expired(entry):
                    published = feeds.entry_publication_date(entry)
                    updated = feeds.entry_publication_date({"published_parsed": entry.get("updated_parsed")})
                    return db.is_historical(conn, source_name, published or updated)

                current_source_updates, skipped_guids = feeds.collect_updates(
                    feed, source_name, source_type, seen_guids,
                    expired=expired if initialize_empty else None,
                )
                if not current_source_updates and not skipped_guids:
                    logging.info(f"{source_name}: No new updates.")
                    continue

                if current_source_updates:
                    logging.info(
                        f"Found {len(current_source_updates)} new updates in {source_name}."
                    )

                successful_guids = []

                for update in current_source_updates:
                    logging.info(f"Processing: {update['title']} -> {update['url']}")

                    if publisher is not None:
                        publisher(source_name, update)
                        continue

                    ai_summary = summarizer(update["text"])

                    if not ai_summary:
                        logging.error(
                            f"Failed to generate AI summary for {source_name} - '{update['title']}'."
                        )
                        continue

                    try:
                        messages = build_messages(
                            source_name,
                            update["title"],
                            update["url"],
                            ai_summary,
                            update["published_date"],
                        )
                    except ValueError as e:
                        logging.error("Failed to render '%s': %s", update["title"], e)
                        continue
                    if telegram.send_telegram_message(messages):
                        successful_guids.append(update["guid"])

                if successful_guids or skipped_guids:
                    db.mark_seen(conn, source_name, [*successful_guids, *skipped_guids])

            except Exception as e:
                logging.error(f"Unexpected error while processing {source_name}: {e}")
    finally:
        conn.close()

    logging.info("release-radar scan process completed.")


def main():
    from .mobile import serve

    settings.load_config(telegram=False)
    serve()


if __name__ == "__main__":
    main()
