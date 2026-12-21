"""Sürüm ve güncelleme denetimi: çalışan kodun sürümü ve GitHub'da daha yenisi olup olmadığı.

Uygulama açılırken `git pull` yapar; bu bir sebeple başarısız olursa (yerelde değiştirilmiş dosya, ağ yok...)
arayüz eski sürümde kalır. Bu modül bunu fark edip arayüzde gösterir."""
from __future__ import annotations

import subprocess
import threading

from .config import ROOT

STATE: dict = {"version": "", "behind": 0, "error": "", "checked": False}


def _git(*args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout)


def _check() -> None:
    try:
        r = _git("rev-parse", "--short", "HEAD")
        STATE["version"] = r.stdout.strip()
        f = _git("fetch", "-q", "origin", timeout=60)
        if f.returncode != 0:
            STATE["error"] = "GitHub'a bağlanılamadı: " + (f.stderr.strip()[-300:] or "bilinmeyen hata")
            return
        b = _git("rev-list", "--count", "HEAD..@{u}")
        STATE["behind"] = int(b.stdout.strip() or 0) if b.returncode == 0 else 0
        if STATE["behind"]:
            # Neden güncellenemediğini bulmak için ileri sarmayı dene (başarılı olursa yeniden başlatınca gelir)
            m = _git("merge", "--ff-only", "-q", "@{u}")
            if m.returncode == 0:
                STATE["error"] = ""
                STATE["pending_restart"] = True
            else:
                STATE["error"] = (m.stderr or m.stdout).strip()[-500:]
    except Exception as e:  # noqa: BLE001 (git yoksa ya da klasör git deposu değilse)
        STATE["error"] = str(e)
    finally:
        STATE["checked"] = True


def start() -> None:
    threading.Thread(target=_check, daemon=True).start()


def status() -> dict:
    return dict(STATE)
