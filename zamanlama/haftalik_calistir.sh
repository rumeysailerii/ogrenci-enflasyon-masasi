#!/bin/bash
# Öğrenci Enflasyon Masası — haftalık iş.
# launchd (macOS) ya da cron bu dosyayı çalıştırır; elle de çalıştırılabilir:
#     bash zamanlama/haftalik_calistir.sh
# Çıktı: veri/loglar/haftalik_YYYY-AA-GG.log
cd "$(dirname "$0")/.." || exit 1
mkdir -p veri/loglar
LOG="veri/loglar/haftalik_$(date +%Y-%m-%d).log"
echo "=== $(date '+%Y-%m-%d %H:%M:%S') başladı ===" >> "$LOG"
.venv/bin/python -m enflasyon haftalik >> "$LOG" 2>&1
DURUM=$?
echo "=== $(date '+%Y-%m-%d %H:%M:%S') bitti (çıkış kodu $DURUM) ===" >> "$LOG"
exit $DURUM
