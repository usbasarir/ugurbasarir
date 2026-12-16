#!/bin/bash
# Kanal Paneli'ni başlatır. Mac'te Finder'dan çift tıklayarak açılabilir.
cd "$(dirname "$0")"

# En az Python 3.10 gerekir (macOS'un kendi python3'ü 3.9 olabilir).
find_python() {
  for c in python3.14 python3.13 python3.12 python3.11 python3.10 \
           /opt/homebrew/bin/python3 /usr/local/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3 python3; do
    p="$(command -v "$c" 2>/dev/null)" || continue
    if "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

PY="$(find_python)"
if [ -z "$PY" ]; then
  echo ""
  echo "Bu bilgisayardaki Python çok eski (en az 3.10 gerekiyor)."
  echo "python.org'dan güncel Python'u indirip kur, sonra bu dosyayı tekrar çalıştır:"
  echo "  https://www.python.org/downloads/macos/"
  open "https://www.python.org/downloads/macos/" 2>/dev/null
  read -r -p "Kapatmak için Enter'a bas..." _
  exit 1
fi

# Eski Python'la kurulmuş sanal ortam varsa yeniden kur
if [ -x .venv/bin/python ] && ! .venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  echo "Eski kurulum yenileniyor..."
  mv .venv ".venv-eski-$(date +%s)"
fi

if [ ! -d .venv ]; then
  echo "İlk kurulum yapılıyor (bir kerelik, $("$PY" --version))..."
  "$PY" -m venv .venv || { echo "Sanal ortam kurulamadı."; read -r; exit 1; }
  .venv/bin/pip install -q --upgrade pip
fi
.venv/bin/pip install -q -r requirements.txt || { echo "Paketler kurulamadı (internet bağlantısını kontrol et)."; read -r; exit 1; }
exec .venv/bin/python run.py "$@"
