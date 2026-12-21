"""YouTube bağlantısı ve veri çekme.

- Data API v3: kanal bilgisi, video listesi, herkese açık sayaçlar (saatlik ölçüm).
- Analytics API v2: günlük izlenme, etkileşimli izlenme, izlenme süresi, gelir (Shorts / uzun ayrı).
"""
from __future__ import annotations

import re
import threading
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import db
from .config import CLIENT_SECRET_FILE, TOKEN_FILE, load_settings

SCOPES = [
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/yt-analytics-monetary.readonly",
]

_auth_state = {"running": False, "error": None}
_sync_lock = threading.Lock()


# ---------------------------------------------------------------- yetkilendirme

def _credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN_FILE.exists():
        return None
    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds if creds.valid else None


def is_connected() -> bool:
    try:
        return _credentials() is not None
    except Exception:
        return False


def auth_status() -> dict:
    return {
        "has_client_secret": CLIENT_SECRET_FILE.exists(),
        "connected": is_connected(),
        "running": _auth_state["running"],
        "error": _auth_state["error"],
        "url": _auth_state.get("url") if _auth_state["running"] else None,
    }


def start_auth() -> dict:
    """Tarayıcıda Google izin ekranını açar (uygulama kendi bilgisayarınızda çalışırken)."""
    if not CLIENT_SECRET_FILE.exists():
        raise RuntimeError("Önce Ayarlar sayfasından Google OAuth dosyasını (client_secret.json) ekleyin.")
    if _auth_state["running"]:
        return auth_status()

    def run():
        from google_auth_oauthlib.flow import InstalledAppFlow
        _auth_state.update(running=True, error=None, url=None)
        try:
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_FILE), SCOPES)
            orig = flow.authorization_url

            def remember_url(**kw):
                url, state = orig(**kw)
                _auth_state["url"] = url
                return url, state
            flow.authorization_url = remember_url
            creds = flow.run_local_server(
                port=0, open_browser=True, prompt="consent",
                authorization_prompt_message="",
                success_message="Bağlantı tamam. Bu sekmeyi kapatıp uygulamaya dönebilirsiniz.",
            )
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
            threading.Thread(target=sync_all, daemon=True).start()
        except Exception as e:  # noqa: BLE001
            _auth_state["error"] = str(e)
        finally:
            _auth_state["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return auth_status()


def disconnect() -> None:
    TOKEN_FILE.unlink(missing_ok=True)


def _data_api():
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=_credentials(), cache_discovery=False)


def _analytics_api():
    from googleapiclient.discovery import build
    return build("youtubeAnalytics", "v2", credentials=_credentials(), cache_discovery=False)


# ---------------------------------------------------------------- yardımcılar

