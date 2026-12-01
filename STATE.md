# STATE — HardForge (2026-11-30)

## Son yapılanlar
- Sierra el kitaplarından (DFM/Clearance/DFA/Via): sierra profilleri kaynaklı; inceleme PART_TO_EDGE (SMD 0.635, THT 0.254 mm).
- Model sağlayıcı katmanı: --model claude-sonnet-5-5 | kimi-k3 (OpenAI uyumlu adaptör); eval raporunda $ maliyet.
- 3B modeli KiCad kütüphanesinde olmayan footprint'e gövde+yükseklikten STEP kutu (RJ45, USB-C); STEP'te eksik gövde kalmadı.
- Otomatik boyutlu kart yerleşimi yasal değilse %8 adımlarla (en çok 3) büyür (rtd: 63×37→68×40, 42/42).
- DFM: silk–pad özel DRC kuralı, maske köprüsü (fab profilleri); Studio'da fab seçimi (JLCPCB / Sierra).
- eth_w5500 + rtd_max31865 (PT100/PT1000, 4 telli; toplam 50 blok). README İngilizce. Deneme kartı
  (G431+W5500, 58×34, 2 kat): inceleme 37/37, 0 DRC, 5 açık. Blok-yerel diff pair adı düzeltildi (uzunluk/öncelik).
- Tanıtım: 3 video (genel, Studio, motor; docs/media/promo, MP4 commit edilmez) + yatırımcı sunumu (claude.ai artifact).
- Bench temel: gateway 1 açık, datalogger 3, BM1 0.5 (1/2 temiz); EMC 11/11, 8/8, 11–13/16.
- Stüdyo kart işi varsayılan deep. Kristal sabit izi + facing yerleşim; tvs_local bloğu. Ayrıntı: HANDOFF.md.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör hamlesi, MCU yön denemesi, escape kuralı,
  müzakereli yerel rota (wip/*), 4 katmanda daha sık ilk boyut (gateway doluluk 0.50/0.55: açık 1 → 2.5/6). Ders: açıkların darboğazı MCU pin çıkışı; vekil ölçü (HPWL/RUDY) rotayı öngörmez.

## Sıradaki adım
1. Anahtarlar gelince: architect-eval 9 istek × (Opus 5.5, Sonnet 5.5, Kimi K3) × 2; ucuz model Opus'un ≥%90'ı → Studio varsayılanı.
2. İşin sonunda (kullanıcı kararı): ANTHROPIC_API_KEY ile architect-eval, Blok Ustası (W5500, MAX31865), tanıtım videosu.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o out/bench` (~1 sa); ön eleme `--placement-only` (~2 dk).
- Regresyon testi: tests/test_four_layer.py::test_gateway_routes_on_four_layers (slow).

## Açık kararlar / kullanıcıdan beklenen
- Karar (30 Kas): kalan 1–3 açık bağlantıyı kullanıcı KiCad'de tamamlar.
- Karar (30 Kas): EMC olduğu gibi kalır; yeni EMC geliştirmesi bekleme listesinde. Odak: 0 açık bağlantı.
- Karar (30 Kas): API anahtarı gerektiren işler en sona.
- Kullanıcıdan: ANTHROPIC_API_KEY (ortam sırrı), GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları.
