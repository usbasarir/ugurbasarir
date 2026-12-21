"""Yapay zekâ özellikleri: kanal profili, konu önerisi, rapor, senaryo atölyesi."""
from __future__ import annotations

import json
import re
import uuid

from . import db, llm, references, stats
import platform
import subprocess
import unicodedata
from pathlib import Path

from .config import SKILLS_DIR, load_settings, prompt as load_prompt

PROFILE_FIELDS = {
    "nis": "Kanalın nişi (konu önerileri bu çerçevenin dışına çıkmaz; ne kadar net yazarsan o kadar isabetli öneri)",
    "firsat_aramalari": "Fırsat araması için YouTube kelimeleri (virgülle; boşsa yapay zekâ nişten çıkarır)",
    "kim": "Kanal kim, ne anlatıyor?",
    "kitle": "Hedef izleyici",
    "tarz": "Anlatım tarzı ve format",
    "tutan": "Bildiğin, tutan şeyler",
    "istemedigin": "İstemediğin konular / kırmızı çizgiler",
    "hedef": "Şu anki hedef (ör. Shorts ile abone kazanmak)",
    "otomatik": "Verilerden çıkan profil (yapay zekâ yazar, sen düzeltirsin)",
}

TOOL_NOTE = ("Kılavuzlarda geçen Claude Doc, klasör erişimi ya da başka araç talimatları bu uygulamada geçerli "
             "değil; referans klasöründeki senaryolar (varsa) uygulama tarafından aşağıya eklenmiştir. Sonucu "
             "doğrudan yanıt metni olarak ver.")


def _profile_text() -> str:
    p = db.get_profile()
    parts = [f"## {label}\n{p[k].strip()}" for k, label in PROFILE_FIELDS.items() if p.get(k, "").strip()]
    return "\n\n".join(parts) or "(Kanal sahibi henüz profil doldurmadı.)"


def _feedback_text() -> str:
    def lines(sql, label_note):
        return [f"- {r['title']}" + (f" ({label_note}: {r['note']})" if r["note"] else "") for r in db.rows(sql)]
    out = []
    removed = lines("SELECT title, note FROM topics WHERE status='removed' ORDER BY id DESC LIMIT 80", "neden")
    disliked = lines("SELECT title, note FROM topics WHERE vote < 0 AND COALESCE(status,'')!='removed' "
                     "ORDER BY id DESC LIMIT 60", "neden")
    saved = lines("SELECT title, note FROM topics WHERE status='saved' ORDER BY id DESC LIMIT 40", "not")
    liked = lines("SELECT title, note FROM topics WHERE vote > 0 AND COALESCE(status,'')!='saved' "
                  "ORDER BY id DESC LIMIT 40", "not")
    if removed:
        out.append("KALDIRDIĞI ÖNERİLER (bunları ve benzerlerini bir daha ASLA önerme):\n" + "\n".join(removed))
    if disliked:
        out.append("BEĞENMEDİĞİ ÖNERİLER (bunlara benzer şey önerme):\n" + "\n".join(disliked))
    if saved:
        out.append("SONRASI İÇİN KAYDETTİĞİ ÖNERİLER (tam aradığı türden; bunları tekrar önerme ama bu çizgide ara):\n"
                   + "\n".join(saved))
    if liked:
        out.append("BEĞENDİĞİ ÖNERİLER:\n" + "\n".join(liked))
    return "\n\n".join(out) or "(Henüz geri bildirim yok.)"


def _voice() -> str:
    """Uğur'un dili ve kuralları: konu, rapor ve senaryo isteklerinin hepsine eklenir."""
    return f"""=== UĞUR'UN SENARYO DİLİ (önerdiğin hook, başlık ve örnek cümleler bu dille yazılır) ===
{load_prompt('ugur-senaryo-dili')}

=== SHORTS / REELS KURALLARI ===
{load_prompt('ugur-shorts-senaryo')}

=== UZUN VİDEO KURALLARI ===
{load_prompt('uzun-form-senaryo')}"""


CHAT_TONE = ("Uğur'la konuşur gibi yaz: samimi, doğrudan, 'sen' diye hitap ederek. Kurumsal rapor dili, "
             "abartılı övgü ve dolgu cümlesi yok. Türkçe düşün, Türkçe kur; çeviri kokan cümle kurma.")


def _provider(p: str | None, key: str) -> str:
    return p or load_settings()[key]


# ---------------------------------------------------------------- profil

def build_auto_profile(provider: str | None = None) -> dict:
    provider = _provider(provider, "topics_provider")
    system = ("Sen Türkçe YouTube kanallarını verilerle analiz eden bir içerik stratejistisin. "
              "Sadece verilen verilere dayan, tahmin yürütüyorsan bunu açıkça söyle. " + CHAT_TONE)
    user = f"""Aşağıda bir kanalın sahibinin yazdığı profil ve kanalın gerçek verileri var.
Bu kanal için kısa ve somut bir "veriden çıkan profil" yaz (en fazla 250 kelime, madde madde):
- Kanalın gerçekte hangi nişte güçlü olduğu
- Hangi tema, karakter tipi ve başlık kalıplarının tuttuğu (örnek başlıklarla)
- Hangilerinin tutmadığı
- Shorts ile uzun video arasındaki fark
- İzleyicinin davranışı (izlenme oranı, beğeni, abone kazanımı) hakkında ne söylenebilir

KANAL SAHİBİNİN PROFİLİ:
{_profile_text()}

KANAL VERİLERİ:
{stats.channel_summary(max_titles=250)}"""
    r = llm.ask(provider, system, user, search=False)
    db.set_profile({"otomatik": r["text"].strip()})
    return r


# ---------------------------------------------------------------- konu önerisi

