"""Web sunucusu: panel arayüzü ve API uçları. Yalnızca bu bilgisayardan erişilir (127.0.0.1)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import ai, db, llm, packaging, pool, reach, references, stats, updates, youtube
from .config import (CLIENT_SECRET_FILE, DEMO, GUIDES, WEB_DIR, prompt, public_settings, reset_prompt,
                     save_prompt, save_settings)

app = FastAPI(title="Kanal Paneli")
updates.start()


@app.middleware("http")
async def _no_cache(request, call_next):
    # Arayüz dosyaları önbelleğe alınmasın: güncellemeden sonra uygulama eski sayfayı göstermesin
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
app.mount("/thumbs", StaticFiles(directory=packaging.THUMBS), name="thumbs")


@app.exception_handler(llm.LLMError)
async def _llm_err(_, e: llm.LLMError):
    return JSONResponse({"detail": str(e), "ai_failed": True, "provider": getattr(e, "provider", None),
                         "prompt": getattr(e, "prompt", None)}, status_code=400)


@app.exception_handler(KeyError)
async def _key_err(_, e: KeyError):
    return JSONResponse({"detail": "Bulunamadı"}, status_code=404)


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


# ---------------------------------------------------------------- durum / ayarlar

@app.get("/api/status")
def status():
    last = {j: db.one("SELECT ts, ok, message FROM sync_log WHERE job=? ORDER BY id DESC LIMIT 1", (j,))
            for j in ("hourly", "daily")}
    return {"demo": DEMO, "youtube": youtube.auth_status(), "channel": db.one("SELECT * FROM channel"),
            "providers": llm.configured(), "last_sync": last,
            "video_count": db.one("SELECT COUNT(*) n FROM videos")["n"],
            "revenue_currency": db.get_meta("revenue_currency", "USD"),
            "last_models": {p: db.get_meta("last_model:" + p, "") for p in llm.PROVIDERS},
            "update": updates.status(), "reach": reach.status()}


@app.get("/api/settings")
def get_settings():
    return public_settings()


@app.post("/api/settings")
def post_settings(body: dict = Body(...)):
    save_settings(body)
    # Para birimi değiştiyse geliri arka planda yeniden çek
    if "currency" in body and not DEMO and youtube.is_connected() \
            and db.get_meta("revenue_currency", "USD") != str(body["currency"]).upper():
        import threading
        threading.Thread(target=youtube.sync_daily, daemon=True).start()
    return public_settings()


@app.post("/api/settings/client-secret")
def client_secret(body: dict = Body(...)):
    text = body.get("json", "")
    try:
        data = json.loads(text)
        assert "installed" in data or "web" in data
    except Exception:
        raise HTTPException(400, "Geçerli bir client_secret.json içeriği değil. Google Cloud'da 'Masaüstü uygulaması' "
                                 "türünde OAuth istemcisi oluşturup JSON'u indirin.")
    if "installed" not in data:
        raise HTTPException(400, "OAuth istemci türü 'Masaüstü uygulaması' (Desktop app) olmalı.")
    CLIENT_SECRET_FILE.write_text(text, encoding="utf-8")
    return youtube.auth_status()


@app.get("/api/cli")
def cli_status():
    return llm.cli_status()


@app.post("/api/llm/test/{provider}")
def llm_test(provider: str):
    return llm.test(provider)


@app.get("/api/models/{provider}")
def models(provider: str):
    try:
        return {"models": llm.list_models(provider)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Model listesi alınamadı: {e}")


# ---------------------------------------------------------------- YouTube

@app.post("/api/youtube/connect")
def yt_connect():
    try:
        return youtube.start_auth()
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.post("/api/youtube/disconnect")
def yt_disconnect():
    youtube.disconnect()
    return youtube.auth_status()


@app.post("/api/sync")
def sync(kind: str = "all"):
    if DEMO:
        raise HTTPException(400, "Demo modunda gerçek veri çekilmez.")
    if not youtube.is_connected():
        raise HTTPException(400, "Önce YouTube kanalını bağlayın.")
    try:
        {"hourly": youtube.sync_hourly, "daily": youtube.sync_daily}.get(kind, youtube.sync_all)()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"Veri çekilemedi: {e}")
    return status()


# ---------------------------------------------------------------- istatistik

@app.get("/api/dashboard")
def dashboard(days: int = 28):
    return stats.dashboard(days)


@app.get("/api/videos")
def videos(sort: str = "published", type: str | None = None):
    return stats.videos(sort=sort, ctype=type)


@app.get("/api/videos/{vid}/hourly")
def video_hourly(vid: str):
    since = (datetime.utcnow() - timedelta(days=7)).isoformat()
    return db.rows("SELECT ts, views, likes, comments FROM snapshots WHERE video_id=? AND ts>=? ORDER BY ts",
                   (vid, since))


# ---------------------------------------------------------------- profil

@app.get("/api/profile")
def get_profile():
    return {"fields": ai.PROFILE_FIELDS, "values": db.get_profile()}


@app.post("/api/profile")
def post_profile(body: dict = Body(...)):
    db.set_profile({k: v for k, v in body.items() if k in ai.PROFILE_FIELDS})
    return get_profile()


@app.post("/api/shutdown")
def shutdown():
    import os
    import threading
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return {"ok": True}


@app.get("/api/references")
def refs():
    return references.status()


@app.get("/api/guides")
def guides():
    return [{"id": k, "label": v, "text": prompt(k)} for k, v in GUIDES.items()]


@app.post("/api/guides/{gid}")
def put_guide(gid: str, body: dict = Body(...)):
    if body.get("reset"):
        reset_prompt(gid)
    else:
        save_prompt(gid, body["text"])
    return guides()


@app.post("/api/profile/auto")
def auto_profile(body: dict = Body(default={})):
    ai.build_auto_profile(body.get("provider"))
    return get_profile()


# ---------------------------------------------------------------- konular

@app.post("/api/topics/suggest")
def suggest(body: dict = Body(...)):
    return ai.suggest_topics(body.get("provider"), int(body.get("count", 8)), body.get("format", "karışık"),
                             body.get("extra", ""), body.get("search"), body.get("raw_text"),
                             bool(body.get("prompt_only")))


@app.get("/api/topics")
def topics(status: str = ""):
    return ai.list_topics(status=status)


@app.get("/api/pool/prompt")
def pool_prompt(extra: str = "", count: int = 10):
    return {"prompt": pool.gemini_prompt(extra, count)}


@app.post("/api/pool/add")
def pool_add(body: dict = Body(...)):
    return pool.add(body.get("text", ""))


@app.post("/api/pool/analyze")
def pool_analyze(body: dict = Body(default={})):
    return pool.analyze(body.get("provider"), body.get("raw_text"))


@app.get("/api/pool/analysis")
def pool_analysis():
    return pool.analysis()


@app.get("/api/topics/pool")
def pool_status():
    return ai.pool_status()


@app.post("/api/topics/{tid}/vote")
def vote(tid: int, body: dict = Body(...)):
    ai.vote_topic(tid, int(body["vote"]) if "vote" in body else None, body.get("note"), body.get("status"))
    return {"ok": True}


@app.get("/api/research/channels")
def research_channels(refresh: bool = False):
    from . import research
    if DEMO or not youtube.is_connected():
        return {"channels": [], "error": "YouTube bağlı değil."}
    try:
        return {"channels": research.refresh_ref_channels(force=refresh)}
    except Exception as e:  # noqa: BLE001
        return {"channels": [], "error": str(e)}


@app.post("/api/topics/check")
def check(body: dict = Body(...)):
    return ai.check_topic(body["topic"], body.get("provider"))


# ---------------------------------------------------------------- rapor

@app.post("/api/report")
def report(body: dict = Body(default={})):
    return ai.make_report(body.get("provider"))


@app.get("/api/reports")
def reports():
    return db.rows("SELECT * FROM reports ORDER BY id DESC LIMIT 30")


@app.post("/api/report/ask")
def report_ask(body: dict = Body(...)):
    try:
        return ai.ask_report(body.get("question", ""), body.get("provider"), body.get("report_id"))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/report/chat")
def report_chat(report_id: int | None = None):
    rid = report_id or (db.one("SELECT id FROM reports ORDER BY id DESC LIMIT 1") or {}).get("id")
    return {"report_id": rid, "messages": ai.report_chat(rid)}


@app.delete("/api/reports/{rid}")
def report_delete(rid: int):
    with db.tx() as c:
        c.execute("DELETE FROM reports WHERE id=?", (rid,))
        c.execute("DELETE FROM report_chat WHERE report_id=?", (rid,))
    return {"ok": True}


# ---------------------------------------------------------------- kapak ve başlık

@app.get("/api/paket/style")
def paket_style():
    return packaging.list_style()


@app.post("/api/paket/style")
def paket_style_add(body: dict = Body(...)):
    try:
        return [packaging.add_style(f.get("name", ""), f.get("data", "")) for f in body.get("files", [])]
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/paket/style/{name}")
def paket_style_del(name: str):
    packaging.delete_style(name)
    return {"ok": True}


@app.get("/api/paket/analysis")
def paket_analysis():
    return packaging.get_analysis() or {}


@app.post("/api/paket/analysis")
def paket_analyze(body: dict = Body(default={})):
    return packaging.analyze(body.get("provider"))


@app.get("/api/paket")
def paket_list():
    return packaging.list_all()


@app.post("/api/paket")
def paket_generate(body: dict = Body(...)):
    try:
        return packaging.generate(body.get("topic", ""), body.get("notes", ""), body.get("provider"),
                                  int(body.get("count") or 5))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/paket/{pid}")
def paket_delete(pid: int):
    packaging.delete(pid)
    return {"ok": True}


@app.post("/api/paket/{pid}/prompt/{idx}")
def paket_prompt(pid: int, idx: int, body: dict = Body(default={})):
    return packaging.thumb_prompt(pid, idx, body.get("extra", ""))


# ---------------------------------------------------------------- senaryo

@app.get("/api/scripts")
def scripts():
    return ai.list_scripts()


@app.post("/api/scripts")
def new_script(body: dict = Body(...)):
    return ai.create_script(body["title"], body.get("format", "short"), body.get("notes", ""), body.get("provider"))


@app.get("/api/scripts/{sid}")
def get_script(sid: int):
    return ai.get_script(sid)


@app.delete("/api/scripts/{sid}")
def del_script(sid: int):
    ai.delete_script(sid)
    return {"ok": True}


@app.post("/api/scripts/{sid}/review")
def review(sid: int, body: dict = Body(...)):
    return ai.review_script(sid, body["version_id"], body.get("providers", ["gemini", "openai"]), body.get("focus", ""))


@app.post("/api/scripts/{sid}/merge")
def merge(sid: int, body: dict = Body(...)):
    return ai.merge_script(sid, body["version_id"], body.get("review_ids", []), body.get("provider"),
                           body.get("instruction", ""))


@app.post("/api/scripts/{sid}/edit")
def edit(sid: int, body: dict = Body(...)):
    return ai.edit_script(sid, body["version_id"], body["instruction"], body.get("provider"))


@app.post("/api/scripts/{sid}/video-plan")
def video_plan(sid: int, body: dict = Body(...)):
    return ai.video_plan(sid, body["version_id"], body.get("provider"), body.get("notes", ""))


@app.post("/api/scripts/{sid}/export")
def export(sid: int):
    return ai.export_project(sid)


@app.post("/api/scripts/{sid}/manual")
def manual(sid: int, body: dict = Body(...)):
    return ai.save_manual(sid, body["version_id"], body["content"])
