"""Claude, Gemini ve ChatGPT için tek tip çağrı."""
from __future__ import annotations

import re

from .config import load_settings

PROVIDERS = {"claude": "Claude", "gemini": "Gemini", "openai": "ChatGPT"}
CLAUDE_DEFAULT = "claude-opus-5-5"


class LLMError(RuntimeError):
    pass


def configured() -> dict:
    s = load_settings()
    return {"claude": bool(s["anthropic_key"]), "gemini": bool(s["gemini_key"]),
            "openai": bool(s["openai_key"])}


def ask(provider: str, system: str, prompt: str, *, search: bool | None = None) -> dict:
    """Metin üretir. Dönen: {"text", "provider", "model"}"""
    s = load_settings()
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
        raise LLMError("Claude kullanım sınırına takıldı, biraz sonra tekrar deneyin.")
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
    """Tercih sırası: en yeni sürüm; aynı sürümde pro > flash > flash-lite; kararlı > önizleme."""
    def score(n):
        tier = 3 if "pro" in n else (1 if "lite" in n else 2)
        stable = 0 if ("preview" in n or "exp" in n) else 1
        return (_version(n), tier, stable, -len(n))
    return sorted(names, key=score, reverse=True)


def _gemini(s: dict, system: str, prompt: str, search: bool) -> dict:
    from google import genai
    from google.genai import errors, types

    if not s["gemini_key"]:
        raise LLMError("Gemini API anahtarı girilmemiş (Ayarlar). aistudio.google.com'dan ücretsiz alınır.")
    client = genai.Client(api_key=s["gemini_key"])
    try:
        candidates = [s["gemini_model"]] if s["gemini_model"] else _gemini_pick(_gemini_models(client))[:4]
    except errors.APIError as e:
        raise LLMError(f"Gemini model listesi alınamadı: {e}")
    last = None
    for model in candidates:
        for use_search in ([True, False] if search else [False]):
            cfg = types.GenerateContentConfig(
                system_instruction=system,
                tools=[types.Tool(google_search=types.GoogleSearch())] if use_search else None)
            try:
                r = client.models.generate_content(model=model, contents=prompt, config=cfg)
                if r.text:
                    return {"text": r.text, "provider": "gemini", "model": model}
            except errors.APIError as e:
                last = e
                if getattr(e, "code", None) in (401, 403) and "API key" in str(e):
                    raise LLMError("Gemini API anahtarı geçersiz.")
                continue  # ücretsiz katman sınırı ya da model kapalıysa sıradakini dene
    raise LLMError(f"Gemini yanıt vermedi: {last}")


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
        raise LLMError("OpenAI kullanım sınırı ya da bakiye yetersiz.")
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
