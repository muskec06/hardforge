# Genel değerlendirme — 30 Kasım 2026

## Çalışan
- Uçtan uca hat: tasarım (YAML/Mimar) → şema + ERC → yerleşim → rota (+ onarım turu, ikinci dalga, tamamlama) →
  DRC/EMC/inceleme → üretim (Gerber, delik, BOM, CPL) + CAD (KiCad, STEP, GLB, PDF, ODB++, IPC-2581).
- Stüdyo (İngilizce): şema, blok grafiği, sürüm/fark, kart sekmesi, 3D, indirmeler; tarayıcıda uçtan uca denendi.
- 42 doğrulanmış blok (şimdi 48), 5 örnek; regresyon ölçümü `hardforge bench` (temel: gateway 1, datalogger 3, BM1 0.5 açık).

## Eksikler — ürünü engelleyen (kullanıcı kararı / girdisi gerekir)
1. **LCSC numaraları**: hiçbir blokta doğrulanmış LCSC yok → her kartta üretim "needs attention"; JLCPCB'ye gerçek
   yükleme testi yapılmadı. (Kullanıcı: LCSC verisi ya da onaylı tedarik API'si.)
2. **API anahtarı**: Mimar (doğal dil → tasarım), Blok Ustası, Mimar değerlendirmesi, tanıtım videosu çalışmıyor.
3. **Barındırma**: sunucu/bulut, veri bölgesi, alan adı yok; Dockerfile var ama dağıtım yok.
4. **CI**: GitHub Actions faturalandırma yüzünden çalışmıyor (testler yalnız oturumlarda koşuyor).
5. **Hukuk**: kullanım şartları, gizlilik/KVKK-GDPR metni, "mühendis onayı gerekir" sorumluluk reddi yok.
6. **Hedef kitle ve fiyat**: SERVICE.md'deki açık kararlar (hobi mi ekip mi, ücretsiz katman, plan sınırları).

## Eksikler — benim yapabileceklerim (karar gerektirmez)
7. **Hesap güvenliği**: giriş deneme sınırı yok, parola sıfırlama yok (e-posta servisi yok), hesap/tasarım silme
   yok (GDPR "silme hakkı" için gerekli).
8. **Sitede sorumluluk notu**: çıktıların mühendis onayı gerektirdiği, EMC/güvenlik kontrollerinin sertifika olmadığı.
9. **Dil tutarlılığı**: site İngilizce; README ve CLI (`hardforge …` çıktıları) Türkçe.
10. **Kalite panosu** (MVP madde 6): iş süresi, açık/hata oranı — bench verisi var, sitede yok.
11. **Kütüphane genişliği**: MCU seçimi dar (STM32F1/G4, RP2040, ESP32-S3/C3); nRF52, STM32 L/H, Ethernet (W5500),
    RTD (MAX31865) yok — son ikisi Blok Ustası (anahtar) bekliyor; elle küratörlü bloklar eklenebilir.
12. **Rota**: kalan 1–3 açık kullanıcıya bırakıldı (karar); 1 kartta temiz çıkış ~%50 (BM1), gateway/datalogger 0/2.

## Öneri sırası
- Ben (hemen): 7 → 8 → 9 → 10, sonra 11 (elle bloklar).
- Kullanıcı: 1 (LCSC), 3 (barındırma), 4 (CI billing), 5 (hukuk metni), 6 (fiyat/kitle); en sonda 2 (API anahtarı).
