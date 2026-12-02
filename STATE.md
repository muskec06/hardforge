# STATE — HardForge (2026-12-02)

## Son yapılanlar
- Yeni bloklar: battery_liion_jst (kutup parametreli), header_uart; `when: "!{p}"`. Test kartı 0/0, eval vakası 12/12.
- Mimar eval (oturum içi Sonnet, anahtarsız): 153/153. Düzeltme: ESP32/nRF I2C sahte ORPHAN uyarısı + adres denetimi; buck dalgalanması anma akımına göre.
- boost_tlv61070a, load_switch_tps22917. Yerleşim: röle/şebeke pedlerinin 3 mm HV açıklığına başka parça giremez (önce DRC 2 hata; şimdi 0/0, bench aynı).
- Yuvarlama sonrası çakışma yeniden yerleştirilir (yalnızca yasal tohum yoksa seçilir): L433 pt100 50×40 sabit kart
  artık yasal. Freerouting göreli -o yolunda DSN bulamıyordu → yollar mutlak. Bench: kartlar main ile aynı yerleşir.
- Model finali (17 vaka = 9 + 8 zor, ×2, OpenRouter): Sonnet 5.5 1.000 $1.90/koşu; Haiku 5.5 0.996 $0.19;
  MiniMax M3.1 Flash 0.996 $0.29; DeepSeek V4.1 Flash 0.996 $0.36; GLM 5.3 Flash 0.993 $0.12; GLM FlashX 0.992 $0.35.
  Zor vakalar da doydu (hepsi ≥63/64). Derleyici: Hz/F parametresi birimsiz reddedilir; param kısayolu hatası düzeldi.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör hamlesi, MCU yön denemesi, escape kuralı,
  müzakereli yerel rota (wip/*), 4 katmanda daha sık ilk boyut (gateway doluluk 0.50/0.55: açık 1 → 2.5/6). Ders: açıkların darboğazı MCU pin çıkışı; vekil ölçü (HPWL/RUDY) rotayı öngörmez.

## Sıradaki adım
1. Açık iş yok (rota); kalan klemens blokları (2 pin, OBD sabit pinout) swappable gerektirmez.
2. Blok adayı: eFuse/ideal diyot (güç yolu), IMU (LSM6DSO); terminal pasif pinleri için isteğe bağlı port.
   Kullanıcı kararı: tanıtım videosu.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o out/bench` (~1 sa); ön eleme `--placement-only` (~2 dk).
- Bench temel: gateway 1 açık (bu konteynerde main de 2–3: rota varyansı), datalogger 3 (şimdi 2), BM1 0.5; regresyon: test_four_layer.py (slow).

## Açık kararlar / kullanıcıdan beklenen
- Karar (1 Ara): Studio modeli Haiku 5.5, yedek GLM 5.3 Flash (OpenRouter; HARDFORGE_MODEL ile değişir).
- Karar (2 Ara): kalan açıkları kullanıcı KiCad'de tamamlar (0–3); yoğun MCU kartında önce LQFP32 bloğu.
- Karar (30 Kas): EMC olduğu gibi kalır; yeni EMC geliştirmesi bekleme listesinde. Odak: 0 açık bağlantı.
- Kullanıcıdan: GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları (OpenRouter anahtarı ortamda).
