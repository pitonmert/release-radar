import pytest
from release_radar import database as db


def _connect(tmp_path):
    return db.get_connection(db_path=str(tmp_path / "test.db"))


def test_get_connection_creates_schema(tmp_path):
    conn = _connect(tmp_path)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='seen_entries'"
    ).fetchall()
    assert len(rows) == 1
    conn.close()


def test_mark_seen_and_get_seen_guids_roundtrip(tmp_path):
    conn = _connect(tmp_path)
    db.mark_seen(conn, "src", ["a", "b", "c"])
    assert db.get_seen_guids(conn, "src") == {"a", "b", "c"}
    conn.close()


def test_mark_seen_dedup_via_primary_key(tmp_path):
    conn = _connect(tmp_path)
    db.mark_seen(conn, "src", ["a", "b"])
    db.mark_seen(conn, "src", ["b", "c"])
    count = conn.execute("SELECT COUNT(*) FROM seen_entries WHERE source = 'src'").fetchone()[0]
    assert count == 3
    conn.close()


def test_get_seen_guids_empty_for_unseen_source(tmp_path):
    conn = _connect(tmp_path)
    assert db.get_seen_guids(conn, "unknown") == set()
    conn.close()


def test_mark_seen_empty_list_is_noop(tmp_path):
    conn = _connect(tmp_path)
    db.mark_seen(conn, "src", [])
    assert db.get_seen_guids(conn, "src") == set()
    conn.close()


def test_mark_seen_isolated_per_source(tmp_path):
    conn = _connect(tmp_path)
    db.mark_seen(conn, "src-a", ["a1"])
    db.mark_seen(conn, "src-b", ["b1"])
    assert db.get_seen_guids(conn, "src-a") == {"a1"}
    assert db.get_seen_guids(conn, "src-b") == {"b1"}
    conn.close()


def test_source_start_is_inferred_once_from_history_and_survives_restart(tmp_path):
    conn = _connect(tmp_path)
    db.mark_seen(conn, "src", ["baseline"])
    conn.execute("UPDATE seen_entries SET seen_at='2026-09-19 08:49:40'")
    conn.commit()
    assert db.ensure_source_started(conn, "src") == "2026-09-19"
    assert db.is_historical(conn, "src", "14.07.2026")
    assert not db.is_historical(conn, "src", "19.09.2026")
    assert not db.is_historical(conn, "src", "24.10.2026")
    assert not db.is_historical(conn, "src", None)
    assert not db.is_historical(conn, "src", "invalid")
    conn.execute("UPDATE seen_entries SET seen_at='2026-10-26 00:00:00'")
    conn.commit()
    conn.close()
    conn = _connect(tmp_path)
    assert db.ensure_source_started(conn, "src") == "2026-09-19"
    conn.close()


@pytest.fixture(autouse=True)
def freeze_scan_date(monkeypatch):
    from datetime import date
    original = db.is_historical
    monkeypatch.setattr(db, "is_historical", lambda *args, **kw: original(*args, today=kw.get("today", date(2026, 9, 19))))

def test_recent_window(tmp_path):
    from datetime import date
    conn = _connect(tmp_path)
    assert db.is_historical(conn, "src", "16.09.2026", today=date(2026, 9, 19))
    assert not db.is_historical(conn, "src", "17.09.2026", today=date(2026, 9, 19))
    conn.close()
