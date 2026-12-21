"""Konu araştırması: YouTube'un kendisinden gerçek rakamlar.

- Referans kanallar (ör. Bentropi, Baso): videoları ve izlenmeleri; hangi konuyu ne zaman yapmışlar, hangisi
  kanalın normalinin kaç katı tutmuş.
- Fırsat avı: küçük kanalda normalinin çok üstünde tutmuş ama 100 binin altında kalmış videolar
  (ör. kanal ortalaması 3 bin, video 50 bin: konu potansiyelli ve henüz doymamış).
- Doygunluk kontrolü: konu Türkçe YouTube'da son 1 yılda yapılmışsa ya da daha önce yapılıp 1 milyonu geçmişse elenir.

YouTube Data API kotası günde 10.000 birimdir; bir arama 100 birim. Aramalar 7 gün önbellekte tutulur.
"""
from __future__ import annotations

import json
import re
import statistics
from datetime import datetime, timedelta, timezone

from . import db
from .config import load_settings
from .youtube import _data_api, _duration_seconds

LONG_MIN_SEC = 240          # uzun video sayılması için en az 4 dakika
SEARCH_TTL = timedelta(days=7)
REF_TTL = timedelta(days=3)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _old(ts: str | None, ttl: timedelta) -> bool:
    return not ts or _now() - datetime.fromisoformat(ts) > ttl


def _split(v: str) -> list[str]:
    out = []
    for x in re.split(r"[,\n]", v or ""):
        x = x.strip()
        if x and x.lower() not in [o.lower() for o in out]:
            out.append(x)
    return out


def settings() -> dict:
    s = load_settings()
    return {"max_views": int(s.get("topic_max_views") or 100_000),
            "gem_ratio": float(s.get("gem_min_ratio") or 5),
            "recent_years": float(s.get("tr_recent_years") or 1),
            "recent_min": int(s.get("tr_recent_min_views") or 10_000),
            "old_max": int(s.get("tr_old_max_views") or 1_000_000),
            "channels": _split(s.get("reference_channels")),
            "sources": _split(s.get("source_channels"))}


KIND_KEY = {"tr": "reference_channels", "src": "source_channels"}


# ---------------------------------------------------------------- referans kanallar

def _resolve(api, q: str, kind: str = "tr") -> dict | None:
    """'@handle', kanal linki, UC… kimliği ya da kanal adından kanalı bulur."""
    q0 = q.strip()
    m = re.search(r"youtube\.com/(?:channel/(UC[\w-]{20,})|@([\w.-]+)|c/([\w.-]+)|user/([\w.-]+))", q0)
    cid = handle = None
    if m:
        cid, handle = m.group(1), m.group(2) or m.group(3) or m.group(4)
    elif re.fullmatch(r"UC[\w-]{20,}", q0):
        cid = q0
    else:
        handle = q0.lstrip("@").replace(" ", "")
    part = "snippet,contentDetails,statistics"
    items = []
    if cid:
        items = api.channels().list(part=part, id=cid).execute().get("items", [])
    elif handle:
        items = api.channels().list(part=part, forHandle=handle).execute().get("items", [])
    by_name = not m and not cid and not q0.startswith("@")
    if not items or by_name:
        # Adla yazıldıysa aynı kullanıcı adına sahip küçük bir kanala takılmasın: adla da ara (100 birim),
        # abonesi en çok olanı seç
        r = api.search().list(part="snippet", q=q0, type="channel", maxResults=3).execute().get("items", [])
        ids = [x["snippet"]["channelId"] for x in r if x.get("snippet", {}).get("channelId")]
        if ids:
            items += api.channels().list(part=part, id=",".join(ids)).execute().get("items", [])
    if not items:
        return None
    from .ai import _norm
    want = _norm(q0.lstrip("@"))

    def score(c):
        sn = c["snippet"]
        exact = _norm(sn["title"]) == want or _norm(sn.get("customUrl", "").lstrip("@")) == want.replace(" ", "")
        home = (sn.get("country") or "").upper() == "TR"
        return (exact, home if kind == "tr" else not home, int(c.get("statistics", {}).get("subscriberCount", 0) or 0))
    c = max(items, key=score)
    st = c.get("statistics", {})
    return {"channel_id": c["id"], "query": q, "title": c["snippet"]["title"],
            "handle": c["snippet"].get("customUrl", ""),
            "uploads": c["contentDetails"]["relatedPlaylists"]["uploads"],
            "subs": int(st.get("subscriberCount", 0) or 0), "views": int(st.get("viewCount", 0) or 0),
            "video_count": int(st.get("videoCount", 0) or 0), "fetched_at": _now().isoformat(),
            "_country": (c["snippet"].get("country") or "").upper(),
            "_lang": (c["snippet"].get("defaultLanguage") or "").lower()}


