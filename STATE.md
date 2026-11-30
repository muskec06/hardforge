# STATE — HardForge (2026-11-30)

## Son yapılanlar
- eth_w5500 + rtd_max31865 (PT100/PT1000, 4 telli; toplam 50 blok). README İngilizce. Deneme kartı
  (G431+W5500, 58×34, 2 kat): inceleme 37/37, 0 DRC, 5 açık. Blok-yerel diff pair adı düzeltildi (uzunluk/öncelik).
- Tanıtım: 3 video (genel, Studio, motor; docs/media/promo, MP4 commit edilmez) + yatırımcı sunumu (claude.ai artifact).
- Site İngilizce (UI, API, inceleme, kütüphane metinleri). Genel değerlendirme: docs/reports/2026-11-30-genel-degerlendirme.md
- `hardforge bench`: referans kartlar × 2 koşu, temel ölçümle karşılaştırma (evals/bench_baseline*.json).
  Temel: gateway 1 açık, datalogger 3, BM1 0.5 (1/2 temiz); EMC 11/11, 8/8, 11–13/16.
- Rota tamamlama (tekli) akışta; kalan açıklar raporda + rotalı SVG'de işaretli + Stüdyo'da listeli.
- Stüdyo kart işi varsayılan deep. Kristal sabit izi + facing yerleşim; tvs_local bloğu. Ayrıntı: HANDOFF.md.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör hamlesi, MCU yön denemesi, escape kuralı,
  müzakereli yerel rota (wip/*). Ders: açıkların darboğazı MCU pin çıkışı; vekil ölçü (HPWL/RUDY) rotayı öngörmez.

## Sıradaki adım
1. Yapıldı: hesap güvenliği, sorumluluk notu, kalite panosu, 6 yeni blok (toplam 48: STM32L433, STM32G031, ESP32-C6 dahil). Sırada: kart
   boyutu tahmini ~%8 küçük (eth/rtd denemelerinde yerleşim yasal değil → elle büyütme gerekti).
2. İşin sonunda (kullanıcı kararı): ANTHROPIC_API_KEY ile architect-eval, Blok Ustası (W5500, MAX31865), tanıtım videosu.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o out/bench` (~1 sa); ön eleme `--placement-only` (~2 dk).
- Regresyon testi: tests/test_four_layer.py::test_gateway_routes_on_four_layers (slow).

## Açık kararlar / kullanıcıdan beklenen
- Karar (30 Kas): kalan 1–3 açık bağlantıyı kullanıcı KiCad'de tamamlar.
- Karar (30 Kas): EMC olduğu gibi kalır; yeni EMC geliştirmesi bekleme listesinde. Odak: 0 açık bağlantı.
- Karar (30 Kas): API anahtarı gerektiren işler en sona.
- Kullanıcıdan: ANTHROPIC_API_KEY (ortam sırrı), GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları.
