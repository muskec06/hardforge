# STATE — HardForge (2026-12-01)

## Son yapılanlar
- stm32g431k_min (LQFP32 0.8 mm): ağ geçidi açıkları 3–7 → 0 (3 tasarım ×2 koşu); mimar ≤~20 pin için bunu seçer.
- Model finali (17 vaka = 9 + 8 zor, ×2, OpenRouter): Sonnet 5.5 1.000 $1.90/koşu; Haiku 5.5 0.996 $0.19;
  MiniMax M3.1 Flash 0.996 $0.29; DeepSeek V4.1 Flash 0.996 $0.36; GLM 5.3 Flash 0.993 $0.12; GLM FlashX 0.992 $0.35.
  Zor vakalar da doydu (hepsi ≥63/64). Derleyici: Hz/F parametresi birimsiz reddedilir; param kısayolu hatası düzeldi.
- Sierra el kitaplarından (DFM/Clearance/DFA/Via): sierra profilleri kaynaklı; inceleme PART_TO_EDGE (SMD 0.635, THT 0.254 mm).
- Model sağlayıcı katmanı: claude-*, kimi-k3, vendor/model → OpenRouter; eval raporunda $ maliyet (faturalı).
- 3B modeli KiCad kütüphanesinde olmayan footprint'e gövde+yükseklikten STEP kutu (RJ45, USB-C); STEP'te eksik gövde kalmadı.
- Otomatik boyutlu kart yerleşimi yasal değilse %8 adımlarla (en çok 3) büyür (rtd: 63×37→68×40, 42/42).

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör hamlesi, MCU yön denemesi, escape kuralı,
  müzakereli yerel rota (wip/*), 4 katmanda daha sık ilk boyut (gateway doluluk 0.50/0.55: açık 1 → 2.5/6). Ders: açıkların darboğazı MCU pin çıkışı; vekil ölçü (HPWL/RUDY) rotayı öngörmez.

## Sıradaki adım
1. Açık bağlantılar QFN48'e özgü (F103 LQFP48 MCU pinleri temiz). Sıradaki aday: röle kontak ağlarında açık (thermostat HEAT_*), sabit boyutlu kartta yasal olmayan yerleşimde net uyarı.
2. İşin sonunda (kullanıcı kararı): ANTHROPIC_API_KEY ile architect-eval, Blok Ustası (W5500, MAX31865), tanıtım videosu.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o out/bench` (~1 sa); ön eleme `--placement-only` (~2 dk).
- Bench temel: gateway 1 açık, datalogger 3, BM1 0.5; regresyon: test_four_layer.py (slow).

## Açık kararlar / kullanıcıdan beklenen
- Karar (1 Ara): Studio modeli Haiku 5.5, yedek GLM 5.3 Flash (OpenRouter; HARDFORGE_MODEL ile değişir).
- Karar (2 Ara): kalan açıkları kullanıcı KiCad'de tamamlar (0–3); yoğun MCU kartında önce LQFP32 bloğu.
- Karar (30 Kas): EMC olduğu gibi kalır; yeni EMC geliştirmesi bekleme listesinde. Odak: 0 açık bağlantı.
- Kullanıcıdan: GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları (OpenRouter anahtarı ortamda).