def _channel_is_turkish(ch: dict) -> bool:
    if ch.get("_country") == "TR" or ch.get("_lang", "").startswith("tr"):
        return True
    titles = [r["title"] for r in db.rows("SELECT title FROM ref_videos WHERE channel_id=? "
                                          "ORDER BY published_at DESC LIMIT 30", (ch["channel_id"],))]
    return bool(titles) and sum(is_turkish({"title": t}) for t in titles) >= len(titles) / 2


def _save_list(kind: str, items: list[str]) -> None:
    from .config import save_settings
    save_settings({KIND_KEY[kind]: ", ".join(items)})


def refresh_ref_channels(force: bool = False, max_videos: int = 300) -> list[dict]:
    """Türk referans kanallarını ve konu alınacak yabancı kanalları günceller. Bulunamayan kanal listeden
    silinir; Türk listesine yazılmış yabancı kanal konu kaynağı listesine taşınır."""
    out = _refresh("tr", force, max_videos)
    out += _refresh("src", force, max_videos)
    return out


def _refresh(kind: str, force: bool, max_videos: int) -> list[dict]:
    cfg = settings()
    wanted = cfg["channels"] if kind == "tr" else cfg["sources"]
    api = _data_api() if wanted else None
    known = {r["query"]: r for r in db.rows("SELECT * FROM ref_channels")}
    out, missing, moved = [], [], []
    for q in wanted:
        ch = known.get(q)
        if not ch or force or _old(ch["fetched_at"], REF_TTL):
            fresh = _resolve(api, q, kind)
            if not fresh:
                missing.append(q)
                out.append({"query": q, "kind": kind, "error": "Kanal bulunamadı", "removed": True})
                continue
            ch = fresh
            _fetch_ref_videos(api, ch, max_videos)
            if kind == "tr" and not _channel_is_turkish(ch):
                moved.append(q)
            ch["kind"] = "src" if q in moved else kind
            with db.tx() as c:
                c.execute("DELETE FROM ref_channels WHERE query=? OR channel_id=?", (q, ch["channel_id"]))
                c.execute("INSERT INTO ref_channels(channel_id, query, title, handle, uploads, subs, views, "
                          "video_count, fetched_at, kind) VALUES (:channel_id,:query,:title,:handle,:uploads,"
                          ":subs,:views,:video_count,:fetched_at,:kind)", ch)
        ch = dict(ch)
        ch.pop("_country", None), ch.pop("_lang", None)
        ch["moved"] = q in moved
        out.append(ch)
    if missing or moved:
        _save_list(kind, [q for q in wanted if q not in missing and q not in moved])
    if moved:
        _save_list("src", settings()["sources"] + moved)
    # Listeden çıkarılan kanalları unut
    ids = [c["channel_id"] for c in out if c.get("channel_id")]
    with db.tx() as c:
        c.execute(f"DELETE FROM ref_channels WHERE COALESCE(kind,'tr')=? AND channel_id NOT IN "
                  f"({','.join('?' * len(ids)) or 'NULL'})", (kind, *ids))
    return out


