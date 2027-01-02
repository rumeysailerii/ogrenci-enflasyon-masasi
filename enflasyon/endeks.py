"""
Fiyat endeksinin hesaplanması.

YÖNTEM (ayrıntılı ve kamuya açık anlatımı: docs/YONTEM.md, bölüm 6)

Hiyerarşi:   GENEL → anket kategorisi → alt kategori → grup → ürün
Dönem:       ISO hafta (ör. 2026-W48). Baz dönem = ayarlar.yaml → endeks.baz_donem, endeks = 100.

1) Ürün fiyatı: öğrencinin ödediği BİRİM fiyat (ayarlar → endekste_kullanilan_fiyat ÷ miktar).
   Yalnızca 'gecerli' ve geçersiz yapılmamış gözlemler kullanılır. Haftada birden çok
   gözlem varsa en sonuncusu; baz haftasında katalogdaki baz fiyat önceliklidir.
   Aylık izlenen ürünlerin fiyatı o ayın bütün haftaları için geçerlidir.

2) Eksik fiyat: ayarlarda taşıma açıksa son fiyat en fazla N dönem "taşınmış" olarak
   kullanılır (sayısı raporlanır). Daha uzun eksikler hesaba girmez.

3) Grup endeksi — zincirleme, ağırlıklı JEVONS:
       bağ(t) = exp( Σ wᵢ · ln(pᵢ,t / pᵢ,t-1) / Σ wᵢ )   [yalnız t-1 ve t'de fiyatı olan ürünler]
       I(t)   = I(t-1) · bağ(t)
   wᵢ: grup içi ürün ağırlığı (market gruplarında mağaza payı ÷ o mağazada t-1 fiyatı
   olan ürün sayısı; o hafta eklenen ürün paydan yer kaplamaz).
   Ürün listesi sabitken bu, baz dönemle doğrudan karşılaştırmayla aynı sonucu verir.

4) Üst düzeyler — sabit ağırlıklı LASPEYRES (ağırlıklı aritmetik ortalama):
       I_üst(t) = Σ w_c · I_c(t) / Σ w_c      [baz dönemden beri izlenen alt düğümler]

5) Eksik ürün: fiyatı o hafta gelmeyen ürünün fiyatı, grubunun o haftaki değişimiyle
   TAHMİN edilir (en fazla N hafta). Ürün geri geldiğinde gerçek fiyatı tahminle
   karşılaştırılır; böylece eksik haftalardaki değişim kaybolmaz.

6) Eksik alt düğüm: Bir hafta hiç fiyatı olmayan grup (ya da kategori), kardeşlerinin o
   haftaki ortalama değişimiyle yürütülür ("yerine_konan"). Sonradan katılan bir grup,
   katıldığı hafta bağlı olduğu üst düğümün o haftaki değeriyle başlar ("yeni"); böylece
   üst endekste yapay sıçrama olmaz.
   Ayın ilk iki haftasından sonra katılan ürün o ayın hesabına girmez; fiyatı ayın son haftasında
   başlangıç sayılır, değişimi sonraki aydan itibaren ölçülür (gec_katilanlari_ertele, 2027-01-02).

8) Haftalık ve aylık endeks AYRI hesaplanır (2026-12-13):
   * Haftalık endeks yalnız her hafta fiyatı toplanan ürünlerle (katalog: cekim_sikligi = haftalik).
   * Aylık endeks ayda bir toplanan ürünlerle (kira, kırtasiye, İstanbul'da elle girilen kafe ürünleri);
     dönem = ay ("2026-12"), baz ay = baz haftasının ayı. Aylık ürünün o ayki fiyatı ayın son gözlemidir;
     zincir bağı bir önceki ayın fiyatıyla kurulur.
   * "Ay içi" kategoriler (ayarlar → endeks.ay_ici_kategoriler; kırtasiye) ayın ilk ve son haftasında
     toplanır; ayın bağı = son haftanın fiyatı ÷ ilk haftanın fiyatı (ay içi değişim). Ürünün ilk
     gözlemi başlangıç fiyatıdır.
   İki endeks birbirine karışmaz: aylık ürünler haftalık endeksi aşağı/yukarı çekmez.

7) İller: Yukarıdaki hesap her il için ayrı yapılır (İstanbul, Ankara, İzmir; ayarlar.yaml →
   iller). Bir ilin ağacında o ilin ürünleri ve her ilde geçerli ('tum') ürünler bulunur.
   "Tüm iller" serisi (il kodu 'tum'), her düzeyde (genel, kategori, alt kategori, grup)
   illerin endekslerinin il ağırlıklarıyla ZİNCİRLEME ortalamasıdır:
       bağ(t) = Σ w_il · I_il(t) / Σ w_il · I_il(t-1)   [t-1 ve t'de değeri olan iller]
   Sonradan katılan il (ör. Ankara'nın ilk fiyatları W50'de) katıldığı haftadan sonraki
   değişimleriyle seriye girer; seride yapay sıçrama olmaz.

Bu dosyadaki `hesapla` fonksiyonu veritabanından bağımsızdır (testler doğrudan çağırır);
`calistir` fonksiyonu veriyi okur, hesaplar ve sonuçları kaydeder.
"""
from __future__ import annotations

import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

YONTEM_SURUMU = "v5"        # v2: il bazında hesap + "tüm iller" serisi; v3: haftalık ve aylık endeks ayrı
                            # v4: mağaza payı yalnız önceki dönemden fiyatı olan ürünlere bölünür
                            # v5: ay ortasından sonra katılan ürün o ayın hesabına girmez


