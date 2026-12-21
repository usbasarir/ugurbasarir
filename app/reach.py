"""Gösterim ve gösterim tıklama oranı (TO).

YouTube bu iki ölçüyü Analytics API'de vermiyor; YouTube Reporting API'nin günlük toplu raporlarında
("channel_reach_basic_a1": video_thumbnail_impressions, video_thumbnail_impressions_ctr) veriyor. Bir kez rapor
işi açılır, YouTube her gün bir CSV üretir; bu modül yeni raporları indirip video ve gün bazında saklar.
İlk raporlar iş açıldıktan sonra genelde 1-2 gün içinde gelir."""
from __future__ import annotations

import csv
import io
from collections import defaultdict

from . import db

REPORT_TYPE = "channel_reach_basic_a1"
ENABLE_URL = "https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com"


def _api():
    from googleapiclient.discovery import build
    from .youtube import _credentials
    return build("youtubereporting", "v1", credentials=_credentials(), cache_discovery=False)


def _job_id(api) -> str:
    jid = db.get_meta("reach_job_id")
    if jid:
        return jid
    jobs = api.jobs().list().execute().get("jobs", [])
    job = next((j for j in jobs if j.get("reportTypeId") == REPORT_TYPE), None)
    if not job:
        types = {t["id"] for t in api.reportTypes().list().execute().get("reportTypes", [])}
        if REPORT_TYPE not in types:
            raise RuntimeError("Bu hesapta gösterim raporu türü bulunamadı.")
        job = api.jobs().create(body={"reportTypeId": REPORT_TYPE, "name": "Kanal Paneli gösterim"}).execute()
        db.set_meta("reach_job_created", db.now_iso())
    db.set_meta("reach_job_id", job["id"])
    return job["id"]


def _download(api, url: str) -> str:
    from googleapiclient.http import MediaIoBaseDownload
    req = api.media().download_media(resourceName=" ")
    req.uri = url
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = dl.next_chunk()
    return buf.getvalue().decode("utf-8")


def _num(x) -> float:
    try:
        return float(x or 0)
    except ValueError:
        return 0.0


def _ingest(text: str) -> int:
    rows = csv.DictReader(io.StringIO(text))
    agg = defaultdict(lambda: [0.0, 0.0])  # (video, gün) -> [gösterim, tıklama]
    for r in rows:
        vid, day = r.get("video_id"), r.get("date")
        imp = _num(r.get("video_thumbnail_impressions"))
        if not vid or not day or not imp:
            continue
        ctr = _num(r.get("video_thumbnail_impressions_ctr"))
        if ctr > 1:  # yüzde olarak gelirse
            ctr /= 100
        agg[(vid, day)][0] += imp
        agg[(vid, day)][1] += imp * ctr
    with db.tx() as c:
        for (vid, day), (imp, clicks) in agg.items():
            d = f"{day[:4]}-{day[4:6]}-{day[6:8]}" if len(day) == 8 and day.isdigit() else day
            c.execute("INSERT OR REPLACE INTO video_reach(video_id, date, impressions, clicks) VALUES (?,?,?,?)",
                      (vid, d, imp, clicks))
    return len(agg)


def sync() -> dict:
    """Yeni gösterim raporlarını indirir. Hata olursa nedenini saklar (arayüzde gösterilir)."""
    try:
        api = _api()
        jid = _job_id(api)
        after = db.get_meta("reach_last_create")
        page, newest, n_reports, n_rows = None, after, 0, 0
        while True:
            kw = {"jobId": jid, "pageToken": page}
            if after:
                kw["createdAfter"] = after
            r = api.jobs().reports().list(**kw).execute()
            for rep in r.get("reports", []):
                n_rows += _ingest(_download(api, rep["downloadUrl"]))
                n_reports += 1
                if not newest or rep["createTime"] > newest:
                    newest = rep["createTime"]
            page = r.get("nextPageToken")
            if not page:
                break
        if newest:
            db.set_meta("reach_last_create", newest)
        db.set_meta("reach_error", "")
        db.set_meta("reach_synced", db.now_iso())
        return {"ok": True, "reports": n_reports, "rows": n_rows}
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "accessNotConfigured" in msg or "has not been used" in msg or "SERVICE_DISABLED" in msg:
            msg = ("YouTube Reporting API projende kapalı. Google Cloud'da aç (tek tık): " + ENABLE_URL
                   + " Sonra uygulamayı yeniden başlat.")
        elif "insufficient" in msg.lower() or "scope" in msg.lower():
            msg = "YouTube izni yetersiz: Ayarlar'dan YouTube bağlantısını kaldırıp yeniden bağla."
        db.set_meta("reach_error", msg[:600])
        return {"ok": False, "error": msg}


def status() -> dict:
    n = (db.one("SELECT COUNT(*) n, MAX(date) last FROM video_reach") or {})
    return {"error": db.get_meta("reach_error", ""), "job_created": db.get_meta("reach_job_created", ""),
            "synced": db.get_meta("reach_synced", ""), "days": n.get("n") or 0, "last": n.get("last")}
