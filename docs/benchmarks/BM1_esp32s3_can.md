# BM1 — ESP32-S3 CAN / OBD2 adaptörü (referans kart #1)

Kaynak: How To Electronics, "Human vs AI PCB Design: Which Board Actually Works?" (Vector + KiCad,
Claude Opus 5.5 High). Aynı girdiyi HardForge'a verip Vector ve insan tasarımıyla kıyaslayacağız.

## Girdi (videodaki prompt, birebir anlam)
1. Şema: ESP32-S3; kod yükleme ve UART için CP2104.
2. Güç araç aküsünden → 3.3 V buck dönüştürücü.
3. ESP32 ile çalışan herhangi bir CAN transceiver.
4. Güç göstergesi LED.
5. 5 pinli konnektör: VCC, GND, CANH, CANL (OBD aracı için).
6. PCB: 50 × 35 mm.

**HardForge varsayılan üretim profili:** 2 katman, tek yüz montaj, JLCPCB kuralları. Katman/yüz artışı
yalnızca gerekçeli öneri + kullanıcı onayıyla.

## Vector'ün ürettiği (videodan) — şema tarafı: hedefimiz en az bu seviye
| Alt sistem | Vector'ün seçimi |
|---|---|
| Giriş koruma | 0.5 A sigorta, SS110 Schottky ters polarite, ek koruma diyotu (TVS) |
| Konnektör | 5 pin klemens: VBAT, GND×2, CANH, CANL + OBD2 pin notu |
| Buck | LMR36510; datasheet örneğiyle aynı FB 100k/43.2k, 22 µH, EN'de 100k pull-up, uygun gerilimli çıkış kapasitörleri |
| MCU | ESP32-S3 modülü, BOOT + EN butonları, EN pull-up/kapasitör |
| CAN | SN65HVD230 + dekuplaj, jumper'lı 120 Ω sonlandırma, NUP2105L ESD |
| USB-C | CC1/CC2 5.1 kΩ, D+/D-, USB ESD |
| USB-UART | CP2104 + VBUS/güç kapasitörleri, UART'ta 470 Ω seri |
| Otomatik programlama | 2× MMBT3904 + 10 kΩ (insan tasarımında eksikti) |
| LED | Yeşil LED + 1 kΩ |

Süreler: şema 10–15 dk, yerleşim ~15 dk, yönlendirme >30 dk. Çıktılar: Gerber, BOM, CPL (JLCPCB kabul etti).

## Vector'ün zayıf kaldığı yerler → HardForge kuralları (ölçülebilir)
| # | Videodaki eleştiri | Kural kodu | Ölçüm / eşik (başlangıç değeri) |
|---|---|---|---|
| 1 | İstenmeden 4 katman | `LAYER_BUDGET` | Profildeki katman sayısı aşılırsa ihlal (onaysız) |
| 2 | Parçalar iki yüzde (maliyet) | `SINGLE_SIDE` | Profil tek yüz ise B.Cu'da parça = ihlal |
| 3 | ESP32 dekuplajları arka yüzde, ince iz + via | `DECAP_PROXIMITY` | Aynı yüz, pad-pad ≤ 2 mm (bloktaki max_mm), aradaki iz via'sız, genişlik ≥ 0.3 mm |
| 4 | Buck bobini bakır/akım döngüsü kötü | `BUCK_HOT_LOOP` | Cin–IC VIN–GND döngü alanı ≤ eşik; SW düğümü bakırı minimum; bobin IC SW pinine ≤ 3 mm |
| 5 | Bobin ESP32 pinleri ve antene yakın | `NOISY_KEEPOUT` | SW düğümü/bobin ↔ anten keep-out ≥ 10 mm, ↔ MCU ≥ 5 mm |
| 6 | BOOT/RESET butonları arka yüzde | `UI_ACCESS` | Buton/LED/konnektör üst yüzde ve erişilebilir (kenara yakın / engelsiz) |
| 7 | BOM'da MPN/tedarikçi yok | `BOM_COMPLETE` | Her satırda MPN + LCSC/JLC kodu + stok durumu |
| 8 | Optimize sürüm için "saatler/1 gün" ek prompt | `TIME_TO_CLEAN` | Kullanıcı düzeltme turu sayısı ve toplam süre |

Vector'ün iyi yaptığı ve bizim de **kural olarak** zorunlu tutacağımız: USB-C kenarda, CP2104 USB'ye
yakın, ESP32 anten keep-out'u, harici konnektör kenarda, güç izleri akıma göre kalın.
(`EDGE_CONNECTOR`, `ANTENNA_KEEPOUT`, `NEAR(CP2104, USB)`, `TRACE_WIDTH_BY_CURRENT`)

## Kabul kriteri (HardForge v1)
- Şema: yukarıdaki tablo ile işlevsel eşdeğer, ERC temiz, tüm pinler resmi kütüphaneyle doğrulanmış.
- PCB: 50×35 mm, 2 katman, tek yüz; 1–6 numaralı kurallarda 0 ihlal; DRC 0; Gerber JLCPCB'ye kabul.
- BOM: %100 MPN + LCSC kodu.
- Toplam süre < Vector (≈60 dk); birden fazla yerleşim adayı.