# ---------------------------------------------------------------------------
# Dönem yardımcıları
# ---------------------------------------------------------------------------
def hafta_kodu(t: date) -> str:
    yil, hafta, _ = t.isocalendar()
    return f"{yil}-W{hafta:02d}"


def hafta_baslangici(kod: str) -> date:
    yil, hafta = kod.split("-W")
    return date.fromisocalendar(int(yil), int(hafta), 1)


def hafta_ayi(kod: str) -> str:
    """Haftanın ait olduğu ay: haftanın perşembesi hangi aydaysa (ISO kuralı)."""
    persembe = hafta_baslangici(kod) + timedelta(days=3)
    return f"{persembe.year}-{persembe.month:02d}"


def hafta_listesi(bas: str, son: str) -> list[str]:
    t, bitis, sonuc = hafta_baslangici(bas), hafta_baslangici(son), []
    while t <= bitis:
        sonuc.append(hafta_kodu(t))
        t += timedelta(days=7)
    return sonuc


def ayin_haftalari(ay: str) -> list[str]:
    """Ayın ISO haftaları (perşembesi o ayda olan haftalar), sırayla."""
    t = date.fromisoformat(ay + "-01")
    t -= timedelta(days=t.weekday())            # ayın ilk gününü içeren haftanın pazartesisi
    haftalar = []
    for i in range(6):
        h = hafta_kodu(t + timedelta(days=7 * i))
        if hafta_ayi(h) == ay:
            haftalar.append(h)
    return haftalar


def ay_listesi(bas: str, son: str) -> list[str]:
    sonuc, a = [], bas
    while a <= son:
        sonuc.append(a)
        a = _ay_ekle(a, 1)
    return sonuc


def _ay_ekle(ay: str, n: int) -> str:
    y, m = map(int, ay.split("-"))
    m += n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y}-{m:02d}"


# ---------------------------------------------------------------------------
# Hesap ağacı
# ---------------------------------------------------------------------------
@dataclass(eq=False)
class Dugum:
    kod: str
    seviye: str                      # genel | anket_kategorisi | alt_kategori | grup
    agirlik: float = 1.0             # üst düğüm içindeki ağırlık
    cocuklar: list["Dugum"] = field(default_factory=list)
    urunler: dict[str, float] = field(default_factory=dict)   # yalnız grupta: {urun_id: ağırlık}
    paylar: dict[str, tuple[str, float]] = field(default_factory=dict)  # market grubunda: {urun_id: (mağaza, mağazanın payı)}
    deger: dict[str, float] = field(default_factory=dict)     # hafta -> endeks
    durum: dict[str, str] = field(default_factory=dict)       # hafta -> baz|hesaplandi|yerine_konan|yeni
    sayac: dict[str, tuple[int, int]] = field(default_factory=dict)  # hafta -> (kullanılan ürün, taşınan)
    tahmin: dict[str, tuple[float, int]] = field(default_factory=dict)  # eksik ürün: {urun_id: (tahmini fiyat, kaç haftadır)}
    tahmin_sayisi: dict[str, int] = field(default_factory=dict)        # hafta -> fiyatı tahmin edilen ürün sayısı
    baslangic: str | None = None
    ust: "Dugum | None" = None

    def ekle(self, cocuk: "Dugum") -> "Dugum":
        cocuk.ust = self
        self.cocuklar.append(cocuk)
        return cocuk

    def tum(self):
        """Ön-sıra (önce kendisi, sonra çocukları) bütün düğümler."""
        yield self
        for c in self.cocuklar:
            yield from c.tum()


def _yerine_koy(d: Dugum, t: str, onceki: str, bag: float) -> None:
    """d'yi ve henüz değeri olmayan bütün alt düğümlerini aynı bağ oranıyla yürütür."""
    if t not in d.deger:
        d.deger[t] = d.deger[onceki] * bag
        d.durum[t] = "yerine_konan"
    for c in d.cocuklar:
        if c.baslangic is not None and c.baslangic != t and t not in c.deger:
            _yerine_koy(c, t, onceki, bag)


def _bag_agirliklari(g: Dugum, eslesen: list[str], eski: set[str]) -> dict[str, float]:
    """Bir haftanın bağında ürün ağırlıkları. Market gruplarında mağazanın payı yalnız önceki
    haftadan fiyatı (gözlenen ya da tahmin edilen) olan ürünlerine bölünür: o hafta eklenen ürünün
    bağı henüz yoktur, paydan yer kaplarsa mağazanın payı yapay olarak küçülür."""
    if not g.paylar:
        return {u: g.urunler[u] for u in eslesen}
    sayi = Counter(m for u, (m, _) in g.paylar.items() if u in eski)
    return {u: g.paylar[u][1] / sayi[g.paylar[u][0]] for u in eslesen}