def _fetch_ref_videos(api, ch: dict, max_videos: int) -> None:
    ids, token = [], None
    from googleapiclient.errors import HttpError
    while len(ids) < max_videos:
        try:
            r = api.playlistItems().list(part="contentDetails", playlistId=ch["uploads"], maxResults=50,
                                         pageToken=token).execute()
        except HttpError as e:
            if e.resp.status == 404:  # kanalın herkese açık videosu yok
                break
            raise
        ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            break
    now = _now().isoformat()
    with db.tx() as c:
        for i in range(0, len(ids), 50):
            r = api.videos().list(part="snippet,contentDetails,statistics", id=",".join(ids[i:i + 50])).execute()
            for v in r.get("items", []):
                c.execute("INSERT OR REPLACE INTO ref_videos VALUES (?,?,?,?,?,?,?)",
                          (v["id"], ch["channel_id"], v["snippet"]["title"], v["snippet"]["publishedAt"],
                           _duration_seconds(v["contentDetails"].get("duration", "PT0S")),
                           int(v.get("statistics", {}).get("viewCount", 0) or 0), now))


def _long_videos(channel_id: str) -> list[dict]:
    return db.rows("SELECT * FROM ref_videos WHERE channel_id=? AND duration_sec>=? ORDER BY published_at DESC",
                   (channel_id, LONG_MIN_SEC))


def ref_summary(per_channel_top: int = 15, per_channel_titles: int = 120) -> str:
    """Yapay zekâya: Türk referans kanalların uzun videoları (neyin yapıldığı, neyin tuttuğu)."""
    cfg = settings()
    chans = db.rows("SELECT * FROM ref_channels WHERE COALESCE(kind,'tr')='tr' ORDER BY subs DESC")
    if not chans:
        return ""
    out = [f"TÜRK REFERANS KANALLAR (YouTube'dan gerçek rakamlar; sadece 4 dakikadan uzun videolar). KURAL: Burada "
           f"son {cfg['recent_years']:g} yıl içinde yapılmış ya da {_k(cfg['old_max'])} izlenmeyi geçmiş bir konuyu "
           "önerme; daha eski ve az izlenmişse yeniden yapılabilir."]
    for ch in chans:
        vs = _long_videos(ch["channel_id"])
        if not vs:
            continue
        med = statistics.median([v["views"] for v in vs]) or 1
        out.append(f"\n## {ch['title']} ({_k(ch['subs'])} abone) — uzun videolarının medyanı {_k(med)} izlenme")
        top = sorted(vs, key=lambda v: v["views"], reverse=True)[:per_channel_top]
        out.append("En çok tutanlar (izlenme, kanal normalinin kaç katı, yayın tarihi):")
        out += [f"- {v['title']} | {_k(v['views'])} | {v['views'] / med:.1f}x | {v['published_at'][:10]}" for v in top]
        out.append("Yaptıkları konular (yeniden eskiye):")
        out += [f"- {v['published_at'][:10]} | {v['title']} | {_k(v['views'])}" for v in vs[:per_channel_titles]]
    return "\n".join(out)


def source_summary(per_channel: int = 25) -> str:
    """Yapay zekâya: konu alınacak yabancı kanalların en çok tutan uzun videoları (konu adayları)."""
    chans = db.rows("SELECT * FROM ref_channels WHERE kind='src' ORDER BY subs DESC")
    if not chans:
        return ""
    out = ["KONU ALINACAK YABANCI KANALLAR (YouTube'dan gerçek rakamlar). Bu videolardaki hikâyeler doğrudan konu "
           "adayıdır: nişe uyan, tek bir karakterin büyük bir sistemi alt ettiği ve Türkçede yapılmamış olanları seç; "
           "\"kanit\" alanına bu videoyu yaz. Kanal normalinin çok üstünde tutanlar en güçlü adaylardır."]
    for ch in chans:
        vs = _long_videos(ch["channel_id"])
        if not vs:
            continue
        med = statistics.median([v["views"] for v in vs]) or 1
        out.append(f"\n## {ch['title']} ({_k(ch['subs'])} abone, uzun video medyanı {_k(med)})")
        top = sorted(vs, key=lambda v: (v["views"] / med, v["views"]), reverse=True)[:per_channel]
        out += [f"- \"{v['title']}\" | {_k(v['views'])} | {v['views'] / med:.1f}x | {v['published_at'][:10]}"
                for v in top]
    return "\n".join(out)


