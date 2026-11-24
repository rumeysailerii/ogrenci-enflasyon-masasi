#!/bin/bash
# Haftalık işi macOS'te otomatik çalışacak şekilde kurar (launchd).
# Varsayılan: her SALI saat 11:00. Bilgisayar o saatte uykudaysa uyanınca çalışır.
# Kaldırmak için:  bash zamanlama/kur_macos.sh kaldir
set -e
PROJE="$(cd "$(dirname "$0")/.." && pwd)"
AD="tr.ogrencienflasyonmasasi.haftalik"
HEDEF="$HOME/Library/LaunchAgents/$AD.plist"
if [ "$1" = "kaldir" ]; then
  launchctl bootout "gui/$(id -u)" "$HEDEF" 2>/dev/null || true
  rm -f "$HEDEF"; echo "Kaldırıldı: $HEDEF"; exit 0
fi
GUN="${GUN:-2}"     # 0=Pazar 1=Pazartesi 2=Salı ... 6=Cumartesi
SAAT="${SAAT:-11}"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$HEDEF" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$AD</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$PROJE/zamanlama/haftalik_calistir.sh</string></array>
  <key>StartCalendarInterval</key>
  <dict><key>Weekday</key><integer>$GUN</integer><key>Hour</key><integer>$SAAT</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$PROJE/veri/loglar/launchd.log</string>
  <key>StandardErrorPath</key><string>$PROJE/veri/loglar/launchd.log</string>
</dict>
</plist>
PLIST
launchctl bootout "gui/$(id -u)" "$HEDEF" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$HEDEF"
echo "Kuruldu: her hafta gün=$GUN saat=$SAAT:00 -> $PROJE/zamanlama/haftalik_calistir.sh"
echo "Durum: launchctl print gui/$(id -u)/$AD | head"