def hesapla(kok: Dugum, seriler: dict[str, dict[str, tuple[float, bool]]],
            haftalar: list[str], baz: str, tahmin_siniri: int = 3,
            oranlar: dict[str, dict[str, float]] | None = None) -> list[str]:
    """Ağaçtaki her düğümün haftalık endeksini hesaplar (düğümlere yazar).

    seriler: {urun_id: {hafta: (birim_fiyat, tasinmis_mi)}}
    tahmin_siniri: fiyatı eksik bir ürünün fiyatı en fazla kaç hafta tahmin edilir
                   (grubundaki diğer ürünlerin değişimiyle; bkz. YONTEM.md 6.5)
    oranlar: {urun_id: {dönem: oran}} — bu ürünlerin bağı bir önceki dönemin fiyatıyla değil,
             verilen oranla kurulur (ay içi değişim: son hafta ÷ ilk hafta). Bu ürünlerin
             seriler'deki değeri yalnız "o dönem fiyatı var" anlamına gelir; fiyatları tahmin edilmez.
    Döndürür: uyarı mesajları listesi.
    """
    oranli = oranlar or {}
    uyarilar = []
    # Sıfır ya da negatif fiyat (site hatası, yanlış giriş) EKSİK sayılır: o hafta ürünün
    # fiyatı, kendi son fiyatı × grubunun değişimi olarak tahmin edilir (madde 5).
    # Başka mağazanın fiyatı KOPYALANMAZ; mağazalar arası fiyat farkı sahte sıçrama yaratır.
    temiz = {}
    for u, seri in seriler.items():
        bozuk = sorted(h for h, (p, _) in seri.items() if p is None or p <= 0)
        for h in bozuk:
            uyarilar.append(f"{h}: {u} fiyatı {seri[h][0]} — eksik sayıldı, grubunun değişimiyle tahmin edildi")
        temiz[u] = {h: v for h, v in seri.items() if h not in bozuk} if bozuk else seri
    seriler = temiz
    dugumler = list(kok.tum())
    gruplar = [d for d in dugumler if d.seviye == "grup"]
    ustler_alttan = [d for d in reversed(dugumler) if d.seviye != "grup"]  # çocuklar önce

    for i, t in enumerate(haftalar):
        onceki = haftalar[i - 1] if i else None
        baz_haftasi = (t == baz) or onceki is None
        kendi: dict[Dugum, float] = {}   # bu hafta kendi verisinden hesaplanan değerler
        yeni: set[Dugum] = set()

        # 1) Gruplar (Jevons)
        for g in gruplar:
            fiyatli = [u for u, w in g.urunler.items() if w > 0 and t in seriler.get(u, {})]
            if g.baslangic is None:
                if fiyatli:
                    g.sayac[t] = (len(fiyatli), sum(seriler[u][t][1] for u in fiyatli))
                    if baz_haftasi:
                        g.deger[t], g.durum[t], g.baslangic = 100.0, "baz", t
                        kendi[g] = 100.0
                    else:
                        yeni.add(g)
                continue
            # Önceki haftanın fiyatı: gözlenen ya da (ürün eksikse) tahmin edilen fiyat
            onceki_fiyat = {u: seriler[u][onceki][0] for u in g.urunler
                            if u not in oranli and onceki in seriler.get(u, {})}
            for u, (p, _) in g.tahmin.items():
                onceki_fiyat.setdefault(u, p)
            g._onceki_fiyat, g._fiyatli = onceki_fiyat, set(fiyatli)
            eslesen = [u for u in fiyatli if u in onceki_fiyat or t in oranli.get(u, {})]
            g.sayac[t] = (len(eslesen), sum(seriler[u][t][1] for u in eslesen))
            if eslesen:
                w = _bag_agirliklari(g, eslesen, {*onceki_fiyat, *(u for u in g.urunler if t in oranli.get(u, {}))})
                toplam_w = sum(w.values())
                ln = sum(w[u] * math.log(oranli[u][t] if u in oranli else seriler[u][t][0] / onceki_fiyat[u])
                         for u in eslesen) / toplam_w
                g.deger[t], g.durum[t] = g.deger[onceki] * math.exp(ln), "hesaplandi"
                kendi[g] = g.deger[t]

        # 2) Üst düğümler (Laspeyres), alttan üste
        for d in ustler_alttan:
            mevcut = [c for c in d.cocuklar if c.baslangic is not None and c.baslangic != t]
            if d.baslangic is None:
                if baz_haftasi:
                    baz_cocuklar = [c for c in d.cocuklar if c in kendi]
                    if baz_cocuklar:
                        d.deger[t] = sum(c.agirlik * kendi[c] for c in baz_cocuklar) / sum(c.agirlik for c in baz_cocuklar)
                        d.durum[t], d.baslangic = "baz", t
                        kendi[d] = d.deger[t]
                elif any(c in yeni for c in d.cocuklar):
                    yeni.add(d)
                continue
            hazir = [c for c in mevcut if c in kendi]
            if hazir:
                bag = (sum(c.agirlik * kendi[c] for c in hazir)
                       / sum(c.agirlik * c.deger[onceki] for c in hazir))
                for c in mevcut:
                    if c not in kendi:
                        _yerine_koy(c, t, onceki, bag)
                d.deger[t] = sum(c.agirlik * c.deger[t] for c in mevcut) / sum(c.agirlik for c in mevcut)
                d.durum[t] = "hesaplandi"
                kendi[d] = d.deger[t]
            elif d is kok:
                _yerine_koy(d, t, onceki, 1.0)
                uyarilar.append(f"{t}: hiçbir grupta karşılaştırılabilir fiyat yok; genel endeks bir önceki dönemden taşındı")

        # 3) Eksik ürünlerin fiyat tahmini: grubun bu haftaki değişimiyle yürütülür
        #    (grup kendi verisiyle hesaplanamadıysa yerine konan değişimiyle).
        for g in gruplar:
            if not hasattr(g, "_onceki_fiyat") or onceki is None or t not in g.deger or onceki not in g.deger:
                continue
            oran = g.deger[t] / g.deger[onceki]
            yeni_tahmin = {}
            for u, p in g._onceki_fiyat.items():
                if u in g._fiyatli:
                    continue
                yas = (g.tahmin[u][1] if u in g.tahmin and onceki not in seriler.get(u, {}) else 0) + 1
                if yas <= tahmin_siniri:
                    yeni_tahmin[u] = (p * oran, yas)
            g.tahmin, g.tahmin_sayisi[t] = yeni_tahmin, len(yeni_tahmin)
            del g._onceki_fiyat, g._fiyatli

        # 4) Yeni katılanlar, üstten alta: üst düğümün bu haftaki değeriyle başlar
        for d in dugumler:
            if d in yeni and d.baslangic is None:
                if d.ust is not None and t in d.ust.deger:
                    deger = d.ust.deger[t]
                else:
                    deger = 100.0
                    if d is kok:
                        uyarilar.append(f"Baz haftası ({baz}) için hiç fiyat yok; endeks {t} haftasında 100 ile başlatıldı")
                d.deger[t], d.durum[t], d.baslangic = deger, "yeni", t
    return uyarilar


