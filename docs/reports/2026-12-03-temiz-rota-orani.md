# Temiz rota oranı — örnek kart seti (3 Aralık 2026, `main` @ `984308d`)

Faz D kabul ölçütü: "kart setinde temiz rota oranı ölçülür ve raporlanır". Komut: `hardforge pcb <örnek> --route
--no-cad`, her kart 2 koşu (rp2040_logger 4), 4 çekirdekli konteyner, varsayılan (derin olmayan) rota.

| Kart | Parça | Katman | Koşular (açık bağlantı / DRC hatası) | Temiz | SW düğümü |
|---|---|---|---|---|---|
| esp32c3_tracker | 35 | 2 | 0/0, 0/0 | 2/2 | — |
| thermostat | 24 | 2 | 0/0, 0/0 | 2/2 | — |
| plc_node | 74 | 2 | 0/0, 1/0 (GND) | 1/2 | 4.9 mm, via 0 |
| bm1 (ESP32-S3 CAN) | 44 | 2 | 0/1 (clearance), 1/0 | 0/2 | 6.0 mm, via 0 |
| gateway | 86 | 4 | 2/0, 3/0 | 0/2 | 5.4–5.8 mm, via 0 |
| rp2040_logger | 45 | 4 | 8/0, 2/0, 2/0, 2/0 | 0/4 | — |

- **Temiz koşu oranı: 5/14 (%36)**; kart bazında en az bir temiz koşu: 3/6.
- **Ortalama açık bağlantı**: 1.5 (rp2040'ın 8'lik aykırı koşusu hariç 1.0). Parite (kart = şema) 14/14 temiz.
- Açıkların yeri yine MCU pin çıkışı ve yoğun bölge: RS-485 DIR/RX (gateway), QSPI/SWCLK/+3V3 (RP2040), UART (BM1).
- rp2040_logger: 8 açık tek koşu, sonraki 3 koşu 2'şer (geçmiş ölçüm 1–2) → rota varyansı; gerileme kanıtı yok.
- **Yeni ölçü — anahtarlama düğümü**: tüm buck SW düğümleri 4.9–6.0 mm, via yok (sınır 8 mm). Buck-boost
  test kartı (imu_bb) L1 3.6 mm; L2 için de kural eklendi. Buck döngüsü rota kalitesi bu kartlarda sorun değil.

## Önceki ölçümle karşılaştırma
- bench temeli (aynı koşullar): gateway 1, datalogger 3 (son 2), BM1 0.5. Bu set: gateway 2.5, BM1 0.5 (+1 clearance).
  Gateway bu konteynerde main'de de 2–3 ölçülmüştü (STATE: rota varyansı).
- Basit/orta kartlar (≤ 75 parça, 2 katman) çoğunlukla temiz; 4 katmanlı yoğun MCU kartları 2 açıkta takılıyor.

## Sonuç ve öneri
- Karar (2 Ara) geçerli: kalan 1–3 açık kullanıcıya listelenir, KiCad'de tamamlanır (Stüdyo işaretli gösterir).
- Hizmette "en iyi koşu": aynı kartı 2 kez rota edip daha az açıklıyı sunmak bu sette temiz kart oranını
  3/6'dan değiştirmez ama ortalama açığı ~1.5 → ~0.7'ye indirir (koşu başına +1–4 dk).
- Sonraki teknik iş: QSPI/RP2040 pin çıkışı (flash yerleşimi), BM1 clearance hatasının kaynağı.