def _parse_json_list(text: str) -> list[dict] | None:
    m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.S) or re.search(r"(\[\s*\{.*\}\s*\])", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
        return data if isinstance(data, list) else None
    except json.JSONDecodeError:
        return None


TOPIC_NEVER = ("claude",)  # Uğur: konu önerisi Claude'a devredilmez (Gemini olmazsa ChatGPT)

DATA_RULES = """UYGULAMANIN VERDİĞİ VERİLERİ NASIL KULLANACAKSIN
- REFERANS KANALLAR ve FIRSAT VİDEOLARI listeleri YouTube'dan gerçek rakamlardır. Bir konunun Türkçe YouTube
  durumunu yazarken önce bunlara bak; listede yoksa ve emin değilsen "kontrol et" yaz. Rakam uydurma.
- FIRSAT VİDEOLARI: Türkçe YouTube'da kanalının normalinin çok üstünde tutmuş ama doymamış videolar.
- YABANCIDA TUTMUŞ VİDEOLAR: İngilizce YouTube'da çok izlenmiş hikâyeler. Asıl fırsat burada: yabancıda tutmuş,
  Türkçede yapılmamış hikâye. Önerilerinin çoğu bu listeden ya da bu türden gelsin.
- KANAL VERİLERİ yalnızca başlık, kapak ve izleyici davranışı için bilgidir; konu şablonu değildir. Kanalın eski
  açıklayıcı videoları (ör. "Türkiye neden ... ülkesine dönüştü") tutmuş olsa bile o türde konu önerme.
  Her öneride tek bir ana karakter (gerçek bir insan) olmak zorunda; "karakter" alanı boş olan konu yazma.
- Kanalın kendi videolarını ve talimattaki yapılan/elenen listesini tekrar önerme. Kaldırılan ve beğenilmeyen
  önerilere benzeyen hiçbir şey önerme.
- Her konu için "arama" alanına konuyu YouTube'da bulduracak 2-5 kelimelik arama yaz (karakterin adı + olayın
  ana kelimesi), "arama_en" alanına aynı aramanın İngilizcesini yaz. Uygulama her konuyu Türkçe YouTube'da arayıp
  son yıllarda çok izlenmiş olanları eleyecek, İngilizce YouTube'da arayıp yabancıda ne kadar tuttuğunu gösterecek.

SADECE UZUN VİDEO (kesin kural, talimatta aksi yazsa bile)
- Kısa video (10-12 dk) konusu ÖNERME. Her konu ~20 dakikalık tam bir uzun video taşıyacak hikâye olmalı.

İYİ KONU NEDİR (hepsini aynı anda karşılamalı)
- Tek bir gerçek insan, büyük ve herkesin bildiği bir sistemi (banka, kumarhane, piyango, devlet, hapishane, dev
  şirket, borsa, havayolu...) kendi zekâsı ya da cüretiyle alt ediyor. Sistem anlatan, karakteri olmayan konu yok.
- Türk izleyici bağ kurabiliyor: para, hile, kaçış, intikam, "ben de yapabilir miydim" duygusu. Türkiye'de
  karşılığı olmayan uzak alt kültürler (buz hokeyi, sanat dünyası, Amerikan futbolu, teknik borsa ayrıntısı) yok.
- "Bu gerçekten oldu mu?" dedirtiyor: akılalmaz ama gerçek, tek cümleyle anlatınca insanın merakını açıyor.
- Hikâyenin dönemeçleri var: plan, ilk başarı, büyüme, işin çatırdaması, yakalanma ya da kaçış, ironik son.
  Tek bir olaydan ibaret ya da teknik açıklamaya dayanan, sıkıcı konu yok.
- Uzun bir videoyu taşıyacak kadar malzeme var (kitap, dava kaydı, belgesel, uzun röportaj).

PUAN VE DERİNLİK
- "puan": 1-10 arası. İyi konu ölçütlerinin kaçını ne kadar güçlü karşıladığına göre dürüst ver; 8 ve üstü
  nadir olmalı. Zayıf konuya yüksek puan verme.
- "malzeme_dk": Hikâyenin gerçek malzemesi kaç dakikalık bir videoyu sıkmadan doldurur? Sahne sayısı, dönemeçler
  ve kaynak derinliğine göre tahmin et. Malzeme en az {min_depth} dakikayı dolduracak derinlikte olmalı. {min_depth} dakikayı
  dolduramayacak, tek olaylık, birkaç cümlede biten konuları hiç yazma.
- "sahneler": Hikâyenin sahne sahne iskeleti (kim olduğu, fikrin doğuşu, hazırlık, uygulama, büyüme, hata ya da
  ihanet, yakalanma ya da kaçış). Derinliği bununla kanıtla."""


def _recent_examples(n: int = 10) -> str:
    """Kanalın yayındaki son uzun videoları: konu önerisinde örnek alınacak çizgi."""
    now = db.now_iso()
    vs = [v for v in stats.videos(ctype="long")
          if v.get("privacy") == "public" and v["published_at"] <= now][:n]
    if not vs:
        return ""
    lines = [f"- {v['title']} | {v['published_at'][:10]} | {'~' if v['ev_estimated'] else ''}{v['ev']:,.0f} etkileşimli izlenme"
             .replace(",", ".") + (f" | kanal normalinin {v['outlier']}x" if v.get("outlier") else "") for v in vs]
    return ("KANALIN HERKESE AÇIK SON UZUN VİDEOLARI (yeniden eskiye) — ÖRNEKLERDEN BİRİ:\n"
            "Bunlar kanalın şu anki çizgisinden örnekler; nasıl bir konunun bu kanala oturduğunu gösterir. Konu "
            "seçerken bunları da hesaba kat ama sadece bunlara bağlı kalma: talimat, niş, fırsat ve yabancıda "
            "tutmuş videolar da aynı derecede önemli; farklı karakter türleri ve farklı hikâyeler öner. Bu videoların "
            "konularını tekrar önerme; en çok tutanları \"neden izletir\" alanında kıyas olarak kullanabilirsin.\n"
            + "\n".join(lines))


DEFAULT_EN_QUERIES = ["man who scammed a bank", "con artist true story", "hacker who outsmarted",
                      "lottery loophole true story", "casino cheat true story"]


def _search_queries(provider: str, n: int = 6) -> dict:
    """Fırsat avı için YouTube aramaları: {"tr": [...], "en": [...]}. Türkçeler profildeki listeden ya da yapay
    zekâdan; İngilizceler her zaman yapay zekâdan (nişin İngilizce YouTube'daki karşılığı)."""
    p = db.get_profile()
    own = [x.strip() for x in re.split(r"[,\n]", p.get("firsat_aramalari", "")) if x.strip()]
    nis = p.get("nis", "").strip()
    if not nis and not own:
        return {"tr": [], "en": []}
    import hashlib
    key = "search_queries:" + hashlib.sha1((nis + "|" + ",".join(own)).encode()).hexdigest()[:12]
    cached = db.get_meta(key)
    if cached:
        try:
            c = json.loads(cached)
            if c.get("en"):
                return c
        except (ValueError, AttributeError):
            pass
    try:
        r = llm.ask(provider, "Kısa ve net cevap ver. Sadece JSON.",
                f"""Bu YouTube kanalının nişi:\n{nis or ', '.join(own)}\n
Bu nişte fırsat videoları bulmak için YouTube arama ifadeleri yaz:
- "tr": {n} Türkçe arama (Türkçe YouTube için)
- "en": 5 İngilizce arama (İngilizce YouTube'da bu türde çok izlenmiş hikâyeleri bulmak için; ör. "man who
  scammed a bank", "hacker who outsmarted", "con artist true story")
Her biri 2-5 kelime, nişin farklı bir köşesini tarasın, genel kelime olmasın.
Yanıt: ```json {{"tr": ["..."], "en": ["..."]}}```""", search=False, never=TOPIC_NEVER)
        data = _parse_json_obj(r["text"])
    except llm.LLMError:  # Gemini meşgul: varsayılan aramalarla devam (kaydedilmez, sonra tekrar denenir)
        return {"tr": own[:8], "en": DEFAULT_EN_QUERIES}
    if not isinstance(data, dict):
        data = {"tr": data if isinstance(data, list) else [], "en": []}
    clean = lambda xs: [str(q) for q in (xs or []) if isinstance(q, str) and q.strip()]
    out = {"tr": own[:8] or clean(data.get("tr"))[:n], "en": clean(data.get("en"))[:5]}
    if out["tr"] or out["en"]:
        db.set_meta(key, json.dumps(out, ensure_ascii=False))
    return out


def _parse_json_obj(text: str):
    """```json``` bloğundaki nesneyi ya da listeyi okur."""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    raw = m.group(1) if m else (text[text.find("{"):text.rfind("}") + 1] if "{" in text else text)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return _parse_json_list(text)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s).lower().replace("ı", "i"))
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", "".join(ch for ch in s if not unicodedata.combining(ch))).split())


def _num(v) -> float | None:
    """"8", "8/10", "8,5", "~22 dk" → sayı; okunamazsa None."""
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"\d+(?:[.,]\d+)?", str(v or ""))
    return float(m.group(0).replace(",", ".")) if m else None


def _done_video(it: dict) -> str:
    """Konu kanalın kendi videolarından birinde (başlık, açıklama, etiket) geçiyorsa o videonun başlığı."""
    from .research import mentions, name_tokens
    toks = name_tokens(_name_of(it))
    if not toks:
        return ""
    for v in db.rows("SELECT title, description, tags FROM videos"):
        if mentions(f"{v['title']} {v.get('description') or ''} {v.get('tags') or ''}", toks):
            return v["title"]
    return ""


def _done_text() -> str:
    """Kanalın bütün herkese açık uzun videoları, kim/ne anlattığı açıklamadan: bunlar asla önerilmez."""
    vs = [v for v in stats.videos(ctype="long") if v.get("privacy") in ("public", "")]
    if not vs:
        return ""
    lines = []
    for v in vs:
        d = db.one("SELECT description FROM videos WHERE id=?", (v["id"],))
        desc = " ".join(((d or {}).get("description") or "").split())[:220]
        lines.append(f"- {v['title']} — {desc}")
    return ("KANALIN YAPTIĞI VİDEOLAR (başlık — açıklama). Bu videolarda anlatılan kişileri ve olayları ASLA "
            "önerme; başlıkta adı geçmese bile açıklamadan kimi anlattığını çıkar (ör. silikon maskeli sahte "
            "bakan, sahte prens, doktoralı banka soyguncusu). Her konu için \"kanalda_var\" alanına, bu listedeki "
            "bir videoyla aynı kişi/olaysa o videonun başlığını yaz; değilse boş bırak.\n" + "\n".join(lines))


