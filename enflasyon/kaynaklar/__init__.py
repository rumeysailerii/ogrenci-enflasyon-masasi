"""Veri kaynağı adaptörleri. Her dosya bir kaynak (bkz. temel.py).

Bu klasöre eklenen her .py dosyası otomatik olarak yüklenir; içindeki
KaynakAdapter sınıfları `platform` adlarıyla kaydedilir. Yani yeni bir
kaynak eklemek için başka bir dosyayı düzenlemeniz gerekmez.
"""
from __future__ import annotations

import importlib
import pkgutil

from .temel import KaynakAdapter


def _alt_siniflar(sinif):
    for alt in sinif.__subclasses__():
        yield alt
        yield from _alt_siniflar(alt)


def adaptorleri_bul() -> dict[str, type[KaynakAdapter]]:
    """{'yemeksepeti': YemeksepetiAdapter, ...} sözlüğü döndürür."""
    for modul in pkgutil.iter_modules(__path__):
        if modul.name != "temel":
            importlib.import_module(f"{__name__}.{modul.name}")
    return {s.platform: s for s in _alt_siniflar(KaynakAdapter) if s.platform}
