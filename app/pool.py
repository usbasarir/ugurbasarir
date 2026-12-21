"""Konu havuzu (Uğur'un düzeni):
1. Uygulama kanal verileriyle ayrıntılı bir Gemini prompt'u hazırlar; Uğur konuları Gemini uygulamasında bulur.
2. Beğendiklerini uygulamaya yapıştırır; her konu YouTube'da kontrol edilip havuza eklenir.
3. Uygulama havuzu kanalın istatistikleriyle analiz eder: hangisi kanala uygun, hangisi büyütür, ne kadar izlenir.
"""
from __future__ import annotations

import json
import re
import statistics
import uuid

from . import db, llm, stats
from .config import load_settings, prompt as load_prompt


# ---------------------------------------------------------------- 1) Gemini prompt'u

def _k(n) -> str:
    from .research import _k as k
    return k(n)


def _long_public() -> list[dict]:
    now = db.now_iso()
    return [v for v in stats.videos(ctype="long") if v.get("privacy") in ("public", "") and v["published_at"] <= now]


def _done_lines() -> str:
    lines = []
    for v in _long_public():
        d = db.one("SELECT description FROM videos WHERE id=?", (v["id"],)) or {}
        desc = " ".join((d.get("description") or "").split())[:200]
        lines.append(f"- {v['title']} — {desc}")
    return "\n".join(lines) or "- (veri yok)"


def _top_lines(n: int = 10) -> str:
    vs = sorted(_long_public(), key=lambda v: v.get("ev") or 0, reverse=True)[:n]
    return "\n".join(f"- {v['title']} | {v['ev']:,.0f} etkileşimli izlenme".replace(",", ".")
                     + (f" | kanal normalinin {v['outlier']}x" if v.get("outlier") else "") for v in vs) or "- (veri yok)"


def _turkish_done_lines() -> str:
    """Türk referans kanallarda eleme kuralına giren videolar (son 1 yıl ya da 1 milyon üstü)."""
    from .research import LONG_MIN_SEC, is_saturated, settings
    cfg = settings()
    rows = db.rows("SELECT v.*, c.title AS channel FROM ref_videos v JOIN ref_channels c ON c.channel_id=v.channel_id "
                   "WHERE COALESCE(c.kind,'tr')='tr' AND v.duration_sec>=? ORDER BY v.views DESC", (LONG_MIN_SEC,))
    out = [f"- {r['title']} | {r['channel']} | {_k(r['views'])} | {r['published_at'][:10]}" for r in rows
           if is_saturated({"published": r["published_at"][:10], "views": r["views"]}, cfg)]
    return "\n".join(out[:250]) or "- (veri yok)"


def _channels(kind: str) -> str:
    return ", ".join(r["title"] for r in db.rows("SELECT title FROM ref_channels WHERE COALESCE(kind,'tr')=? "
                                                  "ORDER BY subs DESC", (kind,))) or "-"


def _feedback_lines() -> str:
    rs = db.rows("SELECT title, note FROM topics WHERE status='removed' OR vote<0 ORDER BY id DESC LIMIT 60")
    return "\n".join(f"- {r['title']}" + (f" (neden: {r['note']})" if r["note"] else "") for r in rs) or "- (yok)"


def _pool_lines() -> str:
    rs = db.rows("SELECT title FROM topics WHERE COALESCE(status,'') IN ('', 'saved') ORDER BY id DESC LIMIT 100")
    return "\n".join(f"- {r['title']}" for r in rs) or "- (havuz boş)"


