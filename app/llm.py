"""Claude, Gemini ve ChatGPT için tek tip çağrı."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import subprocess
import uuid
from pathlib import Path

from .config import DATA_DIR, load_settings

PROVIDERS = {"claude": "Claude", "gemini": "Gemini", "openai": "ChatGPT"}
CLAUDE_DEFAULT = "claude-opus-5-5"


class LLMError(RuntimeError):
    pass


class LimitError(LLMError):
    """Kullanım limiti doldu: iş başka bir yapay zekâya devredilebilir."""


KEY_FIELD = {"claude": "anthropic_key", "gemini": "gemini_key", "openai": "openai_key"}


def configured() -> dict:
    s = load_settings()
    out = {}
    for p in PROVIDERS:
        out[p] = bool(find_cli(p)) if s[f"{p}_mode"] == "cli" else bool(s[KEY_FIELD[p]])
    return out


def ask(provider: str, system: str, prompt: str, *, search: bool | None = None,
        fallback: bool = True, never: tuple = ()) -> dict:
    """Metin üretir; sadece seçilen yapay zekâ kullanılır (otomatik yedeğe geçiş yok).
    Dönen: {"text", "provider", "model", "fallback_from"?}"""
    try:
        r = _ask(provider, system, prompt, search, fallback, never)
    except LLMError as e:
        # Arayüz "meşgul" penceresinde başka yapay zekâyla denemeyi ya da prompt'u kopyalamayı önerir
        e.provider = provider
        e.prompt = (f"{system}\n\n==========\nGÖREV\n==========\n\n{prompt}\n\n"
                    "Yanıtını yukarıdaki talimatlara ve istenen biçime birebir uyarak ver.")
        raise
    try:  # son kullanılan modeli hatırla (arayüzde seçimin yanında görünür)
        from . import db
        db.set_meta("last_model:" + r["provider"], r["model"].split(" (yedek")[0])
    except Exception:  # noqa: BLE001
        pass
    return r


def _ask(provider: str, system: str, prompt: str, search, fallback: bool, never: tuple) -> dict:
    # Uğur'un isteği: ne seçildiyse sadece o çalışır; hata verirse başka yapay zekâya geçilmez, kendi hatası görünür.
    return _ask_one(provider, system, prompt, search)


def _ask_one(provider: str, system: str, prompt: str, search: bool | None) -> dict:
    s = load_settings()
    if provider in PROVIDERS and s.get(f"{provider}_mode") == "cli":
        return _cli(provider, s, system, prompt, s["gemini_search"] if search is None else search)
    if provider == "claude":
        return _claude(s, system, prompt)
    if provider == "gemini":
        return _gemini(s, system, prompt, s["gemini_search"] if search is None else search)
    if provider == "openai":
        return _openai(s, system, prompt)
    raise LLMError(f"Bilinmeyen yapay zekâ: {provider}")


# ---------------------------------------------------------------- Claude

def _claude(s: dict, system: str, prompt: str) -> dict:
    import anthropic

    if not s["anthropic_key"]:
        raise LLMError("Claude API anahtarı girilmemiş (Ayarlar).")
    client = anthropic.Anthropic(api_key=s["anthropic_key"])
    model = s["claude_model"] or CLAUDE_DEFAULT
    kwargs = dict(model=model, max_tokens=64000, system=system,
                  messages=[{"role": "user", "content": prompt}],
                  output_config={"effort": "high"})
    try:
        if model.startswith(("claude-opus-5", "claude-sonnet-5-5", "claude-fable-5")):
            # Güvenlik filtresi isteği reddederse sunucu tarafında yedek modele geçer
            with client.beta.messages.stream(betas=["server-side-fallback-2026-07-01"],
                                             fallbacks="default", **kwargs) as st:
                msg = st.get_final_message()
        else:
            with client.messages.stream(**kwargs) as st:
                msg = st.get_final_message()
    except anthropic.AuthenticationError:
        raise LLMError("Claude API anahtarı geçersiz.")
    except anthropic.RateLimitError:
        raise LimitError("Claude kullanım sınırına takıldı, biraz sonra tekrar deneyin.")
    except anthropic.APIStatusError as e:
        raise LLMError(f"Claude hatası ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError:
        raise LLMError("Claude'a bağlanılamadı (internet bağlantısını kontrol edin).")
    if msg.stop_reason == "refusal":
        raise LLMError("Claude bu isteği yanıtlamadı.")
    text = "".join(b.text for b in msg.content if b.type == "text")
    return {"text": text, "provider": "claude", "model": msg.model}


# ---------------------------------------------------------------- Gemini

def _gemini_models(client) -> list[str]:
    names = []
    for m in client.models.list():
        name = (m.name or "").removeprefix("models/")
        actions = getattr(m, "supported_actions", None) or []
        if not name.startswith("gemini") or (actions and "generateContent" not in actions):
            continue
        if re.search(r"(image|tts|embedding|live|audio|robotics|computer|nano)", name):
            continue
        names.append(name)
    return names


def _version(name: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)", name)
    return float(m.group(1)) if m else 0


def _gemini_pick(names: list[str]) -> list[str]:
    """Tercih sırası: kararlı modeller önce (önizlemeler ücretsiz katmanda sık sık "yoğun" hatası verir);
    sonra en yeni sürüm; aynı sürümde pro > flash > flash-lite."""
    def score(n):
        tier = 3 if "pro" in n else (1 if "lite" in n else 2)
        stable = 0 if ("preview" in n or "exp" in n) else 1
        return (stable, _version(n), tier, -len(n))
    return sorted(names, key=score, reverse=True)


GEMINI_TIMEOUT_MS = 180_000


def _gemini(s: dict, system: str, prompt: str, search: bool) -> dict:
    from google import genai
    from google.genai import errors, types

    if not s["gemini_key"]:
        raise LLMError("Gemini API anahtarı girilmemiş (Ayarlar). aistudio.google.com'dan ücretsiz alınır.")
    # Yoğunlukta Google bazen hiç cevap vermeden bekletiyor: süre dolunca sıradaki modele geç
    client = genai.Client(api_key=s["gemini_key"], http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))
    try:
        auto = _gemini_pick(_gemini_models(client))
    except errors.APIError as e:
        if s["gemini_model"]:
            auto = []
        else:
            raise LLMError(f"Gemini model listesi alınamadı: {e}")
    # Seçili model önce; meşgulse farklı sürüm ve katmanlardan yedekler (aynı aile hep birlikte yoğun olabilir)
    candidates, seen_fam = [], set()
    for m in ([s["gemini_model"]] if s["gemini_model"] else []) + auto:
        fam = (_version(m), "pro" if "pro" in m else ("lite" if "lite" in m else "flash"))
        if m in candidates or fam in seen_fam:
            continue
        seen_fam.add(fam)
        candidates.append(m)
    candidates = candidates[:6]
    last, busy, timeouts = None, 0, 0
    for model in candidates:
        use_search = bool(search)
        for attempt in range(3):
            cfg = types.GenerateContentConfig(
                system_instruction=system,
                tools=[types.Tool(google_search=types.GoogleSearch())] if use_search else None)
            try:
                r = client.models.generate_content(model=model, contents=prompt, config=cfg)
                if r.text:
                    return {"text": r.text, "provider": "gemini", "model": model}
                break
            except errors.APIError as e:
                last = e
                code = getattr(e, "code", None)
                if code in (401, 403) and "API key" in str(e):
                    raise LLMError("Gemini API anahtarı geçersiz.")
                if code in (500, 502, 503, 504) and attempt == 0:
                    busy += 1
                    time.sleep(3)  # yoğunluk genelde kısa sürer: bir kez bekleyip tekrar dene
                    continue
                if code == 400 and use_search:
                    use_search = False  # bu model Google aramasını desteklemiyor
                    continue
                if code in (429, 500, 502, 503, 504):
                    busy += 1
                break  # sıradaki modele geç
            except Exception as e:  # noqa: BLE001  (zaman aşımı / bağlantı koptu)
                if "timeout" not in type(e).__name__.lower() and "timed out" not in str(e).lower():
                    raise
                timeouts += 1
                break
    if last is not None and getattr(last, "code", None) in (429, 500, 502, 503, 504):
        # Limit ya da yoğunluk: iş (ayar açıksa) Claude / ChatGPT'ye devredilir
        code = getattr(last, "code", "")
        why = ("kullanım sınırı (ücretsiz anahtarın dakikalık / günlük sınırı)" if code == 429
               else "Google sunucuları yoğun")
        raise LimitError(f"Gemini cevap veremedi: {why}. {len(candidates)} Gemini modeli denendi. Birkaç dakika "
                         f"sonra tekrar dene. Ayrıntı: {str(last)[:300]}")
    if timeouts and last is None:
        raise LimitError(f"Gemini cevap veremedi: Google sunucuları yoğun, {timeouts} model "
                         f"{GEMINI_TIMEOUT_MS // 60000} dakika içinde cevap vermedi. Birkaç dakika sonra tekrar dene.")
    raise LLMError(f"Gemini yanıt vermedi: {last}")


def _gemini_client(s: dict):
    from google import genai
    if s.get("gemini_mode") == "cli" or not s.get("gemini_key"):
        raise LLMError("Görsel işleri için Gemini API anahtarı gerekiyor (Ayarlar → Gemini → API anahtarı, "
                       "aistudio.google.com'dan ücretsiz).")
    return genai.Client(api_key=s["gemini_key"])


def gemini_vision(system: str, prompt: str, images: list[tuple[str, bytes, str]]) -> dict:
    """Görselleri görüp yazar. images: [(etiket, bayt, mime)]. Kararlı modeller önce, meşgulse sıradaki."""
    from google.genai import errors, types
    s = load_settings()
    client = _gemini_client(s)
    parts = []
    for label, data, mime in images:
        parts.append(types.Part.from_text(text=label))
        parts.append(types.Part.from_bytes(data=data, mime_type=mime))
    parts.append(types.Part.from_text(text=prompt))
    names = ([s["gemini_model"]] if s.get("gemini_model") else []) + _gemini_pick(_gemini_models(client))[:5]
    last = None
    for model in dict.fromkeys(names):
        for attempt in range(2):
            try:
                r = client.models.generate_content(model=model, contents=parts,
                                                   config=types.GenerateContentConfig(system_instruction=system))
                if r.text:
                    return {"text": r.text, "provider": "gemini", "model": model}
                break
            except errors.APIError as e:
                last = e
                if getattr(e, "code", None) in (500, 502, 503, 504) and attempt == 0:
                    time.sleep(3)
                    continue
                break
    raise LLMError(f"Gemini görselleri inceleyemedi: {last}")


def ask_images(provider: str, system: str, prompt: str, images: list[tuple[str, Path]]) -> dict:
    """Görselleri gösterip yazdırır. Abonelik CLI'larıyla (Codex: -i ile ekler, Claude Code: Read aracıyla açar);
    Gemini sadece API anahtarıyla. Seçilen olmazsa sıradakini dener. images: [(etiket, dosya yolu)]."""
    s = load_settings()
    legend = "GÖRSELLER (dosya adı → ne olduğu):\n" + "\n".join(f"- {Path(p).name}: {label}" for label, p in images)
    order = [provider]  # sadece seçilen
    errors_ = []
    for p in order:
        mode = s.get(f"{p}_mode")
        try:
            if p in ("openai", "claude") and mode == "cli" and find_cli(p):
                return _cli(p, s, system, legend + "\n\n" + prompt, False, [str(x) for _, x in images])
            if p == "gemini" and mode != "cli" and s.get("gemini_key"):
                return gemini_vision(system, prompt, [(label, Path(x).read_bytes(), "image/jpeg") for label, x in images])
        except LLMError as e:
            errors_.append(f"{PROVIDERS[p]}: {e}")
            continue
    raise LLMError("Görselleri inceleyebilecek yapay zekâ bulunamadı. ChatGPT (Codex) ya da Claude Code kurulu ve "
                   "giriş yapılmış olmalı (Gemini sadece API anahtarıyla görsel görebilir)."
                   + (" Ayrıntı: " + " | ".join(errors_) if errors_ else ""))


# ---------------------------------------------------------------- ChatGPT

def _openai_pick(client) -> str:
    ids = [m.id for m in client.models.list()]
    main = [i for i in ids if re.fullmatch(r"gpt-\d+(\.\d+)?", i)]
    if main:
        return max(main, key=_version)
    gpt = [i for i in ids if i.startswith("gpt-") and not re.search(r"(audio|realtime|image|tts|transcribe|search|mini|nano)", i)]
    if gpt:
        return max(gpt, key=_version)
    raise LLMError("Hesabınızda kullanılabilir bir ChatGPT modeli bulunamadı.")


def _openai(s: dict, system: str, prompt: str) -> dict:
    import openai

    if not s["openai_key"]:
        raise LLMError("ChatGPT (OpenAI) API anahtarı girilmemiş (Ayarlar).")
    client = openai.OpenAI(api_key=s["openai_key"])
    try:
        model = s["openai_model"] or _openai_pick(client)
        r = client.responses.create(model=model, instructions=system, input=prompt)
    except openai.AuthenticationError:
        raise LLMError("OpenAI API anahtarı geçersiz.")
    except openai.RateLimitError:
        raise LimitError("OpenAI kullanım sınırı ya da bakiye yetersiz.")
    except openai.APIStatusError as e:
        raise LLMError(f"ChatGPT hatası ({e.status_code}): {e.message}")
    except openai.APIConnectionError:
        raise LLMError("OpenAI'a bağlanılamadı.")
    return {"text": r.output_text, "provider": "openai", "model": model}


def list_models(provider: str) -> list[str]:
    s = load_settings()
    if provider == "gemini" and s["gemini_key"]:
        from google import genai
        return _gemini_pick(_gemini_models(genai.Client(api_key=s["gemini_key"])))
    if provider == "openai" and s["openai_key"]:
        import openai
        ids = [m.id for m in openai.OpenAI(api_key=s["openai_key"]).models.list()]
        return sorted([i for i in ids if i.startswith(("gpt-", "o"))], reverse=True)
    if provider == "claude" and s["anthropic_key"]:
        import anthropic
        return [m.id for m in anthropic.Anthropic(api_key=s["anthropic_key"]).models.list()]
    return []


# ---------------------------------------------------------------- abonelik modu (komut satırı araçları)
# Claude Code, Codex (ChatGPT) ve Gemini CLI kendi hesabınla giriş yapılan resmi araçlardır.
# Uygulama onları bu bilgisayarda çalıştırır; iş API kredisinden değil abonelik limitinden düşer.

CLI = {
    "claude": {"bin": "claude", "name": "Claude Code",
               "install": "curl -fsSL https://claude.ai/install.sh | bash",
               "login": "claude   (açılınca /login yazıp Claude hesabınla giriş yap)"},
    "openai": {"bin": "codex", "name": "Codex (ChatGPT)",
               "install": "npm install -g @openai/codex   (Node.js gerekir: brew install node)",
               "login": "codex login   ('Sign in with ChatGPT' seç)"},
    "gemini": {"bin": "gemini", "name": "Gemini CLI",
               "install": "npm install -g @google/gemini-cli   (Node.js gerekir: brew install node)",
               "login": "gemini   (açılınca 'Login with Google' seç)"},
}

_EXTRA_PATHS = ["/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin", "~/.claude/local", "~/.npm-global/bin",
                "~/.volta/bin", "~/.bun/bin", "~/AppData/Roaming/npm"]


def find_cli(provider: str) -> str | None:
    name = CLI[provider]["bin"]
    found = shutil.which(name)
    if found:
        return found
    for d in _EXTRA_PATHS:
        for cand in (Path(d).expanduser() / name, Path(d).expanduser() / f"{name}.cmd"):
            if cand.exists():
                return str(cand)
    nvm = Path("~/.nvm/versions/node").expanduser()
    if nvm.exists():
        for cand in sorted(nvm.glob(f"*/bin/{name}"), reverse=True):
            return str(cand)
    return None


def cli_status() -> dict:
    s = load_settings()
    return {p: {"mode": s[f"{p}_mode"], "path": find_cli(p), **CLI[p]} for p in PROVIDERS}


_LOGIN_HINTS = ("not logged in", "login", "log in", "auth", "credential", "api key", "unauthorized", "401")


def _cli(provider: str, s: dict, system: str, prompt: str, search: bool, images: list | None = None) -> dict:
    exe = find_cli(provider)
    info = CLI[provider]
    if not exe:
        raise LLMError(f"{info['name']} bu bilgisayarda bulunamadı. Terminal'de kur: {info['install']} "
                       f"— sonra bir kez giriş yap: {info['login']}")
    work = DATA_DIR / "cli_work"  # boş çalışma klasörü: araçlar proje dosyalarını görmesin
    work.mkdir(parents=True, exist_ok=True)
    rid = uuid.uuid4().hex[:8]
    model = s.get(f"{provider}_model") or ""
    combined = (f"# TALİMATLAR\n{system}\n\n# GÖREV\n{prompt}\n\n"
                "Yanıtını doğrudan metin olarak ver. Dosya oluşturma, komut çalıştırma.")
    out_file = None
    stdin = combined
    if provider == "claude":
        sys_file = work / f"system-{rid}.txt"
        sys_file.write_text(system, encoding="utf-8")
        tools = ["--tools", "Read", "--allowedTools", "Read", "--add-dir", str(Path(images[0]).parent)] if images else ["--tools", ""]
        cmd = [exe, "-p", "--output-format", "json", *tools, "--strict-mcp-config",
               "--no-session-persistence", "--system-prompt-file", str(sys_file), "--effort", "high"]
        if images:
            prompt = ("Önce aşağıdaki görsel dosyalarının HER BİRİNİ Read aracıyla aç ve gerçekten incele; başka hiçbir "
                      "dosyaya dokunma:\n" + "\n".join(str(i) for i in images) + "\n\n" + prompt)
        # Model seçilmediyse "opus" takma adı: her zaman en son Opus (yeni çıkınca kendiliğinden ona geçer)
        cmd += ["--model", model or "opus"]
        stdin = prompt
    elif provider == "openai":
        out_file = work / f"codex-{rid}.txt"
        cmd = [exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral",
               "--color", "never", "-C", str(work), "-o", str(out_file)]
        if model:
            cmd += ["-m", model]
        for img in images or []:
            cmd += ["-i", str(img)]
        cmd.append("-")
    else:  # gemini
        task = "Yukarıdaki talimatlara göre görevi yap."
        if search:
            task += " Gerekirse Google'da arama yapabilirsin."
        cmd = [exe, "-p", task, "-o", "text", "--approval-mode", "plan", "--skip-trust"]
        if model:
            cmd += ["-m", model]
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([env.get("PATH", "")] + [str(Path(p).expanduser()) for p in _EXTRA_PATHS])
    try:
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, encoding="utf-8",
                           cwd=work, timeout=15 * 60, env=env)
        flag = "--model" if provider == "claude" else "-m"
        out_txt = (r.stderr + r.stdout).lower()
        bad_model = any(h in out_txt for h in ("model_not_found", "not supported", "not_in_accessible",
                                                "invalid model", "unknown model", "model not found"))
        if r.returncode != 0 and flag in cmd and (bad_model or (provider == "claude" and not model
                                                                and "model" in out_txt)):
            # Seçilen model aboneliğinde yoksa (ya da artık yoksa) aracın kendi varsayılan modeliyle tekrar dene
            i = cmd.index(flag)
            del cmd[i:i + 2]
            if out_file:
                out_file.unlink(missing_ok=True)
            r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, encoding="utf-8",
                               cwd=work, timeout=15 * 60, env=env)
            model = ""
    except subprocess.TimeoutExpired:
        raise LLMError(f"{info['name']} 15 dakikada yanıt vermedi.")
    finally:
        for f in work.glob(f"system-{rid}.txt"):
            f.unlink(missing_ok=True)
    used = ""
    if provider == "claude" and r.stdout.strip().startswith("{"):
        try:
            j = json.loads(r.stdout)
            usage = j.get("modelUsage") or {}
            if usage:  # asıl işi yapan model: en çok çıktı üreten
                used = max(usage, key=lambda k: (usage[k] or {}).get("outputTokens", 0))
            if j.get("is_error"):
                r = subprocess.CompletedProcess(r.args, 1, "", str(j.get("result") or r.stdout))
            else:
                r = subprocess.CompletedProcess(r.args, r.returncode, str(j.get("result") or ""), r.stderr)
        except (ValueError, AttributeError):
            pass
    elif provider == "openai":
        m = re.search(r"^model:\s*(\S+)", r.stderr or "", re.M)
        used = m.group(1) if m else ""
    text = ""
    if out_file and out_file.exists():
        text = out_file.read_text(encoding="utf-8").strip()
        out_file.unlink(missing_ok=True)
    elif r.returncode == 0:
        text = r.stdout.strip()
    if r.returncode != 0 or not text:
        err = (r.stderr or r.stdout or "").strip()[-600:]
        if any(h in err.lower() for h in _LOGIN_HINTS):
            raise LLMError(f"{info['name']} giriş yapılmamış görünüyor. Terminal'de bir kez çalıştır: "
                           f"{info['login']}. Ayrıntı: {err[-200:]}")
        bad = re.search(r"['`\"]([\w.\-]+)['`\"] model is not supported|model_not_found", err)
        if bad and provider == "openai":
            name = bad.group(1) if bad.group(1) else "seçili model"
            raise LLMError(f"Codex'in kullandığı model ({name}) ChatGPT aboneliğinde yok. Bu model Codex'in kendi "
                           "ayar dosyasından geliyor: Terminal'de `open ~/.codex/config.toml` ile aç, `model = ...` "
                           "satırını sil ve kaydet (ya da Ayarlar → Modeller → ChatGPT modeli alanına "
                           "aboneliğinde olan bir model yaz, ör. Codex'te /model ile görünenlerden biri).")
        if re.search(r"\b(limit|quota|usage|overloaded|high demand|unavailable|429|503|529)\b|rate[ _-]?limit|usage[ _-]?limit|quota[ _-]?exceeded", err.lower()):
            raise LimitError(f"{info['name']} abonelik kullanım sınırına takıldı, biraz sonra tekrar dene. "
                           f"Ayrıntı: {err[-200:]}")
        raise LLMError(f"{info['name']} hata verdi: {err or 'boş yanıt'}")
    return {"text": text, "provider": provider, "model": f"{info['name']} · {used or model or 'varsayılan model'}"}


def test(provider: str) -> dict:
    r = ask(provider, "Kısa yanıt ver.", "Sadece 'tamam' yaz.", search=False, fallback=False)
    return {"ok": True, "text": r["text"][:200], "model": r["model"]}
