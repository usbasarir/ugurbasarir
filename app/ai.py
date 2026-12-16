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
    liked = db.rows("SELECT title, note FROM topics WHERE vote > 0 ORDER BY id DESC LIMIT 40")
    disliked = db.rows("SELECT title, note FROM topics WHERE vote < 0 ORDER BY id DESC LIMIT 60")
    out = []
    if liked:
        out.append("BEĞENDİĞİ ÖNERİLER:\n" + "\n".join(
            f"- {r['title']}" + (f" (not: {r['note']})" if r["note"] else "") for r in liked))
    if disliked:
        out.append("BEĞENMEDİĞİ ÖNERİLER (bunlara benzer şey önerme):\n" + "\n".join(
            f"- {r['title']}" + (f" (neden: {r['note']})" if r["note"] else "") for r in disliked))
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


def suggest_topics(provider: str | None = None, count: int = 8, fmt: str = "karışık",
                   extra: str = "", search: bool | None = None) -> dict:
    provider = _provider(provider, "topics_provider")
    if _long_only() and fmt in ("", "karışık"):
        fmt = "sadece uzun video"
    system = f"""Sen bu YouTube kanalının konu editörüsün. Görevin, kanalın kendi verilerine ve sahibinin zevkine
dayanarak YAPILABİLİR, güçlü ve özgün konu önermek. Genel geçer, aşınmış, herkesin yaptığı konuları önerme.
Her öneri için neden tutacağını kanalın gerçek verisinden (benzer videosu, kat skoru, izlenme oranı) ya da
dışarıdaki somut bir kanıttan (başka kanalda tutmuş benzer video, gündem) göster. Kanalın zaten yaptığı bir
konuyu önerme; aynı konuyu yeni bir açıdan öneriyorsan bunu açıkça belirt. Uydurma rakam ya da kaynak yazma.

Hook'ları Uğur'un kurallarına göre yaz (Shorts: karakteri gösteren iddialı tek cümle; uzun video: açılış kalıbı).
Konuyu Shorts ve uzun video kurallarındaki "Konu seçimi" ölçütlerinden geçir; geçemeyeni önerme.
{CHAT_TONE}

{_voice()}

{TOOL_NOTE}"""
    user = f"""KANAL SAHİBİNİN PROFİLİ:
{_profile_text()}

GEÇMİŞ GERİ BİLDİRİMLER:
{_feedback_text()}

KANAL VERİLERİ:
{stats.channel_summary()}

İSTEK: {count} konu öner. Format: {fmt}.
{('Ek istek: ' + extra) if extra else ''}

Yanıtını SADECE aşağıdaki biçimde bir JSON listesi olarak ver (```json bloğu içinde):
[{{"baslik": "konunun kısa adı", "format": "Shorts" ya da "Uzun",
  "hook": "kanalın tarzında ilk cümle",
  "neden": "neden tutar: dayandığı veri ya da kanıt, somut",
  "kanit": "varsa benzer video/kanal ve izlenmesi, yoksa boş",
  "risk": "zayıf yanı ya da dikkat edilecek şey"}}]"""
    r = llm.ask(provider, system, user, search=search)
    items = _parse_json_list(r["text"])
    batch = uuid.uuid4().hex[:8]
    saved = []
    if items:
        with db.tx() as c:
            for it in items:
                cur = c.execute(
                    "INSERT INTO topics(batch_id, created_at, provider, title, format, hook, reason, extra) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (batch, db.now_iso(), r["model"], it.get("baslik", ""), it.get("format", ""),
                     it.get("hook", ""), it.get("neden", ""),
                     json.dumps({"kanit": it.get("kanit", ""), "risk": it.get("risk", "")}, ensure_ascii=False)))
                saved.append(cur.lastrowid)
    return {"batch": batch, "items": list_topics(batch=batch) if saved else [],
            "raw": None if items else r["text"], "model": r["model"]}


def list_topics(batch: str | None = None, limit: int = 200) -> list[dict]:
    if batch:
        rs = db.rows("SELECT * FROM topics WHERE batch_id=? ORDER BY id", (batch,))
    else:
        rs = db.rows("SELECT * FROM topics ORDER BY id DESC LIMIT ?", (limit,))
    for r in rs:
        r.update(json.loads(r.pop("extra") or "{}"))
    return rs


def vote_topic(topic_id: int, vote: int, note: str = "") -> None:
    with db.tx() as c:
        c.execute("UPDATE topics SET vote=?, note=? WHERE id=?", (vote, note, topic_id))


def check_topic(topic: str, provider: str | None = None) -> dict:
    """Bir konu fikrini kanalın geçmişine ve kurallara göre değerlendirir."""
    provider = _provider(provider, "topics_provider")
    if _long_only() and fmt in ("", "karışık"):
        fmt = "sadece uzun video"
    system = f"""Sen bu YouTube kanalının konu editörüsün. Bir konu fikrini dürüstçe değerlendir:
Yap / Açıyı değiştir / Ele kararı ver, gerekçesini somut söyle. Zayıfsa daha güçlü bir açı öner.
Kanal bu konuyu ya da çok benzerini daha önce yaptı mı, başlık listesine bakarak söyle.
Biliyorsan başka kanalların bu konuyu yapıp yapmadığını ve ne kadar tuttuğunu söyle; emin değilsen uydurma.

{CHAT_TONE}

{_voice()}

{TOOL_NOTE}"""
    user = f"""KONU FİKRİ: {topic}

KANAL SAHİBİNİN PROFİLİ:
{_profile_text()}

KANAL VERİLERİ:
{stats.channel_summary()}

Yanıt biçimi (Markdown): **Karar**, **Kanalda daha önce yapıldı mı**, **Başka kanallar**, **Neden**,
**Önerilen açı ve hook** (Shorts ise bir, uzun video ise bir başlık + açılış cümlesi)."""
    return llm.ask(provider, system, user)


def _section(md: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", md, re.S | re.M)
    return m.group(1).strip() if m else ""


# ---------------------------------------------------------------- rapor

def _long_only() -> bool:
    return not load_settings().get("show_shorts")


def _report_sections() -> str:
    if _long_only():
        return """Bu verilerle UZUN VİDEOLAR hakkında bir kanal raporu yaz (Markdown). Shorts'tan hiç bahsetme. Bölümler:
1. **Özet**: 3 cümle, uzun videolar nereye gidiyor.
2. **İzlenme ve izleyiciyi tutma**: izlenme, etkileşimli izlenme, izlenme süresi, izlenme oranı; ne iyi, ne kötü.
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

{references.prompt_block()}"""


def create_script(title: str, fmt: str, notes: str, provider: str | None = None) -> dict:
    provider = _provider(provider, "script_provider")
    user = (f"KONU: {title}\n\nNOTLAR / KAYNAKLAR:\n{notes or '(yok)'}\n\n"
            + ("Shorts senaryosunu yaz. Önce hook için 2 alternatif ver, sonra tam metni yaz."
               if fmt == "short" else
               "Kılavuzdaki çalışma sırasına uy: bu aşamada ana soru, bölüm iskeleti ve açılışı yaz. "
               "Notlarda başka bir aşama istendiyse onu yaz."))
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