def illeri_birlestir(koklar: dict[str, Dugum], agirliklar: dict[str, float], haftalar: list[str]) -> Dugum:
    """İllerin hesaplanmış ağaçlarından "tüm iller" ağacını kurar (bkz. modül notu, madde 7).

    Her düğüm (seviye, kod) illerdeki karşılıklarının zincirleme ağırlıklı ortalamasıdır.
    koklar: {il: hesaplanmış kök}; agirliklar: {il: ağırlık} (ağırlığı 0 olan il katılmaz)."""
    kok = Dugum("GENEL", "genel")
    karsilik: dict[tuple[str, str], dict[str, Dugum]] = {("genel", "GENEL"): {}}
    birlesik: dict[tuple[str, str], Dugum] = {("genel", "GENEL"): kok}

    def kur(d: Dugum, il: str, ust: Dugum) -> None:
        anahtar = (d.seviye, d.kod)
        if anahtar not in birlesik:
            birlesik[anahtar] = ust.ekle(Dugum(d.kod, d.seviye, d.agirlik))
            karsilik[anahtar] = {}
        karsilik[anahtar][il] = d
        for c in d.cocuklar:
            kur(c, il, birlesik[anahtar])

    for il, k in koklar.items():
        if agirliklar.get(il, 0) <= 0:
            continue
        karsilik[("genel", "GENEL")][il] = k
        for c in k.cocuklar:
            kur(c, il, kok)

    for anahtar, b in birlesik.items():
        iller_ = karsilik[anahtar]
        for i, t in enumerate(haftalar):
            var = {il: d for il, d in iller_.items() if t in d.deger}
            if b.baslangic is None:
                if var:
                    toplam_w = sum(agirliklar[il] for il in var)
                    b.deger[t] = sum(agirliklar[il] * d.deger[t] for il, d in var.items()) / toplam_w
                    b.durum[t] = "baz" if all(d.durum.get(t) == "baz" for d in var.values()) else "yeni"
                    b.baslangic = t
                else:
                    continue
            else:
                onceki = haftalar[i - 1]
                ortak = {il: d for il, d in var.items() if onceki in d.deger}
                if ortak:
                    bag = (sum(agirliklar[il] * d.deger[t] for il, d in ortak.items())
                           / sum(agirliklar[il] * d.deger[onceki] for il, d in ortak.items()))
                    b.deger[t] = b.deger[onceki] * bag
                    kendi = any(d.durum.get(t) in ("hesaplandi", "baz") for d in ortak.values())
                    b.durum[t] = "hesaplandi" if kendi else "yerine_konan"
                else:   # bu hafta hiçbir ilde değer yok: değer korunur
                    b.deger[t], b.durum[t] = b.deger[onceki], "yerine_konan"
            sayaclar = [d.sayac[t] for d in var.values() if t in d.sayac]
            if sayaclar:
                b.sayac[t] = (sum(x[0] for x in sayaclar), sum(x[1] for x in sayaclar))
            tahminler = [d.tahmin_sayisi[t] for d in var.values() if t in d.tahmin_sayisi]
            if tahminler:
                b.tahmin_sayisi[t] = sum(tahminler)
    return kok


# ---------------------------------------------------------------------------
# Değişim oranları
# ---------------------------------------------------------------------------
def aylik_ortalamalar(d: Dugum) -> dict[str, float]:
    aylar: dict[str, list[float]] = defaultdict(list)
    for h, v in d.deger.items():
        aylar[hafta_ayi(h)].append(v)
    return {a: sum(v) / len(v) for a, v in sorted(aylar.items())}


def degisim(yeni: float | None, eski: float | None) -> float | None:
    if yeni is None or eski is None or eski == 0:
        return None
    return (yeni / eski - 1) * 100


