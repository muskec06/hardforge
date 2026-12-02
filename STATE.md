# STATE — HardForge (2026-12-02)

## Son yapılanlar
- buck_lm5164 (6–100 V, COT + Type-3 dalgalanma ağı, TI örneğiyle aynı değerler); input_protection_auto'ya SMAJ58A (48 V takviyeli kamyon); yeni denetim TVS_CLAMP_OVER_RATING. Kör eval 12/12.
- efuse_tps2660 (24 V PLC: 0.1–2.2 A akım sınırı, −60 V ters kutup, UV/OV kesme, RTN ayrı net): test kartı 2×0/0, kör eval 10/10. fuse.select: sigorta giriş akımından.
- input_protection_ideal_diode (sigorta + SMAJ33CA + LM74700 + DMN6140L, 12/24 V, ≤ 2 A): SS110'un 0.5 V düşümü yerine ~0.1 Ω. Kör eval 7/7; BM1 bu blokla 2 koşu 0 açık/0 DRC.
- reverse_protection_pmos (Li-ion ters kutup); klemens pinleri isteğe bağlı (boşsa NC, pin değişiminde taşınır).
- power_mux_tps2116, imu_lsm6dso; I2C adres denetimi. Mimar eval (oturum içi Sonnet, anahtarsız) 153/153 + yeni vakalar tam.
- Yuvarlama sonrası çakışma yeniden yerleştirilir (L433 50×40 sabit kart yasal); Freerouting yolları mutlak.
- Model finali (17 vaka = 9 + 8 zor, ×2, OpenRouter): Sonnet 5.5 1.000 $1.90/koşu; Haiku 5.5 0.996 $0.19;
  MiniMax M3.1 Flash 0.996 $0.29; DeepSeek V4.1 Flash 0.996 $0.36; GLM 5.3 Flash 0.993 $0.12; GLM FlashX 0.992 $0.35.
  Zor vakalar da doydu (hepsi ≥63/64). Derleyici: Hz/F parametresi birimsiz reddedilir; param kısayolu hatası düzeldi.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör hamlesi, MCU yön denemesi, escape kuralı,
  müzakereli yerel rota (wip/*), 4 katmanda daha sık ilk boyut (gateway doluluk 0.50/0.55: açık 1 → 2.5/6). Ders: açıkların darboğazı MCU pin çıkışı; vekil ölçü (HPWL/RUDY) rotayı öngörmez.

## Sıradaki adım
1. Açık rota işi yok. GND ped düzeltme izi artık keepout'u kesmez (bench kartlarında bakır birebir aynı).
2. Blok adayı: 24 V kamyon konnektörü (obd_terminal 12 V diye anlatılıyor); RS-485/CAN hat koruması bloklarda zaten var.
   Kullanıcı kararı: tanıtım videosu.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o out/bench` (~1 sa); ön eleme `--placement-only` (~2 dk).
- Bench temel: gateway 1 açık (bu konteynerde main de 2–3: rota varyansı), datalogger 3 (şimdi 2), BM1 0.5; regresyon: test_four_layer.py (slow).

## Açık kararlar / kullanıcıdan beklenen
- Karar (1 Ara): Studio modeli Haiku 5.5, yedek GLM 5.3 Flash (OpenRouter; HARDFORGE_MODEL ile değişir).
- Karar (2 Ara): kalan açıkları kullanıcı KiCad'de tamamlar (0–3); yoğun MCU kartında önce LQFP32 bloğu.
- Karar (30 Kas): EMC olduğu gibi kalır; yeni EMC geliştirmesi bekleme listesinde. Odak: 0 açık bağlantı.
- Kullanıcıdan: GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları (OpenRouter anahtarı ortamda).
