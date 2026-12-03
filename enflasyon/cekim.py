"""
Çekim çalıştırıcısı: katalogu okur, ürünleri SAYFALARA göre gruplar, her
sayfayı ilgili adaptörle BİR KEZ ziyaret eder, ham veriyi kaydeder,
eşleştirme yapar ve sonuçları veritabanına yazar.

Akış:
    katalog -> sayfalar (aynı URL'deki ürünler bir arada)
            -> adaptör.sayfa_cek()  (bekleme süresiyle, kibarca)
            -> veri/ham/<tarih>/<kaynak>.json  (sonradan yeniden işleme için)
            -> eşleştirme -> fiyat_gozlemleri + uyarilar
"""
from __future__ import annotations

import csv
import json
import logging
import random
import subprocess
import time
from collections import OrderedDict, deque
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import insert, select, update

from . import veritabani as vt
from .birimler import birim_fiyat, metinden_miktarlar
from .eslestirme import EslesmeSonucu, Eslestirici
from .katalog import aktif_mi, ayarlari_oku, kaynak_kimligi, kontrol_et, sayfa_adresi, urunleri_oku
from .kaynaklar import adaptorleri_bul
from .kaynaklar.temel import MenuOgesi, Sayfa, SayfaDurumu, SayfaSonucu

log = logging.getLogger(__name__)

# Sayfa düzeyindeki durum -> o sayfadaki ürünlerin gözlem durumu
_SAYFA_TO_URUN = {
    SayfaDurumu.KAPALI: "kapali",
    SayfaDurumu.ENGELLENDI: "engellendi",
    SayfaDurumu.SAYFA_YOK: "bulunamadi",
    SayfaDurumu.HATA: "hata",
}


def _kod_surumu(proje: Path) -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=proje,
                              capture_output=True, text=True, timeout=5).stdout.strip() or None
    except Exception:
        return None


def sayfalari_olustur(urunler: list[dict]) -> "OrderedDict[str, tuple[Sayfa, list[dict]]]":
    """Ürünleri kaynak (sayfa) kimliğine göre gruplar."""
    sayfalar: OrderedDict[str, tuple[Sayfa, list[dict]]] = OrderedDict()
    for u in urunler:
        kid = kaynak_kimligi(u)
        if kid not in sayfalar:
            sayfalar[kid] = (Sayfa(kid, u["platform"], sayfa_adresi(u["kaynak_url"]),
                                   u.get("sube_kodu") or None), [])
        sayfalar[kid][1].append(u)
    return sayfalar


def onceki_sayfa_bilgisi(klasor: Path, kaynak_id: str) -> dict | None:
    """Aynı kaynağın en son kaydedilmiş ham dosyasındaki sayfa bilgisi (mağaza no vb.)."""
    dosyalar = sorted(klasor.glob(f"*/{kaynak_id}__*.json"))
    if not dosyalar:
        return None
    try:
        return json.loads(dosyalar[-1].read_text(encoding="utf-8")).get("sayfa_bilgisi")
    except (OSError, ValueError):
        return None


