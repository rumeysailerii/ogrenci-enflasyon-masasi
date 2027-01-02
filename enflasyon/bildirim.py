"""Ekip üyelerinin yönetici sayfalarından yazdığı sorun bildirimleri ("Sorun bildir" düğmesi)."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, insert, select, update

from . import veritabani as vt
from .katalog import ayarlari_oku
from .yonetim import GirisHatasi

EN_UZUN_MESAJ, EN_UZUN_AD, EN_UZUN_ADRES = 2000, 80, 500


def _motor(proje: Path):
    return vt.proje_motoru(proje, ayarlari_oku(proje))


def bildirim_ekle(proje: Path, mesaj: str, bildiren: str, adres: str = "") -> int:
    mesaj, bildiren, adres = (mesaj or "").strip(), (bildiren or "").strip(), (adres or "").strip()
    if not mesaj:
        raise GirisHatasi("Sorunu yazın.")
    if not bildiren:
        raise GirisHatasi("Adınızı ya da rumuzunuzu yazın.")
    if len(mesaj) > EN_UZUN_MESAJ:
        raise GirisHatasi(f"Mesaj en çok {EN_UZUN_MESAJ} karakter olabilir.")
    if len(bildiren) > EN_UZUN_AD:
        raise GirisHatasi(f"Ad en çok {EN_UZUN_AD} karakter olabilir.")
    if not adres.startswith("/yonetici"):        # listede bağlantı olur: yalnız sitenin yönetici sayfaları
        adres = ""
    with _motor(proje).begin() as bag:
        return bag.execute(insert(vt.bildirimler).values(
            mesaj=mesaj, bildiren=bildiren, adres=adres[:EN_UZUN_ADRES] or None, zaman=vt.simdi(),
            cozuldu=0)).inserted_primary_key[0]


def bildirimleri_oku(proje: Path, cozulen_siniri: int = 50) -> tuple[list[dict], list[dict]]:
    """(bekleyenler, son çözülenler); yeniden eskiye."""
    b = vt.bildirimler
    with _motor(proje).connect() as bag:
        bekleyen = bag.execute(select(b).where(b.c.cozuldu == 0).order_by(b.c.bildirim_id.desc())).mappings().all()
        cozulen = bag.execute(select(b).where(b.c.cozuldu == 1).order_by(b.c.cozum_zamani.desc())
                              .limit(cozulen_siniri)).mappings().all()
    return [dict(r) for r in bekleyen], [dict(r) for r in cozulen]


def bekleyen_sayisi(proje: Path) -> int:
    b = vt.bildirimler
    with _motor(proje).connect() as bag:
        return bag.execute(select(func.count()).select_from(b).where(b.c.cozuldu == 0)).scalar() or 0


def durum_degistir(proje: Path, bildirim_id: int, cozuldu: bool) -> None:
    b = vt.bildirimler
    with _motor(proje).begin() as bag:
        n = bag.execute(update(b).where(b.c.bildirim_id == bildirim_id).values(
            cozuldu=1 if cozuldu else 0, cozum_zamani=vt.simdi() if cozuldu else None)).rowcount
    if not n:
        raise GirisHatasi("Böyle bir bildirim yok.")
