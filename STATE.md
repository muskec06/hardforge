# STATE — HardForge (2026-11-29)

## Son yapılanlar
- Yeni blok tvs_local (konnektör pini TVS); datalogger'a +24V döngü beslemesi için eklendi → ESD_DISTANCE geçti.
  Datalogger: 1 açık, DRC 0, EMC 7/8 (yalnız CRYSTAL), inceleme 40/40.
- Facing kuralı (stm32g431_min, yalnız PF0) ölçüldü ve tutuldu:
  gateway 4K 2 açık (DI_COM, BOOT0), DRC 0, EMC 11/11.
  analog_datalogger 3→1 açık, DRC 0; kristal altı artık temiz. EMC 6/8: CRYSTAL uzunluk >15 mm, ESD_DISTANCE +24V.
- Oturum kuralları planowl'dan uyarlandı (CLAUDE.md, STATE.md, ignore dosyaları).
- Önceki: a91e2dc facing near kuralı, 0492a31 yalnız PF0. Ayrıntı: HANDOFF.md.

## Sıradaki adım
1. datalogger CRYSTAL: yasaklı varyant 16.1 mm (OSC_IN köşegen pede 2 via), yasaksız 14.7 mm ama altından NRST.
   Fikir: route_best eşitlikte kristal EMC'sini bağ kırıcı yap; kristal yönü / C_X yeri.
2. Yoğun kartlarda kalan 1–2 açık (gateway DI_COM/BOOT0; datalogger OSC_OUT/+3V3, koşuya göre değişiyor).
3. Izgara rota kontrolü (route/grid.py) ve yerleşim motoru 4 katmanı bilmiyor (kötümser).

## Ölçüm
- `flow.run(design, route=True, cad=False)` → rep["routing"] (errors, unconnected), rep["emc"]. Gateway ~11 dk, datalogger ~6 dk.
- Regresyon: tests/test_four_layer.py::test_gateway_routes_on_four_layers (slow).

## Açık kararlar / kullanıcıdan beklenen
- ANTHROPIC_API_KEY (ortam sırrı) → architect-eval, Blok Ustası (W5500, MAX31865), gerçek tanıtım videosu.
- GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları.