def channel_matches(name: str, kind: str) -> list[dict]:
    """Karakter adının geçtiği referans (tr) ya da kaynak (src) kanal videoları."""
    from .ai import _norm
    n = _norm(name)
    if len(n) < 6 or len(n.split()) < 2:
        return []
    rows = db.rows("SELECT v.*, c.title AS channel FROM ref_videos v JOIN ref_channels c ON c.channel_id=v.channel_id "
                   "WHERE COALESCE(c.kind,'tr')=? AND v.duration_sec>=?", (kind, LONG_MIN_SEC))
    return [{"id": r["video_id"], "title": r["title"], "channel": r["channel"], "views": r["views"],
             "published": r["published_at"][:10], "long": True}
            for r in rows if n in _norm(r["title"])]


# ---------------------------------------------------------------- YouTube araması

def search(query: str, max_results: int = 20, lang: str = "tr") -> list[dict]:
    """YouTube araması (lang="tr": Türkiye/Türkçe, "en": İngilizce, bölgesiz); uzun videolar, izlenme ve
    kanal ortalamasıyla. 7 gün önbellek."""
    key = f"{query.strip().lower()}|{max_results}" + ("" if lang == "tr" else f"|{lang}")
    hit = db.one("SELECT * FROM yt_search_cache WHERE query=?", (key,))
    if hit and not _old(hit["fetched_at"], SEARCH_TTL):
        return json.loads(hit["result"])
    api = _data_api()
    loc = {"relevanceLanguage": "tr", "regionCode": "TR"} if lang == "tr" else {"relevanceLanguage": lang}
    items = api.search().list(part="snippet", q=query, type="video", maxResults=max_results,
                              safeSearch="none", **loc).execute().get("items", [])
    ids = [i["id"]["videoId"] for i in items if i.get("id", {}).get("videoId")]
    res = []
    if ids:
        vr = api.videos().list(part="snippet,contentDetails,statistics", id=",".join(ids)).execute().get("items", [])
        cids = list({v["snippet"]["channelId"] for v in vr})
        chans = {}
        for i in range(0, len(cids), 50):
            for c in api.channels().list(part="snippet,statistics", id=",".join(cids[i:i + 50])).execute().get("items", []):
                st = c.get("statistics", {})
                vc = int(st.get("videoCount", 0) or 0)
                chans[c["id"]] = {"title": c["snippet"]["title"], "subs": int(st.get("subscriberCount", 0) or 0),
                                  "avg": (int(st.get("viewCount", 0) or 0) / vc) if vc else None}
        for v in vr:
            dur = _duration_seconds(v["contentDetails"].get("duration", "PT0S"))
            ch = chans.get(v["snippet"]["channelId"], {})
            views = int(v.get("statistics", {}).get("viewCount", 0) or 0)
            avg = ch.get("avg")
            lang = (v["snippet"].get("defaultAudioLanguage") or v["snippet"].get("defaultLanguage") or "").lower()
            res.append({"lang": lang, "id": v["id"], "title": v["snippet"]["title"], "channel": ch.get("title", v["snippet"]["channelTitle"]),
                        "channel_id": v["snippet"]["channelId"], "subs": ch.get("subs"), "views": views,
                        "channel_avg": round(avg) if avg else None,
                        "ratio": round(views / avg, 1) if avg else None, "duration": dur,
                        "published": v["snippet"]["publishedAt"][:10], "long": dur >= LONG_MIN_SEC})
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO yt_search_cache VALUES (?,?,?)", (key, _now().isoformat(), json.dumps(res)))
    return res


