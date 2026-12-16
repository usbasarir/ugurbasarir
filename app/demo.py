"""Demo modu için örnek veri (gerçek kanal değildir)."""
from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta, timezone

from . import db

SHORT_TITLES = [
    "76 yaşındaki dede soyguna otobüs kartıyla gitti", "Bahçedeki kulübede nükleer reaktör",
    "27 hayali ajan uyduran casus", "Eyfel Kulesi'ni iki kez satan adam", "Kendi cenazesine katılan milyoner",
    "Banka soygununu limon suyuyla yapan adam", "Hapisten pizza kutusuyla kaçış",
    "Sahte prens olup saraya giren garson", "Piyango makinesini hackleyen müdür",
    "Müzeden tabloyu çalıp geri getiren hırsız", "Uçağı bilet almadan kaçıran çocuk",
    "Postayla kendini gönderen adam", "Bütün kasabayı kandıran sahte doktor",
    "Altın külçeyi bisikletle kaçıran kurye", "Kasayı açamayınca kasayı götüren çete",
    "Sahte para basan matbaa ustası", "Kendi evini soyan ev sahibi", "Hayali şirketle bankayı batıran stajyer",
    "Polis kılığında polise yakalanan hırsız", "Bir gecede 3 kez aynı bankayı soyan adam",
    "Ketçabın ilaç olarak satıldığı dönem", "Listerine'in gerçek hikâyesi",
    "Satranç oynayan sahte robot", "Hapishaneyi satın alan mahkûm", "Kaçak çikolata imparatorluğu",
    "Uzaydan kredi kartı borcu yapan astronot", "Sahte tabloları müzeye satan ressam",
    "Trenle altın taşıyan çetenin hatası", "Kendi fidyesini isteyen çocuk", "Arı kovanında elmas saklayan kaçakçı",
    "Bir kasabanın tamamını kiralayan şirket", "Kumarhaneyi rulet çarkıyla yenen fizikçi",
    "Sahte hastane kuran hemşire", "Müzeden dinozor kemiği çalan profesör", "Gizli tünelle bankaya giren fırıncı",
    "Kuşlarla elmas kaçırmak", "Dünyanın en kısa soygunu", "Ünlü olmak için kendini kaçıran şarkıcı",
]
LONG_TITLES = [
    "Bir şehri batıran tek bir imza", "Netflix neden her ay zam yapıyor", "Çikolatanın görünmeyen bedeli",
    "Türkiye'de kira neden bu kadar arttı", "Bir ülkenin parasını basan dolandırıcı",
    "Havayolları boş koltuğa nasıl para kazanıyor", "Kahvenin kâr zinciri", "Bir tarikatın 9 yıllık esareti",
    "İnterneti kurtaran çocuk nasıl tutuklandı", "Süpermarket rafları sizi nasıl yönlendiriyor",
    "Altın neden hiç değer kaybetmiyor", "Bir futbol kulübünü batıran transfer",
    "Hazır giyimin gizli fabrikaları", "Sigorta şirketleri nasıl hiç kaybetmez", "Örümcek Adam lakaplı mücevher hırsızı",
    "Kredi kartı puanları kimin cebinden çıkıyor", "Yapay zekâ çiftliklerinin elektrik faturası",
    "Bir köprünün 40 yıllık borcu", "Harvey'nin bombası: kumarhaneyi tehdit eden adam", "Sahte ilaç ticareti",
    "Kargo şirketleri neden hep geç kalıyor", "Bir kasabanın suyunu satan şirket",
    "Hayali şirketlerle 3 milyar dolar", "Online oyunların para tuzağı", "Petrol fiyatını kim belirliyor",
    "Bir diktatörün kayıp altınları", "Sağlık turizminin karanlık tarafı", "Organik etiketinin gerçek anlamı",
]


