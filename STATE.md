# STATE — HardForge (2026-12-22)
## Son yapılanlar (ayrıntı HANDOFF.md "3 Ara (devam)", "22 Ara")
- 22 Ara gözden geçirme: Mimar sohbetine aylık kota (20/300/3000), vekil arkasında Secure çerez, bozuk istek 400. Yavaş testler yeşil.
- Tanıtım v4–v6 (docs/media/promo), LCSC listesi (library/lcsc.csv, 106 boş satır), docs/KURULUM.md.
- Rakip raporu (docs/reports/2026-12-03-rakip-degerlendirme.md) önerileri 1–6 bitti:
  MCP'de Mimar araçları (Claude Code'dan tasarım) · /library açık blok kataloğu · açık kalan kartta 2. rota ·
  salt okunur paylaşım bağlantısı /s/<token> · mevcut KiCad şeması denetimi (`hardforge check x.kicad_sch`, MCP hf_review_schematic) ·
  galeriye 3 örnek.
- 2. ölçüm (reports/2026-12-03-temiz-rota-orani-2.md): 9 kart, temiz koşu 10/18, ort. açık 0.78 → tries=2 varsayılan.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör, MCU yön, escape kuralı, müzakereli rota,
  sık ilk boyut, rp2040 flaş (SCLK ve SS'ye facing). Ders: darboğaz MCU pin çıkışı; vekil ölçü rotayı öngörmez.
- KiCad 10'a geçildi (10.0.8; rapor kicad10-gecis). Sonradan bulunan 2 kırılma düzeltildi: kart ağları satır içi `(net "ad")`
  (SW/çift ölçüleri), SWIG GetItem→ResolveItem (bitirme adımı sessizce çalışmıyordu). Bench yeniden alındı.

## Sıradaki adım (aday)
1. rp2040_logger KiCad 10'da kötüleşti: 8 koşu açık 2–10 (ort. 5.8; KiCad 9'da 2,2,2,2,2,8). Diğer 6 örnek 0 açık.
   Yerleşim seçimi değişti (10 kütüphanesi: USB-C pedleri roundrect vb. → seed 5, 9'da da 8 açık); --seeds 4 (seed 3) de 6/5.
   Freerouting ilk geçişi kötü (rest 5–8, 9'da 0–3) → DSN farkı mı yerleşim mi, ayrıştırılmalı (HANDOFF "k10 rp2040").
2. Kullanıcı kararı bekleyenler: barındırma (imaj KiCad 10 ile yeniden), LCSC verisi, CI. SWIG→IPC KiCad 11'i bekler.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o <abs>` (~1 sa); ön eleme `--placement-only`. Temel (3 Ara, KiCad 10 + finish düzeltmesi): gateway 2.5, datalogger 1.5, BM1 0.5 (eşik +0.75 açık).
- Spec değişikliğinde hızlı kanıt: tüm örneklerin build_spec çıktısı önce/sonra karşılaştırılır.

## Açık kararlar / kullanıcıdan beklenen
- Karar (3 Ara): ≤10 µm aralık hatası iz inceltmeyle giderilir; açık kalan kart 2. kez rota edilir (varsayılan, ek süre yalnız o kartta).
- Karar (1–2 Ara): Studio modeli Haiku 5.5 (yedek GLM 5.3 Flash); kalan açıkları kullanıcı KiCad'de bitirir.
- Kullanıcıdan: GitHub billing (CI), LCSC numaraları, barındırma/fiyat, videoları yayımlama.
- Silinebilir uzak wip/*: edge-mate, escape, finish, four-layer-hint, mcu-orient, placement-fill dışındakiler (13; main'e girmiş).
