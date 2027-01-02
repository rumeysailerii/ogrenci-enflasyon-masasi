"""
Öğrenci Enflasyon Masası sitesi (Vercel'de; yerelde de çalışır).

    Yerelde:  .venv/bin/uvicorn web.uygulama:app --reload      ->  http://localhost:8000
    Vercel:   api/index.py bu uygulamayı yayımlar (bkz. docs/VERCEL.md)

* Sonuç sayfaları herkese açıktır ve SALT OKUNURDUR: yalnızca yayımlanan son hesaplama,
  yalnızca okuyabilen veritabanı kullanıcısıyla (ENFLASYON_OKUR_DB_ADRES) okunur.
* /yonetici altındaki sayfalar ŞİFRE ister (ENFLASYON_YONETICI_SIFRE_OZETI): fiyat girişi,
  ürün ekleme (tek tek ya da Excel), eksik veri, hesapla ve yayımla.
* ENFLASYON_YONETICI_KAPALI=1 ise yönetici bölümü hiç yoktur (404).
"""
from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from enflasyon import veritabani as vt
from enflasyon import yetki
from enflasyon import yonetim as y
from enflasyon.katalog import (TUM_ILLER, aktif_mi, ayarlari_oku, il_adi, ilde_mi, iller, kontrol_et, urun_ili,
                               urunleri_oku)
from web import okur
from web.oturum import CEREZ, SURE_SN, cerez_gecerli, cerez_uret

PROJE = Path(__file__).resolve().parent.parent
app = FastAPI(title="Öğrenci Enflasyon Masası", docs_url=None, redoc_url=None, openapi_url=None)
sablon = Jinja2Templates(directory=str(Path(__file__).parent / "sablonlar"))

OKUR_MENU = [("/", "📈", "Genel bakış"), ("/barinma", "🏠", "Barınma"), ("/kirtasiye", "✏️", "Kırtasiye"),
             ("/saglik", "🩺", "Sağlık"), ("/yemek", "🍽️", "Yemek"), ("/aylik-enflasyon", "📊", "Aylık enflasyon"),
             ("/indir", "⬇️", "Veriyi indir"), ("/yontem", "📐", "Yöntem")]
YONETICI_MENU = [("/yonetici/kilavuz", "📘", "Kullanma kılavuzu"), ("/yonetici", "🛠️", "Panel"), ("/yonetici/fiyat", "✍️", "Fiyat girişi"),
                 ("/yonetici/urunler", "📦", "Ürünler"), ("/yonetici/eksik", "🧩", "Eksik veri"),
                 ("/yonetici/onay", "✅", "Onay bekleyenler"),
                 ("/yonetici/yayimla", "📤", "Hesapla ve yayımla"), ("/yonetici/bildirimler", "❗", "Bildirimler")]
BILDIRIM_SAYI_SN = 60      # menüdeki bekleyen bildirim sayısı en çok bu kadar saniye saklanır
_bildirim_sayisi: dict[str, float] = {}


def _ortam(ad: str) -> str:
    return (os.environ.get(ad) or vt.env_dosyasi_oku(PROJE).get(ad) or "").strip()


def yonetici_kapali() -> bool:
    return _ortam("ENFLASYON_YONETICI_KAPALI").lower() in ("1", "evet", "true", "yes")


def giris_yapildi(request: Request) -> bool:
    return not yonetici_kapali() and cerez_gecerli(request.cookies.get(CEREZ), yetki.kayitli_ozet(PROJE))


def _sayfa(request: Request, ad: str, durum_kodu: int = 200, **baglam) -> HTMLResponse:
    """Şablonu ortak bilgilerle (menü, giriş durumu, seçili il) doldurur."""
    from urllib.parse import quote
    yonetici = giris_yapildi(request)
    il = request.query_params.get("il") or ""
    return sablon.TemplateResponse(request, ad, {
        "okur_menu": OKUR_MENU, "yonetici_menu": _yonetici_menusu() if yonetici else [],
        "yonetici": yonetici, "yonetici_kapali": yonetici_kapali(), "yol": request.url.path,
        "il_param": f"?il={quote(il)}" if il else "", "vega": _vega_surumleri(), **baglam}, status_code=durum_kodu)


