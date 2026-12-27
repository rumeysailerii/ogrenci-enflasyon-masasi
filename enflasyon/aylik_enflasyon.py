"""Aylık enflasyon: haftalık ve aylık endeksleri tek aylık rakamda birleştirir.

Haftalık endekste yemek ile sağlık, aylık endekste kira ile kırtasiye var; burada bütün kategoriler
anket paylarıyla (ayarlar.yaml) toplanır. Yayımlanan hesaplamanın değerlerinden hesaplanır, veritabanına yazmaz.

1) Kategorinin ay değeri: her hafta izlenen kategoride ayın SON haftasının endeksi, ayda bir izlenende o ayın
   endeksi. Her hafta izlenen kategori varsa aynı kategorinin ayda bir toplanan ürünleri kullanılmaz.
   Ölçümü ayın ilk haftasında başlayan seri, o ilk haftaya göre karşılaştırılır.
2) Aylık değişim: Σ w·I(bu ay) / Σ w·I(önceki ay) - 1   [bu ay KENDİ verisi olan kategoriler]
3) Bu ay verisi olmayan kategori ortalama kadar değişmiş sayılır; verisi gelince gerçek düzeyine döner.
   Verisi olan kategorilerin toplam payı "kapsama"dır.
4) Tüm iller: il endekslerinin il ağırlıklarıyla zincirleme ortalaması.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .endeks import _ay_ekle, ay_listesi, ayin_haftalari, hafta_ayi

Deger = tuple[float, bool]          # (endeks, kendi verisiyle mi)


@dataclass
class Ay:
    ay: str
    endeks: float
    degisim: float | None                                   # % (ilk ayda None)
    kapsama: float                                          # verisi olan kategorilerin payı, 0-1
    kategoriler: dict[str, dict] = field(default_factory=dict)   # kod -> eski, yeni (düzey), katki (puan)


def ay_degerleri(haftalik: dict[str, Deger], aylik: dict[str, Deger], baz_ay: str) -> dict[str, Deger]:
    """Bir kategorinin ay başına değeri. Haftalık serisi varsa o, yoksa aylık serisi kullanılır."""
    if not haftalik:
        return dict(aylik)
    sonuc: dict[str, Deger] = {}
    for h in sorted(haftalik):
        v, kendi = haftalik[h]
        ay = hafta_ayi(h)
        sonuc[ay] = (v, kendi or sonuc.get(ay, (0, False))[1])
    ilk = min(haftalik)
    ay = hafta_ayi(ilk)
    if ay > baz_ay and ilk == ayin_haftalari(ay)[0]:
        sonuc[_ay_ekle(ay, -1)] = haftalik[ilk]
    return sonuc


def il_hesapla(seriler: dict[str, dict[str, Deger]], agirliklar: dict[str, float], baz_ay: str, son_ay: str) -> list[Ay]:
    """seriler: {kategori: {ay: (endeks, kendi)}}. İlk değer 100'dür."""
    w = {k: float(v) for k, v in agirliklar.items() if float(v) > 0}
    toplam = sum(w.values())
    duzey: dict[str, float] = {}      # kategorinin genel endeksle aynı ölçekteki düzeyi
    olcek: dict[str, float] = {}
    sonuc: list[Ay] = []
    for ay in ay_listesi(baz_ay, son_ay):
        var = {k: seriler[k][ay][0] for k in w if ay in seriler.get(k, {}) and seriler[k][ay][1]}
        if not sonuc:
            if not var:
                continue
            endeks, degisim, kategoriler = 100.0, None, {}
        else:
            yeni = {k: v * olcek[k] for k, v in var.items() if k in duzey}
            payda = sum(w[k] * duzey[k] for k in yeni)
            bag = sum(w[k] * v for k, v in yeni.items()) / payda if yeni else 1.0
            degisim = (bag - 1) * 100 if yeni else None
            kategoriler = {k: {"eski": duzey[k], "yeni": v, "katki": w[k] * (v - duzey[k]) / payda * 100}
                           for k, v in yeni.items()}
            endeks = sonuc[-1].endeks * bag
            duzey = {k: yeni.get(k, v * bag) for k, v in duzey.items()}
        for k, v in var.items():
            if k not in duzey:        # yeni katılan kategori genel endeksin düzeyinden başlar
                duzey[k], olcek[k] = endeks, endeks / v
        kapsanan = kategoriler if degisim is not None else var
        sonuc.append(Ay(ay, endeks, degisim, sum(w[k] for k in kapsanan) / toplam, kategoriler))
    return sonuc


def illeri_birlestir(iller: dict[str, list[Ay]], il_agirlik: dict[str, float], agirliklar: dict[str, float]) -> list[Ay]:
    """Tüm iller serisi. Kategori değişimi yalnız o ay verisi olan illerden hesaplanır (hangileri: 'iller')."""
    tablo = {il: {a.ay: a for a in aylar} for il, aylar in iller.items() if aylar and il_agirlik.get(il, 0) > 0}
    sonuc: list[Ay] = []
    for ay in sorted({a for t in tablo.values() for a in t}):
        var = {il: t[ay] for il, t in tablo.items() if ay in t}
        kapsama = sum(il_agirlik[il] * a.kapsama for il, a in var.items()) / sum(il_agirlik[il] for il in tablo)
        ortak = {il: (tablo[il][sonuc[-1].ay].endeks, a) for il, a in var.items()
                 if sonuc and a.degisim is not None and sonuc[-1].ay in tablo[il]}
        if not ortak:
            sonuc.append(Ay(ay, sonuc[-1].endeks if sonuc else 100.0, None, kapsama))
            continue
        payda = sum(il_agirlik[il] * eski for il, (eski, _) in ortak.items())
        bag = sum(il_agirlik[il] * a.endeks for il, (_, a) in ortak.items()) / payda
        kategoriler: dict[str, dict] = {}
        for k in agirliklar:
            parca = {il: a.kategoriler[k] for il, (_, a) in ortak.items() if k in a.kategoriler}
            if parca:
                kategoriler[k] = {
                    "eski": sum(il_agirlik[il] * p["eski"] for il, p in parca.items()),
                    "yeni": sum(il_agirlik[il] * p["yeni"] for il, p in parca.items()),
                    "katki": sum(il_agirlik[il] * ortak[il][0] * p["katki"] for il, p in parca.items()) / payda,
                    "iller": list(parca)}
        sonuc.append(Ay(ay, sonuc[-1].endeks * bag, (bag - 1) * 100, kapsama, kategoriler))
    return sonuc
