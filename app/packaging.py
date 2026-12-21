"""Kapak ve başlık stüdyosu: kapak tarzı örnekleri, "ne tutuyor" analizi, başlık + kapak paketleri,
A/B test planı ve kapak prompt'ları (API yok: Uğur prompt'u referanslarla birlikte Gemini / ChatGPT
uygulamasına kendisi verir). Görseller sadece bu bilgisayarda (data/thumbs) saklanır."""
from __future__ import annotations

import base64
import io
import json
import re
import urllib.request
import uuid

from . import db, llm, stats
from .config import DATA_DIR, prompt as load_prompt

THUMBS = DATA_DIR / "thumbs"
STYLE = THUMBS / "stil"
CHANNEL = THUMBS / "kanal"
for _d in (STYLE, CHANNEL):
    _d.mkdir(parents=True, exist_ok=True)

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def _url(path) -> str:
    return "/thumbs/" + path.relative_to(THUMBS).as_posix()


def _jpeg(data: bytes, max_side: int = 1280) -> bytes:
    """Görseli doğrular, küçültür ve JPEG yapar (bozuk ya da görsel olmayan dosya hata verir)."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    im = im.convert("RGB")
    im.thumbnail((max_side, max_side))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90)
    return out.getvalue()


# ---------------------------------------------------------------- kapak tarzım

def list_style() -> list[dict]:
    fs = sorted((f for f in STYLE.iterdir() if f.suffix.lower() in IMG_EXT), key=lambda f: f.stat().st_mtime,
                reverse=True)
    return [{"name": f.name, "url": _url(f)} for f in fs]


def add_style(name: str, data_url: str) -> dict:
    m = re.match(r"data:[^;]+;base64,(.*)$", data_url or "", re.S)
    if not m:
        raise ValueError("Görsel okunamadı.")
    try:
        data = _jpeg(base64.b64decode(m.group(1)))
    except Exception:  # noqa: BLE001
        raise ValueError(f"{name}: görsel dosyası değil ya da bozuk.")
    stem = re.sub(r"[^\w-]+", "-", (name or "kapak").rsplit(".", 1)[0]).strip("-")[:40] or "kapak"
    f = STYLE / f"{stem}-{uuid.uuid4().hex[:6]}.jpg"
    f.write_bytes(data)
    return {"name": f.name, "url": _url(f)}


def delete_style(name: str) -> None:
    f = STYLE / name
    if f.parent == STYLE and f.exists():
        f.unlink()


def _style_files(limit: int = 6) -> list:
    return sorted((f for f in STYLE.iterdir() if f.suffix.lower() in IMG_EXT), key=lambda f: f.stat().st_mtime,
                  reverse=True)[:limit]


# ---------------------------------------------------------------- ne tutuyor (analiz)

def _channel_thumb(vid: str):
    """Kanal kapağını indirip önbelleğe alır; dosya yolunu döner."""
    f = CHANNEL / f"{vid}.jpg"
    if f.exists():
        return f
    for size in ("maxresdefault", "hqdefault"):
        try:
            with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/{size}.jpg", timeout=15) as r:
                data = _jpeg(r.read())
            f.write_bytes(data)
            return f
        except Exception:  # noqa: BLE001
            continue
    return None


def _long_public() -> list[dict]:
    vs = stats.public_only(stats.videos(limit=10000, ctype="long"))
    return [v for v in vs if v["age_days"] >= 7 and v.get("outlier") is not None]


def analyze(provider: str | None = None) -> dict:
    """Yapay zekâ (abonelik CLI'larıyla) kanalın en çok ve en az tutan kapaklarını + yüklenen tarz örneklerini
    görüp ne tuttuğunu yazar."""
    from .ai import CHAT_TONE, _profile_text
    vs = _long_public()
    if not vs:
        raise llm.LLMError("Analiz için herkese açık uzun video verisi yok (YouTube bağlı ve senkronize olmalı).")
    # Kapak ve başlığın işi tıklatmak: tıklama oranı (TO) varsa ona göre, yoksa etkileşimli izlenmeye göre sırala
    with_ctr = [v for v in vs if v.get("ctr") is not None and (v.get("impressions") or 0) >= 1000]
    if len(with_ctr) >= 6:
        ranked = sorted(with_ctr, key=lambda v: v["ctr"], reverse=True)
        top_tag, low_tag = "EN YÜKSEK TIKLAMA ORANI", "EN DÜŞÜK TIKLAMA ORANI"
    else:
        ranked = sorted(vs, key=lambda v: v["outlier"], reverse=True)
        top_tag, low_tag = "EN ÇOK TUTAN", "EN AZ TUTAN"
    picks = [(top_tag, v) for v in ranked[:8]] + [(low_tag, v) for v in ranked[-4:] if v not in ranked[:8]]
    images = []
    for tag, v in picks:
        path = _channel_thumb(v["id"])
        if path:
            ev = f"{v['ev']:,.0f}".replace(",", ".")
            imp = f"{v.get('impressions') or 0:,.0f}".replace(",", ".")
            reach = f", {imp} gösterim, tıklama oranı %{v['ctr']}" if v.get("ctr") is not None else ""
            images.append((f"[{tag}] \"{v['title']}\" — {ev} etkileşimli izlenme, kanal medyanının {v['outlier']} katı"
                           + reach + (" (az gösterildi)" if v.get("low_exposure") else ""), path))
    for i, f in enumerate(_style_files()):
        images.append((f"[UĞUR'UN BEĞENDİĞİ / KULLANMAK İSTEDİĞİ KAPAK TARZI ÖRNEĞİ {i + 1}]", f))
    if not images:
        raise llm.LLMError("Kapak görselleri indirilemedi (internet bağlantısını kontrol et).")
    system = f"""Sen YouTube kapak (thumbnail) ve başlık uzmanısın. Görselleri gerçekten incele; genel tavsiye verme,
her bulguyu hangi kapağa/başlığa dayandığını söyleyerek yaz. Ölçü ETKİLEŞİMLİ İZLENME. {CHAT_TONE}"""
    prompt = f"""KANAL PROFİLİ:
{_profile_text()}

Yukarıdaki kapaklar kanalın herkese açık uzun videolarından (etiketlerinde başlık ve performans var) ve Uğur'un
yüklediği tarz örneklerinden. Markdown ile yaz:
## Tutan kapaklarda ortak olan
Kompozisyon, yüz/karakter, renk, kontrast, yazı (kelime sayısı, boyut, yer), tek odak, merak unsuru.
## Tutmayanlarda ne eksik
## Başlıklarda ne tutuyor
Tutan başlıkların kalıbı, kelime seçimi, vaat türü, uzunluk; tutmayanlarla farkı.
## Kapak tarzı reçetesi
Uğur'un tarz örnekleriyle tutan kapakları birleştiren net bir reçete: her kapakta olması gerekenler ve yasaklar.
## Başlık + kapak birlikteliği
Başlık ile kapak birbirini nasıl tamamlamalı (tekrar etmemeli)."""
    r = llm.ask_images(provider or "openai", system, prompt, images)
    db.set_meta("paket_analysis", json.dumps({"at": db.now_iso(), "model": r["model"], "text": r["text"]},
                                             ensure_ascii=False))
    return get_analysis()


def get_analysis() -> dict | None:
    raw = db.get_meta("paket_analysis")
    return json.loads(raw) if raw else None


# ---------------------------------------------------------------- paketler

def _latest_report(chars: int = 4000) -> str:
    r = db.one("SELECT content, created_at FROM reports ORDER BY id DESC LIMIT 1")
    return f"SON KANAL RAPORU ({r['created_at'][:10]}):\n{r['content'][:chars]}" if r else ""


def _title_guide() -> str:
    g = load_prompt("uzun-form-senaryo")
    m = re.search(r"## Başlık\n(.*?)(?=\n## )", g, re.S)
    return m.group(1).strip() if m else ""


def generate(topic: str, notes: str = "", provider: str | None = None, count: int = 5) -> dict:
    from .ai import CHAT_TONE, TOOL_NOTE, TOPIC_NEVER, _parse_json_obj, _profile_text, _provider
    if not topic.strip():
        raise ValueError("Konu yaz.")
    provider = _provider(provider, "topics_provider")
    an = get_analysis()
    system = f"""Sen Uğur'un YouTube kanalı için başlık ve kapak paketleyen bir uzmansın. Bir videonun izlenmesini
başlık + kapak birlikte belirler: tek vaat, anında anlaşılır, merak açar, cevabı vermez, mobilde okunur.
Başlık ve kapak birbirini tekrar etmez, tamamlar. Gerçek kurbanların adını başlığa yazma.
Ölçü ETKİLEŞİMLİ İZLENME; kanalın verisinde tutan başlık kalıplarına dayan, uydurma rakam yazma.
{CHAT_TONE}

UĞUR'UN BAŞLIK KURALI:
{_title_guide()}

{TOOL_NOTE}"""
    user = f"""KANAL PROFİLİ:
{_profile_text()}

{('KAPAK VE BAŞLIK ANALİZİ (Gemini kanalın kapaklarını inceledi, ' + an['at'][:10] + '):' + chr(10) + an['text'][:6000]) if an else '(Kapak analizi henüz yapılmadı.)'}

{_latest_report()}

KANAL VERİLERİ:
{stats.channel_summary(max_titles=120)}

VİDEO KONUSU: {topic}
{('NOTLAR: ' + notes) if notes else ''}

{count} farklı paket öner (her biri farklı bir vaat ya da açı denesin), sonra YouTube Studio'daki
"Test ve karşılaştır" (A/B testi; en fazla 3 varyant, kazananı izlenme süresi belirler) için test planı yaz.
Yanıtını SADECE tek bir JSON nesnesi olarak ver (```json bloğu içinde):
{{"neden_tutar": "bu kanalda ne tutuyor, bu konuya nasıl uygulanır (Markdown, kısa)",
 "paketler": [{{"ad": "A", "baslik": "YouTube başlığı", "vaat": "tek cümlelik vaat",
   "kapak_gorsel": "kapakta tek odak: ne var, kim, ne yapıyor, arka plan",
   "kapak_yazi": "kapak üstündeki 2-4 kelimelik yazı (başlığı tekrar etmez; yoksa boş)",
   "renk_kompozisyon": "renk, kontrast, yerleşim", "neden": "neden tıklatır (hangi veri/kalıp)",
   "risk": "zayıf yanı", "puan": 1-10}}],
 "ab_testleri": [{{"test": "neyi test ediyoruz", "varyantlar": ["A", "C", "E"],
   "hipotez": "ne öğrenmek istiyoruz", "nasil": "Studio'da nasıl kurulur, ne kadar beklenir, kazanan nasıl okunur"}}]}}"""
    r = llm.ask(provider, system, user, search=False, never=TOPIC_NEVER)
    data = _parse_json_obj(r["text"])
    if not isinstance(data, dict) or not data.get("paketler"):
        data = {"neden_tutar": r["text"], "paketler": [], "ab_testleri": []}
    with db.tx() as c:
        pid = c.execute("INSERT INTO packages(created_at, provider, topic, notes, content) VALUES (?,?,?,?,?)",
                        (db.now_iso(), r["model"], topic, notes, json.dumps(data, ensure_ascii=False))).lastrowid
    return get(pid)


def get(pid: int) -> dict:
    p = db.one("SELECT * FROM packages WHERE id=?", (pid,))
    if not p:
        raise KeyError(pid)
    p["content"] = json.loads(p["content"])
    return p


def list_all() -> list[dict]:
    out = []
    for p in db.rows("SELECT * FROM packages ORDER BY id DESC LIMIT 30"):
        p["content"] = json.loads(p["content"])
        out.append(p)
    return out


def delete(pid: int) -> None:
    with db.tx() as c:
        c.execute("DELETE FROM packages WHERE id=?", (pid,))


def _refs() -> list[dict]:
    """Prompt'la birlikte uygulamaya eklenecek referans kapaklar: önce yüklenen tarz örnekleri, yoksa / azsa
    kanalın en çok tutan kapakları."""
    refs = [{"label": "Kapak tarzı örneğin", "url": _url(f), "path": str(f)} for f in _style_files(4)]
    if len(refs) < 3:
        for v in sorted(_long_public(), key=lambda v: v["outlier"], reverse=True)[:3 - len(refs)]:
            f = _channel_thumb(v["id"])
            if f:
                refs.append({"label": f"En çok tutan kapağın: {v['title']}", "url": _url(f), "path": str(f)})
    return refs


def thumb_prompt(pid: int, idx: int, extra: str = "") -> dict:
    """Seçilen paketin kapağı için Gemini / ChatGPT uygulamasına yapıştırılacak, referanslı prompt."""
    p = get(pid)
    pks = p["content"].get("paketler") or []
    if not 0 <= idx < len(pks):
        raise KeyError(idx)
    pk = pks[idx]
    refs = _refs()
    an = get_analysis()
    recipe = ""
    if an:
        m = re.search(r"## Kapak tarzı reçetesi\n(.*?)(?=\n## |\Z)", an["text"], re.S)
        recipe = (m.group(1) if m else "").strip()[:1500]
    yazi = (pk.get("kapak_yazi") or "").strip()
    ref_lines = "\n".join(f"- Referans {i + 1}: {r['label']}" for i, r in enumerate(refs))
    lines = [
        "Bir YouTube videosu için kapak (thumbnail) görseli üret. Yatay 16:9, 1280x720.",
        "",
        "REFERANSLAR: Bu mesaja eklediğim görseller kanalımın kapak tarzı. Aynı tarzı kullan: aynı ışık ve renk "
        "işleme, aynı kadraj ve kompozisyon mantığı, aynı yazı tipi karakteri ve yazı yerleşimi. Referanslardaki "
        "kişileri, nesneleri ya da yazıları kopyalama; sadece tarzı al.",
        ref_lines,
        "",
        f"VİDEO: {p['topic']}",
        f"YouTube'da kapağın yanında görünecek başlık: \"{pk.get('baslik', '')}\" (bu başlığı görsele YAZMA).",
        "",
        f"ANA GÖRÜNTÜ (tek ve net odak): {pk.get('kapak_gorsel', '')}",
        f"RENK VE YERLEŞİM: {pk.get('renk_kompozisyon', '')}",
        (f"KAPAK YAZISI: Görselde sadece şu yazı olsun, harfi harfine ve Türkçe karakterleri doğru yazarak: \"{yazi}\". "
         "Büyük, kalın, telefonda okunacak kadar net; ana görüntünün yüzünü ya da önemli yerini kapatmasın.")
        if yazi else "KAPAK YAZISI: Görselde hiç yazı olmasın.",
    ]
    if recipe:
        lines += ["", "KANALIMDA TUTAN KAPAKLARIN ORTAK ÖZELLİKLERİ (bunlara uy):", recipe]
    if extra:
        lines += ["", f"EK İSTEK: {extra}"]
    lines += ["", "Gerçekçi, sinematik, yüksek kontrast. Filigran, YouTube logosu ve fazladan yazı olmasın. "
                  "Önce 1 görsel üret; beğenmezsem varyasyon isteyeceğim."]
    return {"prompt": "\n".join(lines), "refs": [{"label": r["label"], "url": r["url"]} for r in refs],
            "folder": str(STYLE)}