def seed() -> None:
    if db.one("SELECT COUNT(*) n FROM videos")["n"]:
        return
    rnd = random.Random(42)
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    with db.tx() as c:
        c.execute("INSERT INTO channel VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  ("UCdemo", "Demo Kanal (örnek veri)", "@demokanal",
                   "Suç, soygun, dolandırıcılık ve kadrajın dışında kalan hikâyeler.", "", "2023-03-01T00:00:00Z",
                   48200, 9_850_000, len(SHORT_TITLES) + len(LONG_TITLES), "UUdemo", db.now_iso()))

        vids = []
        for i, t in enumerate(SHORT_TITLES):
            days = 4 + i * 9 + rnd.randint(0, 4)
            base = rnd.lognormvariate(10.6, 0.9)
            vids.append(("s%02d" % i, t, "short", days, base, rnd.randint(38, 58)))
        for i, t in enumerate(LONG_TITLES):
            days = 6 + i * 14 + rnd.randint(0, 6)
            base = rnd.lognormvariate(9.9, 0.8)
            vids.append(("l%02d" % i, t, "long", days, base, rnd.randint(480, 1500)))

        for vid, title, ct, days, base, dur in vids:
            pub = now - timedelta(days=days, hours=rnd.randint(0, 20))
            views = int(base * (1 - math.exp(-days / 6)))
            likes = int(views * rnd.uniform(0.02, 0.06))
            comments = int(views * rnd.uniform(0.001, 0.004))
            c.execute("INSERT INTO videos(id, title, description, tags, published_at, duration_sec, content_type, thumbnail, views, likes, comments, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (vid, title, "", "", pub.isoformat().replace("+00:00", "Z"), dur, ct, "",
                       views, likes, comments, db.now_iso()))
            pct = rnd.uniform(55, 95) if ct == "short" else rnd.uniform(22, 48)
            c.execute("INSERT INTO video_stats VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (vid, int(views * 1.05), int(views * (0.62 if ct == "short" else 0.98)),
                       views * dur * pct / 100 / 60, dur * pct / 100, pct, likes, comments,
                       int(views * rnd.uniform(0.002, 0.01)), int(views * rnd.uniform(0.001, 0.006)),
                       round(views / 1000 * (0.06 if ct == "short" else 1.9), 2), db.now_iso()))
            # Saatlik ölçümler (son 72 saat)
            v = views
            snaps = []
            for h in range(72, -1, -1):
                ts = now - timedelta(hours=h)
                if ts < pub:
                    continue
                snaps.append((ts, v))
            age_h = days * 24
            cur = views
            for ts, _ in reversed(snaps):
                c.execute("INSERT INTO snapshots VALUES (?,?,?,?,?)",
                          (vid, ts.isoformat(), int(cur), int(cur * likes / max(views, 1)), comments))
                hour_local = (ts.hour + 3) % 24
                daycurve = 0.4 + 0.6 * math.sin(math.pi * max(hour_local - 7, 0) / 17) if 7 <= hour_local else 0.25
                cur -= max(base / 6 / 24 * math.exp(-age_h / 144) * daycurve * rnd.uniform(0.7, 1.3), 0) + \
                    base * 0.00012 * daycurve
                age_h -= 1

        start = date.today() - timedelta(days=400)
        for d in range(400):
            day = start + timedelta(days=d)
            growth = 0.45 + d / 400
            wk = 1.12 if day.weekday() >= 5 else 1.0
            for ct, base_v, pct, dur in (("short", 19000, 72, 34), ("long", 5200, 36, 560)):
                v = int(base_v * growth * wk * rnd.uniform(0.75, 1.3))
                ev = int(v * (0.63 if ct == "short" else 0.97))
                p = pct * rnd.uniform(0.92, 1.08)
                c.execute("INSERT INTO daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (day.isoformat(), ct, v, ev, v * dur * p / 100 / 60, dur * p / 100, p,
                           int(v * 0.04), int(v * 0.002), int(v * 0.006),
                           int(v * (0.0012 if ct == "short" else 0.0035)), int(v * 0.0003)))
                rpm = (0.07 if ct == "short" else 1.85) * rnd.uniform(0.85, 1.15)
                imp = int(v * (0.25 if ct == "short" else 1.4))
                c.execute("INSERT INTO daily_revenue VALUES (?,?,?,?,?,?,?,?)",
                          (day.isoformat(), ct, v / 1000 * rpm, v / 1000 * rpm * 0.9,
                           rpm * 2.6 if ct == "long" else rpm * 3, rpm * 2.4, int(v * 0.4), imp))
        c.execute("INSERT INTO profile VALUES ('kim', ?)",
                  ("Suç, soygun ve dolandırıcılık hikâyeleri anlatan, seslendirmeli hikâye kanalı. "
                   "Uzun videolarda 'kadrajın dışında kalanlar' merceğiyle ekonomi ve sistem anlatıyorum.",))
    db.log("hourly", True, "demo verisi")
    db.log("daily", True, "demo verisi")
