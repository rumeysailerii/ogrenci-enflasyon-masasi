"""
Yönetici oturumu: imzalı çerez.

* Şifre hiçbir yerde saklanmaz; ortam değişkenindeki ÖZETİYLE doğrulanır (enflasyon/yetki.py).
* Giriş başarılıysa tarayıcıya süreli ve imzalı bir çerez verilir. İmza anahtarı şifre özetinden
  türetilir: şifre değişince bütün açık oturumlar kendiliğinden kapanır.
* Çerez HttpOnly (JavaScript okuyamaz), SameSite=Strict (başka siteden gönderilen formlar
  oturumu kullanamaz) ve Vercel'de Secure (yalnız HTTPS) işaretlidir.
"""
from __future__ import annotations

import hashlib
import hmac
import time

CEREZ = "em_yonetici"
SURE_SN = 12 * 3600          # oturum 12 saat sonra kapanır


def _anahtar(ozet: str) -> bytes:
    return hashlib.sha256(("oturum|" + ozet).encode()).digest()


def cerez_uret(ozet: str, simdi: float | None = None) -> str:
    bitis = int((simdi if simdi is not None else time.time()) + SURE_SN)
    imza = hmac.new(_anahtar(ozet), str(bitis).encode(), hashlib.sha256).hexdigest()
    return f"{bitis}.{imza}"


def cerez_gecerli(deger: str | None, ozet: str | None, simdi: float | None = None) -> bool:
    if not deger or not ozet or "." not in deger:
        return False
    bitis, imza = deger.split(".", 1)
    if not bitis.isdigit() or int(bitis) < (simdi if simdi is not None else time.time()):
        return False
    beklenen = hmac.new(_anahtar(ozet), bitis.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(beklenen, imza)
