"""Ayarlar ve dosya yolları.

API anahtarları ve YouTube izinleri yalnızca bu bilgisayarda, data/ klasöründe tutulur.
data/ klasörü git'e gönderilmez (.gitignore).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("KANAL_DATA_DIR", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
SKILLS_DIR = ROOT / "skills"
WEB_DIR = ROOT / "web"

SETTINGS_FILE = DATA_DIR / "settings.json"
CLIENT_SECRET_FILE = DATA_DIR / "client_secret.json"
TOKEN_FILE = DATA_DIR / "token.json"

DEMO = os.environ.get("KANAL_DEMO") == "1"
DB_FILE = DATA_DIR / ("demo.db" if DEMO else "kanal.db")

DEFAULTS: dict = {
    # "cli": bilgisayardaki resmi komut satırı aracı + abonelik hesabı (API kredisi harcamaz)
    # "api": API anahtarı (kullandıkça öde)
    "claude_mode": "cli",
    "gemini_mode": "cli",
    "openai_mode": "cli",
    "anthropic_key": "",
    "gemini_key": "",
    "openai_key": "",
    # Boş bırakılan model adları otomatik seçilir (Claude için claude-opus-5-5,
    # Gemini ve ChatGPT için hesabınızda açık olan en yeni model).
    "claude_model": "",
    "gemini_model": "",
    "min_topic_score": 8,
    # Konu havuzu: her gün arka planda bu sayıya kadar editörden geçmiş konu biriktirilir
    "pool_auto": False,
    "pool_target": 15,
    "openai_model": "",
    # Hangi iş için varsayılan olarak hangi yapay zekâ kullanılsın
    "topics_provider": "gemini",
    "report_provider": "gemini",
    "script_provider": "claude",
    "gemini_search": True,
    # Bir yapay zekânın limiti dolarsa işi sıradaki yapsın
    "projects_dir": "~/Desktop/Youtube/Projeler",
    # Uğur'un referans senaryoları; senaryo işlerinde bütün yapay zekâlara örnek olarak verilir
    "reference_dir": "~/Desktop/Youtube/Script Referans",
    "video_provider": "gemini",
    "fallback_order": ["claude", "openai", "gemini"],
    # Gelirler hangi para biriminde çekilsin (YouTube Studio'daki gibi)
    "currency": "TRY",
    # Kapalıyken panel, rapor ve öneriler sadece uzun videolara bakar
    "show_shorts": False,
    # Konu önerisi: referans kanallar ve fırsat ölçütleri
    "reference_channels": "Bentropi, Baso, Mehmet Ali Güldal",
    "topic_max_views": 100000,   # YouTube'da bundan fazla izlenmiş konu önerilmez
    "gem_min_ratio": 5,          # fırsat videosu: kanalının ortalamasının en az bu katı
    "min_depth_minutes": 15,     # hikâyenin malzemesi en az bu kadar dakikayı doldurmalı
    "turkish_window_years": 2,   # (eski ayar, artık kullanılmıyor)
    # Türkçe doygunluk: son N yıl içinde Türkçe yapılmışsa ya da daha önce yapılıp şu kadar izlenmişse önerme
    "tr_recent_years": 1,
    "tr_recent_min_views": 10000,  # bundan az izlenmiş küçük videolar "yapılmış" sayılmaz
    "tr_old_max_views": 1000000,
    # Konu alınacak yabancı kanallar: videolarındaki hikâyeler doğrudan konu adayı
    "source_channels": "",
}

# Ortam değişkenleri (.env ya da terminal) dosyadaki boş değerlerin yerine geçer.
ENV_KEYS = {
    "anthropic_key": "ANTHROPIC_API_KEY",
    "gemini_key": "GEMINI_API_KEY",
    "openai_key": "OPENAI_API_KEY",
}

SECRET_FIELDS = ("anthropic_key", "gemini_key", "openai_key")

_lock = threading.Lock()


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def load_settings() -> dict:
    with _lock:
        data = dict(DEFAULTS)
        if SETTINGS_FILE.exists():
            try:
                data.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                pass
        for field, env in ENV_KEYS.items():
            if not data.get(field) and os.environ.get(env):
                data[field] = os.environ[env]
        return data


def save_settings(changes: dict) -> dict:
    with _lock:
        current = dict(DEFAULTS)
        if SETTINGS_FILE.exists():
            try:
                current.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                pass
        for k, v in changes.items():
            if k not in DEFAULTS:
                continue
            # Maskeli gösterilen anahtar geri gelirse değiştirme
            if k in SECRET_FIELDS and isinstance(v, str) and v.startswith("••"):
                continue
            current[k] = v
        SETTINGS_FILE.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(SETTINGS_FILE, 0o600)
        except OSError:
            pass
    return load_settings()


def public_settings() -> dict:
    """Arayüze gönderilecek hâli: anahtarlar maskelenir."""
    s = load_settings()
    for f in SECRET_FIELDS:
        v = s.get(f) or ""
        s[f] = ("••••" + v[-4:]) if v else ""
    return s


USER_PROMPTS_DIR = DATA_DIR / "prompts"  # uygulamadan düzenlenen kılavuzlar burada saklanır

GUIDES = {
    "konu-editoru": "Konu editörü talimatı",
    "ugur-senaryo-dili": "Senaryo dili",
    "ugur-shorts-senaryo": "Shorts / Reels kuralları",
    "uzun-form-senaryo": "Uzun video kuralları",
}


def prompt(name: str) -> str:
    user = USER_PROMPTS_DIR / f"{name}.md"
    if user.exists():
        return user.read_text(encoding="utf-8")
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def save_prompt(name: str, text: str) -> None:
    if name not in GUIDES:
        raise KeyError(name)
    USER_PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
    (USER_PROMPTS_DIR / f"{name}.md").write_text(text, encoding="utf-8")


def reset_prompt(name: str) -> None:
    (USER_PROMPTS_DIR / f"{name}.md").unlink(missing_ok=True)