# ---------------------------------------------------------------------------
# Veriden ağaç ve fiyat serisi kurma
# ---------------------------------------------------------------------------
def agac_kur(proje: Path, il: str | None = None, siklik: str | None = None) -> tuple[Dugum, dict[str, dict]]:
    """Katalog ve ayarlardan bir ilin hesap ağacını kurar (il: o ilin ürünleri + 'tum' ürünleri;
    il=None: bütün ürünler tek ağaçta; siklik: 'haftalik' / 'aylik' ise yalnız o sıklıktaki ürünler).
    Döndürür: (kök, {urun_id: katalog satırı})."""
    from .agirliklar import urun_agirliklari
    from .katalog import (VARSAYILAN_GRUP, aktif_mi, ayarlari_oku, ilde_mi, katalog_oku, magaza_tablosu_oku,
                          market_gruplari_bul, urunleri_oku)
    ayar = ayarlari_oku(proje)
    tablo, _ = magaza_tablosu_oku(proje, ayar)
    market = market_gruplari_bul([u for u in urunleri_oku(proje, ayar) if aktif_mi(u)], tablo)
    urunler = {u["urun_id"]: u for u in urunleri_oku(proje, ayar) if aktif_mi(u) and ilde_mi(u, il)
               and (siklik is None or u["cekim_sikligi"] == siklik)}
    agirlik = urun_agirliklari(proje, il)
    gruplar = {g["grup"]: g for g in katalog_oku(proje / ayar["gruplar_dosyasi"])}
    anket_w = ayar["anket_kategorisi_agirliklari"]
    alt_w = ayar["alt_kategori_agirliklari"]

    kok = Dugum("GENEL", "genel")
    kat_d: dict[str, Dugum] = {}
    alt_d: dict[tuple[str, str], Dugum] = {}
    grup_d: dict[str, Dugum] = {}
    for uid, u in sorted(urunler.items()):
        w = float(agirlik.get(uid, 0))
        if w <= 0:
            continue
        g = gruplar[u["grup"]]
        kat, alt = g["anket_kategorisi"], g["alt_kategori"]
        if float(anket_w.get(kat, 0)) <= 0 or float((alt_w.get(kat) or {}).get(alt, 0)) <= 0:
            continue
        if kat not in kat_d:
            kat_d[kat] = kok.ekle(Dugum(kat, "anket_kategorisi", float(anket_w[kat])))
        if (kat, alt) not in alt_d:
            alt_d[(kat, alt)] = kat_d[kat].ekle(Dugum(alt, "alt_kategori", float(alt_w[kat][alt])))
        if u["grup"] not in grup_d:
            grup_d[u["grup"]] = alt_d[(kat, alt)].ekle(Dugum(u["grup"], "grup", float(g["agirlik"])))
        grup_d[u["grup"]].urunler[uid] = w
        if u["grup"] in market:
            pay = (tablo.get(u["grup"]) or tablo.get(VARSAYILAN_GRUP) or {}).get(u.get("magaza"), 0)
            grup_d[u["grup"]].paylar[uid] = (u.get("magaza"), float(pay))
    return kok, urunler


def fiyat_serileri(proje: Path, urunler: dict[str, dict], fiyat_alani: str, test_dahil: bool,
                   baz: str, tasima_acik: bool, tasima_siniri: int, satirlar: list | None = None) -> tuple[dict, list[str]]:
    """Veritabanından ürün başına haftalık birim fiyat serisi üretir.
    Döndürür: (seriler, haftalar)"""
    if satirlar is None:
        satirlar = _gecerli_gozlemler(proje)

    # 1) Ürünün kendi sıklığında (hafta ya da ay) bir dönem = bir fiyat
    secilen: dict[str, dict[str, dict]] = defaultdict(dict)
    for s in satirlar:
        u = urunler.get(s["urun_id"])
        if u is None or (s["tur"] == "test" and not test_dahil):
            continue
        fiyat = s[fiyat_alani] if s[fiyat_alani] is not None else s["normal_fiyat"]
        miktar = s["miktar"] or u["birim_miktar"]
        if fiyat is None or not miktar:
            continue
        tarih = date.fromisoformat(s["gozlem_tarihi"])
        aylik = u["cekim_sikligi"] == "aylik"
        donem = f"{tarih.year}-{tarih.month:02d}" if aylik else hafta_kodu(tarih)
        kayit = {"p": float(Decimal(str(fiyat)) / Decimal(str(miktar))), "baz": s["veri_kaynagi"] == "baz",
                 "sira": (s["gozlem_tarihi"], s["gozlem_id"])}
        eski = secilen[s["urun_id"]].get(donem)
        if eski is None:
            secilen[s["urun_id"]][donem] = kayit
            continue
        baz_donemi = (donem == baz) if not aylik else (donem == hafta_ayi(baz))
        if baz_donemi:   # baz döneminde katalogdaki baz fiyat öncelikli
            if kayit["baz"] and not eski["baz"]:
                secilen[s["urun_id"]][donem] = kayit
            elif kayit["baz"] == eski["baz"] and kayit["sira"] > eski["sira"]:
                secilen[s["urun_id"]][donem] = kayit
        elif (eski["baz"] and not kayit["baz"]) or (kayit["baz"] == eski["baz"] and kayit["sira"] > eski["sira"]):
            secilen[s["urun_id"]][donem] = kayit

    # 2) Hafta listesi: baz haftasından en son gözlem haftasına
    son = baz
    for uid, donemler in secilen.items():
        for donem in donemler:
            h = donem if "-W" in donem else hafta_kodu(date.fromisoformat(donem + "-01"))
            son = max(son, h)
    haftalar = hafta_listesi(baz, son)

    # 3) Haftalık seriye çevir + taşıma
    seriler: dict[str, dict[str, tuple[float, bool]]] = {}
    for uid, donemler in secilen.items():
        aylik = urunler[uid]["cekim_sikligi"] == "aylik"
        seri, son_fiyat, son_donem_no = {}, None, None
        for no, h in enumerate(haftalar):
            anahtar = hafta_ayi(h) if aylik else h
            if anahtar in donemler:
                seri[h] = (donemler[anahtar]["p"], False)
                son_fiyat, son_donem_no = donemler[anahtar]["p"], (anahtar if aylik else no)
            elif tasima_acik and son_fiyat is not None:
                # son gözlemden bu yana kaç dönem geçti (aylık ürünlerde ay, haftalıklarda hafta)
                fark = _ay_farki(son_donem_no, anahtar) if aylik else no - son_donem_no
                if fark <= tasima_siniri:
                    seri[h] = (son_fiyat, True)
        if seri:
            seriler[uid] = seri
    return seriler, haftalar


