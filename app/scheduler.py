"""Arka plan işleri: her saat sayaç ölçümü, her sabah günlük analiz."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler

from . import ai, db, reach, youtube
from .config import load_settings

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
    # Para birimi ayarı değiştiyse (ör. dolardan TL'ye) geliri hemen yeniden çek
    currency_changed = db.get_meta("revenue_currency", "USD") != (load_settings().get("currency") or "USD").upper()
    if not last_d or currency_changed or now - datetime.fromisoformat(last_d["ts"]) > timedelta(hours=20):
        _safe(youtube.sync_daily)()
    if youtube.is_connected():
        _safe(reach.sync)()
        last_pool = db.get_meta("pool_last", "")
        if not last_pool or now - datetime.fromisoformat(last_pool) > timedelta(hours=20):
            _safe(ai.fill_pool)()


def start() -> BackgroundScheduler:
    s = BackgroundScheduler()
    s.add_job(_safe(youtube.sync_hourly), "cron", minute=2, id="hourly")
    # Analytics verisi gecikmeli gelir; günde iki kez yenile
    s.add_job(_safe(youtube.sync_daily), "cron", hour="8,20", minute=15, id="daily")
    # Gösterim raporları günde bir üretilir; birkaç kez bak
    s.add_job(_safe(lambda: youtube.is_connected() and reach.sync()), "cron", hour="*/6", minute=25, id="reach")
    # Konu havuzu: her gece YouTube kotası yenilendikten sonra (kota Pasifik saatiyle gece yarısı sıfırlanır)
    s.add_job(_safe(lambda: youtube.is_connected() and ai.fill_pool()), "cron", hour=11, minute=40, id="pool")
    s.start()
    threading.Thread(target=_catch_up, daemon=True).start()
    return s
