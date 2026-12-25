# Türkçe manga sıralaması ve çizgi roman fiyatları

Statik bir sayfa: Türkçe manga sıralaması ile Marvel, DC, Image ve benzeri çizgi romanların
Türkiye'deki mağazalardaki fiyat ve stok durumu.

- `comic_update.py` mağazaların herkese açık kategori sayfalarını okur, kitapları eşleştirir, sayfayı üretir.
- `.github/workflows/site.yml` bunu her gün çalıştırır ve GitHub Pages'e koyar.
- Mağaza verileri `data` dalında tek commit olarak durur; her taramada yenilenir.
- Bir mağaza taramayı reddederse son kayıt korunur; üç günden eskiyse “eski kayıt” sayılır.

Fiyatlar okunma saatine aittir. Satın almadan önce mağaza sayfasını kontrol edin.