def _known_topics() -> list[str]:
    """Havuzdaki, kaydedilen, kaldırılan bütün konular ve kanalın kendi videoları (tekrar önerilmesin)."""
    rows = db.rows("SELECT title FROM topics") + db.rows("SELECT title FROM videos")
    return [_norm(r["title"]) for r in rows if r.get("title")]


def _name_of(it: dict) -> str:
    """Konunun karakter adı: "Stefan Mandel (14 kez...)" / "Stefan Mandel, Rumen ekonomist" → "stefan mandel"."""
    k = re.split(r"[(,:;–—-]", str(it.get("karakter") or ""))[0]
    return _norm(k)


def _is_dupe(it: dict, known: list[str]) -> bool:
    name, title = _name_of(it), _norm(it.get("baslik", ""))
    if title and title in known:
        return True
    return len(name) >= 6 and len(name.split()) >= 2 and any(name in k for k in known)


EDITOR_RULES = """SEN ŞİMDİ ACIMASIZ BİR YAYIN EDİTÖRÜSÜN.
Önündeki konu adaylarının her birini bu kanal için ayrı ayrı değerlendir. Kanal sahibi vasat konuyu görmek
istemiyor: emin olmadığın her konuyu ele. Az ama mükemmel konu, çok ama idare eder konudan iyidir.

Her aday için 1-10 arası, dürüst puanla (7 vasat demek; 9-10 nadir):
- "hikaye": Gerçek bir hikâye mi? Dönemeçleri, gerilimi, ironik bir sonu var mı? Teknik açıklama ya da tek olay
  ise düşük.
- "merak": Türk izleyici başlığı ve kapağı görünce tıklar mı? "Bu gerçekten oldu mu?" der mi? Türkiye'de karşılığı
  olmayan uzak bir alan (spor dalı, sanat, niş sektör) ise düşük.
- "derinlik": ~20 dakikalık bir uzun videoyu sıkmadan doldurur mu? Yeterli kaynak var mı?
- "nis": Tek bir insanın büyük bir sistemi alt ettiği hikâye mi? Sistem anlatımı, karakteri olmayan konu ise düşük.
- "karar": "Geç" ya da "Ele". Herhangi bir puan 7'nin altındaysa, kanal bu konuyu ya da çok benzerini zaten
  yaptıysa ya da kanal sahibinin kaldırdığı / beğenmediği konulara benziyorsa "Ele".
- "not": Tek cümle, Türkçe: neden geçti ya da neden elendi."""


def _self_editor(cands: list[dict], min_score: float, drop=lambda it, r: None) -> list[dict]:
    out = []
    for it in cands:
        e = it.get("editor") if isinstance(it.get("editor"), dict) else None
        if not e:
            drop(it, "editör puanı yazılmamış")
            continue
        sc = {k: _num(e.get(k)) or 0 for k in ("hikaye", "merak", "derinlik", "nis")}
        avg = round(sum(sc.values()) / 4, 1)
        if min(sc.values()) < 7 or avg < min_score:
            drop(it, "editör puanı düşük: " + ", ".join(f"{k} {v:g}" for k, v in sc.items()))
            continue
        it["editor"] = sc | {"ort": avg, "not": str(e.get("not", "")).strip(), "model": "Gemini uygulaması"}
        out.append(it)
    return out


def _editor_check(provider: str, cands: list[dict], min_score: float) -> tuple[list[dict], str | None]:
    """İkinci göz: adayları ayrı bir çağrıda sert ölçütlerle puanlatır; geçemeyenleri atar.
    Dönüş: (kalanlar, hata). Hata olursa adaylar editör puanı olmadan döner."""
    from . import research
    if not cands:
        return cands, None

    def evid(it):
        y = it.get("_yt") or {}
        f = [f"{v['title']} ({v['channel']}, {research._k(v['views'])})" for v in (y.get("foreign") or [])[:2]]
        return "; ".join(f) or it.get("kanit", "")
    blocks = []
    for n, it in enumerate(cands, 1):
        sahne = " / ".join(str(s) for s in (it.get("sahneler") or [])[:8])
        blocks.append(f"""#{n} {it.get('baslik', '')}
Karakter: {it.get('karakter', '')} | Karşısındaki güç: {it.get('karsi_guc', '')}
Hikâye: {it.get('hikaye', '')}
Sahneler: {sahne}
Paket: {it.get('paket_baslik', '')} | Kapak: {it.get('paket_kapak', '')}
Yabancıdaki kanıt: {evid(it)}""")
    system = f"""{load_prompt('konu-editoru')}

{EDITOR_RULES}

{TOOL_NOTE}"""
    user = f"""GERİ BİLDİRİMLER (kanal sahibinin kaldırdığı, beğenmediği ve kaydettiği konular; notlarına dikkat et):
{_feedback_text()}

{_recent_examples()}

ADAYLAR:
{chr(10).join(blocks)}

Yanıtını SADECE şu biçimde ver (```json bloğu içinde), her aday için bir satır:
{{"degerlendirme": [{{"no": 1, "hikaye": 8, "merak": 9, "derinlik": 8, "nis": 9, "karar": "Geç", "not": "..."}}]}}"""
    try:
        r = llm.ask(provider, system, user, search=False, never=TOPIC_NEVER)
    except llm.LLMError as e:
        return cands, str(e).split("\n")[0][:200]
    data = _parse_json_obj(r["text"])
    rows = (data.get("degerlendirme") if isinstance(data, dict) else data) or []
    by_no = {}
    for d in rows:
        try:
            by_no[int(d.get("no"))] = d
        except (TypeError, ValueError, AttributeError):
            continue
    if not by_no:
        return cands, "editörün cevabı okunamadı"
    out = []
    for n, it in enumerate(cands, 1):
        d = by_no.get(n)
        if not d:
            continue
        try:
            sc = {k: float(d.get(k) or 0) for k in ("hikaye", "merak", "derinlik", "nis")}
        except (TypeError, ValueError):
            continue
        avg = round(sum(sc.values()) / 4, 1)
        if str(d.get("karar", "")).strip().lower().startswith("ele") or min(sc.values()) < 7 or avg < min_score:
            continue
        it["editor"] = sc | {"ort": avg, "not": str(d.get("not", "")).strip(), "model": r.get("model", "")}
        out.append(it)
    return out, None


