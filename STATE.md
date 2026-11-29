# STATE — HardForge (2026-11-29)

## Son yapılanlar
- Oturum kuralları planowl'dan uyarlandı (CLAUDE.md: okuma sırası, token disiplini, main yeşil, yarım adım, raporlama; .gitignore).
- a91e2dc Yerleşim: "facing near" kuralı (kristal OSC pinleri hizasında, IC gövdesi dışında). Datalogger: 3→2 açık, DRC 0.
- 0492a31 stm32g431_min: facing kuralı yalnız PF0'da (PF0+PF1 gateway'i 4 açığa çıkardı). Gateway ölçümü yapılmadı.
- Önceki durum: 42 blok, Stüdyo, 4 katman (gateway 4K 1–2 açık, DRC 0, EMC 11/11). Ayrıntı: HANDOFF.md.

## Sıradaki adım
1. [devam] PF0-only facing kuralıyla ölç: gateway 4K (tests/test_four_layer.py, slow) + analog_datalogger.
   Hedef: gateway ≤2 açık DRC 0, datalogger ≤2 açık DRC 0. Kötüyse kuralı ayarla/geri al.
2. Sonucu HANDOFF/ROADMAP'e işle.
3. Sonra: yoğun kartlarda kalan 1–3 açık; ızgara rota kontrolü (route/grid.py) ve yerleşim motoru 4 katmanı bilmiyor.

## Açık kararlar / kullanıcıdan beklenen
- ANTHROPIC_API_KEY (ortam sırrı) → architect-eval, Blok Ustası (W5500, MAX31865), gerçek tanıtım videosu.
- GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları.
