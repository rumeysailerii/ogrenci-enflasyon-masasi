#!/bin/bash
# MacBook'ta tek seferlik kurulum / Supabase şifresi değişince yeniden çalıştırın:
#   1) .venv kurulumu ve kontrol
#   2) .env'e yeni Supabase adresi (şifre ekranda görünmeden sorulur, başka yere yazılmaz)
#   3) bağlantı denemesi
#   4) (isteğe bağlı) Vercel'deki ENFLASYON_DB_ADRES'i güncelleme
#   5) haftalık otomatik çekim (launchd, salı 11:00)
# Kullanım (proje klasöründe):  bash zamanlama/mac_kurulum.sh
set -e
cd "$(dirname "$0")/.."
PROJE="$(pwd)"
echo "Proje: $PROJE"

# --- 1) Kurulum ---------------------------------------------------------------
if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  echo "uv kuruluyor…"; curl -LsSf https://astral.sh/uv/install.sh | sh
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
[ -x .venv/bin/python ] || "$UV" venv --python 3.12 .venv
"$UV" pip install -q --python .venv/bin/python -r requirements-yerel.txt
.venv/bin/python -m enflasyon kontrol | tail -1

# --- 2) .env -------------------------------------------------------------------
echo
VARSAYILAN="postgresql://postgres.hvvgludsixppnonszrbf:[YOUR-PASSWORD]@aws-1-eu-central-1.pooler.supabase.com:5432/postgres"
GECICI="$(mktemp)"
cat > "$GECICI" <<'PY'
import getpass, os, re, sys
from pathlib import Path
from urllib.parse import quote

tty = open("/dev/tty")
print("Supabase adresi (Frankfurt projesi, Session pooler):")
print("  " + os.environ["VARSAYILAN"])
print("Bu doğruysa sadece Enter'a basın; başka bir adres kullanacaksanız onu yapıştırın.")
sys.stdout.write("> "); sys.stdout.flush()
adres = tty.readline().strip() or os.environ["VARSAYILAN"]
adres, n = re.subn(r"\[YOUR-[A-Z-]*PASSWORD\]", "[YOUR-PASSWORD]", adres)
if "[YOUR-PASSWORD]" not in adres or not adres.startswith("postgresql://"):
    sys.exit("Adres 'postgresql://' ile başlamalı ve içinde [YOUR-PASSWORD] olmalı. Hiçbir şey değişmedi.")
sifre = getpass.getpass("Yeni veritabanı şifresi (ekranda görünmez): ")
if not sifre:
    sys.exit("Şifre boş. Hiçbir şey değişmedi.")
yeni = adres.replace("[YOUR-PASSWORD]", quote(sifre, safe=""))

yol = Path(".env")
satirlar = yol.read_text(encoding="utf-8").splitlines() if yol.exists() else []
satirlar = [s for s in satirlar if not re.match(r"\s*ENFLASYON_DB_ADRES\s*=", s)]
satirlar.append(f"ENFLASYON_DB_ADRES={yeni}")
yol.write_text("\n".join(satirlar) + "\n", encoding="utf-8")
os.chmod(yol, 0o600)
m = re.search(r"postgres\.([a-z0-9]+):.*@([^:/]+)", yeni)
print(".env güncellendi" + (f" (proje {m.group(1)}, sunucu {m.group(2)})." if m else "."))
PY
VARSAYILAN="$VARSAYILAN" .venv/bin/python "$GECICI" < /dev/tty || { rm -f "$GECICI"; exit 1; }
rm -f "$GECICI"

# --- 3) Bağlantı ---------------------------------------------------------------
echo
if ! .venv/bin/python -m enflasyon veritabani-durum; then
  echo "BAĞLANTI OLMADI. Şifreyi ve adresteki proje kodunu/bölgeyi kontrol edip betiği tekrar çalıştırın."
  exit 1
fi
echo "Bağlantı tamam."

# --- 4) Vercel (isteğe bağlı) ---------------------------------------------------
echo
read -r -p "Vercel'deki ENFLASYON_DB_ADRES de bu adresle güncellensin mi? (e/h) " CEVAP
if [ "$CEVAP" = "e" ] || [ "$CEVAP" = "E" ]; then
  if ! command -v npx >/dev/null 2>&1; then
    echo "npx yok (Node.js kurulu değil). Vercel'i elle güncelleyin: docs/VERCEL.md, 2. adım."
  else
    npx --yes vercel whoami >/dev/null 2>&1 || npx --yes vercel login
    [ -f .vercel/project.json ] || npx --yes vercel link
    ADRES="$(grep '^ENFLASYON_DB_ADRES=' .env | cut -d= -f2-)"
    for ORTAM in production; do
      npx --yes vercel env rm ENFLASYON_DB_ADRES "$ORTAM" --yes >/dev/null 2>&1 || true
      printf '%s' "$ADRES" | npx --yes vercel env add ENFLASYON_DB_ADRES "$ORTAM" >/dev/null
      echo "Vercel ($ORTAM): ENFLASYON_DB_ADRES güncellendi."
    done
    unset ADRES
    echo "Şimdi Vercel → Deployments → en üstteki → ⋯ → Redeploy (değişken ancak yeniden yayımlayınca geçerli olur)."
  fi
fi

# --- 5) Haftalık otomatik çekim ---------------------------------------------------
echo
bash zamanlama/kur_macos.sh
echo
echo "Bitti. Haftalık iş elle denemek için:  bash zamanlama/haftalik_calistir.sh"
echo "Not: Mac o saatte kapalıysa iş çalışmaz; uykudaysa uyanınca çalışır."
