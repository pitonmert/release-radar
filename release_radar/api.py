"""Authenticated feed and device preferences."""

import base64
from contextlib import closing
import json
import os
import secrets
import time

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, ValidationError

from . import attest, config, database as db
from .messages import is_web_url


class Proof(BaseModel):
    nonce: str = Field(max_length=64)
    key: str = Field(max_length=64)
    proof: str = Field(max_length=16000)
    body: str = Field(default="", max_length=4096)


class Preferences(BaseModel):
    token: str | None = Field(pattern=r"^[0-9a-f]{32,256}$", default=None)
    sources: list[str] = Field(max_length=32)


def create_app(path, team, bundle):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app_id = team + "." + bundle

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/challenge")
    def challenge():
        nonce = secrets.token_urlsafe(32)
        with closing(db.get_connection(path)) as conn, conn:
            conn.execute("DELETE FROM challenges WHERE expires<=?", (time.time(),))
            conn.execute("INSERT INTO challenges VALUES (?,?)", (nonce, int(time.time()) + 90))
        return {"nonce": nonce}

    @app.post("/{action}")
    def endpoint(action: str, data: Proof):
        if action not in ("register", "feed", "preferences"):
            raise HTTPException(404)
        with closing(db.get_connection(path)) as conn:
            with conn:
                used = conn.execute("DELETE FROM challenges WHERE nonce=? AND expires>?",
                                    (data.nonce, time.time())).rowcount
            if not used:
                raise HTTPException(401)
            try:
                proof = base64.b64decode(data.proof, validate=True)
                if action == "register":
                    public = attest.register(proof, data.key, app_id, data.nonce.encode(),
                                             os.getenv("APP_ATTEST_ENV") == "development")
                    with conn:
                        conn.execute("INSERT OR IGNORE INTO devices(key_id,public_key) VALUES (?,?)",
                                     (data.key, public))
                    return {"ok": True}
                row = conn.execute("SELECT public_key FROM devices WHERE key_id=?", (data.key,)).fetchone()
                if not row:
                    raise HTTPException(401)
                payload = f"{data.nonce}\n{action}\n{data.body}".encode()
                count = attest.verify(proof, row[0], app_id, payload)
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(401) from None
            with conn:
                if not conn.execute("UPDATE devices SET counter=? WHERE key_id=? AND counter<?",
                                    (count, data.key, count)).rowcount:
                    raise HTTPException(401)
                sources = list(config.load_json_file(config.CONFIG_FILE, {}))
                if action == "preferences":
                    try:
                        prefs = Preferences.model_validate_json(data.body)
                    except ValidationError:
                        raise HTTPException(422) from None
                    if not set(prefs.sources) <= set(sources):
                        raise HTTPException(422)
                    if prefs.token and conn.execute(
                        "SELECT 1 FROM devices WHERE token=? AND key_id<>?", (prefs.token, data.key)
                    ).fetchone():
                        raise HTTPException(409)
                    conn.execute("UPDATE devices SET token=?,sources=? WHERE key_id=?",
                                 (prefs.token, json.dumps(prefs.sources), data.key))
                    return {"ok": True}
                rows = conn.execute("""
                    SELECT r.id,r.source,r.title,r.published_date,r.url,f.summary
                    FROM mobile_feed f JOIN releases r ON r.id=f.release_id
                    ORDER BY r.discovered_at DESC,r.rowid DESC
                """)
                items = [{"id": rid, "source": source, "title": title, "date": date,
                          "url": url if is_web_url(url) else None,
                          "summary": json.loads(raw) if raw else None}
                         for rid, source, title, date, url, raw in rows]
                return {"sources": sources, "items": items}

    return app
