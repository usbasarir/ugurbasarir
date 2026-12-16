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
  <key>CFBundleExecutable</key><string>__EXEC__</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
  <key>KanalRepo</key><string>$REPO</string>
  <key>NSAppTransportSecurity</key><dict>
    <key>NSAllowsLocalNetworking</key><true/>
    <key>NSAllowsArbitraryLoadsInWebContent</key><true/>
  </dict>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSDesktopFolderUsageDescription</key><string>Kanal Paneli, Masaüstü'ndeki kanal-paneli, Script Referans ve Projeler klasörlerini kullanır.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Kanal Paneli proje dosyalarını okumak için erişim ister.</string>
  <key>NSDownloadsFolderUsageDescription</key><string>Kanal Paneli indirilen görselleri projeye almak için erişim ister.</string>
</dict></plist>
PLIST

# 1) Yerel uygulama: Xcode'un derleyicisiyle (kendi penceresi olan gerçek Mac uygulaması)
EXEC=""
if xcrun --find swiftc >/dev/null 2>&1; then
  echo "Uygulama derleniyor (Xcode)..."
  mkdir -p "$REPO/data"
  if xcrun swiftc -O -swift-version 5 -parse-as-library -o "$APP/Contents/MacOS/KanalPaneli" "$REPO/mac/KanalPaneli/KanalPaneli.swift" \
       -framework AppKit -framework WebKit 2> "$REPO/data/derleme.log"; then
    EXEC=KanalPaneli; rm -f "$REPO/data/derleme.log"
  else
    echo "Derleme olmadı (ayrıntı: data/derleme.log), basit sürüm kuruluyor."
  fi
fi
if [ -n "$EXEC" ]; then
  sed -i '' "s/__EXEC__/$EXEC/" "$APP/Contents/Info.plist" 2>/dev/null || sed -i "s/__EXEC__/$EXEC/" "$APP/Contents/Info.plist"
else
# 2) Yedek: tarayıcıda açan basit başlatıcı
sed -i '' "s/__EXEC__/kanal-paneli/" "$APP/Contents/Info.plist" 2>/dev/null || sed -i "s/__EXEC__/kanal-paneli/" "$APP/Contents/Info.plist"
cat > "$APP/Contents/MacOS/kanal-paneli" <<SCRIPT
#!/bin/bash
REPO="$REPO"
URL="http://127.0.0.1:8787"
# Finder'dan açılınca PATH kısa olur; Terminal'deki PATH'i al (claude, codex, python bulunsun diye).
P="\$(/bin/zsh -ilc 'printf "%s" "\$PATH"' 2>/dev/null | tail -n 1)"
[ -n "\$P" ] && export PATH="\$P"
export PATH="\$PATH:/opt/homebrew/bin:/usr/local/bin:\$HOME/.local/bin"

if curl -fs -o /dev/null "\$URL/api/status"; then open "\$URL"; exit 0; fi
if [ ! -d "\$REPO" ]; then
  osascript -e 'display alert "Kanal Paneli klasörü bulunamadı" message "'"\$REPO"'"'; exit 1
fi
# macOS Masaüstü/Belgeler klasörlerini korur: izin yoksa kullanıcıya nasıl vereceğini göster
if ! ls "\$REPO" >/dev/null 2>&1 || ! [ -r "\$REPO/baslat.command" ]; then
  BTN=\$(osascript -e 'button returned of (display dialog "Kanal Paneli'"'"'nin Masaüstü klasörüne erişim izni yok.\n\nAçılacak ayarda + düğmesine bas, Uygulamalar klasöründen Kanal Paneli'"'"'ni seç ve anahtarını aç. Sonra Kanal Paneli'"'"'ni yeniden aç." buttons {"Vazgeç", "Ayarları aç"} default button 2 with title "İzin gerekiyor" with icon caution)' 2>/dev/null)
  if [ "\$BTN" = "Ayarları aç" ]; then
    open "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"
    open -R "\$(cd "\$(dirname "\$0")/../.." && pwd)"
  fi
  exit 1
fi
cd "\$REPO" || exit 1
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
fi

# Simge
if [ -f "$REPO/mac/icon.png" ] && command -v iconutil >/dev/null; then
  T="$(mktemp -d)/AppIcon.iconset"; mkdir -p "$T"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$REPO/mac/icon.png" --out "$T/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) "$REPO/mac/icon.png" --out "$T/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$T" -o "$APP/Contents/Resources/AppIcon.icns" && rm -rf "$(dirname "$T")"
fi
# Yerel imza: macOS verdiğin izni uygulamaya bağlı tutsun
codesign --force --deep -s - "$APP" >/dev/null 2>&1 || true
touch "$APP"
echo ""
echo "  Hazır: $APP"
[ -n "$EXEC" ] && echo "  Kendi penceresiyle açılan Mac uygulaması kuruldu." || echo "  Basit sürüm kuruldu (panel tarayıcıda açılır)."
echo "  Launchpad'den ya da Uygulamalar klasöründen aç; istersen Dock'a sürükle."
# Eski sürüm açıksa kapat ki yenisi açılsın
curl -fs -X POST http://127.0.0.1:8787/api/shutdown >/dev/null 2>&1 || true
pkill -f "Kanal Paneli.app/Contents/MacOS" 2>/dev/null || true
open -R "$APP"