def gemini_prompt(extra: str = "", count: int = 10) -> str:
    """Gemini uygulamasına (Deep Research / Pro) verilecek, kanal verileriyle dolu ayrıntılı prompt."""
    from .research import settings
    cfg = settings()
    ch = db.one("SELECT * FROM channel") or {}
    min_depth = int(load_settings().get("min_depth_minutes") or 15)
    brief = load_prompt("konu-editoru")
    return f"""# GÖREV
Sen "{ch.get('title', 'Uğur Başarır')}" YouTube kanalının ({_k(ch.get('subs'))} abone) baş konu araştırmacısısın.
Kanal Türkçe, ~20 dakikalık uzun hikâye videoları yapıyor. Senden bu kanal için TUTMASI NEREDEYSE KESİN, Türkçede
yapılmamış {count} konu bulmanı istiyorum. Acele etme: önce geniş araştır, sonra acımasızca ele. Google'da ve
YouTube'da gerçekten ara; tahminle yazma, emin olmadığın bilgiyi "emin değilim" diye belirt.

# KANALIN NİŞİ: BÜYÜK SİSTEMLERİ ALT EDEN İNSANLAR
Tek bir gerçek insan; banka, kumarhane, piyango, devlet, hapishane, dev şirket, borsa, havayolu, sanat piyasası gibi
herkesin bildiği büyük bir sistemi kendi zekâsı, cüreti ya da bir açığı bularak alt ediyor. İzleyici "bu gerçekten
oldu mu?" diyor.

## Kanal sahibinin kendi talimatı
{brief}

## Kanalda en çok tutan videolar (etkileşimli izlenmeye göre)
DİKKAT: Bu listede kanalın eski açıklayıcı videoları da var ("Türkiye neden ...", Japonya, Bali, abonelikler gibi).
Onlar ESKİ çizgi; asla örnek alma, o türde konu önerme. Örnek alınacak olanlar sadece tek bir insanın hikâyesini
anlatan videolar (sahte prens, doktoralı soyguncu, silikon maskeli sahte bakan gibi).
{_top_lines()}

# İYİ KONU ÖLÇÜTLERİ (hepsi aynı anda)
1. Tek bir ana karakter, gerçek bir insan. Sistem anlatan, karakteri olmayan konu yok ("Türkiye neden X oldu",
   "havayolları nasıl bankaya dönüştü" gibi açıklayıcı konular yok).
2. Türk izleyici bağ kurabilmeli: para, hile, kaçış, intikam, "ben de yapabilir miydim" duygusu. Türkiye'de karşılığı
   olmayan uzak alt kültürler (buz hokeyi, Amerikan futbolu, niş sanat dünyası, teknik borsa ayrıntısı) yok.
3. Dönemeçli hikâye: plan, ilk başarı, büyüme, işin çatırdaması, yakalanma ya da kaçış, ironik son. Tek olaylık,
   birkaç cümlede biten ya da teknik açıklamaya dayanan sıkıcı konu yok.
4. Derinlik: en az {min_depth} dakikalık, ideali 20 dakikalık videoyu sıkmadan dolduracak malzeme (kitap, dava kaydı,
   belgesel, uzun röportaj, haber arşivi).
5. Yabancıda kanıtlanmış: İngilizce YouTube'da bu hikâyeyi anlatan ve en az 300 bin izlenmiş bir video olmalı (ya da
   küçük bir kanalda kanal ortalamasının 5 katından fazla tutmuş olmalı). Linkini ve izlenmesini yaz.

# KESİN ELEME KURALLARI
A) Kanalın zaten yaptığı videolar. Başlıkta kişi adı geçmeyebilir; açıklamadan kimi anlattığını çıkar ve aynı kişiyi
   ya da aynı olayı ASLA önerme:
{_done_lines()}

B) Türkçe YouTube'da yapılmış konular: YouTube'da Türkçe ara. Bir Türk kanal bu kişiyi/olayı SON 1 YIL içinde
   anlattıysa ya da daha önce anlatıp {_k(cfg['old_max'])} izlenmeyi geçtiyse ÖNERME. Daha eski ve az izlenmişse
   önerebilirsin ama hangi videoyu bulduğunu yaz. Özellikle bu Türk kanallara bak: {_channels('tr')}.
   Bu kanallarda kurala giren videolar (bunların konusunu önerme):
{_turkish_done_lines()}

C) Kanal sahibinin kaldırdığı / beğenmediği konular ve sebepleri (bunlara benzeyenleri de önerme):
{_feedback_lines()}

D) Havuzda zaten olan konular (tekrar yazma):
{_pool_lines()}

# NEREDEN ARA
- Bu yabancı kanalların en çok izlenen videoları iyi bir başlangıç: {_channels('src')}.
- İngilizce YouTube aramaları: "con artist true story", "man who scammed a bank", "hacker who outsmarted",
  "lottery loophole", "casino cheat", "prison escape true story", "fake heir", "art forger", "insurance fraud story".
- Reddit, Wikipedia "List of ... fraudsters / heists / escapes", uzun gazete haberleri, podcast bölümleri.
{('- Bu turda özellikle şuna bak: ' + extra) if extra else ''}

# ÇALIŞMA ŞEKLİ
1. En az 30 aday topla.
2. Her adayı A, B, C, D kurallarına göre ele (YouTube'da Türkçe ara, kanal listesine bak).
3. Kalanları acımasız bir yayın editörü gibi 1-10 puanla: Hikâye (dönemeç, gerilim, ironik son), Merak (Türk izleyici
   başlığı görünce tıklar mı), Derinlik (20 dk dolar mı), Niş (tek insan büyük sistemi alt ediyor mu). Herhangi biri
   7'nin altındaysa ele. 7 vasat demek; 9-10 nadir.
4. En iyi {count} tanesini, en güçlüsü başta olacak şekilde aşağıdaki biçimde yaz. Az ama mükemmel konu, çok ama
   vasat konudan iyidir; {count} tane sağlam konu çıkmazsa daha az yaz.

# ÇIKTI BİÇİMİ (her konu tam olarak böyle; uygulamaya yapıştıracağım)
### 1. [Karakterin adı] — [olay, birkaç kelime]
**Hikâye:** 3-4 cümle; kim, neyi nasıl alt etti (sonu ele verme).
**Neden bu kanalda tutar:** kanalın hangi videosuna benziyor, Türk izleyici neden tıklar.
**Yabancıdaki kanıt:** video başlığı | kanal | izlenme | link
**Türkçe durum:** Türkçe ne aradın, ne buldun (video, kanal, izlenme, tarih) ya da "Türkçe video yok".
**Paket başlık:** tek vaat, merak açar, cevabı vermez.
**Kapak:** tek görüntü + üstündeki 2-4 kelime.
**Açılış cümlesi:** videonun ilk cümlesi; tuhaf, somut bir ayrıntı.
**Sahneler:** 6-8 maddelik sahne iskeleti.
**Kaynaklar:** kitap, belgesel, dava, haber.
**Editör puanı:** Hikâye x/10 · Merak x/10 · Derinlik x/10 · Niş x/10
"""


