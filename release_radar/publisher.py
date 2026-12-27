"""Cache generated summaries and deliver their first page."""

from contextlib import closing
from dataclasses import asdict
import json
import logging
import time

from . import database as db
from .messages import ReleaseSummary, build_messages
from .telegram import TelegramError
from .summarizer import SummaryDeferred, LanguageError, check_language

MAX_SUMMARY_ATTEMPTS = 3


class Publisher:
    def __init__(self, pager, summarizer, model, *, allow_historical=False):
        self.pager = pager
        self.sources = pager.sources
        self.summarizer = summarizer
        self.model = model
        self.attempted = set()
        self.allow_historical = allow_historical

    def retry_pending(self):
        self.attempted.clear()
        with closing(db.get_connection(self.pager.db_path)) as conn:
            ids = conn.execute("SELECT id FROM releases WHERE notified=0 "
                               "AND id NOT IN (SELECT release_id FROM suppressed_releases) "
                               "ORDER BY discovered_at, rowid").fetchall()
        for (release_id,) in ids:
            with closing(db.get_connection(self.pager.db_path)) as conn:
                release = db.get_release(conn, release_id)
            if release["source"] in self.sources:
                self.publish(release_id)

    def __call__(self, source, update):
        with closing(db.get_connection(self.pager.db_path)) as conn:
            release = db.save_release(conn, source, update)
        return self.publish(release["id"])

    def publish(self, release_id):
        if release_id in self.attempted:
            return False
        self.attempted.add(release_id)
        try:
            with closing(db.get_connection(self.pager.db_path)) as conn:
                release = db.get_release(conn, release_id)
                if (not release["notified"] and not self.allow_historical
                        and db.is_historical(conn, release["source"], release["published_date"])):
                    db.suppress_release(conn, release)
                    logging.info("Historical release suppressed without AI: %s", release["title"])
                    return False
            if release["notified"]:
                return True
            if release["pages_json"] and release["summary_json"]:
                check_language(ReleaseSummary(**json.loads(release["summary_json"])))
            if not release["pages_json"]:
                with closing(db.get_connection(self.pager.db_path)) as conn:
                    cooldown = float(db.get_meta(conn, "ai_cooldown:" + self.model, "0"))
                    if time.time() < cooldown:
                        return False
                    row = conn.execute("SELECT attempts FROM summary_attempts WHERE release_id=? AND model=?",
                                       (release_id, self.model)).fetchone()
                    if row and row[0] >= MAX_SUMMARY_ATTEMPTS:
                        logging.warning("Summary retry limit reached; release held: %s", release["title"])
                        return False
                    conn.execute("INSERT INTO summary_attempts VALUES (?, ?, 1) "
                                 "ON CONFLICT(release_id, model) DO UPDATE SET attempts=attempts+1",
                                 (release_id, self.model))
                    conn.commit()
                summary = self.summarizer(release["source_text"])
                if summary is None:
                    logging.error("Summary unavailable; queued for the next scan.")
                    return False
                pages = build_messages(release["source"], release["title"], release["url"], summary,
                                       release["published_date"])
                with closing(db.get_connection(self.pager.db_path)) as conn:
                    db.save_summary(conn, release_id, self.model, asdict(summary), [p.text for p in pages])
                    release = db.get_release(conn, release_id)
            message_id = self.pager.client.send(*self.pager.release_view(release_id, 0))
            with closing(db.get_connection(self.pager.db_path)) as conn:
                db.mark_notified(conn, release, self.pager.client.chat_id, message_id)
            logging.info("Interactive notification sent; summary cached (%s).", release["title"])
            return True
        except LanguageError:
            with closing(db.get_connection(self.pager.db_path)) as conn:
                db.suppress_release(conn, release, "Non-Turkish summary")
            logging.warning("Non-Turkish summary held without retry: %s", release["title"])
            return False
        except SummaryDeferred as error:
            with closing(db.get_connection(self.pager.db_path)) as conn:
                db.set_meta(conn, "ai_cooldown:" + self.model, time.time() + error.seconds)
            logging.warning("Gemini calls paused for %s seconds after API error %s.",
                            error.seconds, error.code)
            return False
        except (TelegramError, ValueError) as error:
            logging.error("Release deferred until next scan: %s", error)
            return False
        except Exception as error:
            logging.error("Release deferred after unexpected %s.", type(error).__name__)
            return False
