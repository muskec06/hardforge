# STATE — HardForge (2026-12-03)

## Son yapılanlar (ayrıntı HANDOFF.md "3 Ara (devam)")
- Rakip raporu (docs/reports/2026-12-03-rakip-degerlendirme.md) önerileri 1–6 bitti:
  MCP'de Mimar araçları (Claude Code'dan tasarım) · /library açık blok kataloğu · Stüdyo'da isteğe bağlı "2 koşu, iyisini seç" ·
  salt okunur paylaşım bağlantısı /s/<token> · mevcut KiCad şeması denetimi (`hardforge check x.kicad_sch`, MCP hf_review_schematic) ·
  galeriye 3 örnek (kamyon CAN, motor sürücü, IMU güç yolu; hepsi 2×0 açık/0 DRC).
- Faz D: örnek sette temiz rota 5/14, ort. açık 1.5 (docs/reports/2026-12-03-temiz-rota-orani.md); rota raporunda SW düğümü ölçümü.
- Kütüphane 65 blok / 94 parça; koruma/güç ailesi tamam (ideal diyot, eFuse, LM5164, TPS63001). Kör mimar eval 23 vaka 210/211.
- Denetimler: PIN_MUX, CAN_PIN_NO_CONTROLLER, TVS_CLAMP_OVER_RATING (ray boyunca), CHARGER_LOAD_SHARING.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör, MCU yön, escape kuralı, müzakereli rota,
  sık ilk boyut, rp2040 flash facing. Ders: darboğaz MCU pin çıkışı; vekil ölçü rotayı öngörmez.

## Sıradaki adım (aday)
1. Buck/buck-boost bobin yakınlığı: kamyon SW 9.7 mm, imu reg_L2 11–23 mm (hedef ≤8 mm) → near kuralı sıkılaştırma (bench gerekli).
2. Paylaşım sayfasına PCB önizlemesi; /library'den "bu blokla başla" bağlantısı.
3. Yoğun MCU kartlarında açık (LQFP32 bloğu fikri).

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o <abs>` (~1 sa); ön eleme `--placement-only`. Temel: gateway 1 (konteynerde 2–3 varyans), datalogger 3, BM1 0.5.
- Spec değişikliğinde hızlı kanıt: tüm örneklerin build_spec çıktısı önce/sonra karşılaştırılır.

## Açık kararlar / kullanıcıdan beklenen
- Karar (3 Ara): ≤10 µm aralık hatası iz inceltmeyle giderilir; "2 koşu" yalnız isteğe bağlı (sunucu süresi ×2).
- Karar (1 Ara): Studio modeli Haiku 5.5, yedek GLM 5.3 Flash (OpenRouter). Karar (2 Ara): kalan 0–3 açığı kullanıcı KiCad'de bitirir.
- Kullanıcıdan: GitHub billing (CI), LCSC numaraları, barındırma/fiyat, tanıtım videosu.
- Silinebilir uzak branch: wip/rp2040-flash-facing, wip/shave, wip/catalog-list, wip/swap-undo, wip/pour-keepout.
