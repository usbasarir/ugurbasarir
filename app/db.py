"""SQLite veritabanı: kanal verileri, saatlik ölçümler, öneriler, senaryolar."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DB_FILE

SCHEMA = """
CREATE TABLE IF NOT EXISTS channel (
    id TEXT PRIMARY KEY, title TEXT, handle TEXT, description TEXT, thumbnail TEXT,
    published_at TEXT, subs INTEGER, views INTEGER, video_count INTEGER,
    uploads_playlist TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY, title TEXT, description TEXT, tags TEXT, published_at TEXT,
    duration_sec INTEGER, content_type TEXT, thumbnail TEXT,
    views INTEGER, likes INTEGER, comments INTEGER, updated_at TEXT
);
-- Saatlik herkese açık sayaç ölçümleri (Data API)
CREATE TABLE IF NOT EXISTS snapshots (
    video_id TEXT, ts TEXT, views INTEGER, likes INTEGER, comments INTEGER,
    PRIMARY KEY (video_id, ts)
);
CREATE TABLE IF NOT EXISTS channel_snapshots (
    ts TEXT PRIMARY KEY, views INTEGER, subs INTEGER, video_count INTEGER
);
-- Günlük analiz (Analytics API), içerik türüne göre
CREATE TABLE IF NOT EXISTS daily (
    date TEXT, content_type TEXT, views INTEGER, engaged_views INTEGER,
    minutes_watched REAL, avg_view_duration REAL, avg_view_pct REAL,
    likes INTEGER, comments INTEGER, shares INTEGER,
    subs_gained INTEGER, subs_lost INTEGER,
    PRIMARY KEY (date, content_type)
);
CREATE TABLE IF NOT EXISTS daily_revenue (
    date TEXT, content_type TEXT, revenue REAL, ad_revenue REAL, cpm REAL,
    playback_cpm REAL, monetized_playbacks INTEGER, ad_impressions INTEGER,
    PRIMARY KEY (date, content_type)
);
-- Video başına toplam analiz
CREATE TABLE IF NOT EXISTS video_stats (
    video_id TEXT PRIMARY KEY, views INTEGER, engaged_views INTEGER,
    minutes_watched REAL, avg_view_duration REAL, avg_view_pct REAL,
    likes INTEGER, comments INTEGER, shares INTEGER, subs_gained INTEGER,
    revenue REAL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, value TEXT);
-- Gösterim ve tıklama (YouTube Reporting API, video ve gün bazında)
CREATE TABLE IF NOT EXISTS video_reach (
    video_id TEXT, date TEXT, impressions REAL, clicks REAL, PRIMARY KEY (video_id, date)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS ref_channels (
    channel_id TEXT PRIMARY KEY, query TEXT, title TEXT, handle TEXT, uploads TEXT,
    subs INTEGER, views INTEGER, video_count INTEGER, fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS ref_videos (
    video_id TEXT PRIMARY KEY, channel_id TEXT, title TEXT, published_at TEXT, duration_sec INTEGER,
    views INTEGER, fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS yt_search_cache (query TEXT PRIMARY KEY, fetched_at TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT, created_at TEXT, provider TEXT,
    title TEXT, format TEXT, hook TEXT, reason TEXT, extra TEXT, vote INTEGER DEFAULT 0,
    note TEXT
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, provider TEXT, content TEXT
);
-- Rapor sayfasındaki sohbet (rapor ve kanal verisi üzerine sorular)
CREATE TABLE IF NOT EXISTS report_chat (
    id INTEGER PRIMARY KEY AUTOINCREMENT, report_id INTEGER, created_at TEXT, provider TEXT,
    question TEXT, answer TEXT
);
-- Kapak ve başlık paketleri
CREATE TABLE IF NOT EXISTS packages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, provider TEXT, topic TEXT, notes TEXT, content TEXT
);
CREATE TABLE IF NOT EXISTS scripts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, format TEXT, notes TEXT,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS script_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, script_id INTEGER, created_at TEXT,
    provider TEXT, kind TEXT, instruction TEXT, content TEXT, parent_id INTEGER
);
CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, job TEXT, ok INTEGER, message TEXT
);
CREATE INDEX IF NOT EXISTS idx_snap_ts ON snapshots(ts);
"""

_local = threading.local()


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        c = sqlite3.connect(DB_FILE, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        _migrate(c)
        _local.conn = c
    return c


def _migrate(c: sqlite3.Connection) -> None:
    cols = {r[1] for r in c.execute("PRAGMA table_info(topics)")}
    if "status" not in cols:  # '' = öneri, 'saved' = sonrası için kaydedildi, 'removed' = kaldırıldı
        c.execute("ALTER TABLE topics ADD COLUMN status TEXT DEFAULT ''")
        c.commit()
    rcols = {r[1] for r in c.execute("PRAGMA table_info(ref_channels)")}
    if "kind" not in rcols:  # 'tr' = Türk kanalı (elemek için), 'src' = yabancı kanal (konu almak için)
        c.execute("ALTER TABLE ref_channels ADD COLUMN kind TEXT DEFAULT 'tr'")
        c.commit()
    vcols = {r[1] for r in c.execute("PRAGMA table_info(videos)")}
    if "privacy" not in vcols:  # public / unlisted / private (boş: henüz bilinmiyor)
        c.execute("ALTER TABLE videos ADD COLUMN privacy TEXT DEFAULT ''")
        c.commit()


@contextmanager
def tx():
    c = conn()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise


def rows(sql: str, params=()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, params).fetchall()]


def one(sql: str, params=()) -> dict | None:
    r = conn().execute(sql, params).fetchone()
    return dict(r) if r else None


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_profile() -> dict:
    return {r["key"]: r["value"] for r in rows("SELECT key, value FROM profile")}


def get_meta(key: str, default: str | None = None) -> str | None:
    r = one("SELECT value FROM meta WHERE key=?", (key,))
    return r["value"] if r else default


def set_meta(key: str, value: str) -> None:
    with tx() as c:
        c.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, value))


def set_profile(values: dict) -> None:
    with tx() as c:
        for k, v in values.items():
            c.execute("INSERT INTO profile(key, value) VALUES(?, ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))


def log(job: str, ok: bool, message: str = "") -> None:
    with tx() as c:
        c.execute("INSERT INTO sync_log(ts, job, ok, message) VALUES(?,?,?,?)",
                  (now_iso(), job, 1 if ok else 0, message[:2000]))