def suggest_topics(provider: str | None = None, count: int = 8, fmt: str = "karışık",
                   extra: str = "", search: bool | None = None, raw_text: str | None = None,
                   prompt_only: bool = False) -> dict:
    """prompt_only: araştırmayı yapıp Gemini uygulamasına yapıştırılacak prompt'u döndürür.
    raw_text: Uğur prompt'u Gemini uygulamasına verip cevabı yapıştırdıysa o cevap; kontroller (derinlik, puan,
    Türkçe doygunluk, kanıt) aynen uygulanır, editör puanı olarak Gemini'nin kendi verdiği sert puan kullanılır."""
    from . import research, youtube
    from .config import DEMO

    provider = "gemini"  # Uğur: yeni konu sadece Gemini'yle aranır (editör puanlaması da)
    if _long_only() and fmt in ("", "karışık"):
        fmt = "sadece uzun video"
    notes = []
    research_text = ""
    gem_items = []
    can_research = not DEMO and youtube.is_connected()
    if can_research and raw_text is None:
        try:
            chans = research.refresh_ref_channels()
            missing = [c["query"] for c in chans if c.get("removed")]
            moved = [c["query"] for c in chans if c.get("moved")]
            if missing:
                notes.append("Bulunamayan kanallar listeden silindi: " + ", ".join(missing)
                             + ". Gerekirse @kullanıcıadı ya da kanal linkiyle yeniden ekle.")
            if moved:
                notes.append("Yabancı olduğu için 'Konu alınacak kanallar' listesine taşındı: " + ", ".join(moved))
            research_text = research.ref_summary() + "\n\n" + research.source_summary()
        except Exception as e:  # noqa: BLE001
            notes.append(f"Referans kanallar okunamadı: {e}")
        try:
            qs = _search_queries(provider)
            gem_items = research.gems(qs["tr"])
            research_text += "\n\n" + research.gems_text(gem_items)
            research_text += "\n\n" + research.foreign_text(research.foreign_gems(qs["en"]))
        except Exception as e:  # noqa: BLE001
            notes.append(f"Fırsat araması yapılamadı: {e}")
    if "Bu varsayılan, genel bir taslak" in load_prompt("konu-editoru") and not db.get_profile().get("nis", "").strip():
        notes.append("Konu editörü talimatı henüz yazılmadı (Kanal profili → Kurallarım ve dilim → Konu editörü "
                     "talimatı). Öneriler genel kalabilir.")

    cfg = load_settings()
    min_depth = int(cfg.get("min_depth_minutes") or 15)
    system = f"""{load_prompt('konu-editoru')}

{DATA_RULES.format(min_depth=min_depth)}

=== UZUN VİDEO KURALLARI (başlık ve açılış ayrıntısı bu dille) ===
{load_prompt('uzun-form-senaryo')}

{TOOL_NOTE}"""
    min_score = float(cfg.get("min_topic_score") or 8)
    want = min(max(count * 2, count + 4), 20)  # çoğu puan, derinlik, doygunluk ve kanıt kontrolünde elenecek
    from .packaging import _latest_report
    user = f"""KANAL SAHİBİNİN PROFİLİ:
{_profile_text()}

GERİ BİLDİRİMLER (uygulamadaki 👍/👎, yorumlar, kaydedilen ve kaldırılan öneriler):
{_feedback_text()}

{_pool_text()}

{_done_text()}

{_recent_examples()}

{_latest_report(5000) or "(Henüz kanal raporu yok.)"}
(Rapordaki bulgular konu seçimini yönlendirir: neyin tuttuğu, neyin geliştirilmesi gerektiği.)

{research_text.strip() or "(YouTube araştırması yapılamadı: referans kanal ve fırsat listesi yok.)"}

KANAL VERİLERİ:
{stats.channel_summary()}

KALİTE EŞİĞİ (kesin): Sadece tutması neredeyse kesin konuları yaz. Her konu, yukarıdaki YABANCIDA TUTMUŞ ya da
FIRSAT VİDEOLARI listelerinden somut bir videoya (ya da senin bildiğin, İngilizce YouTube'da çok izlenmiş bir
videoya) dayanmalı ve bunu "kanit" alanında başlık + izlenme ile yazmalı. Puanı {min_score:.0f}'in altında
kalacak, derinliği olmayan, kanıtı zayıf konuyu hiç yazma: az ama sağlam konu, çok ama vasat konudan iyidir.
Uygulama her konuyu YouTube'da kontrol edip kanıtsız, doymuş ve düşük puanlı olanları atacak.

İSTEK: En fazla {want} konu öner (uygulama kontrol edip en iyi {count} tanesini gösterecek).
Format: {fmt}.
{('Ek istek: ' + extra) if extra else ''}

Yanıtını SADECE aşağıdaki biçimde tek bir JSON nesnesi olarak ver (```json bloğu içinde):
{{"konular": [{{
  "baslik": "konunun kısa adı (karakter + olay)",
  "karakter": "kim olduğu ve hikâyedeki rolü",
  "karsi_guc": "kimi alt ettiği",
  "hikaye": "ne yaptığı, 2-3 cümle, sonucu ele verme",
  "acilis": "ilk cümlede kullanılabilecek tuhaf, somut ayrıntı",
  "paket_baslik": "videoyu paketleyeceğimiz YouTube başlığı: tek vaat, merak açar, cevabı vermez, gerçek kurbanın adı yok",
  "paket_kapak": "o başlıkla giden kapak: tek görüntüde ne var + üstündeki 2-4 kelimelik yazı (başlığı tekrar etmez)",
  "neden_izletir": "hangi son videoya benziyor ve neden",
  "kanit": "dayandığı video: başlık | kanal | izlenme (yabancıda tutmuş ya da fırsat listesinden)",
  "zayif_yan": "elenen konulardaki risklerden biri var mı",
  "sure": "Uzun (~20 dk)",
  "turkce_durum": "Türkçe YouTube'da yapıldı mı, kim, ne kadar izlendi, ne zaman; emin değilsen 'kontrol et'",
  "kaynak": "Güçlü / Orta / Zayıf",
  "karar": "Yap / Açıyı değiştir" (Ele dediğin konuyu hiç yazma),
  "puan": 1-10,
  "malzeme_dk": sayı,
  "sahneler": ["sahne 1", "sahne 2", "..."],
  "arama": "YouTube araması (Türkçe)",
  "arama_en": "aynı aramanın İngilizcesi",
  "kanalda_var": "",
  "editor": {{"hikaye": 1-10, "merak": 1-10, "derinlik": 1-10, "nis": 1-10, "not": "tek cümle"}}
}}],
 "ozet": "En güçlü üç konu sırayla ve net önerin (Markdown, kısa)"}}

SON ADIM, "editor" ALANI: Listeyi yazdıktan sonra her konuyu aşağıdaki gözle yeniden puanla ve bu puanları
"editor" alanına yaz. 7'nin altında puan alan konuyu listeden tamamen çıkar.
{EDITOR_RULES}"""
    if prompt_only:
        return {"prompt": f"# TALİMATLAR\n{system}\n\n# GÖREV\n{user}", "notes": notes}
    r = ({"text": raw_text, "model": "Gemini uygulaması (elle yapıştırıldı)"} if raw_text is not None
         else llm.ask(provider, system, user, search=search, never=TOPIC_NEVER))
    db.set_meta("last_topic_answer", r["text"][:200_000])
    data = _parse_json_obj(r["text"])
    items = (data.get("konular") if isinstance(data, dict) else data) or []
    items = [it for it in items if isinstance(it, dict)]
    summary = data.get("ozet", "") if isinstance(data, dict) else ""
    if not items:
        notes.append("Cevapta konu listesi okunamadı. Gemini'nin cevabının tamamını (```json ile başlayan kısım "
                     "dahil) yapıştırdığından emin ol.")

    why: dict[str, str] = {}  # elenen konu → sebep (tur boş kalırsa gösterilir)

    def drop(it, reason):
        why[str(it.get("baslik") or it.get("karakter") or "?")] = reason

    cands = []
    known = _known_topics()
    dupes = 0
    for it in items:
        kv = str(it.get("kanalda_var") or "").strip()
        if kv and kv.lower() not in ("yok", "hayır", "hayir", "-", "no", "none", "null"):
            dupes += 1
            drop(it, f"kanalında zaten var: \"{kv}\"")
            continue
        done = _done_video(it)
        if done:
            dupes += 1
            drop(it, f"kanalında zaten var: \"{done}\"")
            continue
        if _is_dupe(it, known):
            dupes += 1
            drop(it, "havuzda ya da kaldırdıkların arasında zaten var")
            continue
        ref = [v for v in (research.channel_matches(_name_of(it), "tr") if can_research else [])
               if research.is_saturated(v)]
        if ref:
            dupes += 1
            drop(it, f"Türk kanalda yapılmış: \"{ref[0]['title']}\" ({ref[0]['channel']})")
            continue
        if str(it.get("karar", "")).strip().lower().startswith("ele") or "kısa" in str(it.get("sure", "")).lower():
            drop(it, "Gemini kendisi ele / kısa dedi")
            continue
        if not str(it.get("karakter", "")).strip():
            drop(it, "karakter yok")
            continue
        depth = _num(it.get("malzeme_dk"))
        if depth and depth < min_depth:
            drop(it, f"malzeme {depth:.0f} dk, en az {min_depth} dk gerekli")
            continue
        p = _num(it.get("puan"))
        if p is not None and p < min_score:
            drop(it, f"puan {p:g}")
            continue
        cands.append(it)

    def safe(fn, arg):
        try:
            return fn(arg)
        except Exception as e:  # noqa: BLE001
            if "quota" in str(e).lower():
                quota_hit.append(True)
            return None
    quota_hit: list = []
    # Türkçe doygunluk kontrolü: bütün adaylar için aynı anda
    if can_research:
        sats = research.pmap(lambda it: safe(lambda q: research.check_saturation(q, name=_name_of(it)),
                                             str(it["arama"])) if it.get("arama") else None, cands)
    else:
        sats = [None] * len(cands)
    kept = []
    for it, yt in zip(cands, sats):
        if yt and yt["saturated"]:
            b = yt["blocker"]
            drop(it, f"Türkçede yapılmış: \"{b['title']}\" ({b['channel']}, {research._k(b['views'])}, {b['published'][:4]})")
            continue
        it["_yt"] = yt
        kept.append(it)

    # Yabancıdaki karşılığı ve kanıt kontrolü: kalan bütün adaylar için aynı anda
    if can_research and not quota_hit and kept:
        qs = [str(it.get("arama_en") or it.get("arama") or "").strip() for it in kept]
        fs = research.pmap(lambda q: safe(research.foreign_check, q) if q else None, qs)
        for it, q_en, f in zip(kept, qs, fs):
            y = it.get("_yt") or {"query": it.get("arama", ""), "top": [], "foreign": [], "gem": None,
                                  "saturated": False, "blocker": None, "old_big": None, "max_views": 0}
            seen = {v["id"] for v in y["foreign"]}
            y["foreign"] = sorted(y["foreign"] + [v for v in (f or []) if v["id"] not in seen],
                                  key=lambda v: v["views"], reverse=True)[:3]
            y["query_en"] = q_en
            it["_yt"] = y
    # Konu alınacak kanallarda bu karakterin videosu varsa o da yabancıdaki kanıttır
    for it in kept:
        src = research.channel_matches(_name_of(it), "src") if can_research else []
        if src:
            y = it.get("_yt") or {"query": it.get("arama", ""), "top": [], "foreign": [], "gem": None,
                                  "saturated": False, "blocker": None, "old_big": None, "max_views": 0}
            seen = {v["id"] for v in y["foreign"]}
            y["foreign"] = sorted(y["foreign"] + [v for v in src if v["id"] not in seen],
                                  key=lambda v: v["views"], reverse=True)[:3]
            it["_yt"] = y
    verified = can_research and not quota_hit
    if verified:
        # Kanıt şartı: yabancıda çok izlenmiş bir video ya da kanal normalinin çok üstünde tutmuş bir fırsat videosu
        def proven(it):
            y = it.get("_yt") or {}
            return bool(y.get("gem")) or any(v["views"] >= research.FOREIGN_MIN_VIEWS for v in y.get("foreign", []))
        for it in kept:
            if not proven(it):
                drop(it, "yabancıda çok izlenmiş bir videosu bulunamadı (kanıt yok)")
        kept = [it for it in kept if proven(it)]
    else:
        notes.append("YouTube kontrolü yapılamadığı için konuların kanıtı (yabancıda / fırsat videosu) doğrulanmadı.")
    if quota_hit:
        notes.append("YouTube günlük arama kotası doldu; bazı öneriler YouTube'da kontrol edilemedi.")
    if dupes:
        notes.append(f"{dupes} konu havuzda, kaldırdıkların arasında, kanalında ya da Türk referans kanallarda zaten "
                     "olduğu için atlandı.")

    # İkinci göz: editör her adayı hikâye, merak, derinlik ve niş uyumuna göre ayrıca puanlar.
    # Elle yapıştırılan cevapta Gemini'nin aynı cevapta verdiği editör puanı kullanılır (API'ye gidilmez).
    before = len(kept)
    kept, err = ((_self_editor(kept, min_score, drop), None) if raw_text is not None
                 else _editor_check(provider, kept, min_score))
    if err:
        notes.append(f"Editör kontrolü yapılamadı ({err}); bu turdaki konular editör puanı olmadan eklendi.")
    elif before > len(kept):
        notes.append(f"Editör {before - len(kept)} konuyu hikâye, merak, derinlik ya da niş uyumu zayıf diye eledi.")

    def rank(it):
        try:
            p = float(it.get("puan") or 0)
        except (TypeError, ValueError):
            p = 0
        y = it.get("_yt") or {}
        best = max([v["views"] for v in y.get("foreign", [])] + [0])
        return (-(it.get("editor") or {}).get("ort", 0), -p, -best)
    kept.sort(key=rank)
    kept = kept[:count]
    if not kept:
        notes.append("Bu turda sağlam konu çıkmadı: önerilenlerin hepsi puan, derinlik, Türkçe doygunluk ya da "
                     "kanıt (yabancıda tutmuş video) kontrolünden geçemedi. Kötü konu göstermek yerine boş bıraktım; "
                     "tekrar dene ya da 'Ek istek'e bir yön yaz.")
        if why:
            notes.append("Neden elendiler: " + " · ".join(f"{k}: {v}" for k, v in list(why.items())[:20]))
    # Özet: sadece gösterilen konulardan (elenen konuları önermesin)
    if kept:
        def ev(it):
            y = it.get("_yt") or {}
            f = (y.get("foreign") or [None])[0]
            if f and f["views"] >= research.FOREIGN_MIN_VIEWS:
                return f"yabancıda {research._k(f['views'])} izlenmiş ({f['channel']})"
            if y.get("gem"):
                g = y["gem"]
                return f"fırsat: {g['channel']} kanal normalinin {g['ratio']}x'i"
            return it.get("kanit", "")
        summary = "\n".join(f"{n}. **{it.get('baslik', '')}** · editör {(it.get('editor') or {}).get('ort', '?')}/10 · {ev(it)}"
                             for n, it in enumerate(kept[:3], 1))
        summary += f"\n\n**Önerim:** {kept[0].get('baslik', '')}"
    else:
        summary = ""

    batch = uuid.uuid4().hex[:8]
    with db.tx() as c:
        for it in kept:
            c.execute(
                "INSERT INTO topics(batch_id, created_at, provider, title, format, hook, reason, extra, status) "
                "VALUES (?,?,?,?,?,?,?,?, '')",
                (batch, db.now_iso(), r["model"], it.get("baslik", ""), it.get("sure", "Uzun"),
                 it.get("acilis", ""), it.get("neden_izletir", ""),
                 json.dumps({k: v for k, v in it.items() if k not in ("baslik", "acilis", "neden_izletir", "_yt")}
                            | {"youtube": it.get("_yt")}, ensure_ascii=False)))
    if summary and kept:
        db.set_meta("batch_summary:" + batch, summary)
    return {"batch": batch, "items": list_topics(batch=batch) if kept else [], "summary": summary,
            "raw": None if items else r["text"], "model": r["model"], "notes": notes}


