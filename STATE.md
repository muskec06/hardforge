# STATE — HardForge (2026-12-02)

## Son yapılanlar
- input_protection_ideal_diode (sigorta + SMAJ33CA + LM74700 + DMN6140L, 12/24 V, ≤ 2 A): SS110'un 0.5 V düşümü yerine ~0.1 Ω. Kör eval 7/7; BM1 bu blokla 2 koşu 0 açık/0 DRC.
- reverse_protection_pmos (AO3401A, Li-ion ters kutup, şarj yönünde de iletir); klemens pinleri isteğe bağlı (boşsa NC; pin değişiminde NC adı da taşınır). Test kartı 0/0 ve 1 açık, eval 13/13.
- Yeni bloklar: power_mux_tps2116 (USB öncelikli güç yolu), imu_lsm6dso; I2C adres denetimi LIS3DH/LSM6/SHT3x; @I2C_SCL ESP32'de çalışır.
- Mimar eval (oturum içi Sonnet, anahtarsız): 153/153. Düzeltme: ESP32/nRF I2C sahte ORPHAN uyarısı + adres denetimi; buck dalgalanması anma akımına göre.
- Yuvarlama sonrası çakışma yeniden yerleştirilir (L433 50×40 sabit kart yasal); Freerouting yolları mutlak.
- Model finali (17 vaka = 9 + 8 zor, ×2, OpenRouter): Sonnet 5.5 1.000 $1.90/koşu; Haiku 5.5 0.996 $0.19;
  MiniMax M3.1 Flash 0.996 $0.29; DeepSeek V4.1 Flash 0.996 $0.36; GLM 5.3 Flash 0.993 $0.12; GLM FlashX 0.992 $0.35.
  Zor vakalar da doydu (hepsi ≥63/64). Derleyici: Hz/F parametresi birimsiz reddedilir; param kısayolu hatası düzeldi.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör hamlesi, MCU yön denemesi, escape kuralı,
  müzakereli yerel rota (wip/*), 4 katmanda daha sık ilk boyut (gateway doluluk 0.50/0.55: açık 1 → 2.5/6). Ders: açıkların darboğazı MCU pin çıkışı; vekil ölçü (HPWL/RUDY) rotayı öngörmez.

## Sıradaki adım
1. Açık rota işi yok. GND ped düzeltme izi artık keepout'u kesmez (bench kartlarında bakır birebir aynı).
2. Blok adayı: eFuse (TPS2660, 24 V endüstriyel aşırı akım/gerilim); 48 V takviyeli kamyon girişi (65 V üstü).
   Kullanıcı kararı: tanıtım videosu.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o out/bench` (~1 sa); ön eleme `--placement-only` (~2 dk).
- Bench temel: gateway 1 açık (bu konteynerde main de 2–3: rota varyansı), datalogger 3 (şimdi 2), BM1 0.5; regresyon: test_four_layer.py (slow).

## Açık kararlar / kullanıcıdan beklenen
- Karar (1 Ara): Studio modeli Haiku 5.5, yedek GLM 5.3 Flash (OpenRouter; HARDFORGE_MODEL ile değişir).
- Karar (2 Ara): kalan açıkları kullanıcı KiCad'de tamamlar (0–3); yoğun MCU kartında önce LQFP32 bloğu.
- Karar (30 Kas): EMC olduğu gibi kalır; yeni EMC geliştirmesi bekleme listesinde. Odak: 0 açık bağlantı.
- Kullanıcıdan: GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları (OpenRouter anahtarı ortamda).
