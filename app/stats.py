"""Panel için hesaplamalar ve yapay zekâya verilecek kanal özeti."""
from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta, timezone

from . import db
from .config import load_settings

TYPE_LABEL = {"short": "Shorts", "long": "Uzun video", "live": "Canlı yayın", "other": "Diğer", "all": "Tümü"}


def _sum_period(start: str, end: str) -> dict:
    out = {}
    for r in db.rows(
        """SELECT content_type AS t, SUM(views) v, SUM(engaged_views) ev, SUM(minutes_watched) mw,
                  SUM(likes) l, SUM(comments) c, SUM(shares) s, SUM(subs_gained) sg, SUM(subs_lost) sl,
                  SUM(avg_view_duration * views) / NULLIF(SUM(views),0) avd,
                  SUM(avg_view_pct * views) / NULLIF(SUM(views),0) avp
           FROM daily WHERE date BETWEEN ? AND ? GROUP BY content_type""", (start, end)):
        out[r["t"]] = r
    for r in db.rows(
        """SELECT content_type t, SUM(revenue) rev, SUM(ad_revenue) adrev,
                  SUM(cpm * ad_impressions) / NULLIF(SUM(ad_impressions),0) cpm,
                  SUM(monetized_playbacks) mp
           FROM daily_revenue WHERE date BETWEEN ? AND ? GROUP BY content_type""", (start, end)):
        out.setdefault(r["t"], {}).update(r)
    # RPM: gelir / etkileşimli izlenme × 1000 (para etkileşimli izlenmeden kazanılıyor). Gelir son günler için gecikmeli geldiğinden
    # sadece geliri yazılmış günlerin izlenmesi sayılır; yoksa RPM olduğundan düşük çıkar.
    for t, r in out.items():
        v = r.get("ev") or r.get("v") or 0  # oranlar etkileşimli izlenme üzerinden
        inter = (r.get("l") or 0) + (r.get("c") or 0) + (r.get("s") or 0)
        r["engagement_rate"] = inter / v * 100 if v else None
        r["rpm"] = None
        if r.get("rev") is None:
            continue
        type_filter = "" if t == "all" else "AND d.content_type = :t"
        rv = db.one(f"""SELECT SUM(COALESCE(d.engaged_views, d.views)) v, MAX(d.date) last FROM daily d
                        WHERE d.date BETWEEN :s AND :e {type_filter}
                          AND d.date IN (SELECT date FROM daily_revenue
                                         WHERE revenue > 0 AND content_type = :t AND date BETWEEN :s AND :e)""",
                    {"s": start, "e": end, "t": t})
        if rv and rv["v"]:
            r["rpm"] = r["rev"] / rv["v"] * 1000
            r["rev_last"] = rv["last"]
    return out


def last_data_date() -> str | None:
    r = db.one("SELECT MAX(date) d FROM daily")
    return r["d"] if r else None


def dashboard(days: int = 28) -> dict:
    end_s = last_data_date()
    end = date.fromisoformat(end_s) if end_s else date.today()
    start = end - timedelta(days=days - 1)
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    cur = _sum_period(start.isoformat(), end.isoformat())
    prev = _sum_period(prev_start.isoformat(), prev_end.isoformat())
    st = load_settings()
    show_shorts = bool(st.get("show_shorts"))

    daily = db.rows("SELECT * FROM daily WHERE date BETWEEN ? AND ? ORDER BY date",
                    (start.isoformat(), end.isoformat()))
    revenue = db.rows("SELECT * FROM daily_revenue WHERE date BETWEEN ? AND ? ORDER BY date",
                      (start.isoformat(), end.isoformat()))
    return {
        "range": {"start": start.isoformat(), "end": end.isoformat(), "days": days},
        "current": cur, "previous": prev, "daily": daily, "revenue": revenue,
        "hourly": hourly(),
        "channel": db.one("SELECT * FROM channel"),
        "top": videos(limit=10, sort="recent_perf", ctype=None if show_shorts else "long"),
        "has_revenue": bool(db.one("SELECT 1 x FROM daily_revenue LIMIT 1")),
        "currency": (st.get("currency") or "USD").upper(),
        "revenue_currency": db.get_meta("revenue_currency", "USD"),
        "show_shorts": show_shorts,
    }


