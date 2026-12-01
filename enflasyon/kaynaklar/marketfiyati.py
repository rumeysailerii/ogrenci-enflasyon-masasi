"""
Market Fiyatı (marketfiyati.org.tr, TÜBİTAK BİLGEM) adaptörü (henüz kullanılmıyor).

DURUM (2026-11-23): Sitenin Kullanım Koşulları, içeriğin TÜBİTAK BİLGEM'in
yazılı izni olmadan kopyalanmasını, işlenmesini, herhangi bir şekilde
kullanılmasını ve kaynak kodunun çıkarılmasını yasaklıyor. Bu yüzden:

  * Bu adaptör, config/ayarlar.yaml içinde
        marketfiyati:
          yazili_izin: true
    yazılana kadar siteye hiç istek göndermez.
  * İzin talebi taslağı: docs/marketfiyati_izin_talebi.md
  * İzin yazısında resmî bir API / veri seti erişimi istendi. İzin ve erişim
    yöntemi gelince `_cek` fonksiyonu o yönteme göre yazılacak; sitenin iç
    yapısı tersine mühendislikle ÇIKARILMAYACAK.

Neden değerli? A101, BİM, ŞOK, Migros, CarrefourSA, Hakmar ve Tarım Kredi
fiyatlarını tek, resmî kaynaktan; birim fiyatı ve indirimiyle birlikte verir.
Aynı ürünün farklı marketlerdeki fiyatını eşleştirdiği için mağaza ağırlıklı
ortalama (Kural 3) için de idealdir.
"""
from __future__ import annotations

from .temel import KaynakAdapter, Sayfa, SayfaDurumu, SayfaSonucu


class MarketFiyatiAdapter(KaynakAdapter):
    platform = "marketfiyati"

    def __init__(self, ayarlar: dict):
        super().__init__(ayarlar)
        mf = ayarlar.get("marketfiyati") or {}
        self.izin = bool(mf.get("yazili_izin", False))
        self.izin_belgesi = mf.get("izin_belgesi")

    def sayfa_cek(self, sayfa: Sayfa) -> SayfaSonucu:
        if not self.izin:
            return SayfaSonucu(
                SayfaDurumu.HATA, "yok",
                hata_mesaji="marketfiyati: TÜBİTAK BİLGEM yazılı izni yok (ayarlar.yaml -> "
                            "marketfiyati.yazili_izin: false). Siteye istek gönderilmedi.")
        return self._cek(sayfa)

    def _cek(self, sayfa: Sayfa) -> SayfaSonucu:
        # İzin ve resmî erişim yöntemi (API/veri seti) gelince yazılacak.
        return SayfaSonucu(SayfaDurumu.HATA, "yok",
                           hata_mesaji="marketfiyati: izin var ama erişim yöntemi henüz kodlanmadı")
