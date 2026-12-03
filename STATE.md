# STATE — HardForge (2026-12-03)

## Son yapılanlar
- Faz D ölçümü (docs/reports/2026-12-03-temiz-rota-orani.md): 6 örnek × 2 koşu, temiz 5/14, ort. açık 1.5; basit kartlar temiz, 4 katman yoğun MCU kartları ~2 açık. Rota raporunda SW düğümü (uzunluk/via): tüm buck'lar 4.9–6 mm, via 0.
- buckboost_tps63001 (1.8–5.5 V → 3.3 V, Li-ion + USB; TI SLVS520C devresi, buckboost.tps6300x tepe akım): imu kartı 2×0/0. Eval vakaları LDO yerine bunu da kabul eder.
- Mimar blok listesi tek satır/blok (45 KB JSON → 13 KB); kör eval 23 vaka 210/211 (aynı). TVS kenetleme denetimi rayı sigorta/FET/Schottky/şönt üzerinden izler (DRV8871 45 V: ajan bulgusu); istem: çıplak net uç değil, propose biçimi; AP2112K başlığında 5 V ısı sınırı.
- Tam mimar eval 210/211: tek kayıp motor i_trip (ideal diyot 2 A sınırı ajanı akımı düşürmeye itti) → ideal diyota NTMFS016N06 (≤5 A) seçeneği + uyarı ipucu; tekrar 10/10, motor kartı 2×0/0. buck.stage düşük dalgalanma uyarısı (5 V girişte yanlış alarm) VIN ≥ 2·VOUT'ta değerlendirilir.
- buck_lm5164 (6–100 V, COT + Type-3 dalgalanma ağı, TI örneğiyle aynı değerler); input_protection_auto'ya SMAJ58A (48 V takviyeli kamyon); yeni denetim TVS_CLAMP_OVER_RATING. Kör eval 12/12; kamyon kartı 2×0/0.
- efuse_tps2660 (24 V PLC: 0.1–2.2 A akım sınırı, −60 V ters kutup, UV/OV kesme, RTN ayrı net): test kartı 2×0/0, kör eval 10/10. fuse.select: sigorta giriş akımından.
- input_protection_ideal_diode (sigorta + SMAJ33CA + LM74700 + DMN6140L, 12/24 V, ≤ 2 A): SS110'un 0.5 V düşümü yerine ~0.1 Ω. Kör eval 7/7; BM1 bu blokla 2 koşu 0 açık/0 DRC.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör hamlesi, MCU yön denemesi, escape kuralı,
  müzakereli yerel rota (wip/*), 4 katmanda daha sık ilk boyut (gateway doluluk 0.50/0.55: açık 1 → 2.5/6). Ders: açıkların darboğazı MCU pin çıkışı; vekil ölçü (HPWL/RUDY) rotayı öngörmez.

## Sıradaki adım
1. Reddedilen onarım turu artık pin değişimini geri alır (main'de; bench: gateway 2/2 varyans — geri alma orada hiç çalışmadı, datalogger 2/2, bm1 0.5).
2. Örnek plc_node (74 parça, 2 katman): rota 0/0 ve 1 GND açık (eFuse GND pini RTN pedinin yanında). Blok adayı: kullanıcı isteğine göre; kütüphane 64 blok, koruma/güç ailesi tamam (obd_terminal 12/24 V + J1939 pinleri).
3. Ajan geri bildirimi işlendi (bilinmeyen port → '@FUNC' önerisi + yakın adlar; buck giriş aralığı denetimi; INA219 şönt ≥0.5 W'ta düşük PGA aralığı). CAN alıcı-verici → CAN'sız MCU pini artık hata (CAN_PIN_NO_CONTROLLER; PIN_MUX 'bu MCU'da CAN yok' der); header_uart_swd TX/RX isteğe bağlı (yalnız SWD).

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o out/bench` (~1 sa); ön eleme `--placement-only` (~2 dk).
- Bench temel: gateway 1 açık (bu konteynerde main de 2–3: rota varyansı), datalogger 3 (şimdi 2), BM1 0.5; regresyon: test_four_layer.py (slow).

## Açık kararlar / kullanıcıdan beklenen
- Karar (3 Ara): rota sonu ≤10 µm aralık hatası (Freerouting 45° yuvarlaması) yalnız o iz parçası inceltilerek giderilir (fab min iz altına inmez); bench: BM1 1/2 temiz (inceltme yalnız orada çalıştı, o koşuyu temizledi), gateway 3 (inceltme hiç çalışmadı → varyans), datalogger 2. 'En iyi 2 koşu' hizmette şimdilik yok (sunucu süresi ×2).
- Karar (1 Ara): Studio modeli Haiku 5.5, yedek GLM 5.3 Flash (OpenRouter; HARDFORGE_MODEL ile değişir).
- Karar (2 Ara): kalan açıkları kullanıcı KiCad'de tamamlar (0–3); yoğun MCU kartında önce LQFP32 bloğu.
- Karar (30 Kas): EMC olduğu gibi kalır; yeni EMC geliştirmesi bekleme listesinde. Odak: 0 açık bağlantı.
- Kullanıcıdan: GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları (OpenRouter anahtarı ortamda).