def gec_katilanlari_ertele(seriler: dict[str, dict[str, tuple[float, bool]]]) -> dict:
    """Ayın ilk iki haftasından sonra katılan ürünü o ayın hesabından çıkarır: ayın son haftasından
    önceki fiyatları kullanılmaz, son haftanın fiyatı başlangıç olur.

    Neden: katılan grup üst düğümün O HAFTAKİ düzeyinden başlar. O hafta geçici indirim varsa grup, indirim
    bittikten sonra da düşük düzeyde kalır ve ayın değişimini olduğundan aşağı gösterir.
    İzlenmesi bütünüyle ay ortasından sonra başlayan ilde (önceki ürünü yok) uygulanmaz."""
    ilkler = {u: min(s) for u, s in seriler.items() if s}
    if not ilkler:
        return seriler
    il_ilk, sonuc = min(ilkler.values()), {}
    for u, s in seriler.items():
        aydakiler = ayin_haftalari(hafta_ayi(ilkler[u])) if s else []
        if ilkler.get(u) in aydakiler[2:-1] and il_ilk < aydakiler[2]:
            s = {h: v for h, v in s.items() if h >= aydakiler[-1]}
        if s:
            sonuc[u] = s
    return sonuc


def _gecerli_gozlemler(proje: Path) -> list:
    from sqlalchemy import select
    from . import veritabani as vt
    from .katalog import ayarlari_oku
    ayar = ayarlari_oku(proje)
    g, c, k = vt.fiyat_gozlemleri, vt.sayfa_cekimleri, vt.calismalar
    with vt.proje_motoru(proje, ayar).connect() as bag:
        return bag.execute(
            select(g, k.c.tur).join(c, g.c.cekim_id == c.c.cekim_id, isouter=True)
            .join(k, c.c.calisma_id == k.c.calisma_id, isouter=True)
            .where((g.c.gecersiz == 0) & (g.c.durum == "gecerli"))).mappings().all()


def aylik_seriler(satirlar: list, urunler: dict[str, dict], fiyat_alani: str, test_dahil: bool, baz_ay: str,
                  ay_ici: set[str], tasima_acik: bool = False, tasima_siniri: int = 3
                  ) -> tuple[dict, dict, list[str]]:
    """Aylık ürünlerin ay başına birim fiyat serisi (bkz. modül notu, madde 8).
    ay_ici: ayın ilk ve son haftasında toplanan ürünler (bağ = son ÷ ilk; ayda iki ayrı haftada
    gözlem yoksa o ay fiyatı yok sayılır). Döndürür: (seriler, oranlar, aylar)."""
    kayitlar: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for s in satirlar:
        u = urunler.get(s["urun_id"])
        if u is None or (s["tur"] == "test" and not test_dahil):
            continue
        fiyat = s[fiyat_alani] if s[fiyat_alani] is not None else s["normal_fiyat"]
        miktar = s["miktar"] or u["birim_miktar"]
        if fiyat is None or not miktar or float(fiyat) <= 0:
            continue
        tarih = date.fromisoformat(s["gozlem_tarihi"])
        kayitlar[s["urun_id"]][f"{tarih.year}-{tarih.month:02d}"].append(
            {"p": float(Decimal(str(fiyat)) / Decimal(str(miktar))), "baz": s["veri_kaynagi"] == "baz",
             "sira": (s["gozlem_tarihi"], s["gozlem_id"]), "hafta": hafta_kodu(tarih)})

    seriler: dict[str, dict[str, tuple[float, bool]]] = defaultdict(dict)
    oranlar: dict[str, dict[str, float]] = defaultdict(dict)
    son_ay = baz_ay
    for uid, aylar in kayitlar.items():
        for ay in sorted(aylar):
            if ay < baz_ay:
                continue
            son_ay = max(son_ay, ay)
            ks = aylar[ay]
            if ay == baz_ay:      # baz ayında katalogdaki baz fiyat öncelikli, yoksa son gözlem
                seriler[uid][ay] = (max(ks, key=lambda k: (k["baz"], k["sira"]))["p"], False)
                continue
            gercek = [k for k in ks if not k["baz"]] or ks
            if uid not in ay_ici:
                seriler[uid][ay] = (max(gercek, key=lambda k: k["sira"])["p"], False)
                continue
            # Ay içi: ilk ve son haftanın fiyatı (aynı haftada baz + elle giriş varsa elle giriş)
            hafta_fiyati = {}
            for k in sorted(ks, key=lambda k: (not k["baz"], k["sira"])):
                hafta_fiyati[k["hafta"]] = k["p"]
            haftalar_ = sorted(hafta_fiyati)
            ilk, son = hafta_fiyati[haftalar_[0]], hafta_fiyati[haftalar_[-1]]
            if not seriler[uid]:
                # Ürünün ilk gözlemi başlangıç fiyatıdır: bir önceki aya yazılır (baz ayından önce değilse),
                # böylece ilk ayın kendi içindeki değişimi de hesaba girer.
                onceki_ay = _ay_ekle(ay, -1)
                if onceki_ay >= baz_ay:
                    seriler[uid][onceki_ay] = (ilk, False)
            if len(haftalar_) > 1:
                seriler[uid][ay], oranlar[uid][ay] = (son, False), son / ilk

    aylar = ay_listesi(baz_ay, son_ay)
    if tasima_acik:       # ay içi olmayan ürünlerde son fiyat en fazla N ay taşınır
        for uid, seri in seriler.items():
            if uid in ay_ici:
                continue
            son_fiyat, son_no = None, None
            for no, ay in enumerate(aylar):
                if ay in seri and not seri[ay][1]:
                    son_fiyat, son_no = seri[ay][0], no
                elif son_fiyat is not None and no - son_no <= tasima_siniri:
                    seri[ay] = (son_fiyat, True)
    return dict(seriler), dict(oranlar), aylar


