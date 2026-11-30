# STATE — HardForge (2026-11-29)

## Son yapılanlar
- `hardforge bench`: referans kartlar × 2 koşu, temel ölçümle karşılaştırma (evals/bench_baseline*.json).
  Temel: gateway 1 açık, datalogger 3, BM1 0.5 (1/2 temiz); EMC 11/11, 8/8, 11–13/16.
- Kristal: sabit iz (uzak ped → MCU pini), EMC bağ kırıcı, facing yerleşim terimleri (koridor, yön, sıra, hiza).
  Datalogger 1 açık, DRC 0, EMC 8/8 (kristal 11.6 mm); gateway 4K 1 açık, DRC 0, EMC 11/11.
- tvs_local bloğu (konnektör pini TVS); datalogger +24V döngü beslemesi korundu (ESD_DISTANCE geçti).
- Facing kuralı (stm32g431_min, yalnız PF0) tutuldu. Oturum kuralları planowl'dan uyarlandı. Ayrıntı: HANDOFF.md.

## Sıradaki adım
- Rota tamamlama (wip/finish): tekli 90→81; müzakereli yerel rota uzlaşmadı (MCU çevresi kapasite sınırında).
- Yapıldı: rota tamamlama (tekli) akışta; kalan açıklar raporda + SVG'de işaretli + Stüdyo'da listeli (kullanıcı KiCad'de tamamlar).
- Onarım turu en etkili açık azaltıcı (gateway 8–10→2–3, BM1 2→0) → kalır; 2. tur denendi, faydasız (gateway 1→2, 2→3).
- Freerouting geçişleri 8/12 denendi: süre −%22/−%10 ama açıklar arttı → 20'de kaldı.
- Stüdyo kart işi varsayılan deep. Eşli konnektör hamlesi denendi, yerleşim maliyetini kötüleştirdi → alınmadı.
- Vekil ölçü (HPWL/RUDY) rotayı öngörmüyor: MCU yön denemesi HPWL −%14 ama rota 3 açık → alınmadı.
- Escape kuralı denendi: ilk rota gateway 8–10→3–4 ama onarım sonrası aynı (2–3), süre uzun → alınmadı (wip/escape).
0. Not: datalogger deep=True ile 0 açık (temiz, 12 dk). Gateway deep ile 3 açık, 27 dk.
1. Kalan tek açıklar: datalogger AI2, gateway NRST (4-20 mA / NRST rota yolu).
2. Izgara rota kontrolü (route/grid.py) ve yerleşim motoru 4 katmanı bilmiyor (kötümser).

## Ölçüm
- `flow.run(design, route=True, cad=False)` → rep["routing"] (errors, unconnected), rep["emc"]. Gateway ~11 dk, datalogger ~6 dk.
- Regresyon: tests/test_four_layer.py::test_gateway_routes_on_four_layers (slow).

## Açık kararlar / kullanıcıdan beklenen
- Karar (30 Kas): kalan 1–3 açık bağlantıyı kullanıcı KiCad'de tamamlar.
- Karar (30 Kas): EMC kontrolleri/kuralları olduğu gibi kalır (~1 sn, üretimi engellemez); yeni EMC geliştirmesi bekleme listesinde. Odak: 0 açık bağlantı.
- ANTHROPIC_API_KEY (ortam sırrı) → architect-eval, Blok Ustası (W5500, MAX31865), gerçek tanıtım videosu.
- GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları.
