"""Kanal Paneli'ni başlatır.

    python run.py          # normal çalışma
    python run.py --demo   # örnek verilerle arayüzü dene (YouTube bağlantısı gerekmez)
"""
from __future__ import annotations

import argparse
import os
import threading
import webbrowser


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="Örnek verilerle çalıştır")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    if args.demo:
        os.environ["KANAL_DEMO"] = "1"

    import uvicorn

    from app import scheduler
    from app.config import DEMO

    if DEMO:
        from app import demo
        demo.seed()
    else:
        scheduler.start()

    url = f"http://127.0.0.1:{args.port}"
    print(f"\n  Kanal Paneli açılıyor: {url}\n  Kapatmak için Ctrl+C\n")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run("app.server:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