def pmap(fn, items, workers: int = 8) -> list:
    """fn'i öğelere aynı anda uygular (YouTube istekleri sırayla beklemesin); sıra korunur."""
    items = list(items)
    if len(items) <= 1:
        return [fn(x) for x in items]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as ex:
        return list(ex.map(fn, items))


def _try_search(q: str, lang: str = "tr"):
    try:
        return search(q, lang=lang)
    except Exception:  # noqa: BLE001
        return None


def _own_channel_id() -> str | None:
    r = db.one("SELECT id FROM channel")
    return r["id"] if r else None


def gems(queries: list[str]) -> list[dict]:
    """Normalinin çok üstünde tutmuş ama doymamış uzun videolar."""
    cfg = settings()
    own = _own_channel_id()
    seen, out = set(), []
    qs = queries[:8]
    for q, rs in zip(qs, pmap(_try_search, qs)):
        if rs is None:
            continue
        for v in rs:
            if v["id"] in seen or not v["long"] or v["channel_id"] == own:
                continue
            seen.add(v["id"])
            if v["ratio"] and v["ratio"] >= cfg["gem_ratio"] and 10_000 <= v["views"] <= cfg["max_views"]:
                out.append({**v, "query": q})
    return sorted(out, key=lambda v: v["ratio"] or 0, reverse=True)[:25]


FOREIGN_MIN_VIEWS = 300_000


def foreign_gems(queries: list[str]) -> list[dict]:
    """İngilizce YouTube'da çok tutmuş uzun videolar: Türkçede yapılmadıysa en iyi fırsat bunlar."""
    cfg = settings()
    seen, out = set(), []
    qs = queries[:5]
    for q, rs in zip(qs, pmap(lambda q: _try_search(q, "en"), qs)):
        if rs is None:
            continue
        for v in rs:
            if v["id"] in seen or not v["long"] or is_turkish(v):
                continue
            seen.add(v["id"])
            if v["views"] >= FOREIGN_MIN_VIEWS or (v["ratio"] and v["ratio"] >= cfg["gem_ratio"] and v["views"] >= 50_000):
                out.append({**v, "query": q})
    return sorted(out, key=lambda v: v["views"], reverse=True)[:30]


def foreign_text(items: list[dict]) -> str:
    if not items:
        return ""
    return ("YABANCIDA TUTMUŞ VİDEOLAR (İngilizce YouTube'dan gerçek rakamlar). En değerli öneri şu: yabancıda çok "
            "izlenmiş ama Türkçe YouTube'da yapılmamış ya da son yıllarda büyük bir kanalda tutmamış hikâye. Bu "
            "listedeki hikâyeleri öncelikle değerlendir (talimata ve elenenlere uyanları):\n"
            + "\n".join(f"- \"{v['title']}\" | {v['channel']} | {_k(v['views'])} izlenme"
                        + (f" | kanal ortalamasının {v['ratio']}x" if v.get("ratio") else "") + f" | {v['published']}"
                        for v in items))


def foreign_check(query_en: str) -> list[dict]:
    """Konunun İngilizce YouTube'daki en çok izlenen uzun videoları."""
    own = _own_channel_id()
    rs = [v for v in search(query_en, max_results=10, lang="en")
          if v["long"] and v["channel_id"] != own and not is_turkish(v)]
    return sorted(rs, key=lambda v: v["views"], reverse=True)[:3]


def gems_text(items: list[dict]) -> str:
    if not items:
        return ""
    return ("FIRSAT VİDEOLARI (YouTube'dan gerçek rakamlar: kanalının normalinin çok üstünde tutmuş ama "
            f"{_k(settings()['max_views'])} izlenmenin altında kalmış uzun videolar; konunun potansiyeli var ve doymamış):\n"
            + "\n".join(f"- \"{v['title']}\" | {v['channel']} | {_k(v['views'])} izlenme | kanal ortalaması "
                        f"{_k(v['channel_avg'])} → {v['ratio']}x | {v['published']}" for v in items))


