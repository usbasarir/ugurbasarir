"""Arka plan işleri: her saat sayaç ölçümü, her sabah günlük analiz."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler

from . import db, youtube

log = logging.getLogger("kanal")


def _safe(fn):
    def run():
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log.warning("Zamanlanmış iş hata verdi: %s", e)
    return run


def _catch_up():
    """Uygulama kapalıyken kaçan işleri açılışta yap."""
    last_h = db.one("SELECT ts FROM sync_log WHERE job='hourly' AND ok=1 ORDER BY id DESC LIMIT 1")
    last_d = db.one("SELECT ts FROM sync_log WHERE job='daily' AND ok=1 ORDER BY id DESC LIMIT 1")
    now = datetime.now(timezone.utc)
    if not last_h or now - datetime.fromisoformat(last_h["ts"]) > timedelta(minutes=55):
        _safe(youtube.sync_hourly)()
    if not last_d or now - datetime.fromisoformat(last_d["ts"]) > timedelta(hours=20):
        _safe(youtube.sync_daily)()


def start() -> BackgroundScheduler:
    s = BackgroundScheduler()
    s.add_job(_safe(youtube.sync_hourly), "cron", minute=2, id="hourly")
    # Analytics verisi gecikmeli gelir; günde iki kez yenile
    s.add_job(_safe(youtube.sync_daily), "cron", hour="8,20", minute=15, id="daily")
    s.start()
    threading.Thread(target=_catch_up, daemon=True).start()
    return s