def _yonetici_menusu() -> list[tuple[str, str, str]]:
    """Yönetici menüsü; "Bildirimler" yanında bekleyen bildirim sayısıyla."""
    from enflasyon.bildirim import bekleyen_sayisi
    if time.monotonic() - _bildirim_sayisi.get("an", float("-inf")) > BILDIRIM_SAYI_SN:
        try:
            _bildirim_sayisi["sayi"] = bekleyen_sayisi(PROJE)
        except Exception:          # veritabanına ulaşılamıyorsa menü sayısız görünür
            _bildirim_sayisi["sayi"] = 0
        _bildirim_sayisi["an"] = time.monotonic()
    n = int(_bildirim_sayisi["sayi"])
    return [(yol, ikon, f"{ad} ({n})" if n and yol == "/yonetici/bildirimler" else ad)
            for yol, ikon, ad in YONETICI_MENU]


def _vega_surumleri() -> dict:
    import altair as alt
    return {"vega": alt.VEGA_VERSION, "lite": alt.VEGALITE_VERSION, "embed": alt.VEGAEMBED_VERSION}


def _okur_sayfasi(request: Request, ad: str, uret, *args) -> HTMLResponse:
    """Okur sayfası: veri yoksa ya da veritabanına ulaşılamıyorsa anlaşılır mesaj."""
    try:
        return _sayfa(request, ad, **uret(*args))
    except okur.VeriYok:
        return _sayfa(request, "mesaj.html", baslik="Henüz yayımlanmış bir endeks yok", tur="bilgi",
                      metin="İlk hesaplama yayımlanınca sonuçlar burada görünecek.")
    except Exception as hata:          # bağlantı hatası: ayrıntı (adres/şifre) gösterilmez
        return _sayfa(request, "mesaj.html", baslik="Veriye şu an ulaşılamıyor", tur="hata",
                      metin=f"Biraz sonra yeniden deneyin. Neden: {vt.baglanti_hatasi_nedeni(hata)}", durum_kodu=503)


# =============================================================================
# SONUÇLAR (herkese açık)
# =============================================================================
@app.get("/", response_class=HTMLResponse)
def sayfa_genel(request: Request, il: str | None = None):
    return _okur_sayfasi(request, "genel.html", okur.genel, il)


@app.get("/kira", response_class=HTMLResponse)
@app.get("/disarida", response_class=HTMLResponse)
@app.get("/market", response_class=HTMLResponse)
def sayfa_alan(request: Request, il: str | None = None, grup: str | None = None):
    return _okur_sayfasi(request, "alan.html", okur.alan, request.url.path.strip("/"), il, grup)


@app.get("/kategoriler", response_class=HTMLResponse)
def sayfa_kategoriler(request: Request, il: str | None = None, kategori: str | None = None):
    return _okur_sayfasi(request, "kategoriler.html", okur.kategoriler, il, kategori,
                         request.query_params.getlist("g"))


@app.get("/barinma", response_class=HTMLResponse)
@app.get("/kirtasiye", response_class=HTMLResponse)
@app.get("/saglik", response_class=HTMLResponse)
@app.get("/yemek", response_class=HTMLResponse)
def sayfa_kategori(request: Request, il: str | None = None):
    """Kenar menüsündeki kategori sayfaları: kategori ve alt kategorileri, grupları."""
    return _okur_sayfasi(request, "kategoriler.html", okur.kategoriler, il, request.url.path.strip("/"),
                         request.query_params.getlist("g"))


@app.get("/aylik-enflasyon", response_class=HTMLResponse)
def sayfa_aylik_enflasyon(request: Request, il: str | None = None):
    return _okur_sayfasi(request, "aylik_enflasyon.html", okur.aylik_enflasyon, il)


@app.get("/aylik")
def eski_aylik(request: Request):
    """Kaldırılan "Aylık değişim" sekmesi: eski bağlantılar Aylık enflasyon sayfasına gider."""
    soru = request.url.query
    return RedirectResponse("/aylik-enflasyon" + (f"?{soru}" if soru else ""), status_code=307)


@app.get("/yontem", response_class=HTMLResponse)
def sayfa_yontem(request: Request):
    return _sayfa(request, "yontem.html")


@app.get("/indir", response_class=HTMLResponse)
def sayfa_indir(request: Request):
    def uret():
        hid, df = okur.yayimlanan()
        return {"kunye": okur.kunye(hid, df), "hid": hid}
    return _okur_sayfasi(request, "indir.html", uret)


