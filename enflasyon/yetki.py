"""
Yönetici ekranı şifresi.

Şifrenin kendisi hiçbir yerde saklanmaz; .env dosyasına yalnızca "özeti" (scrypt,
tuzlu) yazılır:

    ENFLASYON_YONETICI_SIFRE_OZETI=scrypt$<tuz>$<özet>

Şifreyi belirlemek / değiştirmek için (şifre ekranda görünmez):

    .venv/bin/python -m enflasyon yonetici-sifresi

Not: Bu, ekranın yanlışlıkla açılmasına karşı basit bir kilittir. İnternete açılan
kopyada ENFLASYON_YONETICI_KAPALI=1 yapılır; yönetici bölümü orada hiç görünmez.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

ORTAM_DEGISKENI = "ENFLASYON_YONETICI_SIFRE_OZETI"
EN_KISA = 10
_N, _R, _P = 2 ** 14, 8, 1


def ozet_uret(sifre: str) -> str:
    if len(sifre) < EN_KISA:
        raise ValueError(f"Şifre en az {EN_KISA} karakter olmalı.")
    tuz = secrets.token_bytes(16)
    oz = hashlib.scrypt(sifre.encode("utf-8"), salt=tuz, n=_N, r=_R, p=_P)
    return f"scrypt${tuz.hex()}${oz.hex()}"


def dogrula(sifre: str, ozet: str | None) -> bool:
    try:
        yontem, tuz, beklenen = (ozet or "").split("$")
        if yontem != "scrypt":
            return False
        oz = hashlib.scrypt(sifre.encode("utf-8"), salt=bytes.fromhex(tuz), n=_N, r=_R, p=_P)
    except ValueError:
        return False
    return hmac.compare_digest(oz.hex(), beklenen)


def kayitli_ozet(proje: Path) -> str | None:
    from .veritabani import env_dosyasi_oku
    return os.environ.get(ORTAM_DEGISKENI) or env_dosyasi_oku(proje).get(ORTAM_DEGISKENI)


def ozeti_kaydet(proje: Path, ozet: str) -> Path:
    """.env dosyasındaki ENFLASYON_YONETICI_SIFRE_OZETI satırını yazar/değiştirir;
    dosyadaki diğer satırlara (veritabanı adresi vb.) dokunmaz."""
    yol = Path(proje) / ".env"
    satirlar = yol.read_text(encoding="utf-8").splitlines() if yol.exists() else []
    yeni = f"{ORTAM_DEGISKENI}={ozet}"
    for i, s in enumerate(satirlar):
        if s.strip().startswith(ORTAM_DEGISKENI + "="):
            satirlar[i] = yeni
            break
    else:
        satirlar += ["", "# Yönetici ekranı şifresinin özeti (şifrenin kendisi değil)", yeni]
    yol.write_text("\n".join(satirlar) + "\n", encoding="utf-8")
    try:
        yol.chmod(0o600)
    except OSError:
        pass
    return yol