def list_topics(batch: str | None = None, status: str = "", limit: int = 200) -> list[dict]:
    """status "" = havuz: editör puanı en yüksek olan üstte."""
    if batch:
        rs = db.rows("SELECT * FROM topics WHERE batch_id=? ORDER BY id", (batch,))
    else:
        rs = db.rows("SELECT * FROM topics WHERE COALESCE(status,'')=? ORDER BY id DESC LIMIT ?", (status, limit))
    summaries = {}
    for r in rs:
        r.update(json.loads(r.pop("extra") or "{}"))
        b = r["batch_id"]
        if b not in summaries:
            summaries[b] = db.get_meta("batch_summary:" + b, "")
        r["batch_summary"] = summaries[b]
    if not batch and status == "":
        def score(r):
            try:
                p = float(r.get("puan") or 0)
            except (TypeError, ValueError):
                p = 0
            a = (r.get("analiz") or {}).get("sira")
            try:
                a = float(a)
            except (TypeError, ValueError):
                a = 999
            return (a, -(r.get("editor") or {}).get("ort", 0), -p, -r["id"])
        rs.sort(key=score)
    return rs


def _pool_text(limit: int = 80) -> str:
    rs = db.rows("SELECT title FROM topics WHERE COALESCE(status,'') IN ('', 'saved') ORDER BY id DESC LIMIT ?",
                 (limit,))
    if not rs:
        return ""
    return ("HAVUZDA ZATEN OLAN KONULAR (bunları ya da aynı karakteri tekrar yazma; yeni, farklı hikâyeler bul):\n"
            + "\n".join(f"- {r['title']}" for r in rs))