@app.get("/indir/{tur}.csv")
def indir(tur: str):
    if tur not in ("haftalik", "aylik"):
        return Response(status_code=404)
    ad, icerik = okur.indir_csv(tur)
    return Response(icerik, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{ad}"'})


# =============================================================================
# YÖNETİCİ (şifreli)
# =============================================================================
class GirisGerekli(Exception):
    pass


def _yonetici(request: Request) -> None:
    if yonetici_kapali():
        raise KapaliBolum()
    if not giris_yapildi(request):
        raise GirisGerekli()


class KapaliBolum(Exception):
    pass


@app.exception_handler(GirisGerekli)
def _giris_yonlendir(request: Request, _hata):
    return RedirectResponse("/yonetici/giris", status_code=303)


@app.exception_handler(KapaliBolum)
def _kapali(request: Request, _hata):
    return _sayfa(request, "mesaj.html", baslik="Sayfa bulunamadı", tur="bilgi", metin="", durum_kodu=404)


def _veritabani_hatasi(request: Request, hata):
    """Veritabanına bağlanılamayınca (şifre, adres, ağ) çökmek yerine nedeni anlaşılır bir sayfada gösterir.
    Hata metninin kendisi gösterilmez (adres/şifre parçası içerebilir)."""
    neden = vt.baglanti_hatasi_nedeni(hata)
    if request.url.path.startswith("/yonetici") and "şifre" in neden:
        neden = ("Yönetici bağlantısının veritabanı şifresi kabul edilmedi. Supabase'te veritabanı şifresi değiştiyse "
                 "ENFLASYON_DB_ADRES (Vercel ortam değişkenleri ve bilgisayardaki .env) yeni şifreyle güncellenmeli.")
    return _sayfa(request, "mesaj.html", baslik="Veritabanına bağlanılamadı", tur="hata", metin=neden, durum_kodu=503)


try:
    from sqlalchemy.exc import OperationalError as _SqlBaglantiHatasi
    app.add_exception_handler(_SqlBaglantiHatasi, _veritabani_hatasi)
except ImportError:  # pragma: no cover
    pass


@app.get("/yonetici/giris", response_class=HTMLResponse)
def giris_formu(request: Request):
    if yonetici_kapali():
        raise KapaliBolum()
    return _sayfa(request, "yonetici/giris.html", ozet_var=bool(yetki.kayitli_ozet(PROJE)))


@app.post("/yonetici/giris", response_class=HTMLResponse)
def giris(request: Request, sifre: str = Form("")):
    if yonetici_kapali():
        raise KapaliBolum()
    ozet = yetki.kayitli_ozet(PROJE)
    if ozet and yetki.dogrula(sifre, ozet):
        yanit = RedirectResponse("/yonetici/kilavuz", status_code=303)     # girişte önce kısa kılavuz
        yanit.set_cookie(CEREZ, cerez_uret(ozet), max_age=SURE_SN, httponly=True, samesite="strict",
                         secure=bool(os.environ.get("VERCEL")), path="/")
        return yanit
    time.sleep(1.5)          # art arda tahmin denemesini yavaşlatır
    return _sayfa(request, "yonetici/giris.html", ozet_var=bool(ozet), hata="Şifre yanlış.", durum_kodu=401)


@app.post("/yonetici/cikis")
def cikis():
    yanit = RedirectResponse("/", status_code=303)
    yanit.delete_cookie(CEREZ, path="/")
    return yanit


def _il_secenekleri() -> list[tuple[str, str]]:
    ayar = ayarlari_oku(PROJE)
    return [(TUM_ILLER, "Tüm iller"), *((k, v["ad"]) for k, v in iller(ayar).items())]


def _il_adi(kod: str) -> str:
    return il_adi(ayarlari_oku(PROJE), kod)


@app.get("/yonetici/kilavuz", response_class=HTMLResponse)
def kilavuz(request: Request):
    _yonetici(request)
    return _sayfa(request, "yonetici/kilavuz.html")


@app.get("/yonetici", response_class=HTMLResponse)
def panel(request: Request):
    _yonetici(request)
    ayar = ayarlari_oku(PROJE)
    bulgular = kontrol_et(PROJE, sessiz=True)
    katalog = [u for u in urunleri_oku(PROJE, ayar) if aktif_mi(u)]
    sayilar = [(_il_adi(il), sum(urun_ili(u) == il for u in katalog)) for il in iller(ayar)]
    sayilar.append((_il_adi(TUM_ILLER), len(katalog)))
    adres = vt.veritabani_adresi(PROJE, ayar)
    return _sayfa(request, "yonetici/panel.html", hatalar=[str(b) for b in bulgular if b.seviye == "HATA"],
                  uyarilar=[str(b) for b in bulgular if b.seviye == "UYARI"], sayilar=sayilar,
                  veritabani="Supabase (PostgreSQL)" if adres.startswith("postgresql") else "yerel SQLite",
                  bulut=y.bulut_modu(PROJE))


# --- Fiyat girişi -------------------------------------------------------------
def _fiyat_sayfasi(request: Request, il: str = TUM_ILLER, **ek) -> HTMLResponse:
    urunler = sorted((u for u in y.fiyat_girilebilecek_urunler(PROJE) if il == TUM_ILLER or ilde_mi(u, il)),
                     key=lambda u: (urun_ili(u), u["grup"], u["marka_isletme"], u["urun"]))
    secenek = [(u["urun_id"], f"[{_il_adi(urun_ili(u))}] {u['grup']} · {u['marka_isletme']} – {u['urun']} "
                              f"({u['birim_miktar']} {u['birim_turu']})" + ("" if u["elle"] else " · otomatik"),
                u["marka_isletme"]) for u in urunler]
    try:
        son = y.son_manuel_girisler(PROJE)
    except Exception:
        son = []
    return _sayfa(request, "yonetici/fiyat.html", urunler=secenek, il=il, il_secenekleri=_il_secenekleri(),
                  son=son, bugun=date.today().isoformat(), db_belge=y.DB_BELGE_ONEKI, **ek)


@app.get("/yonetici/fiyat", response_class=HTMLResponse)
def fiyat_formu(request: Request, il: str = TUM_ILLER):
    _yonetici(request)
    return _fiyat_sayfasi(request, il)


@app.post("/yonetici/fiyat", response_class=HTMLResponse)
async def fiyat_kaydet(request: Request, urun_id: str = Form(...), tarih: str = Form(...), raf: str = Form(""),
                       normal: str = Form(""), miktar: str = Form(""), kisi: str = Form(""),
                       baglanti: str = Form(""), notlar: str = Form(""), uzerine: str = Form(""),
                       il: str = Form(TUM_ILLER), belge: UploadFile | None = File(None)):
    _yonetici(request)
    try:
        t = date.fromisoformat(tarih)
        kanit = baglanti.strip()
        if belge is not None and belge.filename:
            kanit = y.belge_kaydet(PROJE, belge.filename, await belge.read(), urun_id, t)
        r = y.manuel_gozlem_ekle(PROJE, urun_id, t, raf, normal, miktar, kisi, kanit, notlar,
                                 uzerine_yaz=bool(uzerine))
    except (y.GirisHatasi, ValueError) as e:
        return _fiyat_sayfasi(request, il, hata=str(e))
    if r["durum"] == "gecerli":
        return _fiyat_sayfasi(request, il, mesaj=f"Kaydedildi (gözlem no {r['gozlem_id']}).")
    return _fiyat_sayfasi(request, il, uyari=f"Kaydedildi ama durum: {r['durum']}. " + " ".join(r["mesajlar"]))


@app.post("/yonetici/fiyat/toplu", response_class=HTMLResponse)
async def fiyat_toplu(request: Request, dosya: UploadFile = File(...), tarih: str = Form(""), kisi: str = Form(""),
                      baglanti: str = Form(""), il: str = Form(TUM_ILLER), belge: UploadFile | None = File(None)):
    """Toplu fiyat girişi (Excel). Formdaki tarih / kişi / kanıt, tabloda boş bırakılan satırlara uygulanır."""
    _yonetici(request)
    try:
        t = date.fromisoformat(tarih) if tarih else None
        kanit = baglanti.strip()
        if belge is not None and belge.filename:
            kanit = y.belge_kaydet(PROJE, belge.filename, await belge.read(), "toplu_giris", t or date.today())
        sonuc = y.manuel_tablo_yukle(PROJE, await dosya.read(), dosya.filename or "", t, kisi, kanit)
    except (y.GirisHatasi, ValueError) as e:
        return _fiyat_sayfasi(request, il, hata=str(e))
    basarili = sum(1 for r in sonuc if r.get("sonuc") != "HATA")
    ek = {"mesaj": f"{basarili} fiyat kaydedildi."} if basarili == len(sonuc) else \
        {"uyari": f"{basarili}/{len(sonuc)} satır kaydedildi; hatalı satırlar aşağıda."}
    return _fiyat_sayfasi(request, il, toplu_sonuc=sonuc, **ek)


@app.get("/yonetici/fiyat/sablon.xlsx")
def fiyat_sablonu(request: Request, il: str = TUM_ILLER):
    _yonetici(request)
    ad = "fiyat_girisi" + ("" if il == TUM_ILLER else f"_{il}") + ".xlsx"
    return Response(y.manuel_excel_sablonu(PROJE, il),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{ad}"'})


@app.post("/yonetici/fiyat/gecersiz", response_class=HTMLResponse)
def gecersiz(request: Request, gozlem_id: int = Form(...), neden: str = Form("")):
    _yonetici(request)
    try:
        y.gozlemi_gecersiz_yap(PROJE, gozlem_id, neden)
    except y.GirisHatasi as e:
        return _fiyat_sayfasi(request, hata=str(e))
    return _fiyat_sayfasi(request, mesaj=f"{gozlem_id} numaralı gözlem geçersiz yapıldı (silinmedi).")


@app.get("/yonetici/belge")
def belge_indir(request: Request, belge: str):
    _yonetici(request)
    b = y.belge_getir(PROJE, belge)
    if not b:
        return Response("Kanıt bulunamadı.", status_code=404)
    return Response(b[1], media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{b[0]}"'})


# --- Ürünler --------------------------------------------------------------------
def _grup_basliklari() -> list[tuple[str, list[str]]]:
    """Ürün ekleme formundaki grup listesi: ana kategori / alt kategori başlıkları altında, gruplar.csv sırasıyla."""
    from web.grafik import ad
    basliklar: dict[str, list[str]] = {}
    for g in y.gruplar(PROJE):
        basliklar.setdefault(f"{ad(g['anket_kategorisi'])} › {ad(g['alt_kategori'])}", []).append(g["grup"])
    return list(basliklar.items())


def _urunler_sayfasi(request: Request, il: str = TUM_ILLER, ara: str = "", hepsi: bool = False, **ek) -> HTMLResponse:
    ayar = ayarlari_oku(PROJE)
    katalog = [u for u in urunleri_oku(PROJE, ayar) if il == TUM_ILLER or ilde_mi(u, il)]
    if not hepsi:
        katalog = [u for u in katalog if aktif_mi(u)]
    if ara.strip():
        a = ara.strip().lower()
        katalog = [u for u in katalog if a in " ".join(str(v) for v in u.values()).lower()]
    satirlar = [{"urun_id": u["urun_id"], "aktif": aktif_mi(u), "il": _il_adi(urun_ili(u)), "grup": u["grup"],
                 "isletme": u["marka_isletme"], "urun": u["urun"], "miktar": f"{u['birim_miktar']} {u['birim_turu']}",
                 "platform": u["platform"], "veritabaninda": bool(u.get("_veritabaninda"))} for u in katalog]
    return _sayfa(request, "yonetici/urunler.html", satirlar=satirlar[:400], toplam=len(satirlar), il=il, ara=ara,
                  hepsi=hepsi, il_secenekleri=_il_secenekleri(), grup_basliklari=_grup_basliklari(),
                  birimler=["adet", "porsiyon", "g", "ml", "kwh", "m3", "m2"], bulut=y.bulut_modu(PROJE), **ek)


@app.get("/yonetici/urunler", response_class=HTMLResponse)
def urunler(request: Request, il: str = TUM_ILLER, ara: str = "", hepsi: str = ""):
    _yonetici(request)
    return _urunler_sayfasi(request, il, ara, bool(hepsi))


@app.post("/yonetici/urunler/ekle", response_class=HTMLResponse)
def urun_ekle(request: Request, il: str = Form(...), marka_isletme: str = Form(""), urun: str = Form(""),
              grup: str = Form(""), birim_turu: str = Form(""), birim_miktar: str = Form("1"),
              cekim_sikligi: str = Form("haftalik"), magaza: str = Form(""), baz_fiyat_tl: str = Form(""),
              not_: str = Form("", alias="not"), ekleyen: str = Form("")):
    _yonetici(request)
    try:
        uid = y.urun_ekle(PROJE, None, {"il": il, "marka_isletme": marka_isletme, "urun": urun, "grup": grup,
                                        "birim_turu": birim_turu, "birim_miktar": birim_miktar,
                                        "cekim_sikligi": cekim_sikligi, "magaza": magaza,
                                        "baz_fiyat_tl": baz_fiyat_tl, "not": not_}, ekleyen=ekleyen)
    except y.GirisHatasi as e:
        return _urunler_sayfasi(request, hata=str(e))
    return _urunler_sayfasi(request, mesaj=f"Eklendi: {uid}. Fiyatını “Fiyat girişi” sayfasından girebilirsiniz.")


@app.post("/yonetici/urunler/excel", response_class=HTMLResponse)
async def urun_excel(request: Request, dosya: UploadFile = File(...), ekleyen: str = Form("")):
    _yonetici(request)
    try:
        satirlar = y.urun_tablosu_oku(await dosya.read(), dosya.filename or "")
        eklenen = y.urunleri_ekle(PROJE, satirlar, ekleyen=ekleyen)
    except y.GirisHatasi as e:
        return _urunler_sayfasi(request, hata=str(e))
    return _urunler_sayfasi(request, mesaj=f"{len(eklenen)} ürün eklendi: " + ", ".join(eklenen))


@app.get("/yonetici/urunler/sablon.xlsx")
def urun_sablonu(request: Request):
    _yonetici(request)
    return Response(y.urun_sablonu_xlsx(PROJE),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="urun_ekleme_sablonu.xlsx"'})


@app.post("/yonetici/urunler/aktiflik", response_class=HTMLResponse)
def aktiflik(request: Request, urun_id: str = Form(...), hedef: str = Form(...), neden: str = Form("")):
    _yonetici(request)
    try:
        y.aktiflik_degistir(PROJE, urun_id, hedef == "aktif", neden)
    except y.GirisHatasi as e:
        return _urunler_sayfasi(request, hata=str(e), hepsi=True)
    return _urunler_sayfasi(request, mesaj=f"{urun_id}: {hedef} yapıldı.", hepsi=True)


# --- Eksik veri ---------------------------------------------------------------
def _hafta_secenekleri(adet: int = 16) -> list[tuple[str, str]]:
    """Bu hafta ve önceki haftalar: (kod, '30 Kas – 6 Ara 2026')."""
    from datetime import timedelta

    from enflasyon.endeks import hafta_kodu
    bugun = date.today()
    return [(k, ("Bu hafta · " if i == 0 else "") + okur.hafta_tarihi(k))
            for i, k in enumerate(hafta_kodu(bugun - timedelta(weeks=n)) for n in range(adet))]


MATRIS_HAFTA = 8  # eksik veri sayfasındaki hafta × kategori tablosunun genişliği


@app.get("/yonetici/eksik", response_class=HTMLResponse)
def eksik(request: Request, hafta: str = "", il: str = TUM_ILLER, manuel: str = "", csv: str = "",
          kategori: str = "", grup: str = ""):
    _yonetici(request)
    from datetime import timedelta

    from web.grafik import ad
    from enflasyon.endeks import hafta_baslangici, hafta_kodu
    from enflasyon.raporlar import eksik_veri_haftalari, listelenir_mi, ozet
    hafta = (hafta or hafta_kodu(date.today())).strip()
    ortak = dict(hafta=hafta, haftalar=_hafta_secenekleri(), il=il, il_secenekleri=_il_secenekleri(), manuel=manuel,
                 kategori=kategori, grup=grup)
    try:
        bas = hafta_baslangici(hafta)
        matris_haftalari = [hafta_kodu(bas - timedelta(weeks=n)) for n in range(MATRIS_HAFTA)]  # en yeni solda
        urunler, raporlar = eksik_veri_haftalari(PROJE, matris_haftalari, False, il=None if il == TUM_ILLER else il)
    except ValueError:
        return _sayfa(request, "yonetici/eksik.html", hata="Hafta anlaşılamadı.", rapor=[], ozet={}, matris=None,
                      kategori_secenekleri=[], grup_secenekleri=[], **ortak)

    def suz(satirlar: list[dict], grup_da: bool = True) -> list[dict]:
        return [r for r in satirlar if (not manuel or r["veri_girisi"] == "manuel")
                and (not kategori or r["anket_kategorisi"] == kategori)
                and (not grup_da or not grup or r["grup"] == grup)]

    rapor = suz(raporlar[hafta])
    if csv:
        import pandas as pd
        return Response(pd.DataFrame(rapor).to_csv(index=False).encode("utf-8-sig"), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="eksik_veri_{hafta}.csv"'})

    # Hafta × kategori tablosu: her hücre "eksik / toplam"; tıklanınca o hafta ve kategori açılır.
    temel = [u for u in urunler if not manuel or u["veri_girisi"] == "manuel"]
    kategoriler = sorted({u["anket_kategorisi"] for u in temel}, key=ad)
    satirlar = []
    for k in [*kategoriler, ""]:
        hucreler = []
        for h in matris_haftalari:
            eks = [r for r in raporlar[h] if (not manuel or r["veri_girisi"] == "manuel")
                   and (not k or r["anket_kategorisi"] == k)]
            # o hafta izlenen ürünler (sonradan eklenenler önceki haftalarda, aylık ürünler ay ortasında sayılmaz)
            t = sum(1 for u in temel if (not k or u["anket_kategorisi"] == k) and u["baslangic_haftasi"] <= h
                    and listelenir_mi(u, h))
            hucreler.append({"hafta": h, "eksik": len(eks), "toplam": t,
                             "oran": len(eks) / t if t else 0})
        satirlar.append({"kod": k, "ad": ad(k) if k else "Tümü", "hucreler": hucreler})
    # Seçilen kategori izleniyor ama bu hafta aranmıyor mu (kira, kırtasiye: ay ortası)? "Eksik yok" denmesin.
    aranmiyor = any(u["anket_kategorisi"] == kategori and u["baslangic_haftasi"] <= hafta and not listelenir_mi(u, hafta)
                    for u in temel)
    matris = {"haftalar": [(h, okur.hafta_tarihi(h)) for h in matris_haftalari], "satirlar": satirlar}

    gruplar = sorted({u["grup"] for u in temel if not kategori or u["anket_kategorisi"] == kategori})
    for r in rapor:
        r["il_adi"] = _il_adi(r["il"])
        r["donem_adi"] = okur.ay_adi(r["donem"]) if "-W" not in r["donem"] else okur.hafta_tarihi(r["donem"])
        r["kategori_adi"] = ad(r["anket_kategorisi"])
    bolumler: dict[str, list[dict]] = {}
    for r in sorted(rapor, key=lambda r: (ad(r["anket_kategorisi"]), r["grup"], r["isletme_magaza"], r["urun"])):
        bolumler.setdefault(r["kategori_adi"], []).append(r)
    return _sayfa(request, "yonetici/eksik.html", rapor=rapor, bolumler=bolumler, ozet=ozet(rapor), matris=matris,
                  aranmiyor=aranmiyor, hafta_adi=okur.hafta_tarihi(hafta),
                  kategori_secenekleri=[("", "Tüm kategoriler"), *((k, ad(k)) for k in kategoriler)],
                  grup_secenekleri=[("", "Tüm gruplar"), *((g, g) for g in gruplar)], **ortak)


# --- Onay bekleyen eşleşmeler -------------------------------------------------
def _onay_sayfasi(request: Request, **ek) -> HTMLResponse:
    try:
        bekleyen = y.onay_bekleyenler(PROJE)
    except Exception as e:  # veritabanı henüz yoksa
        return _sayfa(request, "yonetici/onay.html", bekleyen=[], hata=f"Liste okunamadı: {e}", **ek)
    for r in bekleyen:
        r["il_adi"] = _il_adi(r["il"])
    return _sayfa(request, "yonetici/onay.html", bekleyen=bekleyen, bulut=y.bulut_modu(PROJE), **ek)


@app.get("/yonetici/onay", response_class=HTMLResponse)
def onay(request: Request):
    _yonetici(request)
    return _onay_sayfasi(request)


@app.post("/yonetici/onay", response_class=HTMLResponse)
async def onay_gonder(request: Request):
    _yonetici(request)
    form = await request.form()
    try:
        secilen = [int(v) for v in form.getlist("gozlem_id")]
        mesajlar = y.eslesmeleri_onayla(PROJE, secilen, str(form.get("kisi") or ""))
    except ValueError as e:  # GirisHatasi da bir ValueError
        return _onay_sayfasi(request, hata=str(e))
    return _onay_sayfasi(request, mesaj="\n".join(mesajlar))


# --- Sorun bildirimleri -------------------------------------------------------
def _bildirim_sayfasi(request: Request, durum_kodu: int = 200, **ek) -> HTMLResponse:
    from enflasyon.bildirim import bildirimleri_oku
    bekleyen, cozulen = bildirimleri_oku(PROJE)
    for r in [*bekleyen, *cozulen]:
        yol = (r["adres"] or "").split("?")[0]
        # adres form gönderilen bir alt yolsa (…/urunler/ekle) bağlantı ana sayfasına gider
        eslesen = max((m for m in YONETICI_MENU if yol == m[0] or yol.startswith(m[0] + "/")),
                      key=lambda m: len(m[0]), default=None)
        r["sayfa"] = eslesen[2] if eslesen else ""
        r["baglanti"] = (r["adres"] if yol == eslesen[0] else eslesen[0]) if eslesen else ""
        r["zaman"] = str(r["zaman"])[:16].replace("T", " ")
    _bildirim_sayisi.update(sayi=len(bekleyen), an=time.monotonic())
    return _sayfa(request, "yonetici/bildirimler.html", durum_kodu, bekleyen=bekleyen, cozulen=cozulen, **ek)


@app.get("/yonetici/bildirimler", response_class=HTMLResponse)
def bildirimler(request: Request):
    _yonetici(request)
    return _bildirim_sayfasi(request)


@app.post("/yonetici/bildirimler")
def bildirim_gonder(request: Request, mesaj: str = Form(""), bildiren: str = Form(""), adres: str = Form(""),
                    arka: str = Form("")):
    """Üst şeritteki kutudan gelir. arka=1: sayfa yenilenmeden gönderilir (yarım kalan form kaybolmasın)."""
    _yonetici(request)
    from enflasyon.bildirim import bildirim_ekle
    try:
        bildirim_ekle(PROJE, mesaj, bildiren, adres)
    except y.GirisHatasi as e:
        return JSONResponse({"hata": str(e)}, 400) if arka else _bildirim_sayfasi(request, 400, hata=str(e))
    _bildirim_sayisi.clear()
    return JSONResponse({"tamam": True}) if arka else _bildirim_sayfasi(request, mesaj="Bildiriminiz kaydedildi.")


@app.post("/yonetici/bildirimler/durum", response_class=HTMLResponse)
def bildirim_durumu(request: Request, bildirim_id: int = Form(...), cozuldu: str = Form("")):
    _yonetici(request)
    from enflasyon.bildirim import durum_degistir
    try:
        durum_degistir(PROJE, bildirim_id, cozuldu == "1")
    except y.GirisHatasi as e:
        return _bildirim_sayfasi(request, 400, hata=str(e))
    return _bildirim_sayfasi(request, mesaj="Çözüldü olarak işaretlendi." if cozuldu == "1" else "Yeniden bekleyenlere alındı.")


# --- Hesapla ve yayımla -------------------------------------------------------
def _yayim_sayfasi(request: Request, **ek) -> HTMLResponse:
    from sqlalchemy import func, select

    from enflasyon.endeks import calistir
    canli, uyarilar = [], []
    try:
        s = calistir(PROJE, kaydet=False)
        son = {}
        for r in s["satirlar"]:
            if r["seviye"] == "genel":
                son[r["il"]] = r
        canli = [{"il": "Tüm iller" if il == TUM_ILLER else _il_adi(il), "donem": okur.hafta_tarihi(r["donem"]),
                  "endeks": okur.tr_sayi(r["endeks"]),
                  "degisim": okur.tr_sayi(r["haftalik_degisim_yuzde"], isaret=True)} for il, r in son.items()]
        uyarilar = s["uyarilar"]
    except Exception as e:
        uyarilar = [f"Canlı hesap yapılamadı: {type(e).__name__}"]
    e_ = vt.endeks_degerleri
    with vt.proje_motoru(PROJE, ayarlari_oku(PROJE)).connect() as bag:
        gecmis = [dict(r) for r in bag.execute(
            select(e_.c.hesaplama_id, func.min(e_.c.hesaplama_zamani).label("zaman"), e_.c.yontem_surumu,
                   func.max(e_.c.donem).label("son_hafta"))
            .where(e_.c.donem.like("%-W%"))            # aylık endeksin dönemi ay ('2026-12'); burada hafta
            .group_by(e_.c.hesaplama_id, e_.c.yontem_surumu).order_by(e_.c.hesaplama_id.desc()).limit(20)).mappings()]
    for g in gecmis:
        g["zaman"] = str(g["zaman"])[:16].replace("T", " ")
        g["son_hafta"] = okur.hafta_tarihi(g["son_hafta"])
        g["tur"] = ("test dahil" if "test_dahil=1" in (g["yontem_surumu"] or "") else
                    "liste fiyatı" if "normal_fiyat" in (g["yontem_surumu"] or "") else "yayımlanan")
    return _sayfa(request, "yonetici/yayimla.html", canli=canli, uyarilar=uyarilar, gecmis=gecmis,
                  bulut=y.bulut_modu(PROJE), **ek)


@app.get("/yonetici/yayimla", response_class=HTMLResponse)
def yayim(request: Request):
    _yonetici(request)
    return _yayim_sayfasi(request)


@app.post("/yonetici/yayimla", response_class=HTMLResponse)
def yayimla(request: Request):
    _yonetici(request)
    from enflasyon.endeks import calistir
    # Katalog (sitede eklenen ürünler dahil) veritabanına eşitlenir ve katalogdaki baz fiyatlar
    # yüklenir; yoksa yeni ürünlerin Excel'de yazılan ilk fiyatları hesaba girmez.
    ayar = ayarlari_oku(PROJE)
    motor = vt.proje_motoru(PROJE, ayar)
    katalog = urunleri_oku(PROJE, ayar)
    vt.katalogu_esitle(motor, katalog)
    vt.baz_fiyatlari_yukle(motor, katalog)
    s = calistir(PROJE)
    okur.onbellegi_temizle()
    return _yayim_sayfasi(request, mesaj=f"Yayımlandı: hesaplama no {s['hesaplama_id']}. Sonuç sayfaları en geç "
                                         "bir dakika içinde yeni hesaplamayı gösterir.")


@app.get("/yonetici/excel")
def excel(request: Request):
    _yonetici(request)
    from enflasyon.disa_aktar import excel_olustur
    yol = excel_olustur(PROJE)
    return Response(yol.read_bytes(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{yol.name}"'})
