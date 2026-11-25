-- =============================================================================
-- İnternetteki okur ekranı için YALNIZCA OKUYABİLEN veritabanı kullanıcısı.
--
-- Supabase > SQL Editor'e yapıştırıp çalıştırın. Şifreyi BURADA siz yazın;
-- şifreyi kimseyle (Claude dahil) paylaşmayın, depoya da yazmayın.
-- Şifrede yalnızca harf ve rakam kullanın (en az 24 karakter); özel karakterler
-- bağlantı adresinde sorun çıkarır.
--
-- Bu kullanıcı yalnızca yayımlanan endeks değerlerini (endeks_degerleri) okuyabilir:
-- fiyat gözlemlerini, giren kişi adlarını, kanıtları göremez; hiçbir şeyi değiştiremez.
-- =============================================================================

create role enflasyon_okur with login password 'BURAYA_GUCLU_BIR_SIFRE_YAZIN';
alter role enflasyon_okur set default_transaction_read_only = on;

grant usage on schema public to enflasyon_okur;
grant select on public.endeks_degerleri to enflasyon_okur;

-- Tablolarda RLS (satır düzeyinde güvenlik) açık; bu kullanıcının okuyabilmesi için politika:
create policy okur_endeks_okur on public.endeks_degerleri
  for select to enflasyon_okur using (true);

-- Şifreyi sonradan değiştirmek için:
--   alter role enflasyon_okur with password 'YENI_SIFRE';
-- Kullanıcıyı tamamen kaldırmak için:
--   drop policy okur_endeks_okur on public.endeks_degerleri;
--   revoke all on public.endeks_degerleri from enflasyon_okur;
--   revoke usage on schema public from enflasyon_okur;
--   drop role enflasyon_okur;