TR_CHARS = re.compile(r"[çğışöüÇĞİŞÖÜ]")
TR_WORDS = re.compile(r"\b(ve|bir|bu|nasıl|neden|için|ile|adam|kadın|tarihin|dünyanın|olan|en|kim|milyon|soygun|"
                      r"dolandırıcı|hikayesi|hikâyesi|gerçek|yıl)\b", re.I)


def is_turkish(v: dict) -> bool:
    if v.get("lang"):
        return v["lang"].startswith("tr")
    t = v.get("title", "")
    return bool(TR_CHARS.search(t) or len(TR_WORDS.findall(t)) >= 2)


def is_saturated(v: dict, cfg: dict | None = None) -> bool:
    """Türkçe video konuyu "yapılmış" sayar mı: son N yıl içinde (küçük videolar hariç) ya da daha eskiyse
    sınırın (1 milyon) üstünde izlenmişse."""
    cfg = cfg or settings()
    since = (_now() - timedelta(days=365 * cfg["recent_years"])).date().isoformat()
    if v["published"] >= since:
        return v["views"] >= cfg["recent_min"]
    return v["views"] >= cfg["old_max"]


STOP = {"adam", "kadin", "the", "and", "who", "man", "story", "true", "hikayesi", "hikaye", "gercek", "nasil",
        "neden", "bank", "banka", "soygun", "soygunu", "dolandirici", "kumarhane", "casino", "piyango", "lottery"}


def name_tokens(name: str) -> list[str]:
    """Karakter adının ayırt edici kelimeleri (ör. "Stefan Mandel" → ["stefan", "mandel"])."""
    from .ai import _norm
    return [t for t in _norm(name).split() if len(t) >= 4 and t not in STOP]


def mentions(title: str, toks: list[str]) -> bool:
    """Başlık bu kişiden mi bahsediyor: soyadı (son kelime) ya da iki kelime birden geçiyorsa."""
    from .ai import _norm
    t = set(_norm(title).split())
    if not toks:
        return False
    return toks[-1] in t or sum(x in t for x in toks) >= 2


def check_saturation(query: str, query_en: str | None = None, name: str | None = None) -> dict:
    """Konu Türkçe YouTube'da yapılmış mı: son 1 yılda yapılmışsa ya da daha önce yapılıp 1 milyonu geçmişse
    doymuş sayılır. Yabancıda çok izlenmiş olması iyi işarettir, eleme sebebi değildir."""
    cfg = settings()
    own = _own_channel_id()
    rs = [v for v in search(query, max_results=15) if v["long"] and v["channel_id"] != own]
    tr = sorted([v for v in rs if is_turkish(v)], key=lambda v: v["views"], reverse=True)
    foreign = sorted([v for v in rs if not is_turkish(v)], key=lambda v: v["views"], reverse=True)
    # Sadece aynı kişiyi anlatan videolar eleme sebebi (aramada çıkan alakasız videolar değil)
    toks = name_tokens(name or query)
    blockers = [v for v in tr if is_saturated(v, cfg) and mentions(v["title"], toks)]
    old_big = [v for v in tr if not is_saturated(v, cfg) and v["views"] > cfg["max_views"]]
    gem = next((v for v in sorted(tr, key=lambda v: v["ratio"] or 0, reverse=True)
                if v["ratio"] and v["ratio"] >= cfg["gem_ratio"] and v["views"] <= cfg["max_views"]), None)
    if query_en:
        seen = {v["id"] for v in foreign}
        foreign = sorted(foreign + [v for v in foreign_check(query_en) if v["id"] not in seen],
                         key=lambda v: v["views"], reverse=True)
    return {"query": query, "max_views": tr[0]["views"] if tr else 0, "top": tr[:3], "foreign": foreign[:3],
            "gem": gem, "saturated": bool(blockers), "blocker": blockers[0] if blockers else None,
            "old_big": old_big[0] if old_big else None}


def _k(n) -> str:
    if n is None:
        return "?"
    n = float(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} milyon".replace(".", ",")
    if n >= 1_000:
        return f"{n / 1_000:.0f} bin"
    return f"{n:.0f}"