def _ay_farki(a: str, b: str) -> int:
    ya, ma = map(int, a.split("-"))
    yb, mb = map(int, b.split("-"))
    return (yb - ya) * 12 + (mb - ma)


# ---------------------------------------------------------------------------
# Çalıştırma, kayıt ve rapor
# ---------------------------------------------------------------------------
def calistir(proje: Path, test_dahil: bool = False, fiyat_alani: str | None = None,
             kaydet: bool = True) -> dict:
    from sqlalchemy import func, insert, select
    from . import veritabani as vt
    from .katalog import TUM_ILLER, aktif_mi, ayarlari_oku, il_adi, iller, urunleri_oku
    ayar = ayarlari_oku(proje)
    e = ayar.get("endeks") or {}
    baz = e.get("baz_donem", "2026-W48")
    alan = fiyat_alani or e.get("endekste_kullanilan_fiyat", "raf_fiyati")
    tas = e.get("tasima") or {}

    tahmin_siniri = int(e.get("eksik_fiyat_tahmini_en_fazla_hafta", 3))
    il_agirlik = {il: v["agirlik"] for il, v in iller(ayar).items()}
    gozlemler = _gecerli_gozlemler(proje)
    tum_urunler = {u["urun_id"]: u for u in urunleri_oku(proje, ayar) if aktif_mi(u)}

    # --- Haftalık endeks: yalnız haftalık ürünler. Her ilin kendi ağacı (ürünü olmayan il hesaplanmaz)
    koklar: dict[str, Dugum] = {}
    for il in iller(ayar):
        kok_il, _ = agac_kur(proje, il, "haftalik")
        if kok_il.cocuklar:
            koklar[il] = kok_il
    urunler = {uid: u for uid, u in tum_urunler.items() if u["cekim_sikligi"] != "aylik"}
    seriler, haftalar = fiyat_serileri(proje, urunler, alan, test_dahil, baz,
                                       bool(tas.get("acik", True)), int(tas.get("en_fazla_ardisik_donem", 3)),
                                       satirlar=gozlemler)
    uyarilar = []
    for il, kok_il in koklar.items():
        ilin = {u for d in kok_il.tum() for u in d.urunler}
        uyarilar += [f"{il_adi(ayar, il)}: {m}" for m in
                     hesapla(kok_il, gec_katilanlari_ertele({u: s for u, s in seriler.items() if u in ilin}),
                             haftalar, baz, tahmin_siniri)]
    birlesik = illeri_birlestir(koklar, il_agirlik, haftalar)
    surum = f"{YONTEM_SURUMU}|{alan}|test_dahil={int(test_dahil)}"

    # --- Aylık endeks: aylık ürünler, dönem = ay
    baz_ay = hafta_ayi(baz)
    ay_ici_kat = set(e.get("ay_ici_kategoriler") or [])
    a_urunler = {uid: u for uid, u in tum_urunler.items() if u["cekim_sikligi"] == "aylik"}
    a_seriler, a_oranlar, aylar = aylik_seriler(
        gozlemler, a_urunler, alan, test_dahil, baz_ay,
        {uid for uid, u in a_urunler.items() if u["anket_kategorisi"] in ay_ici_kat},
        bool(tas.get("acik", True)), int(tas.get("en_fazla_ardisik_donem", 3)))
    a_koklar: dict[str, Dugum] = {}
    for il in iller(ayar):
        kok_il, _ = agac_kur(proje, il, "aylik")
        if kok_il.cocuklar:
            a_koklar[il] = kok_il
            ilin = {u for d in kok_il.tum() for u in d.urunler}
            uyarilar += [f"{il_adi(ayar, il)} (aylık): {m}" for m in
                         hesapla(kok_il, {u: s for u, s in a_seriler.items() if u in ilin}, aylar, baz_ay,
                                 tahmin_siniri, oranlar=a_oranlar)]
    a_birlesik = illeri_birlestir(a_koklar, il_agirlik, aylar) if a_koklar else None

    # Satırlar: her il × düğüm × hafta ("tum" = tüm iller birlikte, en sonda)
    satirlar, aylik_satirlar = [], []
    for il, kok_il in [*koklar.items(), (TUM_ILLER, birlesik)]:
        for d in kok_il.tum():
            onceki = None
            for h in haftalar:
                v = d.deger.get(h)
                if v is not None:
                    kullanilan, tasinan = d.sayac.get(h, (None, None))
                    satirlar.append({"il": il, "seviye": d.seviye, "kod": d.kod, "ust": d.ust.kod if d.ust else "",
                                     "donem": h, "endeks": round(v, 4), "durum": d.durum.get(h),
                                     "haftalik_degisim_yuzde": round(degisim(v, onceki), 2) if onceki else None,
                                     "kullanilan_urun": kullanilan, "tasinan_urun": tasinan,
                                     "tahmin_edilen_urun": d.tahmin_sayisi.get(h) if d.seviye == "grup" else None})
                onceki = v
            ort = aylik_ortalamalar(d)
            for ay, v in ort.items():
                aylik_satirlar.append({"il": il, "seviye": d.seviye, "kod": d.kod, "ay": ay,
                                       "ortalama_endeks": round(v, 4),
                                       "aylik_degisim_yuzde": _yuvarla(degisim(v, ort.get(_ay_ekle(ay, -1)))),
                                       "yillik_degisim_yuzde": _yuvarla(degisim(v, ort.get(_ay_ekle(ay, -12))))})

    aylik_endeks = []
    for il, kok_il in [*a_koklar.items(), *([(TUM_ILLER, a_birlesik)] if a_birlesik else [])]:
        for d in kok_il.tum():
            onceki = None
            for ay in aylar:
                v = d.deger.get(ay)
                if v is not None:
                    kullanilan, tasinan = d.sayac.get(ay, (None, None))
                    aylik_endeks.append({"il": il, "seviye": d.seviye, "kod": d.kod, "ust": d.ust.kod if d.ust else "",
                                         "donem": ay, "endeks": round(v, 4), "durum": d.durum.get(ay),
                                         "aylik_degisim_yuzde": round(degisim(v, onceki), 2) if onceki else None,
                                         "kullanilan_urun": kullanilan, "tasinan_urun": tasinan,
                                         "tahmin_edilen_urun": d.tahmin_sayisi.get(ay) if d.seviye == "grup" else None})
                onceki = v

    sonuc = {"haftalar": haftalar, "satirlar": satirlar, "aylik": aylik_satirlar, "uyarilar": uyarilar,
             "koklar": koklar, "birlesik": birlesik, "surum": surum, "seriler": seriler, "urunler": urunler,
             "aylar": aylar, "aylik_endeks": aylik_endeks, "aylik_koklar": a_koklar}
    if not kaydet:
        return sonuc

    motor = vt.proje_motoru(proje, ayar)
    zaman = vt.simdi()
    with motor.begin() as bag:
        hid = (bag.execute(select(func.max(vt.endeks_degerleri.c.hesaplama_id))).scalar() or 0) + 1
        # Toplu yazım: uzak veritabanında (Supabase) her satır ayrı gidiş-dönüş olmasın
        kayitlar = [dict(hesaplama_id=hid, il=s["il"], seviye=s["seviye"], kod=s["kod"], donem=s["donem"], endeks=s["endeks"],
                         gozlem_sayisi=s["kullanilan_urun"], tasinan_sayisi=s["tasinan_urun"],
                         hesaplama_zamani=zaman, yontem_surumu=surum, durum=s["durum"])
                    for s in [*satirlar, *aylik_endeks]]   # aylık endeksin dönemi ay: "2026-12"
        for i in range(0, len(kayitlar), 1000):
            bag.execute(insert(vt.endeks_degerleri), kayitlar[i:i + 1000])
    rapor = proje / ayar["klasorler"]["raporlar"]
    if _bulut():          # internetteki kopyada proje klasörü salt okunur: raporlar geçici klasöre
        import tempfile
        rapor = Path(tempfile.gettempdir()) / "enflasyon_raporlar"
    rapor.mkdir(parents=True, exist_ok=True)
    ek = "_liste" if alan == "normal_fiyat" else ""
    _csv(rapor / f"endeks_{hid}{ek}_haftalik.csv", satirlar)
    _csv(rapor / f"endeks_{hid}{ek}_aylik.csv", aylik_satirlar)
    _csv(rapor / f"endeks_{hid}{ek}_aylik_endeks.csv", aylik_endeks)
    _csv(rapor / f"endeks_{hid}{ek}_grup_ortalama_fiyat.csv",
         grup_ortalama_fiyatlari(proje, koklar, seriler, urunler, haftalar))
    sonuc["hesaplama_id"] = hid
    sonuc["rapor_klasoru"] = rapor
    return sonuc


