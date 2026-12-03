# Temiz rota oranı, 2. ölçüm — 9 örnek kart (3 Aralık 2026, `main` @ `5eaa57b`)

Komut: `hardforge pcb <örnek> --route --no-cad`, her kart 2 koşu, varsayılan rota. İlk ölçüm: 2026-12-03-temiz-rota-orani.md.

| Kart | Katman | Koşular (açık/DRC) | Kalan açıklar | SW düğümü |
|---|---|---|---|---|
| esp32c3_tracker | 2 | 0/0, 1/0 | ACC_INT | — |
| thermostat | 2 | 1/0, 0/0 | NRST | — |
| plc_node | 2 | 0/0, 1/0 | GND | ✔ |
| bm1 | 2 | 0/0, 1/0 | GND | ✔ |
| gateway (QFN48) | 4 | 2/0, 3/0 | RS-485 DIR/RX/TX, FDCAN_RX, DI1 | ✔ |
| rp2040_logger (QFN56) | 4 | 2/0, 2/0 | QSPI_SD0/SD1, GND | — |
| truck_can_node (yeni) | 2 | 0/0, 0/0 | — | 9.7/14 mm ✔ |
| motor_driver (yeni) | 2 | 0/0, 0/0 | — | ✔ |
| imu_powerpath (yeni) | 2 | 0/0, 0/0 | — | L1 5.6, L2 8.1 mm |

- **Temiz koşu: 10/18 (%56)** (önce 5/14); ortalama açık 0.78 (önce 1.5). DRC hatası 0/18 (iz inceltme sonrası).
- **En az bir temiz koşusu olan kart: 7/9.** Küçük kartların açıkları tek koşuda 1 tane ve varyans: tracker
  yerleşimi ilk ölçümle bayt bayt aynı (35/35 parça), fark yalnız Freerouting'de.
- Karar: hizmette kart açık kalırsa bir kez daha rota edilir, iyisi tutulur (varsayılan; `tries: 1` kapatır).
  Bu sette beklenen temiz kart oranı 7/9; ek süre yalnız açık kalan kartlarda (+1–4 dk).
- Kalan darboğaz değişmedi: QFN48/QFN56 MCU pin çıkışı (gateway, rp2040). Gateway sınıfında çözüm LQFP32
  (stm32g431k_min; Mimar ≤~20 sinyal pininde seçiyor, 3 ağ geçidi tasarımı 0/0). RP2040'ın küçük paketi yok.
- TPS63001 bobini iki pinle tutuldu: L2 düğümü 11–23 mm → 8.1 mm (4/4 koşu 0/0).
