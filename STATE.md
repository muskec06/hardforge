# STATE — HardForge (2026-12-24)
## Son yapılanlar (ayrıntı HANDOFF.md "3 Ara (devam)", "22 Ara")
- 22 Ara gözden geçirme: Mimar sohbetine aylık kota (20/300/3000), sunucu geneli günlük Mimar tavanı (HF_ARCHITECT_DAILY=500), vekil arkasında Secure çerez, bozuk istek 400. Yavaş testler yeşil. Tanıtım v4–v6 (docs/media/promo), docs/KURULUM.md. Lisans: tüm hakları saklı, depo geçici public (CI için).
- 24 Ara: buck giriş döngüsü: kondansatörün GND tarafı da yakın (tighten_loops), rotadan önce sabit GND izi (loop_straps), finish kritik hatların altından geçmiyor. İz kuyrukları kesiliyor (trim). Sunucu betiği `deploy/server.sh` hazır, gerçek sunucuda denenmedi.
- 23 Ara: LCSC: 8 örnek 106/106, tüm bloklar dahil 159 satırın 152'si dolu (stokta olmayan 7: test_library_core NOT_STOCKED) (library/lcsc.csv; ped çizimleri EasyEDA ile karşılaştırıldı). STM32G431KBT6 → K8T6 (64 KB flash, aynı pinler; kullanıcı onayladı).
- Katalog hatası düzeltildi: röle bobini kontak pedlerine bağlıydı; PC817 kodu delikli kılıftı. Adsız sembol pinleri artık `pins_source` ister (libcheck). Docker imajında numpy eksikti, finish adımı boşa dönüyordu: düzeltildi. CPL açı/konum artık parça başına (library/jlc_placement.csv); thermostat dosyaları kullanıcıda, JLCPCB önizlemesi bekleniyor.
- Rakip raporu (docs/reports/2026-12-03-rakip-degerlendirme.md) önerileri 1–6 bitti: MCP'de Mimar araçları (Claude Code'dan tasarım) · /library açık blok kataloğu · açık kalan kartta 2. rota ·
  salt okunur paylaşım bağlantısı /s/<token> · mevcut KiCad şeması denetimi (`hardforge check x.kicad_sch`, MCP hf_review_schematic) · galeriye 3 örnek.
- 2. ölçüm (reports/2026-12-03-temiz-rota-orani-2.md): 9 kart, temiz koşu 10/18, ort. açık 0.78 → tries=2 varsayılan.

## Denenip alınmayanlar (ayrıntı HANDOFF.md)
- Freerouting geçiş 8/12, 2. onarım turu, kart büyütme, eşli konnektör, MCU yön, escape kuralı, müzakereli rota, sık ilk boyut, rp2040 flaş (SCLK ve SS'ye facing). Ders: darboğaz MCU pin çıkışı; vekil ölçü rotayı öngörmez.
- KiCad 10'a geçildi (10.0.8; rapor kicad10-gecis). Sonradan bulunan 2 kırılma düzeltildi: kart ağları satır içi `(net "ad")` (SW/çift ölçüleri), SWIG GetItem→ResolveItem (bitirme adımı sessizce çalışmıyordu). Bench yeniden alındı.

## Sıradaki adım (aday)
1. rp2040_logger: tek koşu 1–7 açık (6 koşu ort. 4.0), 2 denemenin iyisi ort. 2.7; kaynak KiCad 10 değil. İlk yerleşim hep aynı, sonucu
   rota sonrası onarım turunun (yeniden yerleştirme) tutup tutmadığı belirliyor: tutmazsa 6–7, tutarsa 1–5 açık.
   2. denemede yeni tohum ölçüldü (koşulsuz ve ≥5 açık kuralı): kabul ölçütünü geçmedi, main'e alınmadı. Yeni aday yok.
2. Kullanıcı kararı bekleyenler: sunucuyu satın alma (Hetzner CX43 önerildi; kurulum `deploy/server.sh`). SWIG→IPC KiCad 11'i bekler.

## Ölçüm
- Değişiklik kabulü: `hardforge bench -o <abs>` (~1 sa); ön eleme `--placement-only`. Temel (3 Ara, KiCad 10 + finish düzeltmesi): gateway 2.5, datalogger 1.5, BM1 0.5 (eşik +0.75 açık).
- Spec değişikliğinde hızlı kanıt: tüm örneklerin build_spec çıktısı önce/sonra karşılaştırılır.

## Açık kararlar / kullanıcıdan beklenen
- Karar (23 Ara): günlük Mimar tavanı 500 koşu/24 sa, ücretsiz hesaplar en çok yarısı (Haiku ile kaba tahmin ≤ ~6 $/gün); istenirse değişir.
- Karar (3 Ara): ≤10 µm aralık hatası iz inceltmeyle giderilir; açık kalan kart 2. kez rota edilir (varsayılan, ek süre yalnız o kartta).
- Karar (1–2 Ara): Studio modeli Haiku 5.5 (yedek GLM 5.3 Flash); kalan açıkları kullanıcı KiCad'de bitirir.
- Kullanıcıdan: depoyu tekrar private yapma (öncesinde GitHub billing), lisansta yasal ad, sunucu + alan adı, abonelik fiyatı, videoları yayımlama.
- Silinebilir uzak wip/*: edge-mate, escape, finish, four-layer-hint, mcu-orient, placement-fill dışındakiler (14; 13'ü main'e girmiş, alt-placement-try alınmadı).