def grup_ortalama_fiyatlari(proje: Path, koklar: dict[str, Dugum], seriler: dict, urunler: dict,
                            haftalar: list[str]) -> list[dict]:
    """Ürün düzeyi çıktı: her ilde, grup içinde mağaza ağırlıklı ortalama birim fiyat (TL/kg, TL/L, TL/adet …).
    Bilgi amaçlıdır; endeks fiyat DÜZEYİNDEN değil fiyat ORANLARINDAN hesaplanır.
    koklar: {il: kök} (endeks.calistir çıktısındaki "koklar")."""
    from .birimler import BIRIM_DONUSUM
    sonuc = []
    for il, g in ((il, d) for il, kok in koklar.items() for d in kok.tum() if d.seviye == "grup"):
        for h in haftalar:
            pay = payda = 0.0
            etiket, adet = None, 0
            for uid, w in g.urunler.items():
                if h in seriler.get(uid, {}):
                    carpan, etiket = BIRIM_DONUSUM[urunler[uid]["birim_turu"]]
                    pay += w * seriler[uid][h][0] * float(carpan)
                    payda += w
                    adet += 1
            if payda:
                sonuc.append({"il": il, "grup": g.kod, "donem": h, "ortalama_birim_fiyat": round(pay / payda, 2),
                              "birim": etiket, "urun_sayisi": adet})
    return sonuc


def _bulut() -> bool:
    import os
    return (os.environ.get("ENFLASYON_BULUT") or "").strip().lower() in ("1", "evet", "true", "yes")


def _yuvarla(x):
    return round(x, 2) if x is not None else None


def _csv(yol: Path, satirlar: list[dict]) -> None:
    if not satirlar:
        return
    with yol.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(satirlar[0].keys()))
        w.writeheader()
        w.writerows(satirlar)
