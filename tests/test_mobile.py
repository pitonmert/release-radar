import base64
from contextlib import closing
import json

import cbor2
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from release_radar import attest, database as db, mobile
from release_radar.api import create_app
from release_radar.messages import ReleaseSummary


def update(guid):
    return {"guid": guid, "title": "Release", "url": "https://example.org", "text": "Notes"}


def test_archive_is_imported_only_once(tmp_path):
    path = str(tmp_path / "test.db")
    with closing(db.get_connection(path)) as conn:
        release = db.save_release(conn, "Claude Code", update("old"))
        db.save_summary(conn, release["id"], "test", {
            "overview": "The model is now available to all users.",
            "critical": [], "features": [], "fixes": [], "changes": [],
        }, [])
        db.mark_notified(conn, release, "123", 1)
        db.save_release(conn, "Claude Code", update("pending"))
    calls = []
    for _ in range(2):
        publisher = mobile.MobilePublisher(path, calls.append, "test")
        publisher.sources = {"Claude Code"}
        publisher.retry_pending()
    with closing(db.get_connection(path)) as conn:
        assert conn.execute("SELECT count(*),count(summary) FROM mobile_feed").fetchone() == (2, 0)
        assert conn.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM bot_messages").fetchone()[0] == 1
    assert not calls


def test_device_delivery_and_retry_budget(tmp_path):
    path = str(tmp_path / "test.db")
    calls = []
    publisher = mobile.MobilePublisher(path, calls.append, "test")
    publisher.sources = {"Claude Code"}
    with closing(db.get_connection(path)) as conn, conn:
        for key, sources in [("a", ["Claude Code"]), ("b", ["VS Code"]), ("c", ["Claude Code"])]:
            conn.execute("INSERT INTO devices(key_id,public_key,token,sources) VALUES (?,?,?,?)",
                         (key, b"key", key, json.dumps(sources)))
    publisher("Claude Code", update("new"))
    publisher.retry_pending()
    sent = []
    mobile.deliver(path, lambda *args: sent.append(args))
    assert not sent
    publisher.retry_pending()
    publisher.retry_pending()

    def send(token, rid, source, title, preview):
        sent.append(token)
        assert preview == "Türkçe özet yok"
        return "pending" if token == "a" and sent.count("a") == 1 else "sent"

    for _ in range(3):
        mobile.deliver(path, send)
    assert sorted(sent) == ["a", "a", "c"]
    assert len(calls) == 3


def test_signed_feed_and_replay_rejection(tmp_path):
    path = str(tmp_path / "test.db")
    publisher = mobile.MobilePublisher(path, lambda _: ReleaseSummary("Yeni özellik."), "test")
    publisher("Claude Code", update("new"))
    client = TestClient(create_app(path, "TEAM", "bundle"))
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
    )
    with closing(db.get_connection(path)) as conn, conn:
        conn.execute("INSERT INTO devices(key_id,public_key) VALUES (?,?)", ("a", public))

    def signed(action, body, counter, extensions=b""):
        nonce = client.get("/challenge").json()["nonce"]
        payload = f"{nonce}\n{action}\n{body}".encode()
        auth = attest.digest(b"TEAM.bundle") + bytes([1]) + counter.to_bytes(4, "big") + extensions
        signature = key.sign(attest.digest(auth + attest.digest(payload)), ec.ECDSA(hashes.SHA256()))
        proof = cbor2.dumps({"authenticatorData": auth, "signature": signature})
        return {"nonce": nonce, "key": "a", "body": body, "proof": base64.b64encode(proof).decode()}

    data = signed("feed", "", 1, bytes(62))
    response = client.post("/feed", json=data)
    assert response.status_code == 200
    assert response.json()["items"][0]["summary"]["overview"] == "Yeni özellik."
    assert client.post("/feed", json=data).status_code == 401
    assert client.post("/feed", json=signed("feed", "", 1)).status_code == 401
    assert client.post("/preferences", json=signed("feed", "", 2)).status_code == 401
    prefs = json.dumps({"token": "a" * 64, "sources": ["Claude Code"]})
    assert client.post("/preferences", json=signed("preferences", prefs, 2)).status_code == 200
    assert client.post("/feed", json={**signed("feed", "", 3), "proof": "bad"}).status_code == 401