# ---------------------------------------------------------------- 2) seçilen konuları havuza ekle

HEAD = re.compile(r"^\s*(?:#{1,4}\s*|\*\*\s*)?(?:\d+\s*[.)]\s*)?(?P<t>.+?)\s*(?:\*\*)?\s*$")


def _blocks(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").strip()
    if re.search(r"^\s*#{1,4}\s", text, re.M):
        parts = re.split(r"(?m)^(?=\s*#{1,4}\s)", text)
        parts = [p for p in parts if re.match(r"\s*#{1,4}\s", p)]  # başlıktan önceki giriş cümlesi konu değil
    elif re.search(r"^\s*(?:\*\*)?\d+\s*[.)]\s", text, re.M):
        parts = re.split(r"(?m)^(?=\s*(?:\*\*)?\d+\s*[.)]\s)", text)
        parts = [p for p in parts if re.match(r"\s*(?:\*\*)?\d+\s*[.)]\s", p)]
    else:
        parts = re.split(r"\n\s*\n", text)
    return [p.strip() for p in parts if p.strip() and len(p.strip()) > 3]


def _field(body: str, name: str) -> str:
    m = re.search(rf"\*?\*?{name}\*?\*?\s*:\s*\*?\*?\s*(.+?)(?=\n\s*\*\*[^*\n]+:\*\*|\n\s*\*\*[^*\n]+\*\*\s*:|\Z)",
                  body, re.S | re.I)
    return m.group(1).strip() if m else ""


def parse(text: str) -> list[dict]:
    out = []
    for b in _blocks(text):
        first, _, body = b.partition("\n")
        m = HEAD.match(first)
        title = (m.group("t") if m else first).strip(" *#")
        if not title or title.lower().startswith(("işte", "here", "tabii", "aşağıda")) and not body:
            continue
        name = re.split(r"\s[—–-]\s|:|\(", title)[0].strip()
        sahne = _field(body, "Sahneler")
        out.append({
            "title": title, "karakter": name, "detay": body.strip(),
            "hikaye": _field(body, "Hikâye") or _field(body, "Hikaye"),
            "paket_baslik": _field(body, "Paket başlık"), "paket_kapak": _field(body, "Kapak"),
            "hook": _field(body, "Açılış cümlesi"), "kanit": _field(body, "Yabancıdaki kanıt"),
            "turkce_durum": _field(body, "Türkçe durum"), "reason": _field(body, "Neden bu kanalda tutar"),
            "kaynak": _field(body, "Kaynaklar"),
            "sahneler": [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", x).strip() for x in sahne.split("\n") if x.strip()],
        })
    return out


def add(text: str) -> dict:
    """Yapıştırılan konuları ayırır, YouTube'da kontrol eder (Türkçe durum + yabancıdaki izlenme), havuza ekler."""
    from . import research, youtube
    from .ai import _done_video, _is_dupe, _known_topics
    from .config import DEMO
    items = parse(text)
    if not items:
        return {"added": [], "skipped": [], "notes": ["Yapıştırılan metinde konu bulunamadı."]}
    known = _known_topics()
    skipped, fresh = [], []
    for it in items:
        it["baslik"] = it["title"]
        done = _done_video(it)
        if done:
            skipped.append(f"{it['title']}: kanalında zaten var (\"{done}\")")
        elif _is_dupe(it, known):
            skipped.append(f"{it['title']}: havuzda ya da kaldırdıkların arasında zaten var")
        else:
            fresh.append(it)
    notes = []
    if not DEMO and youtube.is_connected() and fresh:
        def check(it):
            try:
                return research.check_saturation(it["karakter"] or it["title"], query_en=it["karakter"] or it["title"],
                                                 name=it["karakter"])
            except Exception as e:  # noqa: BLE001
                return {"error": str(e)[:200]}
        for it, y in zip(fresh, research.pmap(check, fresh)):
            if y and not y.get("error"):
                it["youtube"] = y
                if y.get("saturated"):
                    b = y["blocker"]
                    it["uyari"] = (f"Türkçede yapılmış olabilir: \"{b['title']}\" ({b['channel']}, "
                                   f"{research._k(b['views'])}, {b['published'][:4]})")
            elif y and y.get("error"):
                notes.append(f"YouTube kontrolü yapılamadı: {y['error']}")
    batch = uuid.uuid4().hex[:8]
    with db.tx() as c:
        for it in fresh:
            extra = {k: v for k, v in it.items() if k not in ("title", "hook", "reason", "baslik") and v}
            c.execute("INSERT INTO topics(batch_id, created_at, provider, title, format, hook, reason, extra, status) "
                      "VALUES (?,?,?,?,?,?,?,?, '')",
                      (batch, db.now_iso(), "Gemini uygulaması (senin seçimin)", it["title"], "Uzun",
                       it.get("hook", ""), it.get("reason", ""), json.dumps(extra, ensure_ascii=False)))
    return {"added": [it["title"] for it in fresh], "skipped": skipped, "notes": list(dict.fromkeys(notes))}


# ---------------------------------------------------------------- 3) havuz analizi

def _pool() -> list[dict]:
    from .ai import list_topics
    return list_topics(status="")


def _evidence(t: dict) -> str:
    from .research import _k as k
    y = t.get("youtube") or {}
    parts = []
    if y.get("foreign"):
        parts.append("yabancıda: " + "; ".join(f"{v['title']} ({v['channel']}, {k(v['views'])})" for v in y["foreign"][:2]))
    if y.get("blocker"):
        b = y["blocker"]
        parts.append(f"Türkçede yapılmış: {b['title']} ({b['channel']}, {k(b['views'])}, {b['published'][:4]})")
    elif y.get("top"):
        parts.append("Türkçe aramada: " + "; ".join(f"{v['title']} ({k(v['views'])}, {v['published'][:4]})"
                                                    for v in y["top"][:2]))
    elif y:
        parts.append("Türkçe aramada uzun video yok")
    return " | ".join(parts) or "YouTube kontrolü yok"


def analysis_prompt() -> tuple[str, str, list[dict]]:
    from .ai import CHAT_TONE, _recent_examples
    from .packaging import _latest_report
    pool = _pool()
    vs = _long_public()
    evs = [v.get("ev") or 0 for v in vs]
    med = statistics.median(evs) if evs else 0
    system = ("Sen bu YouTube kanalının verileriyle çalışan bir büyüme analistisin. Konuları kanalın GERÇEK "
              "istatistiklerine dayanarak kıyaslarsın: hangi konu tipi, karakter, başlık ve kapak kalıbı bu kanalda "
              "etkileşimli izlenme, tıklama oranı ve izleme süresi getirmiş. Rakam uydurma; tahminlerini kanalın "
              "benzer videolarına dayandır ve hangi videoya dayandığını yaz. " + CHAT_TONE)
    blocks = []
    for t in pool:
        body = (t.get("detay") or t.get("hikaye") or "")[:1800]
        blocks.append(f"## [id {t['id']}] {t['title']}\n{body}\nYOUTUBE KONTROLÜ: {_evidence(t)}")
    user = f"""KANAL İSTATİSTİKLERİ (asıl ölçü etkileşimli izlenme):
{stats.channel_summary()}

Kanalın uzun videolarında etkileşimli izlenme medyanı: {med:,.0f}

{_recent_examples()}

{_latest_report(4000)}

HAVUZDAKİ KONULAR ({len(pool)} tane):
{chr(10).join(blocks)}

GÖREV: Havuzdaki her konuyu bu kanalın verilerine göre değerlendir ve sırala.
- "uygunluk" (1-10): kanalın tutan çizgisine ve nişine ne kadar oturuyor.
- "buyume" (1-10): yeni izleyici ve abone getirme gücü (merak, paylaşılabilirlik, geniş kitle).
- "izlenme": kanalın benzer videolarına dayanarak ilk 30 günde beklenen etkileşimli izlenme aralığı (ör. "40-70 bin").
- "benzer": kanalın en benzer 1-2 videosu ve gerçek rakamları.
- "neden": 2-3 cümle, istatistiğe dayalı.
- "risk": tek cümle (Türkçede yapılmış olması, uzak konu, malzeme azlığı gibi).
- "sira": 1 en iyi.
Sonra kısa bir genel özet yaz: ilk çekilmesi gereken konu ve neden; havuzda eksik olan konu tipi.

Yanıtını SADECE şu biçimde ver (```json bloğu içinde):
{{"siralama": [{{"id": 12, "sira": 1, "uygunluk": 9, "buyume": 8, "izlenme": "40-70 bin", "benzer": "...", "neden": "...", "risk": "..."}}],
 "ozet": "Markdown, kısa"}}"""
    return system, user, pool


def analyze(provider: str | None = None, raw_text: str | None = None) -> dict:
    from .ai import _parse_json_obj
    provider = provider or load_settings().get("report_provider") or "gemini"
    system, user, pool = analysis_prompt()
    if not pool:
        return {"summary": "", "notes": ["Havuz boş: önce konu ekle."]}
    r = ({"text": raw_text, "model": "Elle yapıştırılan cevap"} if raw_text is not None
         else llm.ask(provider, system, user, search=False))
    data = _parse_json_obj(r["text"])
    rows = (data.get("siralama") if isinstance(data, dict) else data) or []
    ids = {t["id"]: t for t in pool}
    n = 0
    with db.tx() as c:
        for d in rows:
            if not isinstance(d, dict):
                continue
            try:
                tid = int(d.get("id"))
            except (TypeError, ValueError):
                continue
            if tid not in ids:
                continue
            row = c.execute("SELECT extra FROM topics WHERE id=?", (tid,)).fetchone()
            extra = json.loads((row[0] if row else None) or "{}")
            extra["analiz"] = {k: d.get(k) for k in ("sira", "uygunluk", "buyume", "izlenme", "benzer", "neden", "risk")}
            c.execute("UPDATE topics SET extra=? WHERE id=?", (json.dumps(extra, ensure_ascii=False), tid))
            n += 1
    summary = data.get("ozet", "") if isinstance(data, dict) else ""
    if not n:
        summary = summary or r["text"]
    db.set_meta("pool_analysis", json.dumps({"summary": summary, "model": r.get("model", ""), "at": db.now_iso(),
                                             "count": n}, ensure_ascii=False))
    return analysis()


def analysis() -> dict:
    try:
        return json.loads(db.get_meta("pool_analysis", "") or "{}")
    except ValueError:
        return {}