def ham_kaydet(klasor: Path, sayfa: Sayfa, sonuc: SayfaSonucu, zaman: str) -> Path:
    """Sayfada bulunan TÜM ürünleri tarihli klasöre JSON olarak yazar."""
    gun = zaman[:10]
    hedef = klasor / gun
    hedef.mkdir(parents=True, exist_ok=True)
    dosya = hedef / f"{sayfa.kaynak_id}__{zaman[11:19].replace(':', '')}.json"
    veri = {
        "kaynak_id": sayfa.kaynak_id, "platform": sayfa.platform, "url": sayfa.url, "zaman": zaman,
        "durum": sonuc.durum.value, "yontem": sonuc.yontem, "http_kodu": sonuc.http_kodu,
        "hata_mesaji": sonuc.hata_mesaji, "notlar": sonuc.notlar, "sayfa_bilgisi": sonuc.sayfa_bilgisi,
        "ogeler": [o.sozluk() for o in sonuc.ogeler],
    }
    dosya.write_text(json.dumps(veri, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return dosya


def gozlem_olustur(urun: dict, sayfa: Sayfa, sonuc: SayfaSonucu, es: EslesmeSonucu | None,
                   tarih: date) -> dict:
    """Bir ürün için fiyat_gozlemleri satırı hazırlar (henüz yazmaz)."""
    g = {
        "urun_id": urun["urun_id"], "gozlem_tarihi": tarih.isoformat(),
        "donem": vt.donem(tarih, urun["cekim_sikligi"]), "veri_kaynagi": "otomatik",
        "kaynak_url": urun.get("kaynak_url"), "kayit_zamani": vt.simdi(), "indirimli": 0,
        "birim": urun["birim_turu"],
    }
    if sonuc.durum != SayfaDurumu.BASARILI or es is None:
        g["durum"] = _SAYFA_TO_URUN.get(sonuc.durum, "hata")
        g["notlar"] = sonuc.hata_mesaji or sonuc.notlar
        return g

    g["durum"] = es.durum
    g["eslesme_skoru"] = es.skor
    notlar = [es.aciklama] if es.aciklama else []
    if es.oge is None:
        notlar.append("en yakın adaylar: " + "; ".join(f"{a[1]} ({a[0]}, {a[2]} TL)" for a in es.adaylar))
        g["notlar"] = " ".join(notlar)
        return g

    o: MenuOgesi = es.oge
    g["bulunan_ad"] = o.ad
    g["bulunan_bolum"] = o.bolum
    # Fiyatlar: normal = üstü çizili varsa o, yoksa görünen fiyat
    normal = o.eski_fiyat if o.eski_fiyat is not None else o.fiyat
    g["raf_fiyati"] = o.fiyat
    g["normal_fiyat"] = normal
    g["indirimli"] = 1 if (o.eski_fiyat is not None and o.fiyat is not None and o.fiyat < o.eski_fiyat) else 0
    # Boy: Yemeksepeti menüde yalnızca "başlangıç" fiyatını gösteriyor (en küçük/varsayılan boy)
    if o.fiyat_baslangic:
        g["secilen_secenek"] = "başlangıç fiyatı (varsayılan boy)"
    # Miktar: menü adında katalogla aynı birimde gramaj varsa onu, yoksa katalogdakini kullan
    menudeki = [m for m, b in metinden_miktarlar(o.ad) if b == urun["birim_turu"]]
    if menudeki and urun["birim_turu"] in ("g", "ml"):
        g["miktar"], g["miktar_kaynagi"] = menudeki[0], "sayfa"
    else:
        g["miktar"], g["miktar_kaynagi"] = Decimal(urun["birim_miktar"]), "katalog"
    # Not: Ürün değiştiyse (urun_degisti) birim fiyatı yine de hesaplayıp saklarız
    # (bilgi için), ama durum 'gecerli' olmadığı için endekse girmez.
    g["birim_fiyat"], g["birim_fiyat_birimi"] = birim_fiyat(normal, g["miktar"], urun["birim_turu"])
    if g["indirimli"]:
        g["indirimli_birim_fiyat"], _ = birim_fiyat(o.fiyat, g["miktar"], urun["birim_turu"])
    if sonuc.notlar:
        notlar.append(sonuc.notlar)
    g["notlar"] = " ".join(notlar) or None
    return g


ENDEKS_FIYAT_ALANLARI = ("raf_fiyati", "normal_fiyat")


def fiyat_degisimi(yeni: dict, onceki: dict | None, alan: str) -> Decimal | None:
    """Önceki geçerli gözleme göre yüzde değişim; endekste kullanılan fiyat
    alanıyla (ayarlar.yaml -> endeks.endekste_kullanilan_fiyat) hesaplanır."""
    if not onceki or yeni.get(alan) is None or not onceki.get(alan):
        return None
    return (Decimal(str(yeni[alan])) / Decimal(str(onceki[alan])) - 1) * 100


def _uyari(bag, tur: str, mesaj: str, urun_id=None, gozlem_id=None, cekim_id=None):
    bag.execute(insert(vt.uyarilar).values(tur=tur, mesaj=mesaj, urun_id=urun_id, gozlem_id=gozlem_id,
                                           cekim_id=cekim_id, olusturma=vt.simdi(), cozuldu=0))


_DURUM_UYARI = {
    "kontrol_edilmeli": "dusuk_eslesme",
    "bulunamadi": "bulunamadi",
    "urun_degisti": "urun_degisti",
    "kapali": "kapali",
    "engellendi": "engellendi",
}


def calistir(proje: Path, platform: str | None = None, sadece: list[str] | None = None,
             sinir: int | None = None, siklik: str | None = None, tur: str = "haftalik",
             gorunur: bool | None = None) -> list[dict]:
    """Çekimi çalıştırır, özet satırlarını döndürür.

    platform : yalnızca bu platformu çek (ör. 'yemeksepeti')
    sadece   : yalnızca bu şube kodlarını / kaynak kimliklerini çek (ör. ['mdh3', 'aqfc'])
    sinir    : en fazla bu kadar sayfa çek (test için)
    siklik   : 'haftalik' / 'aylik' — yalnızca bu sıklıktaki ürünler
    """
    ayar = ayarlari_oku(proje)
    if gorunur is not None:
        ayar.setdefault("cekim", {})["tarayici_gorunur"] = gorunur

    # 0) Yönetim ekranında (internette de) onaylanan eşleşmelerin menü adlarını kataloğa işle
    from .yonetim import bekleyen_onaylari_kataloga_isle, bulut_modu
    if not bulut_modu(proje):
        try:
            for m in bekleyen_onaylari_kataloga_isle(proje):
                log.info("onay kataloğa işlendi: %s", m)
        except Exception:  # onay işlenemese de çekim sürsün
            log.exception("onaylanan eşleşmeler kataloğa işlenemedi")

    # 1) Katalog kontrolü: HATA varsa çekim yapılmaz
    bulgular = kontrol_et(proje, sessiz=True)
    hatalar = [b for b in bulgular if b.seviye == "HATA"]
    if hatalar:
        for b in hatalar:
            log.error(str(b))
        raise SystemExit("Katalogda hata var; önce `python -m enflasyon kontrol` çıktısını düzeltin.")

    katalog = urunleri_oku(proje, ayar)
    motor = vt.proje_motoru(proje, ayar)
    for m in vt.katalogu_esitle(motor, katalog):
        log.warning(m)
    n_baz = vt.baz_fiyatlari_yukle(motor, katalog)
    if n_baz:
        log.info("%d baz fiyat yüklendi", n_baz)

    # 2) Çekilecek ürünler ve sayfalar
    adaptor_siniflari = adaptorleri_bul()
    secili = [u for u in katalog if aktif_mi(u) and u["platform"] != "manuel"
              and (u.get("veri_girisi") or "otomatik") != "manuel"
              and (platform is None or u["platform"] == platform)
              and (siklik is None or u["cekim_sikligi"] == siklik)]
    sayfalar = sayfalari_olustur(secili)
    if sadece:
        sayfalar = OrderedDict((k, v) for k, v in sayfalar.items()
                               if k in sadece or (v[0].sube_kodu or "") in sadece)
    if sinir:
        sayfalar = OrderedDict(list(sayfalar.items())[:sinir])
    log.info("%d sayfa, %d ürün çekilecek", len(sayfalar), sum(len(v[1]) for v in sayfalar.values()))

    ham_klasor = proje / ayar["klasorler"]["ham_veri"]
    cekim_ayari = ayar.get("cekim", {})
    bekleme = cekim_ayari.get("istekler_arasi_bekleme_sn", [8, 15])
    esik = Decimal(str(ayar.get("uyari", {}).get("buyuk_fiyat_degisimi_yuzde", 40)))
    fiyat_alani = ayar.get("endeks", {}).get("endekste_kullanilan_fiyat", "raf_fiyati")
    if fiyat_alani not in ENDEKS_FIYAT_ALANLARI:
        raise SystemExit(f"ayarlar.yaml: endekste_kullanilan_fiyat {ENDEKS_FIYAT_ALANLARI} değerlerinden biri olmalı")
    eslestirici = Eslestirici(ayar)
    adaptorler = {}
    engellenen_platformlar: set[str] = set()
    ozet: list[dict] = []
    bugun = date.today()

    with motor.begin() as bag:
        calisma_id = bag.execute(insert(vt.calismalar).values(
            baslangic=vt.simdi(), tur=tur, kod_surumu=_kod_surumu(proje),
            ayarlar_ozeti=json.dumps({"eslestirme": ayar.get("eslestirme"), "platform": platform,
                                      "sadece": sadece, "sinir": sinir}, ensure_ascii=False)
        )).inserted_primary_key[0]

    # Kibar çekim: her site için ayrı bekleme. Sayfalar platform kuyruklarına ayrılır;
    # her adımda "bir sonraki isteğe en erken hazır olan" siteden sayfa çekilir. Böylece
    # Yemeksepeti'ne yine 45-90 sn'de bir istek gider ama aradaki sürede Migros/ŞOK çekilir.
    kuyruklar: OrderedDict[str, deque] = OrderedDict()
    for kid, v in sayfalar.items():
        kuyruklar.setdefault(v[0].platform, deque()).append((kid, v))
    hazir_zamani = {p: 0.0 for p in kuyruklar}  # time.monotonic() cinsinden

    def sirayla():
        while any(kuyruklar.values()):
            p = min((p for p, q in kuyruklar.items() if q), key=lambda p: hazir_zamani[p])
            yield kuyruklar[p].popleft()

    for sira, (kid, (sayfa, sayfa_urunleri)) in enumerate(sirayla()):
        # 3) Sayfayı çek (ya da platform engellendiyse atla)
        if sayfa.platform in engellenen_platformlar:
            sonuc = SayfaSonucu(SayfaDurumu.ENGELLENDI, "atlandi",
                                hata_mesaji="bu çalışmada platform daha önce engelledi; siteyi zorlamamak için atlandı")
        elif sayfa.platform not in adaptor_siniflari:
            sonuc = SayfaSonucu(SayfaDurumu.HATA, "yok", hata_mesaji=f"'{sayfa.platform}' için adaptör henüz yazılmadı")
        else:
            bekle = hazir_zamani[sayfa.platform] - time.monotonic()
            if bekle > 0:
                time.sleep(bekle)  # kibar scraping: aynı siteye art arda istek atma
            adaptor = adaptorler.setdefault(sayfa.platform, adaptor_siniflari[sayfa.platform](ayar))
            log.info("[%d/%d] %s çekiliyor: %s", sira + 1, len(sayfalar), kid, sayfa.url)
            try:
                sonuc = adaptor.sayfa_cek(sayfa)
            except Exception as e:  # adaptör hatası programı durdurmasın
                log.exception("%s: beklenmeyen hata", kid)
                sonuc = SayfaSonucu(SayfaDurumu.HATA, "?", hata_mesaji=f"beklenmeyen hata: {e}")
            hazir_zamani[sayfa.platform] = time.monotonic() + random.uniform(*bekleme)
            if (sonuc.hata_mesaji or "").startswith("bağlantı hatası"):
                ek = cekim_ayari.get("baglanti_kesilince_ek_bekleme_sn", 300)
                log.warning("%s: bağlantı kesildi (engelleme habercisi olabilir); %s'e %d sn istek atılmayacak",
                            kid, sayfa.platform, ek)
                hazir_zamani[sayfa.platform] = time.monotonic() + ek
            if sonuc.durum == SayfaDurumu.ENGELLENDI and cekim_ayari.get("engellenince_platformu_durdur", True):
                engellenen_platformlar.add(sayfa.platform)
                log.error("%s ENGELLENDİ. %s platformunun kalan sayfaları bu çalışmada atlanacak.", kid, sayfa.platform)
        log.info("   -> %s (%s), %d menü öğesi %s", sonuc.durum.value, sonuc.yontem, len(sonuc.ogeler),
                 sonuc.notlar or sonuc.hata_mesaji or "")

        zaman = vt.simdi()
        onceki_bilgi = onceki_sayfa_bilgisi(ham_klasor, kid)
        ham_yol = ham_kaydet(ham_klasor, sayfa, sonuc, zaman) if sonuc.yontem != "atlandi" else None

        # 4) Veritabanına yaz
        with motor.begin() as bag:
            cekim_id = bag.execute(insert(vt.sayfa_cekimleri).values(
                calisma_id=calisma_id, kaynak_id=kid, zaman=zaman, durum=sonuc.durum.value,
                yontem=sonuc.yontem, http_kodu=sonuc.http_kodu, menu_oge_sayisi=len(sonuc.ogeler),
                ham_dosya=str(ham_yol.relative_to(proje)) if ham_yol else None,
                hata_mesaji=sonuc.hata_mesaji)).inserted_primary_key[0]
            if sonuc.durum in (SayfaDurumu.KAPALI, SayfaDurumu.ENGELLENDI, SayfaDurumu.HATA):
                _uyari(bag, sonuc.durum.value if sonuc.durum != SayfaDurumu.HATA else "sayfa_hatasi",
                       f"{kid}: {sonuc.hata_mesaji or sonuc.notlar or sonuc.durum.value}", cekim_id=cekim_id)
            # Fiyatın alındığı mağaza değişti mi? (ör. Migros varsayılan teslimat mağazası)
            yeni_magaza = (sonuc.sayfa_bilgisi or {}).get("magaza_id")
            eski_magaza = (onceki_bilgi or {}).get("magaza_id")
            if yeni_magaza and eski_magaza and yeni_magaza != eski_magaza:
                _uyari(bag, "magaza_degisti", f"{kid}: fiyatlar artık farklı bir mağazadan geliyor "
                       f"({eski_magaza} -> {yeni_magaza}); fiyat farkı mağaza değişikliğinden olabilir",
                       cekim_id=cekim_id)

            for urun in sayfa_urunleri:
                es = eslestirici.eslestir(urun, sonuc.ogeler) if sonuc.durum == SayfaDurumu.BASARILI else None
                g = gozlem_olustur(urun, sayfa, sonuc, es, bugun)
                g["cekim_id"] = cekim_id
                onceki = vt.son_gecerli_gozlem(bag, urun["urun_id"])
                degisim = fiyat_degisimi(g, onceki, fiyat_alani)
                if degisim is not None:
                    if g["durum"] == "gecerli" and abs(degisim) > esik:
                        g["durum"] = "kontrol_edilmeli"
                        g["notlar"] = (g.get("notlar") or "") + f" önceki geçerli fiyata göre %{degisim:.1f} değişim;"
                gid = bag.execute(insert(vt.fiyat_gozlemleri).values(**g)).inserted_primary_key[0]
                buyuk = degisim is not None and abs(degisim) > esik
                uyari_turu = _DURUM_UYARI.get(g["durum"])
                # Eşleşme iyi ama yalnızca fiyat sıçradığı için kontrol_edilmeli olduysa
                # "düşük eşleşme" uyarısı verme; aşağıda "büyük fiyat değişimi" verilecek.
                if uyari_turu == "dusuk_eslesme" and buyuk and (g.get("eslesme_skoru") or 0) >= eslestirici.kabul:
                    uyari_turu = None
                if uyari_turu:
                    _uyari(bag, uyari_turu,
                           f"{urun['urun_id']}: {g['durum']} — {g.get('notlar') or ''}".strip(),
                           urun_id=urun["urun_id"], gozlem_id=gid, cekim_id=cekim_id)
                if buyuk:
                    _uyari(bag, "buyuk_fiyat_degisimi", f"{urun['urun_id']}: %{degisim:.1f}",
                           urun_id=urun["urun_id"], gozlem_id=gid, cekim_id=cekim_id)
                ozet.append({
                    "urun_id": urun["urun_id"], "durum": g["durum"], "aranan": urun.get("menu_adi"),
                    "bulunan_ad": g.get("bulunan_ad"), "bolum": g.get("bulunan_bolum"),
                    "skor": g.get("eslesme_skoru"), "endeks_fiyati": g.get(fiyat_alani),
                    "normal_fiyat": g.get("normal_fiyat"),
                    "raf_fiyati": g.get("raf_fiyati"), "indirimli": g.get("indirimli"),
                    "onceki_fiyat": onceki[fiyat_alani] if onceki else None,
                    "degisim_yuzde": round(degisim, 1) if degisim is not None else None,
                    "secenek": g.get("secilen_secenek"), "notlar": g.get("notlar"),
                })

    for a in adaptorler.values():
        a.kapat()
    with motor.begin() as bag:
        bag.execute(update(vt.calismalar).where(vt.calismalar.c.calisma_id == calisma_id)
                    .values(bitis=vt.simdi()))

    # 5) Özet CSV
    rapor_klasor = proje / ayar["klasorler"]["raporlar"]
    rapor_klasor.mkdir(parents=True, exist_ok=True)
    rapor = rapor_klasor / f"cekim_{calisma_id}_{bugun.isoformat()}.csv"
    if ozet:
        with rapor.open("w", encoding="utf-8-sig", newline="") as f:
            yaz = csv.DictWriter(f, fieldnames=list(ozet[0].keys()))
            yaz.writeheader()
            yaz.writerows(ozet)
        log.info("Özet rapor: %s", rapor.relative_to(proje))
    return ozet


def yeniden_isle(proje: Path, ham_dosyalar: list[Path]) -> list[dict]:
    """Daha önce kaydedilmiş ham JSON dosyalarını siteye GİTMEDEN yeniden
    eşleştirir (ör. katalogda menu_adi düzeltildikten sonra). Aynı çekimin
    eski gözlemleri silinmez, 'gecersiz' yapılır; yeni gözlemler eklenir."""
    ayar = ayarlari_oku(proje)
    katalog = urunleri_oku(proje, ayar)
    motor = vt.proje_motoru(proje, ayar)
    for m in vt.katalogu_esitle(motor, katalog):
        log.warning(m)
    vt.baz_fiyatlari_yukle(motor, katalog)  # katalogda birim/baz düzeltildiyse bazı da yenile
    eslestirici = Eslestirici(ayar)
    ozet = []
    for yol in ham_dosyalar:
        veri = json.loads(Path(yol).read_text(encoding="utf-8"))
        sonuc = SayfaSonucu(SayfaDurumu(veri["durum"]), veri["yontem"],
                            [MenuOgesi.sozlukten(o) for o in veri["ogeler"]], veri.get("http_kodu"),
                            veri.get("hata_mesaji"), veri.get("notlar"), veri.get("sayfa_bilgisi") or {})
        sayfa = Sayfa(veri["kaynak_id"], veri["platform"], veri["url"], None)
        tarih = datetime.fromisoformat(veri["zaman"]).date()
        urunler = [u for u in katalog if kaynak_kimligi(u) == veri["kaynak_id"] and aktif_mi(u)]
        with motor.begin() as bag:
            cekim = bag.execute(select(vt.sayfa_cekimleri.c.cekim_id).where(
                vt.sayfa_cekimleri.c.ham_dosya == str(Path(yol).resolve().relative_to(proje)))).first()
            cekim_id = cekim[0] if cekim else None
            if cekim_id:
                bag.execute(update(vt.fiyat_gozlemleri).where(
                    (vt.fiyat_gozlemleri.c.cekim_id == cekim_id) & (vt.fiyat_gozlemleri.c.gecersiz == 0))
                    .values(gecersiz=1, notlar="yeniden işlendi; yerine yeni gözlem eklendi"))
            for urun in urunler:
                es = eslestirici.eslestir(urun, sonuc.ogeler) if sonuc.durum == SayfaDurumu.BASARILI else None
                g = gozlem_olustur(urun, sayfa, sonuc, es, tarih)
                g["cekim_id"] = cekim_id
                g["notlar"] = ((g.get("notlar") or "") + " [yeniden işlendi]").strip()
                bag.execute(insert(vt.fiyat_gozlemleri).values(**g))
                fiyat_alani = ayar.get("endeks", {}).get("endekste_kullanilan_fiyat", "raf_fiyati")
                ozet.append({"urun_id": urun["urun_id"], "durum": g["durum"], "bulunan_ad": g.get("bulunan_ad"),
                             "skor": g.get("eslesme_skoru"), "endeks_fiyati": g.get(fiyat_alani),
                             "normal_fiyat": g.get("normal_fiyat"), "raf_fiyati": g.get("raf_fiyati"),
                             "indirimli": g.get("indirimli")})
    return ozet
