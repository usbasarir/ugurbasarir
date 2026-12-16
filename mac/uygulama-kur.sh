#!/bin/bash
# "Kanal Paneli.app" oluşturur: çift tıklayınca kendini günceller, arka planda başlar ve paneli açar.
# Bir kez çalıştırman yeterli:  ./mac/uygulama-kur.sh
set -e
REPO="$(cd "$(dirname "$0")/.." && pwd)"
if [ -w /Applications ]; then DEST=/Applications; else DEST="$HOME/Applications"; mkdir -p "$DEST"; fi
APP="$DEST/Kanal Paneli.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Kanal Paneli</string>
  <key>CFBundleDisplayName</key><string>Kanal Paneli</string>
  <key>CFBundleIdentifier</key><string>local.kanal-paneli</string>
  <key>CFBundleExecutable</key><string>kanal-paneli</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
</dict></plist>
PLIST

cat > "$APP/Contents/MacOS/kanal-paneli" <<SCRIPT
#!/bin/bash
REPO="$REPO"
URL="http://127.0.0.1:8787"
# Finder'dan açılınca PATH kısa olur; Terminal'deki PATH'i al (claude, codex, python bulunsun diye).
P="\$(/bin/zsh -ilc 'printf "%s" "\$PATH"' 2>/dev/null | tail -n 1)"
[ -n "\$P" ] && export PATH="\$P"
export PATH="\$PATH:/opt/homebrew/bin:/usr/local/bin:\$HOME/.local/bin"

if curl -fs -o /dev/null "\$URL/api/status"; then open "\$URL"; exit 0; fi
cd "\$REPO" || { osascript -e 'display alert "Kanal Paneli klasörü bulunamadı" message "'"\$REPO"'"'; exit 1; }
osascript -e 'display notification "Güncelleniyor ve açılıyor…" with title "Kanal Paneli"' >/dev/null 2>&1
mkdir -p data
git pull -q --ff-only >> data/uygulama.log 2>&1 || true
nohup ./baslat.command < /dev/null >> data/uygulama.log 2>&1 &

# İlk açılışta paket kurulumu birkaç dakika sürebilir
for i in \$(seq 1 300); do
  sleep 1
  curl -fs -o /dev/null "\$URL/api/status" && exit 0
  kill -0 \$! 2>/dev/null || break
done
osascript -e 'display alert "Kanal Paneli açılamadı" message "Ayrıntı: kanal-paneli/data/uygulama.log dosyası. Son satırları Claude'"'"'a gönder."'
open -R "\$REPO/data/uygulama.log"
SCRIPT
chmod +x "$APP/Contents/MacOS/kanal-paneli"

# Simge
if [ -f "$REPO/mac/icon.png" ] && command -v iconutil >/dev/null; then
  T="$(mktemp -d)/AppIcon.iconset"; mkdir -p "$T"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$REPO/mac/icon.png" --out "$T/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) "$REPO/mac/icon.png" --out "$T/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$T" -o "$APP/Contents/Resources/AppIcon.icns" && rm -rf "$(dirname "$T")"
fi
touch "$APP"
echo ""
echo "  Hazır: $APP"
echo "  Launchpad'den ya da Uygulamalar klasöründen aç; istersen Dock'a sürükle."
open -R "$APP"