def _duration_seconds(iso: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def _is_short_url(video_id: str) -> bool | None:
    """youtube.com/shorts/ID adresi Shorts için 200 döner, normal videoda yönlendirir."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(f"https://www.youtube.com/shorts/{video_id}", method="HEAD",
                                 headers={"User-Agent": "Mozilla/5.0"})
    try:
        with opener.open(req, timeout=10) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        if 300 <= e.code < 400:
            return False
        return None
    except Exception:
        return None


def _classify(video: dict, known: str | None) -> str:
    if video.get("liveStreamingDetails"):
        return "live"
    if known in ("short", "long"):
        return known
    dur = _duration_seconds(video["contentDetails"].get("duration", ""))
    if dur > 180:
        return "long"
    res = _is_short_url(video["id"])
    if res is None:
        return "short" if dur <= 180 else "long"
    return "short" if res else "long"


def _content_type(api_value: str) -> str:
    v = re.sub(r"[^a-z]", "", (api_value or "").lower())
    return {"shorts": "short", "videoondemand": "long", "livestream": "live"}.get(v, "other")


def _hour_ts() -> str:
    return datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0).isoformat()


# ---------------------------------------------------------------- Data API

def sync_videos() -> int:
    """Kanal bilgisi + tüm videolar + saatlik sayaç ölçümü. Kota: ~1 birim / 50 video."""
    yt = _data_api()
    ch = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
    if not ch.get("items"):
        raise RuntimeError("Bu Google hesabına bağlı bir YouTube kanalı bulunamadı.")
    c = ch["items"][0]
    uploads = c["contentDetails"]["relatedPlaylists"]["uploads"]
    stats = c["statistics"]
    ts = _hour_ts()
    with db.tx() as con:
        con.execute(
            "INSERT OR REPLACE INTO channel VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (c["id"], c["snippet"]["title"], c["snippet"].get("customUrl", ""),
             c["snippet"].get("description", ""),
             c["snippet"]["thumbnails"].get("default", {}).get("url", ""),
             c["snippet"].get("publishedAt", ""), int(stats.get("subscriberCount", 0)),
             int(stats.get("viewCount", 0)), int(stats.get("videoCount", 0)), uploads, db.now_iso()))
        con.execute("INSERT OR REPLACE INTO channel_snapshots VALUES (?,?,?,?)",
                    (ts, int(stats.get("viewCount", 0)), int(stats.get("subscriberCount", 0)),
                     int(stats.get("videoCount", 0))))

    ids: list[str] = []
    page = None
    while True:
        r = yt.playlistItems().list(part="contentDetails", playlistId=uploads,
                                    maxResults=50, pageToken=page).execute()
        ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        page = r.get("nextPageToken")
        if not page:
            break

    known = {r["id"]: r["content_type"] for r in db.rows("SELECT id, content_type FROM videos")}
    for i in range(0, len(ids), 50):
        r = yt.videos().list(part="snippet,contentDetails,statistics,liveStreamingDetails,status",
                             id=",".join(ids[i:i + 50])).execute()
        with db.tx() as con:
            for v in r.get("items", []):
                sn, st = v["snippet"], v.get("statistics", {})
                views, likes, comments = (int(st.get(k, 0)) for k in ("viewCount", "likeCount", "commentCount"))
                ctype = _classify(v, known.get(v["id"]))
                con.execute(
                    "INSERT OR REPLACE INTO videos(id, title, description, tags, published_at, duration_sec, "
                    "content_type, thumbnail, views, likes, comments, updated_at, privacy) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (v["id"], sn["title"], sn.get("description", ""), ",".join(sn.get("tags", [])),
                     sn["publishedAt"], _duration_seconds(v["contentDetails"].get("duration", "")),
                     ctype, sn["thumbnails"].get("medium", {}).get("url", ""),
                     views, likes, comments, db.now_iso(), v.get("status", {}).get("privacyStatus", "")))
                con.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?,?)",
                            (v["id"], ts, views, likes, comments))
    return len(ids)


# ---------------------------------------------------------------- Analytics API

def _query(api, *, start: str, end: str, dims: str, required: list[str], optional: list[str],
           **extra) -> tuple[list[str], list[list]]:
    """Önce isteğe bağlı metriklerle dener; desteklenmiyorsa onlarsız tekrar sorar."""
    from googleapiclient.errors import HttpError

    for metrics in (required + optional, required):
        try:
            r = api.reports().query(ids="channel==MINE", startDate=start, endDate=end,
                                    dimensions=dims, metrics=",".join(metrics), **extra).execute()
            headers = [h["name"] for h in r.get("columnHeaders", [])]
            return headers, r.get("rows", []) or []
        except HttpError as e:
            if e.resp.status == 400 and metrics != required and optional:
                continue
            raise
    return [], []


CORE = ["views", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage",
        "likes", "comments", "shares", "subscribersGained", "subscribersLost"]


def sync_analytics(days: int = 120, currency: str = "USD") -> str:
    from googleapiclient.errors import HttpError

    api = _analytics_api()
    end = date.today().isoformat()
    first = db.one("SELECT published_at FROM channel")
    start_all = (first or {}).get("published_at", "2006-01-01")[:10] or "2006-01-01"
    start = (date.today() - timedelta(days=days)).isoformat()
    notes = []

    # 1) Günlük, içerik türüne göre
    h, data = _query(api, start=start, end=end, dims="day,creatorContentType",
                     required=CORE, optional=["engagedViews"], sort="day")
    with db.tx() as con:
        for row in data:
            r = dict(zip(h, row))
            ct = _content_type(r["creatorContentType"])
            con.execute(
                """INSERT INTO daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(date, content_type) DO UPDATE SET
                   views=excluded.views, engaged_views=excluded.engaged_views,
                   minutes_watched=excluded.minutes_watched, avg_view_duration=excluded.avg_view_duration,
                   avg_view_pct=excluded.avg_view_pct, likes=excluded.likes, comments=excluded.comments,
                   shares=excluded.shares, subs_gained=excluded.subs_gained, subs_lost=excluded.subs_lost""",
                (r["day"], ct, r.get("views"), r.get("engagedViews"), r.get("estimatedMinutesWatched"),
                 r.get("averageViewDuration"), r.get("averageViewPercentage"), r.get("likes"),
                 r.get("comments"), r.get("shares"), r.get("subscribersGained"), r.get("subscribersLost")))
    if "engagedViews" not in h:
        notes.append("Etkileşimli izlenme bu hesap için API'den gelmedi.")

    # 2) Gelir (kanal para kazanıyorsa)
    rev = ["estimatedRevenue", "estimatedAdRevenue", "cpm", "playbackBasedCpm",
           "monetizedPlaybacks", "adImpressions"]
    try:
        try:
            h, data = _query(api, start=start, end=end, dims="day,creatorContentType",
                             required=["estimatedRevenue"], optional=rev[1:], sort="day", currency=currency)
            split = True
        except HttpError as e:
            if e.resp.status != 400:
                raise
            h, data = _query(api, start=start, end=end, dims="day",
                             required=["estimatedRevenue"], optional=rev[1:], sort="day", currency=currency)
            split = False
        with db.tx() as con:
            for row in data:
                r = dict(zip(h, row))
                ct = _content_type(r["creatorContentType"]) if split else "all"
                con.execute("INSERT OR REPLACE INTO daily_revenue VALUES (?,?,?,?,?,?,?,?)",
                            (r["day"], ct, r.get("estimatedRevenue"), r.get("estimatedAdRevenue"),
                             r.get("cpm"), r.get("playbackBasedCpm"), r.get("monetizedPlaybacks"),
                             r.get("adImpressions")))
        if not split:
            notes.append("Gelir Shorts/uzun ayrımı olmadan geldi.")
    except HttpError as e:
        if e.resp.status in (401, 403):
            notes.append("Gelir verisi yok (kanal para kazanmıyor ya da izin verilmedi).")
        else:
            notes.append(f"Gelir verisi alınamadı: {e.resp.status}")

    # 3) Video başına toplamlar. API sıralı listede en fazla 200 video verir (ikinci sayfa desteklenmez);
    # kalan videolar kimlik listesiyle (filters=video==...) 200'erli istenir.
    def by_video(required, optional, sort, **kw):
        h, data = _query(api, start=start_all, end=end, dims="video", required=required, optional=optional,
                         sort=sort, maxResults=200, **kw)
        if len(data) >= 200:
            seen = {row[0] for row in data}
            rest = [r["id"] for r in db.rows("SELECT id FROM videos") if r["id"] not in seen]
            for i in range(0, len(rest), 200):
                ph, pdata = _query(api, start=start_all, end=end, dims="video", required=required,
                                   optional=optional, filters="video==" + ",".join(rest[i:i + 200]), **kw)
                if ph and h and ph != h:  # isteğe bağlı metrik bu sorguda yoksa sütunları hizala
                    pdata = [[dict(zip(ph, row)).get(c) for c in h] for row in pdata]
                data += pdata
        return h, data

    h, data = by_video(["views", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage",
                        "likes", "comments", "shares", "subscribersGained"], ["engagedViews"], "-views")
    revenue = {}
    try:
        rh, rdata = by_video(["estimatedRevenue"], [], "-estimatedRevenue", currency=currency)
        revenue.update({row[0]: row[1] for row in rdata})
    except HttpError:
        pass
    with db.tx() as con:
        for row in data:
            r = dict(zip(h, row))
            con.execute("INSERT OR REPLACE INTO video_stats VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (r["video"], r.get("views"), r.get("engagedViews"), r.get("estimatedMinutesWatched"),
                         r.get("averageViewDuration"), r.get("averageViewPercentage"), r.get("likes"),
                         r.get("comments"), r.get("shares"), r.get("subscribersGained"),
                         revenue.get(r["video"]), db.now_iso()))
    return " ".join(notes)


# ---------------------------------------------------------------- işler

def sync_hourly() -> None:
    if not is_connected():
        return
    with _sync_lock:
        try:
            n = sync_videos()
            db.log("hourly", True, f"{n} video ölçüldü")
        except Exception as e:  # noqa: BLE001
            db.log("hourly", False, str(e))
            raise


def sync_daily() -> None:
    if not is_connected():
        return
    with _sync_lock:
        try:
            first_run = db.one("SELECT COUNT(*) AS n FROM daily")["n"] == 0
            cur = (load_settings().get("currency") or "USD").upper()
            # Para birimi değiştiyse eski gelir kayıtlarını silip bir yıllık geliri yeniden çek
            currency_changed = db.get_meta("revenue_currency", "USD") != cur
            if currency_changed:
                with db.tx() as con:
                    con.execute("DELETE FROM daily_revenue")
                    con.execute("UPDATE video_stats SET revenue = NULL")
                    con.execute("INSERT INTO meta(key, value) VALUES('revenue_currency', ?) "
                                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (cur,))
            note = sync_analytics(days=365 if first_run or currency_changed else 60, currency=cur)
            db.set_meta("revenue_currency", cur)
            db.log("daily", True, note or "tamam")
        except Exception as e:  # noqa: BLE001
            db.log("daily", False, str(e))
            raise


def sync_all() -> None:
    sync_hourly()
    sync_daily()