def pool_status() -> dict:
    cfg = load_settings()
    n = db.one("SELECT COUNT(*) AS n FROM topics WHERE COALESCE(status,'')=''")["n"]
    return {"count": n, "target": int(cfg.get("pool_target") or 15), "auto": bool(cfg.get("pool_auto")),
            "last": db.get_meta("pool_last", ""), "error": db.get_meta("pool_error", "")}


def fill_pool(max_rounds: int = 2, force: bool = False) -> dict:
    """Havuzu hedef sayıya kadar doldurur (arka planda, günde bir; sadece Gemini)."""
    cfg = load_settings()
    provider = "gemini"
    if not cfg.get("pool_auto") and not force:
        return pool_status()
    added, err = 0, ""
    for _ in range(max_rounds):
        st = pool_status()
        if st["count"] >= st["target"]:
            break
        try:
            r = suggest_topics(provider, count=min(8, st["target"] - st["count"]),
                               search=bool(cfg.get("gemini_search")))
            added += len(r["items"])
        except Exception as e:  # noqa: BLE001
            err = str(e).split("\n")[0][:300]
            break
    db.set_meta("pool_last", db.now_iso())
    db.set_meta("pool_error", err)
    return pool_status() | {"added": added}


def vote_topic(topic_id: int, vote: int | None = None, note: str | None = None, status: str | None = None) -> None:
    sets, vals = [], []
    for col, val in (("vote", vote), ("note", note), ("status", status)):
        if val is not None:
            sets.append(f"{col}=?")
            vals.append(val)
    if sets:
        with db.tx() as c:
            c.execute(f"UPDATE topics SET {', '.join(sets)} WHERE id=?", (*vals, topic_id))


def check_topic(topic: str, provider: str | None = None) -> dict:
    """Bir konu fikrini konu editörü talimatına, kanalın geçmişine ve YouTube'daki gerçek duruma göre değerlendirir."""
    from . import research, youtube
    from .config import DEMO

    provider = _provider(provider, "topics_provider")
    yt_text = ""
    if not DEMO and youtube.is_connected():
        try:
            y = research.check_saturation(topic, query_en=topic)
            lines = [f"- {v['title']} | {v['channel']} | {research._k(v['views'])} | {v['published']}" for v in y["top"]]
            lines += [f"- (yabancı) {v['title']} | {v['channel']} | {research._k(v['views'])}" for v in y["foreign"]]
            yt_text = "YOUTUBE'DA BU KONU (gerçek arama sonuçları):\n" + ("\n".join(lines) or "- Sonuç yok")
            if y["saturated"]:
                yt_text += "\nUYGULAMA KARARI: Türkçe YouTube'da son 1 yılda yapılmış ya da 1 milyonu geçmiş; doymuş say."
        except Exception as e:  # noqa: BLE001
            yt_text = f"(YouTube araması yapılamadı: {e})"
    system = f"""{load_prompt('konu-editoru')}

Şimdi tek bir konu fikrini bu talimata göre dürüstçe değerlendir. Zayıf fikri yumuşatma.
Kanal bu konuyu ya da çok benzerini yaptı mı, başlık listesine bakarak söyle. Rakam uydurma.

{DATA_RULES.format(min_depth=int(load_settings().get("min_depth_minutes") or 15))}

=== UZUN VİDEO KURALLARI ===
{load_prompt('uzun-form-senaryo')}

{TOOL_NOTE}"""
    user = f"""KONU FİKRİ: {topic}

{yt_text}

KANAL SAHİBİNİN PROFİLİ:
{_profile_text()}

GERİ BİLDİRİMLER:
{_feedback_text()}

{_recent_examples()}

KANAL VERİLERİ:
{stats.channel_summary()}

Yanıt biçimi (Markdown): **Karar** (Yap / Açıyı değiştir / Ele) ve **Puan** (1-10), **Malzeme** (kaç dakikayı
doldurur, sahne iskeleti), **Karakter / Karşısındaki güç / Hikâye**, **Türkçe YouTube durumu**, **Zayıf yanı**,
**Önerilen açı, başlık fikri ve açılış ayrıntısı**."""
    return llm.ask(provider, system, user, never=TOPIC_NEVER)


