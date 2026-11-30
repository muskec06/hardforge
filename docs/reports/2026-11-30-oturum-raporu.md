# Oturum raporu — 29–30 Kasım 2026 (37 commit, `ea4c741`…`a260f7e`)

## Kart üretim hattı
- **Kristal (EMC CRYSTAL)**: uzak pedden MCU pinine sabit iz + facing yerleşim (koridor, yön, sıra, hiza). Datalogger ve
  gateway'de kristal izi ~11–12 mm, altı temiz.
- **ESD**: yeni `tvs_local` bloğu; datalogger +24V döngü beslemesi konnektörde korunuyor.
- **Rota tamamlama** adımı akışta (45 kartta açık 90→81, DRC güvenli). Kalan 1–3 açık raporda, rotalı kart
  görselinde camgöbeği işaretli ve Stüdyo'da listeli; kullanıcı KiCad'de tamamlar (karar).
- Stüdyo kart işi varsayılan **derin rota**; ızgara rota kontrolü 4 katmanı tanıyor.
- **Denenip alınmayan 7 fikir** (ölçümle): Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör
  hamlesi, MCU yön denemesi, pin çıkış kuralı, müzakereli yerel rota. Ders: açıkların darboğazı MCU pin çıkışı.

## Ölçüm altyapısı
- `hardforge bench`: 3 referans kart × 2 koşu, temel ölçümle karar (kötüleşirse çıkış kodu 1); `--placement-only`
  ön eleme. Temel: gateway 1 açık, datalogger 3, BM1 0.5 (1/2 temiz).
- Sitede **kalite panosu** (`/quality`): temiz kart oranı, açık/DRC/EMC/inceleme oranları, süreler, son işler.

## Site ve ürün
- Site tamamen **İngilizce** (arayüz, API, inceleme, üretim uyarıları, kütüphane ve parça metinleri, örnekler).
- Hesap güvenliği: giriş deneme sınırı, tasarım ve hesap silme (GDPR), "mühendis onayı gerekir" notu.
- Stüdyo uçtan uca tarayıcıda denendi; datalogger kartı temiz çıktı, pürüzler giderildi.

## Kütüphane: 42 → 48 blok
- `spi_flash_w25q128`, `ntc_input`, `button_input`; MCU'lar `stm32l433_min` (düşük güç, USB/CAN),
  `stm32g031_min` (ucuz M0+), `esp32c6_module` (Wi-Fi 6/BLE/Thread). Her biri deneme kartında temiz çıktı.
- Derleyici: `@FONKSİYON` pinleri MCU başına eşleştiriliyor (G031'de bir isteğin pinsiz kalması düzeldi; eski
  tasarımların atamaları aynı). `when` ile kapalı parçanın yerleşim kuralı düşüyor.
- EMC kenar dikişi anten kenarını artık hata saymıyor.
- Yeni MCU pin tabloları (L433, G031, C6) datasheet'le satır satır yeniden doğrulanmalı.

## Kararlar (kullanıcı)
- Kalan açıkları kullanıcı tamamlar · EMC olduğu gibi, yeni EMC işi bekleme listesinde · API anahtarı işleri en sona.

## Kullanıcıdan beklenen
- LCSC numaraları (üretim "needs attention"), barındırma, CI faturalandırma, hukuk metinleri, kitle/fiyat; en sonda
  ANTHROPIC_API_KEY. Ayrıntı: `docs/reports/2026-11-30-genel-degerlendirme.md`.

## Sıradaki
- CLI İngilizce (bu adım) → W5500 Ethernet (datasheet doğrulamalı) → yeni MCU pin tablolarının doğrulaması.
