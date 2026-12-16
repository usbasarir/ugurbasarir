#!/bin/bash
# RedPuppet becerisini Claude Code'a (ve istenirse Codex'e) kurar.
#
#   ./skills/kur.sh                          # Claude Code'a kur
#   ./skills/kur.sh ~/Downloads/redpuppet.zip  # referans videoları da zip'ten ekle
#   ./skills/kur.sh --codex                  # Codex'teki kopyayı da güncelle (eskisi yedeklenir)
set -e
cd "$(dirname "$0")"
SRC="$PWD/redpuppet"
ZIP=""
CODEX=0
for a in "$@"; do
  case "$a" in
    --codex) CODEX=1 ;;
    *.zip) ZIP="$a" ;;
  esac
done

install_to() {
  local dest="$1/redpuppet"
  mkdir -p "$1"
  if [ -d "$dest" ]; then
    # Yedek, beceri klasörünün dışına alınır (aynı adla iki beceri yüklenmesin)
    local backup="$1-yedek/redpuppet-$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$1-yedek"
    mv "$dest" "$backup"
    echo "  Eski kopya yedeklendi: $backup"
    # Referans videolar eski kopyada varsa yenisine taşı
    mkdir -p "$dest/references"
    cp -R "$SRC/." "$dest/"
    cp -n "$backup"/references/*.mp4 "$dest/references/" 2>/dev/null || true
  else
    mkdir -p "$dest"
    cp -R "$SRC/." "$dest/"
  fi
  if [ -n "$ZIP" ]; then
    local tmp
    tmp="$(mktemp -d)"
    unzip -q "$ZIP" -d "$tmp"
    find "$tmp" -name "*.mp4" -path "*references*" -exec cp {} "$dest/references/" \;
  fi
  echo "  Kuruldu: $dest"
}

echo "Claude Code:"
install_to "$HOME/.claude/skills"
if [ "$CODEX" = 1 ]; then
  echo "Codex:"
  install_to "${CODEX_HOME:-$HOME/.codex}/skills"
fi
echo "Tamam. Claude Code'da proje klasöründe 'claude' yazıp 'redpuppet ile bu senaryonun videosunu hazırla' diyebilirsin."
