"""Uğur'un referans senaryo klasörü (ör. ~/Desktop/Youtube/Script Referans).

Senaryo yazımı, inceleme, birleştirme ve düzeltmede bütün yapay zekâlara bu metinler örnek olarak verilir.
Okunan türler: .txt .md .docx .rtf .doc .odt (son üçü macOS'taki textutil ile). .pages ve .pdf okunmaz.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from .config import load_settings

TEXT_EXT = {".txt", ".md", ".markdown"}
DOCX_EXT = {".docx"}
TEXTUTIL_EXT = {".rtf", ".doc", ".odt", ".rtfd"}
UNSUPPORTED = {".pages", ".pdf"}
MAX_TOTAL = 60_000      # yapay zekâya giden toplam karakter
MAX_PER_FILE = 15_000

_cache: dict[tuple[str, float], str] = {}


def folder() -> Path:
    return Path(load_settings().get("reference_dir") or "~/Desktop/Youtube/Script Referans").expanduser()


def _docx(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    for a, b in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'")):
        text = text.replace(a, b)
    return text


def _textutil(path: Path) -> str:
    tu = shutil.which("textutil")
    if tu:
        r = subprocess.run([tu, "-convert", "txt", "-stdout", str(path)], capture_output=True, timeout=30)
        if r.returncode == 0:
            return r.stdout.decode("utf-8", "ignore")
    if path.suffix.lower() == ".rtf":  # kaba yedek
        raw = path.read_text("latin-1", "ignore")
        raw = re.sub(r"\\'([0-9a-f]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1254", "ignore"), raw)
        raw = re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", raw)
        return raw
    return ""


def _read(path: Path) -> str:
    key = (str(path), path.stat().st_mtime)
    if key in _cache:
        return _cache[key]
    ext = path.suffix.lower()
    try:
        if ext in TEXT_EXT:
            text = path.read_text("utf-8", "ignore")
        elif ext in DOCX_EXT:
            text = _docx(path)
        elif ext in TEXTUTIL_EXT:
            text = _textutil(path)
        else:
            text = ""
    except Exception:  # noqa: BLE001
        text = ""
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    _cache[key] = text
    return text


def _files() -> list[Path]:
    root = folder()
    if not root.is_dir():
        return []
    fs = [p for p in root.rglob("*") if p.is_file() and not p.name.startswith((".", "~$"))]
    return sorted(fs, key=lambda p: p.stat().st_mtime, reverse=True)  # en yeni önce


def status() -> dict:
    root = folder()
    fs = _files()
    ok = [p for p in fs if p.suffix.lower() in TEXT_EXT | DOCX_EXT | TEXTUTIL_EXT and _read(p)]
    skipped = [p.name for p in fs if p not in ok]
    return {"folder": str(root), "exists": root.is_dir(),
            "files": [str(p.relative_to(root)) for p in ok], "skipped": skipped}


def prompt_block() -> str:
    """Yapay zekâya verilecek referans metinleri; klasör yoksa boş."""
    parts, total = [], 0
    root = folder()
    for p in _files():
        text = _read(p) if p.suffix.lower() in TEXT_EXT | DOCX_EXT | TEXTUTIL_EXT else ""
        if not text:
            continue
        text = text[:MAX_PER_FILE]
        if total + len(text) > MAX_TOTAL:
            if total:
                break
            text = text[:MAX_TOTAL]
        parts.append(f"### {p.relative_to(root)}\n{text}")
        total += len(text)
    if not parts:
        return ""
    return ("=== UĞUR'UN REFERANS SENARYOLARI (Script Referans klasörü, en yeni önce) ===\n"
            "Yazarken bu metinlerin ritmini ve sesini kulağında tut. Uğur'un kendi onayladığı senaryolar "
            "başka kanallardan alınmış referanslardan önce gelir. Hiçbir cümleyi, kalıbı, açılışı ya da "
            "outro'yu kopyalama.\n\n" + "\n\n".join(parts))