def _section(md: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", md, re.S | re.M)
    return m.group(1).strip() if m else ""


# ---------------------------------------------------------------- rapor

def _long_only() -> bool:
    return not load_settings().get("show_shorts")


def _report_sections() -> str:
    if _long_only():
        return """Bu verilerle UZUN VİDEOLAR hakkında bir kanal raporu yaz (Markdown). Shorts'tan, canlı yayınlardan ve
gizli / liste dışı videolardan hiç bahsetme; sadece herkese açık uzun videoları değerlendir. Bütün kıyasları
ETKİLEŞİMLİ İZLENME üzerinden yap. Bölümler:
1. **Özet**: 3 cümle, uzun videolar nereye gidiyor.
2. **Etkileşimli izlenme ve izleyiciyi tutma**: etkileşimli izlenme (asıl ölçü), izlenme süresi, izlenme oranı;
   ne iyi, ne kötü. Normal (görüntülenme) sayısını ölçü olarak kullanma.
3. **Gelir**: RPM ve CPM yorumu, hangi videolar daha çok kazandırıyor ve neden olabilir.
4. **En çok ve en az tutanlar arasındaki fark**: konu, başlık, süre, yayın saati açısından.
5. **Geliştirebileceğin 5-7 şey**: her biri için ne yapmalı, neden (hangi veri), nasıl ölçülür.
6. **Önümüzdeki 2 hafta için deney planı**: 2-3 somut test."""
    return """Bu verilerle bir kanal raporu yaz (Markdown). Bölümler:
1. **Özet**: 3 cümle, kanal nereye gidiyor.
2. **Shorts**: ne iyi gidiyor, ne kötü; etkileşimli izlenme, izlenme oranı ve abone kazanımı üzerinden.
3. **Uzun videolar**: aynı şekilde; izlenme süresi ve izlenme oranı üzerinden.
4. **Gelir**: veri varsa RPM/CPM yorumu ve Shorts/uzun karşılaştırması.
5. **En çok ve en az tutanlar arasındaki fark**: konu, başlık, süre, yayın saati açısından.
6. **Geliştirebileceğin 5-7 şey**: her biri için ne yapmalı, neden (hangi veri), nasıl ölçülür.
7. **Önümüzdeki 2 hafta için deney planı**: 2-3 somut test."""


def make_report(provider: str | None = None) -> dict:
    provider = _provider(provider, "report_provider")
    system = f"""Sen deneyimli bir YouTube büyüme danışmanısın. Net ve somut yaz.
Genel tavsiye ("tutarlı olun", "kaliteli içerik üretin") yazma; her öneri bu kanalın verisindeki bir bulguya dayansın
ve hangi rakama dayandığını söyle. Veri yetersizse bunu belirt, uydurma.
Önerilerin Uğur'un aşağıdaki kurallarıyla çelişmesin; hook ya da başlık örneği verirsen onun diliyle yaz.
{CHAT_TONE}

{_voice()}

{TOOL_NOTE}"""
    user = f"""KANAL SAHİBİNİN PROFİLİ:
{_profile_text()}

KANAL VERİLERİ:
{stats.channel_summary(max_titles=150)}

{_report_sections()}"""
    r = llm.ask(provider, system, user, search=False)
    with db.tx() as c:
        c.execute("INSERT INTO reports(created_at, provider, content) VALUES (?,?,?)",
                  (db.now_iso(), r["model"], r["text"]))
    return r


def ask_report(question: str, provider: str | None = None, report_id: int | None = None) -> dict:
    """Rapor sayfasında soru: seçilen rapor (yoksa en sonuncusu), kanal verisi ve önceki sorularla cevaplar."""
    if not question.strip():
        raise ValueError("Soru yaz.")
    provider = _provider(provider, "report_provider")
    rep = (db.one("SELECT * FROM reports WHERE id=?", (report_id,)) if report_id
           else db.one("SELECT * FROM reports ORDER BY id DESC LIMIT 1"))
    rid = rep["id"] if rep else None
    hist = db.rows("SELECT question, answer FROM report_chat WHERE report_id IS ? ORDER BY id DESC LIMIT 6", (rid,))[::-1]
    system = f"""Sen deneyimli bir YouTube büyüme danışmanısın ve Uğur'un sorularını cevaplıyorsun. Cevabını
kanalın verisine ve rapora dayandır; hangi rakama dayandığını söyle, veri yoksa söyle, uydurma.
Sadece herkese açık UZUN videoları değerlendir; ölçü ETKİLEŞİMLİ İZLENME (görüntülenme sayısını baz alma).
Somut ve uygulanabilir ol. {CHAT_TONE}

{_voice()}

{TOOL_NOTE}"""
    user = f"""KANAL SAHİBİNİN PROFİLİ:
{_profile_text()}

KANAL VERİLERİ:
{stats.channel_summary(max_titles=150)}

{('RAPOR (' + rep['created_at'][:10] + ', ' + rep['provider'] + '):' + chr(10) + rep['content']) if rep else '(Henüz rapor yok.)'}

{('ÖNCEKİ SORULAR VE CEVAPLAR:' + chr(10) + chr(10).join('S: ' + h['question'] + chr(10) + 'C: ' + h['answer'][:3000] for h in hist)) if hist else ''}

SORU: {question}"""
    r = llm.ask(provider, system, user, search=False)
    with db.tx() as c:
        c.execute("INSERT INTO report_chat(report_id, created_at, provider, question, answer) VALUES (?,?,?,?,?)",
                  (rid, db.now_iso(), r["model"], question, r["text"]))
    return {"report_id": rid, "messages": report_chat(rid)}


def report_chat(report_id: int | None) -> list[dict]:
    return db.rows("SELECT * FROM report_chat WHERE report_id IS ? ORDER BY id", (report_id,))


# ---------------------------------------------------------------- senaryo atölyesi

def _style_system(fmt: str) -> str:
    guide = load_prompt("ugur-shorts-senaryo") if fmt == "short" else load_prompt("uzun-form-senaryo")
    return f"""Sen Uğur'un YouTube kanalı için senaryo yazıyorsun. Aşağıdaki iki kılavuz onun kendi kurallarıdır,
harfiyen uygula. Türkçe düşün, Türkçe kur; çeviri kokan cümle kurma. Eleştiri ve açıklama yazarken de
Uğur'la konuşur gibi samimi ve doğrudan ol.
{TOOL_NOTE}

=== SENARYO DİLİ ===
{load_prompt('ugur-senaryo-dili')}

=== FORMAT KILAVUZU ({'Shorts/Reels' if fmt == 'short' else 'Uzun video'}) ===
{guide}

=== KANAL PROFİLİ ===
{_profile_text()}

{references.prompt_block()}
{LONG_RULES if fmt != "short" else ""}"""


LONG_RULES = """=== UZUNLUK VE HOOK (Uğur'un kesin isteği) ===
- Uzun videonun tam metni 2.000-2.500 kelime olur; ne kısa ne uzun. Tam metin yazdığında, düzelttiğinde ya da
  birleştirdiğinde bu aralıkta tut ve metnin sonuna "(~N kelime)" yaz. Sadece iskelet ya da tek bölüm yazıyorsan
  bölümlerin toplamı bu aralığa sığacak şekilde planla.
- Hook her zaman iki ayrı hâlde yazılır, Uğur birini seçer:
  1) HABER HOOK'U: açılış kalıbıyla, haber gibi: kesin tarih, tek belirleyici ayrıntısıyla kişi, güçlü fiil,
     belirli yer, güç dengesizliği, beklenen sonuç ve bozulacağını haber veren son cümle.
  2) KEŞİF HOOK'U: hikâyenin ortasından, bir keşif anından açılır: biri bir şeyi görür, bulur ya da fark eder;
     o an tek tuhaf ayrıntıyla kurulur, merak soru olarak bırakılır (Tilly hook'u gibi).
  İkisini "Hook 1 (haber)" ve "Hook 2 (keşif)" başlıklarıyla ayrı ver."""


def create_script(title: str, fmt: str, notes: str, provider: str | None = None) -> dict:
    provider = _provider(provider, "script_provider")
    user = (f"KONU: {title}\n\nNOTLAR / KAYNAKLAR:\n{notes or '(yok)'}\n\n"
            + ("Shorts senaryosunu yaz. Önce hook için 2 alternatif ver, sonra tam metni yaz."
               if fmt == "short" else
               "Kılavuzdaki çalışma sırasına uy: bu aşamada ana soru, bölüm iskeleti (2.000-2.500 kelimelik "
               "tam metne göre, her bölümün yaklaşık kelime sayısıyla) ve iki hook'u (Hook 1 haber, Hook 2 keşif) "
               "yaz. Notlarda başka bir aşama istendiyse onu yaz."))
    r = llm.ask(provider, _style_system(fmt), user, search=False)
    now = db.now_iso()
    with db.tx() as c:
        sid = c.execute("INSERT INTO scripts(title, format, notes, created_at, updated_at) VALUES (?,?,?,?,?)",
                        (title, fmt, notes, now, now)).lastrowid
        c.execute("INSERT INTO script_versions(script_id, created_at, provider, kind, instruction, content) "
                  "VALUES (?,?,?,?,?,?)", (sid, now, r["model"], "draft", "İlk taslak", r["text"]))
    return get_script(sid)


def get_script(sid: int) -> dict:
    s = db.one("SELECT * FROM scripts WHERE id=?", (sid,))
    if not s:
        raise KeyError(sid)
    s["versions"] = db.rows("SELECT * FROM script_versions WHERE script_id=? ORDER BY id", (sid,))
    return s


def list_scripts() -> list[dict]:
    return db.rows("""SELECT s.*, (SELECT COUNT(*) FROM script_versions v WHERE v.script_id=s.id) n
                      FROM scripts s ORDER BY updated_at DESC""")


def _version(vid: int) -> dict:
    v = db.one("SELECT * FROM script_versions WHERE id=?", (vid,))
    if not v:
        raise KeyError(vid)
    return v


def _add_version(sid: int, provider: str, kind: str, instruction: str, content: str, parent: int | None) -> int:
    now = db.now_iso()
    with db.tx() as c:
        vid = c.execute("INSERT INTO script_versions(script_id, created_at, provider, kind, instruction, content, "
                        "parent_id) VALUES (?,?,?,?,?,?,?)",
                        (sid, now, provider, kind, instruction, content, parent)).lastrowid
        c.execute("UPDATE scripts SET updated_at=? WHERE id=?", (now, sid))
    return vid


def review_script(sid: int, version_id: int, providers: list[str], focus: str = "") -> dict:
    """Seçilen yapay zekâlar metni eleştirir ve kendi düzeltilmiş hâlini önerir."""
    s = get_script(sid)
    v = _version(version_id)
    system = _style_system(s["format"])
    user = f"""Aşağıdaki senaryoyu kılavuzlara göre değerlendir.
{('Özellikle şuna odaklan: ' + focus) if focus else ''}

Yanıt biçimi:
## Eleştiri
En önemli 5-8 sorun; her biri için metinden alıntı ve neden sorun olduğu (kılavuzdaki hangi kurala aykırı).
## Güçlü yanlar
2-3 madde, korunmalı.
## Düzeltilmiş metin
Senaryonun tamamı, düzeltilmiş hâliyle.

SENARYO:
{v['content']}"""
    results, errors = [], {}
    for p in providers:
        try:
            r = llm.ask(p, system, user, search=False)
            vid = _add_version(sid, r["model"], "review", f"{llm.PROVIDERS[p]} incelemesi"
                               + (f": {focus}" if focus else ""), r["text"], version_id)
            results.append(vid)
        except llm.LLMError as e:
            errors[p] = str(e)
    return {"script": get_script(sid), "errors": errors}


def merge_script(sid: int, version_id: int, review_ids: list[int], provider: str | None = None,
                 instruction: str = "") -> dict:
    """İncelemeleri değerlendirip yeni bir sürüm yazar (varsayılan: Claude)."""
    provider = _provider(provider, "script_provider")
    s = get_script(sid)
    base = _version(version_id)
    reviews = "\n\n".join(f"=== İNCELEME ({_version(r)['provider']}) ===\n{_version(r)['content']}" for r in review_ids)
    user = f"""Aşağıda bir senaryo ve farklı yapay zekâların incelemeleri var.
İncelemelerdeki önerileri kılavuzlara göre süz: kılavuza uyan ve metni gerçekten iyileştirenleri uygula,
kılavuza aykırı olanları (ör. çeviri dili, yasaklı kalıplar, uydurma bilgi) uygulama.
{('Ek talimat: ' + instruction) if instruction else ''}

Yanıt biçimi:
## Uygulanan değişiklikler
Kısa madde listesi (hangi öneriyi neden aldın / almadın).
## Yeni metin
Senaryonun tamamı.

=== MEVCUT SENARYO ===
{base['content']}

{reviews}"""
    r = llm.ask(provider, _style_system(s["format"]), user, search=False)
    _add_version(sid, r["model"], "merge", "İncelemeler birleştirildi" + (f": {instruction}" if instruction else ""),
                 r["text"], version_id)
    return {"script": get_script(sid), "errors": {}}


def edit_script(sid: int, version_id: int, instruction: str, provider: str | None = None) -> dict:
    provider = _provider(provider, "script_provider")
    s = get_script(sid)
    base = _version(version_id)
    user = f"""TALİMAT: {instruction}

Talimatı aşağıdaki senaryoya uygula. Talimat sadece bir bölümle ilgiliyse geri kalanını aynen koru.
Yanıt olarak senaryonun tamamını ver, başka açıklama ekleme.

SENARYO:
{base['content']}"""
    r = llm.ask(provider, _style_system(s["format"]), user, search=False)
    _add_version(sid, r["model"], "edit", instruction, r["text"], version_id)
    return {"script": get_script(sid), "errors": {}}


def save_manual(sid: int, version_id: int, content: str) -> dict:
    _add_version(sid, "Uğur", "manual", "Elle düzenlendi", content, version_id)
    return {"script": get_script(sid), "errors": {}}


def delete_script(sid: int) -> None:
    with db.tx() as c:
        c.execute("DELETE FROM script_versions WHERE script_id=?", (sid,))
        c.execute("DELETE FROM scripts WHERE id=?", (sid,))


# ---------------------------------------------------------------- video (RedPuppet)

def _redpuppet() -> str:
    base = SKILLS_DIR / "redpuppet"
    parts = [(base / "SKILL.md").read_text(encoding="utf-8")]
    for f in sorted((base / "references").glob("*.md")):
        parts.append(f"=== {f.name} ===\n{f.read_text(encoding='utf-8')}")
    return "\n\n".join(parts)


PLAN_SPLIT = "## Görsel prompt'ları"


def video_plan(sid: int, version_id: int, provider: str | None = None, notes: str = "") -> dict:
    """Senaryodan RedPuppet sahne planı ve Gemini görsel prompt'ları çıkarır (ajan kredisini korur)."""
    provider = _provider(provider, "video_provider")
    s = get_script(sid)
    base = _version(version_id)
    system = f"""Sen RedPuppet tarzı 2.5D belgesel animasyonlarının sahne planlamacısısın. Aşağıdaki beceri Uğur'un
onayladığı üretim kurallarıdır; plan ve görseller bu kurallara harfiyen uysun. Bu aşamada video üretmiyorsun:
sadece sahne planını ve gerekli görsellerin Gemini prompt'larını yazıyorsun. Render, ses ve zamanlama işini daha
sonra Codex ya da Claude Code bu planla yapacak. Ses kaydı henüz yok; zamanları cümle sırasına göre ver.
{CHAT_TONE}
{TOOL_NOTE}

=== REDPUPPET BECERİSİ ===
{_redpuppet()}"""
    user = f"""SENARYO:
{base['content']}

{('EK NOT: ' + notes) if notes else ''}

Yanıtı tam olarak şu iki bölümle ver:

## Sahne planı
Markdown tablo: | # | Anlatım (cümle) | Görüntü ve eylem | Katmanlar | Kamera ve geçiş | SFX | Görseller |
- Her cümleyi bir eylem ya da bilgiyle eşleştir; neden-sonuç ilişkisini göster.
- "Görseller" sütununda aşağıdaki görsel kimliklerini (G01, G02...) kullan.
- Gerçek fotoğraf gereken yerleri FOTO-01, FOTO-02 diye işaretle (bunlar arşivden gelecek, üretilmeyecek).
Tablodan sonra kısa liste: **Kullanıcıdan gelecek gerçek fotoğraflar** (FOTO kimliği, kim/ne, hangi dönem).

{PLAN_SPLIT}
Her üretilecek görsel için:
### G01 — kısa ad (dosya: G01-kisa-ad.png)
- Kullanıldığı sahne: #
- Katman notu: boş dekor mu, düz yeşil fonda karakter mi, ön plan nesnesi mi
- Prompt (İngilizce, doğrudan Gemini'ye yapıştırılacak, 16:9, siyah-beyaz gümüş tonlu fotoğraf gerçekliği,
  seçici kırmızı vurgu kuralına uygun; gerçek kişiyi tanınır biçimde üretme, yüz referansı gerekiyorsa
  "referans fotoğrafı ekle" notu düş)
Gruplanabilecek planları beceride anlatıldığı gibi 2×2 olarak birleştir ve bunu belirt."""
    r = llm.ask(provider, system, user, search=False)
    _add_version(sid, r["model"], "video", "Video planı (RedPuppet)" + (f": {notes}" if notes else ""), r["text"],
                 version_id)
    return {"script": get_script(sid), "errors": {}}


def _slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.replace("ı", "i").replace("İ", "I"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()
    return t[:60] or "video"


def export_project(sid: int) -> dict:
    """Son senaryo sürümünü ve son video planını proje klasörüne yazar."""
    s = get_script(sid)
    vs = s["versions"]
    script = next((v for v in reversed(vs) if v["kind"] not in ("review", "video")), None)
    plan = next((v for v in reversed(vs) if v["kind"] == "video"), None)
    if not script:
        raise KeyError(sid)
    root = Path(load_settings()["projects_dir"]).expanduser() / _slug(s["title"])
    for d in ("gorseller", "ses", "render"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "senaryo.md").write_text(f"# {s['title']}\n\n{script['content']}\n", encoding="utf-8")
    files = ["senaryo.md"]
    if plan:
        text = plan["content"]
        i = text.find(PLAN_SPLIT)
        scenes, prompts = (text[:i], text[i:]) if i >= 0 else (text, "")
        (root / "sahne-plani.md").write_text(scenes.strip() + "\n", encoding="utf-8")
        files.append("sahne-plani.md")
        if prompts:
            (root / "gorsel-promptlari.md").write_text(prompts.strip() + "\n", encoding="utf-8")
            files.append("gorsel-promptlari.md")
    (root / "BENİ-OKU.md").write_text(
        "# Bu video projesi\n\n"
        "1. `gorsel-promptlari.md` içindeki prompt'ları Gemini'de üretip `gorseller/` klasörüne dosya adlarıyla koy "
        "(ya da bunu ajana bırak).\n"
        "2. Gerçek fotoğrafları (FOTO-01...) ve ses kaydını `ses/` klasörüne koy.\n"
        "3. Bu klasörde Terminal açıp `claude` (ya da Codex) çalıştır ve şunu yaz: "
        "\"redpuppet becerisiyle bu projenin 360p ön izlemesini hazırla\".\n",
        encoding="utf-8")
    if platform.system() == "Darwin":
        subprocess.run(["open", str(root)], check=False)
    return {"path": str(root), "files": files, "has_plan": bool(plan)}
