"""Shared release feed and per-device delivery state."""

from contextlib import closing
from dataclasses import asdict
from functools import partial
import json
import logging
import os
import re
import threading
import time

from . import config, database as db, summarizer
from .messages import ReleaseSummary
from .publisher import MAX_SUMMARY_ATTEMPTS


def validated_summary(raw):
    if not raw:
        return None
    try:
        summary = ReleaseSummary.from_json(raw)
        summarizer.check_language(summary)
        return raw
    except (ValueError, TypeError):
        return None


def migrate(conn):
    """Import the Telegram archive once, without creating delivery jobs."""
    with conn:
        conn.execute("INSERT OR IGNORE INTO bot_meta VALUES ('mobile_archive', '0')")
        if db.get_meta(conn, "mobile_archive") == "1":
            return
        for rid, raw in conn.execute("SELECT id,summary_json FROM releases").fetchall():
            conn.execute("INSERT OR IGNORE INTO mobile_feed VALUES (?,?,1)",
                         (rid, validated_summary(raw)))
        conn.execute("INSERT OR IGNORE INTO seen_entries(source,guid) SELECT source,guid FROM releases")
        conn.execute("UPDATE bot_meta SET value='1' WHERE key='mobile_archive'")


def finalize(conn, release, raw):
    with conn:
        inserted = conn.execute("INSERT OR IGNORE INTO mobile_feed VALUES (?,?,0)",
                                (release["id"], raw))
        if not inserted.rowcount:
            return
        conn.execute("INSERT OR IGNORE INTO seen_entries(source,guid) VALUES (?,?)",
                     (release["source"], release["guid"]))
        conn.execute("""
            INSERT INTO deliveries(release_id,key_id)
            SELECT ?,key_id FROM devices WHERE token IS NOT NULL
            AND ? IN (SELECT value FROM json_each(sources))
        """, (release["id"], release["source"]))


class MobilePublisher:
    def __init__(self, path, summarize, model):
        self.path = path
        self.summarize = summarize
        self.model = model
        self.sources = set()
        self.attempted = set()
        with closing(db.get_connection(path)) as conn:
            migrate(conn)

    def retry_pending(self):
        self.attempted.clear()
        with closing(db.get_connection(self.path)) as conn:
            for rid, source in conn.execute("""
                SELECT id,source FROM releases WHERE id NOT IN (SELECT release_id FROM mobile_feed)
                ORDER BY discovered_at
            """).fetchall():
                if source in self.sources:
                    self.publish(conn, rid)

    def __call__(self, source, update):
        with closing(db.get_connection(self.path)) as conn:
            self.publish(conn, db.save_release(conn, source, update)["id"])

    def publish(self, conn, rid):
        if rid in self.attempted:
            return
        self.attempted.add(rid)
        release = db.get_release(conn, rid)
        if db.is_historical(conn, release["source"], release["published_date"]):
            db.suppress_release(conn, release)
            with conn:
                conn.execute("INSERT OR IGNORE INTO mobile_feed VALUES (?,NULL,1)", (rid,))
            return
        key = "ai_cooldown:" + self.model
        attempts = conn.execute("SELECT attempts FROM summary_attempts WHERE release_id=? AND model=?",
                                (rid, self.model)).fetchone()
        count = attempts[0] if attempts else 0
        if count >= MAX_SUMMARY_ATTEMPTS:
            return finalize(conn, release, None)
        if time.time() < float(db.get_meta(conn, key, "0")):
            return
        with conn:
            conn.execute("INSERT OR REPLACE INTO summary_attempts VALUES (?,?,?)",
                         (rid, self.model, count + 1))
        try:
            summary = self.summarize(release["source_text"])
            if summary:
                summarizer.check_language(summary)
                return finalize(conn, release, json.dumps(asdict(summary), ensure_ascii=False))
        except summarizer.LanguageError:
            return finalize(conn, release, None)
        except summarizer.SummaryDeferred as error:
            db.set_meta(conn, key, time.time() + error.seconds)
        if count + 1 >= MAX_SUMMARY_ATTEMPTS:
            finalize(conn, release, None)


def preview(raw):
    if not raw:
        return "Türkçe özet yok"
    summary = json.loads(raw)
    text = summary["overview"] or next(
        summary[field][0] for field in ("critical", "features", "fixes", "changes") if summary[field]
    )
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text).replace(chr(96), "")
    return text[:157] + "…" if len(text) > 157 else text


def deliver(path, send):
    with closing(db.get_connection(path)) as conn:
        jobs = conn.execute("""
            SELECT r.id,d.key_id,r.source,r.title,f.summary
            FROM deliveries j JOIN devices d ON d.key_id=j.key_id
            JOIN releases r ON r.id=j.release_id JOIN mobile_feed f ON f.release_id=r.id
            WHERE j.status='pending'
        """).fetchall()
        for rid, key, source, title, raw in jobs:
            current = conn.execute("SELECT token,sources FROM devices WHERE key_id=?", (key,)).fetchone()
            token, sources = current
            if not token or source not in json.loads(sources):
                status = "skipped"
            else:
                try:
                    status = send(token, rid, source, title, preview(raw))
                except Exception:
                    logging.warning("Push failed for release %s", rid)
                    continue
            with conn:
                if status == "invalid":
                    conn.execute("UPDATE devices SET token=NULL WHERE key_id=? AND token=?", (key, token))
                conn.execute("UPDATE deliveries SET status=? WHERE release_id=? AND key_id=?",
                             (status, rid, key))


def serve():
    import uvicorn
    from .api import create_app
    from .push import Push
    from .service import run_scan_cycle

    model = os.getenv("GEMINI_MODEL", config.DEFAULT_MODEL)
    publisher = MobilePublisher(db.DB_PATH, partial(summarizer.process_ai, model=model), model)
    app = create_app(db.DB_PATH, os.environ["APPLE_TEAM_ID"], os.environ["APPLE_BUNDLE_ID"])
    push = Push()
    stop = threading.Event()

    def worker():
        while not stop.is_set():
            try:
                run_scan_cycle(publisher=publisher)
                deliver(db.DB_PATH, push.send)
            except Exception:
                logging.exception("Mobile scan failed")
            stop.wait(config.SCAN_INTERVAL_SECONDS)

    scanner = threading.Thread(target=worker, daemon=True)
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=8080, access_log=False))
    scanner.start()
    try:
        server.run()
    finally:
        stop.set()
        scanner.join(timeout=60)
        push.client.close()