def hourly(hours: int = 72) -> list[dict]:
    """Saatlik izlenme artışı (herkese açık sayaç farkı), türlere göre."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours + 1)).replace(microsecond=0).isoformat()
    return db.rows(
        """WITH d AS (
             SELECT s.ts, v.content_type t,
                    s.views - LAG(s.views) OVER (PARTITION BY s.video_id ORDER BY s.ts) dv,
                    s.likes - LAG(s.likes) OVER (PARTITION BY s.video_id ORDER BY s.ts) dl,
                    (julianday(s.ts) - julianday(LAG(s.ts) OVER (PARTITION BY s.video_id ORDER BY s.ts))) * 24 gap
             FROM snapshots s JOIN videos v ON v.id = s.video_id WHERE s.ts >= ?)
           SELECT ts, t, SUM(MAX(dv, 0)) views, SUM(MAX(dl, 0)) likes
           FROM d WHERE dv IS NOT NULL AND gap BETWEEN 0.5 AND 1.5
           GROUP BY ts, t ORDER BY ts""", (since,))


def videos(limit: int = 500, sort: str = "published", ctype: str | None = None) -> list[dict]:
    vs = db.rows(
        """SELECT v.id, v.title, v.published_at, v.privacy, v.duration_sec, v.content_type, v.thumbnail,
                  v.views AS public_views, v.likes, v.comments,
                  s.views AS a_views, s.engaged_views, s.minutes_watched, s.avg_view_duration,
                  s.avg_view_pct, s.shares, s.subs_gained, s.revenue,
                  r.impressions, r.clicks
           FROM videos v LEFT JOIN video_stats s ON s.video_id = v.id
           LEFT JOIN (SELECT video_id, SUM(impressions) impressions, SUM(clicks) clicks
                      FROM video_reach GROUP BY video_id) r ON r.video_id = v.id""")
    # Sadece herkese açık videolar: gizli, liste dışı ve planlanmış videolar hiçbir listeye ve hesaba girmez
    vs = public_only(vs)
    now = datetime.now(timezone.utc)
    # Aynı türdeki videoların medyanına göre "kaç kat tuttu" skoru (7 günden eski videolar)
    # Asıl ölçü etkileşimli izlenme. Analytics 2-3 gün gecikmeli olduğundan 3 günden yeni videolarda
    # (ya da Analytics'te henüz olmayanlarda) geçici olarak herkese açık sayaç kullanılır.
    for v in vs:
        age = max((now - _dt(v["published_at"])).total_seconds() / 86400, 0.04)
        v["age_days"] = round(age, 1)
        if v.get("engaged_views") is not None and age >= 3:
            v["ev"], v["ev_estimated"] = v["engaged_views"], False
        else:
            v["ev"], v["ev_estimated"] = v["public_views"] or 0, True
    medians = {}
    for t in {v["content_type"] for v in vs}:
        pool = [v["ev"] for v in vs if v["content_type"] == t and v["age_days"] >= 7
                and v.get("privacy") in (None, "", "public")]  # gizli videolar ölçüyü bozmasın
        medians[t] = statistics.median(pool) if pool else None
    for v in vs:
        age = max(v["age_days"], 0.04)
        v["views_per_day"] = v["ev"] / age
        m = medians.get(v["content_type"])
        v["outlier"] = round(v["ev"] / m, 2) if m else None
        pv = v["ev"]
        v["like_rate"] = round((v["likes"] or 0) / pv * 100, 2) if pv else None
        av = v.get("engaged_views") or v.get("a_views") or 0
        v["rpm"] = round(v["revenue"] / av * 1000, 2) if v.get("revenue") is not None and av else None
        v["type_label"] = TYPE_LABEL.get(v["content_type"], v["content_type"])
        imp = v.get("impressions") or 0
        v["impressions"] = round(imp) if imp else None
        v["ctr"] = round(v["clicks"] / imp * 100, 2) if imp else None
    # Az gösterilen videolar: aynı türün gösterim medyanının yarısından az gösterilmişse "başarısız" sayılmaz
    for t in {v["content_type"] for v in vs}:
        pool = [v["impressions"] for v in vs if v["content_type"] == t and v["impressions"] and v["age_days"] >= 7]
        mi = statistics.median(pool) if pool else None
        for v in vs:
            if v["content_type"] == t:
                v["low_exposure"] = bool(mi and v["impressions"] is not None and v["impressions"] < mi * 0.5)
    if ctype:
        vs = [v for v in vs if v["content_type"] == ctype]
    keys = {
        "published": lambda v: v["published_at"],
        "views": lambda v: v["ev"],
        "outlier": lambda v: v["outlier"] or 0,
        "retention": lambda v: v["avg_view_pct"] or 0,
        "recent_perf": lambda v: v["views_per_day"] if v["age_days"] <= 60 else -1,
    }
    vs.sort(key=keys.get(sort, keys["published"]), reverse=True)
    return vs[:limit]


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _fmt(n, digits=0) -> str:
    if n is None:
        return "-"
    return f"{n:,.{digits}f}".replace(",", ".")


def public_only(vs: list[dict]) -> list[dict]:
    """Sadece herkese açık videolar (gizli, liste dışı, planlanmış hariç). Gizlilik bilgisi henüz hiç
    senkronize edilmediyse (güncellemeden sonraki ilk dakikalar) listeyi olduğu gibi bırakır."""
    if not any(v.get("privacy") for v in vs):
        return vs
    return [v for v in vs if v.get("privacy") == "public"]


def channel_summary(max_titles: int = 400) -> str:
    """Yapay zekâya verilecek, veriye dayalı kanal özeti (Türkçe, düz metin)."""
    ch = db.one("SELECT * FROM channel") or {}
    out = [f"KANAL: {ch.get('title', '?')} ({ch.get('handle', '')}) — {_fmt(ch.get('subs'))} abone, "
           f"{_fmt(ch.get('views'))} toplam izlenme, {_fmt(ch.get('video_count'))} video."]
    if ch.get("description"):
        out.append(f"Kanal açıklaması: {ch['description'][:600]}")

    show_shorts = bool(load_settings().get("show_shorts"))
    cur = (load_settings().get("currency") or "USD").upper()
    sym = {"TRY": "₺", "USD": "$", "EUR": "€"}.get(cur, cur + " ")
    types = ("short", "long", "live") if show_shorts else ("long",)
    out.append("ÖLÇÜ: Asıl ölçü ETKİLEŞİMLİ İZLENME'dir; para ve gerçek izlenme oradan gelir. Bütün kıyas, oran ve "
               "yorumları etkileşimli izlenmeye göre yap; normal (herkese açık) izlenme sayısını baz alma. "
               f"Gelirler {cur} cinsindendir; RPM = gelir / etkileşimli izlenme × 1000.")
    if not show_shorts:
        out.append("ODAK: Kanal sahibi sadece UZUN VİDEOLARLA ilgileniyor. Shorts verisi bilerek verilmedi; "
                   "analiz, rapor ve önerileri sadece uzun videolar için yap.")

    d = dashboard(28)
    out.append(f"\nSON 28 GÜN ({d['range']['start']} – {d['range']['end']}) ve önceki 28 günle kıyas:")
    for t in types:
        c, p = d["current"].get(t), d["previous"].get(t)
        if not c:
            continue
        def ch_(k):
            if not p or not p.get(k) or c.get(k) is None:
                return ""
            return f" ({(c[k] - p[k]) / p[k] * 100:+.0f}%)"
        out.append(
            f"- {TYPE_LABEL[t]}: etkileşimli izlenme {_fmt(c.get('ev'))}{ch_('ev')} (asıl ölçü), izlenme {_fmt(c.get('v'))}, "
            f"izlenme süresi {_fmt((c.get('mw') or 0) / 60)} saat{ch_('mw')}, ort. izleme süresi {_fmt(c.get('avd'))} sn, "
            f"ort. izlenme oranı %{_fmt(c.get('avp'), 1)}, abone +{_fmt(c.get('sg'))}/-{_fmt(c.get('sl'))}, "
            f"etkileşim oranı %{_fmt(c.get('engagement_rate'), 2)}"
            + (f", gelir {sym}{_fmt(c.get('rev'), 2)}, RPM {sym}{_fmt(c.get('rpm'), 2)}, CPM {sym}{_fmt(c.get('cpm'), 2)}"
               if c.get("rev") is not None else ""))
    if "all" in d["current"] and d["current"]["all"].get("rev") is not None:
        a = d["current"]["all"]
        out.append(f"- Toplam gelir {sym}{_fmt(a.get('rev'), 2)}, RPM {sym}{_fmt(a.get('rpm'), 2)}, CPM {sym}{_fmt(a.get('cpm'), 2)}")

    vs = public_only(videos(limit=10000))
    if not show_shorts:
        vs = [v for v in vs if v["content_type"] == "long"]
    if any(v.get("impressions") for v in vs):
        out.append("GÖSTERİM: 'gösterim' YouTube'un kapağı kaç kez gösterdiği, 'TO' gösterim tıklama oranı. Az "
                   "gösterilen bir video başarısız değildir, sadece YouTube onu az insana göstermiştir: böyle "
                   "videoları (AZ GÖSTERİLDİ) konu ya da içerik başarısızlığı diye yorumlama. Kapak ve başlığın "
                   "başarısını TO ile, içeriğin başarısını izlenme oranı ve gösterim başına etkileşimli izlenmeyle ölç.")
    else:
        out.append("GÖSTERİM: Gösterim ve tıklama oranı verisi henüz yok; düşük izlenme az gösterimden de "
                   "kaynaklanabilir, bunu kesin başarısızlık diye yorumlama.")
    out.append("KAPSAM: Video listeleri sadece HERKESE AÇIK videolardan oluşur (gizli, liste dışı ve planlanmış "
               "videolar dahil değil)" + ("; sadece uzun videolar." if not show_shorts else "."))
    for t in [x for x in ("short", "long") if x in types]:
        pool = [v for v in vs if v["content_type"] == t and v["age_days"] >= 7]
        if not pool:
            continue
        top = sorted(pool, key=lambda v: v["outlier"] or 0, reverse=True)[:15]
        bottom = sorted(pool, key=lambda v: v["outlier"] or 0)[:8]
        out.append(f"\nEN ÇOK TUTAN {TYPE_LABEL[t].upper()} (etkileşimli izlenmeye göre, kanal medyanının kaç katı):")
        out += [_vline(v) for v in top]
        out.append(f"\nEN AZ TUTAN {TYPE_LABEL[t].upper()}:")
        out += [_vline(v) for v in bottom]

    # Yayın saati / günü etkisi
    hours = {}
    for v in vs:
        if v["outlier"] is None:
            continue
        h = (_dt(v["published_at"]) + timedelta(hours=3)).hour  # Türkiye saati
        hours.setdefault(h, []).append(v["outlier"])
    if hours:
        out.append("\nYAYIN SAATİNE GÖRE MEDYAN PERFORMANS (Türkiye saati: medyan kat, video sayısı): " + ", ".join(
            f"{h:02d}:00 → {statistics.median(x):.2f} ({len(x)})" for h, x in sorted(hours.items())))

    out.append(f"\nKANALDAKİ TÜM VİDEO BAŞLIKLARI (yeniden eskiye, en fazla {max_titles}):")
    for v in sorted(vs, key=lambda v: v["published_at"], reverse=True)[:max_titles]:
        out.append(f"- [{v['type_label']}] {v['published_at'][:10]} | {v['title']} | {_fmt(v['ev'])} etkileşimli izlenme")
    return "\n".join(out)


def _vline(v: dict) -> str:
    extra = []
    if v.get("impressions"):
        extra.append(f"gösterim {_fmt(v['impressions'])}, TO %{v['ctr']}")
    if v.get("low_exposure"):
        extra.append("AZ GÖSTERİLDİ (başarısız sayma)")
    if v.get("avg_view_pct"):
        extra.append(f"izlenme oranı %{v['avg_view_pct']:.0f}")
    if v.get("like_rate") is not None:
        extra.append(f"beğeni %{v['like_rate']}")
    if v.get("subs_gained"):
        extra.append(f"+{v['subs_gained']} abone")
    if v.get("rpm") is not None:
        extra.append(f"RPM {v['rpm']}")
    return (f"- {v['title']} | {v['published_at'][:10]} | {_fmt(v['ev'])} etkileşimli izlenme | "
            f"{v['outlier']}x | " + ", ".join(extra))
