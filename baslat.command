#!/bin/bash
# Kanal Paneli'ni başlatır. Mac'te Finder'dan çift tıklayarak açılabilir.
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "İlk kurulum yapılıyor (bir kerelik)..."
  python3 -m venv .venv || { echo "Python 3 bulunamadı: https://www.python.org/downloads/"; read -r; exit 1; }
  .venv/bin/pip install -q --upgrade pip
fi
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python run.py "$@"
