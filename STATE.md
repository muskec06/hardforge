# STATE — HardForge (2026-12-03)
## Son yapılanlar (ayrıntı HANDOFF.md "3 Ara (devam)")
- Rakip raporu (docs/reports/2026-12-03-rakip-degerlendirme.md) önerileri 1–6 bitti:
  MCP'de Mimar araçları (Claude Code'dan tasarım) · /library açık blok kataloğu · açık kalan kartta 2. rota ·
  salt okunur paylaşım bağlantısı /s/<token> · mevcut KiCad şeması denetimi (`hardforge check x.kicad_sch`, MCP hf_review_schematic) ·
  galeriye 3 örnek (kamyon CAN, motor sürücü, IMU güç yolu; hepsi 2×0 açık/0 DRC).
- SW düğümü: sınır 8 mm + düğümdeki her ek ped için 3 mm (BST kondansatörü, dalgalanma ağı) → kamyon 9.7/14 ✔.
  TPS63001 bobini iki pinle de tutulur: L2 11–23 mm → 8.1 mm, 4/4 koşu 0/0. /library'de "bu blokla başla". Web'de şema yükleyip denetleme (.kicad_sch / .net).
- 2. ölçüm (docs/reports/2026-12-03-temiz-rota-orani-2.md): 9 kart, temiz koşu 10/18, ort. açık 0.78; 7/9 kartın temiz koşusu var.
  → Hizmet açık kalan kartı varsayılan olarak bir kez daha rota eder (tries=2). Paylaşım sayfası sürümün kartını gösterir.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör, MCU yön, escape kuralı, müzakereli rota,
  sık ilk boyut, rp2040 flaş (SCLK ve SS'ye facing). Ders: darboğaz MCU pin çıkışı; vekil ölçü rotayı öngörmez.
- KiCad 10'a geçildi (10.0.8; rapor kicad10-gecis). Sonradan bulunan 2 kırılma düzeltildi: kart ağları satır içi `(net "ad")`
  (SW/çift ölçüleri), SWIG GetItem→ResolveItem (bitirme adımı sessizce çalışmıyordu). Bench yeniden alındı.

## Sıradaki adım (aday)
1. Teknik kuyruk boşaldı: RP2040 2 açık kapandı (10 deneme); SWIG→IPC API KiCad 11'i bekler (başsız API yok).
2. Kullanıcı kararı bekleyenler ilerlemenin önünde: barındırma (imaj KiCad 10 ile yeniden), LCSC verisi, CI.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o <abs>` (~1 sa); ön eleme `--placement-only`. Temel (3 Ara, KiCad 10 + finish düzeltmesi): gateway 2.5, datalogger 1.5, BM1 0.5 (eşik +0.75 açık).
- Spec değişikliğinde hızlı kanıt: tüm örneklerin build_spec çıktısı önce/sonra karşılaştırılır.

## Açık kararlar / kullanıcıdan beklenen
- Karar (3 Ara): ≤10 µm aralık hatası iz inceltmeyle giderilir; açık kalan kart 2. kez rota edilir (varsayılan, ek süre yalnız o kartta).
- Karar (1–2 Ara): Studio modeli Haiku 5.5 (yedek GLM 5.3 Flash); kalan açıkları kullanıcı KiCad'de bitirir.
- Kullanıcıdan: GitHub billing (CI), LCSC numaraları, barındırma/fiyat, tanıtım videosu.
- Silinebilir uzak branch: wip/rp2040-flash-facing, shave, catalog-list, swap-undo, pour-keepout, kicad10, k10-net-format.
