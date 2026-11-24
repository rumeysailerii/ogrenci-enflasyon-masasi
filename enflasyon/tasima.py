"""
Yerel SQLite veritabanını başka bir veritabanına (ör. Supabase PostgreSQL) kopyalar.

    python -m enflasyon veritabani-tasi            # hedef boşsa kopyalar
    python -m enflasyon veritabani-tasi --uzerine  # hedefteki verileri silip yeniden kopyalar

Kaynak: config/ayarlar.yaml'daki yerel SQLite (veri/enflasyon.db).
Hedef : ENFLASYON_DB_ADRES (ortam değişkeni ya da .env dosyası).

Bütün tablolar, kimlik numaralarıyla (gozlem_id, cekim_id …) birlikte aynen
kopyalanır; böylece ham dosyalara ve uyarılara olan bağlar korunur. Sonunda
her tablonun satır sayısı karşılaştırılır.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import Integer, delete, func, insert, select, text

from . import veritabani as vt
from .katalog import ayarlari_oku

PARTI = 500


def yerel_adres(proje: Path, ayar: dict) -> str:
    adres = ayar["veritabani"]["adres"]
    if adres.startswith("sqlite:///") and not adres.startswith("sqlite:////"):
        adres = "sqlite:///" + str(Path(proje) / adres.removeprefix("sqlite:///"))
    return adres


def tasi(proje: Path, hedef_adres: str | None = None, uzerine: bool = False) -> dict[str, tuple[int, int]]:
    """Döndürür: {tablo: (kaynaktaki satır, hedefteki satır)}"""
    ayar = ayarlari_oku(proje)
    kaynak_adres = yerel_adres(proje, ayar)
    hedef_adres = hedef_adres or vt.veritabani_adresi(proje, ayar)
    if hedef_adres == kaynak_adres:
        raise SystemExit("Hedef veritabanı tanımlı değil: .env dosyasına ENFLASYON_DB_ADRES=... yazın "
                         "(bkz. .env.ornek). Şu an hedef ile kaynak aynı (yerel SQLite).")
    kaynak, hedef = vt.baglan(kaynak_adres), vt.baglan(hedef_adres)
    tablolar = vt.meta.sorted_tables          # yabancı anahtar sırasına göre (önce bağımsızlar)

    with hedef.connect() as bag:
        dolu = {t.name: bag.execute(select(func.count()).select_from(t)).scalar() for t in tablolar}
    if any(dolu.values()) and not uzerine:
        raise SystemExit("Hedef veritabanı boş değil: " + ", ".join(f"{k}={v}" for k, v in dolu.items() if v)
                         + ". Üzerine yazmak için --uzerine kullanın (hedefteki veriler SİLİNİR).")

    with hedef.begin() as hb:
        if uzerine:
            for t in reversed(tablolar):
                hb.execute(delete(t))
        with kaynak.connect() as kb:
            for t in tablolar:
                sira = list(t.primary_key.columns)
                satirlar = [dict(r) for r in kb.execute(select(t).order_by(*sira)).mappings()]
                for i in range(0, len(satirlar), PARTI):
                    hb.execute(insert(t), satirlar[i:i + PARTI])
        if hedef.dialect.name == "postgresql":
            # Kimlik numaraları elle yazıldığı için sayaçları en büyük değere ilerlet
            for t in tablolar:
                pk = list(t.primary_key.columns)
                if len(pk) == 1 and isinstance(pk[0].type, Integer) and pk[0].autoincrement is not False:
                    hb.execute(text(
                        f"SELECT setval(pg_get_serial_sequence('\"{t.name}\"', '{pk[0].name}'), "
                        f"COALESCE((SELECT MAX(\"{pk[0].name}\") FROM \"{t.name}\"), 1), "
                        f"(SELECT MAX(\"{pk[0].name}\") FROM \"{t.name}\") IS NOT NULL)"))

    sonuc = {}
    with kaynak.connect() as kb, hedef.connect() as hb:
        for t in tablolar:
            sonuc[t.name] = (kb.execute(select(func.count()).select_from(t)).scalar(),
                             hb.execute(select(func.count()).select_from(t)).scalar())
    return sonuc
