# HardForge — Yol Haritası v3 (2026-11-24)

**Ürün:** Doğal dil gereksinimden KiCad şeması üreten, ardından üretime uygun PCB yerleşimi yapan AI sistemi.
**Rakip referansı:** Vector (heyvector.co). Bağımsız incelemeye göre şeması insan seviyesinde,
yerleşimi zayıf (bkz. `docs/benchmarks/BM1_esp32s3_can.md`). **Farkımız yerleşim kalitesi + maliyet bilinci.**

## Kesinleşen kararlar
| Konu | Karar |
|---|---|
| İlk referans kart | BM1: ESP32-S3 CAN/OBD2 adaptörü (Vector ile aynı girdi) |
| KiCad | 10 (3 Ara 2026); şema ve rotasız kart 9 biçiminde, rota edilmiş kart 10 biçiminde (pcbnew 10 kaydı) |
| İlk ürün biçimi | CLI + MCP sunucusu (Claude Desktop/Code'dan sohbetle). Masaüstü arayüz M4'te |
| Varsayılan üretim profili | 2 katman, tek yüz montaj, JLCPCB kuralları. Katman/yüz artışı = gerekçe + onay |
| BM1 parça seçimleri (2026-11-24) | ESP32-S3-WROOM-1-N8, 3.5 mm klemens, 120 Ω için lehim köprüsü, USB-C HRO TYPE-C-31-M-12, SMAJ24A |
| MPN / tedarik | M1.6'ya kadar elle; sonra LCSC/JLCPCB API ile |
| İz genişliği | Şimdilik IPC-2221 (dış katmanda temkinli); IPC-2152 katman yığını verisiyle M2'de |
| Kart–şema bağı | Kart net adları KiCad'in şemadan türettiği adlarla yazılır (`pin_nets`); DRC `--schematic-parity` 0 olmalı |
| Üretim uyarlaması | Fab sınırının altındaki termal via'lar (ör. ESP32 0.2 mm) sınıra büyütülür ve raporlanır; diğer delikler uyarı |
| Yerleşim kuralları | Tek belge: `PlacementSpec` (`place/spec.py`), her kuralın kaynağı var (block/derived/llm/user). LLM kural önerir, koordinat üretmez; doğrulayıcıdan geçmeyen LLM kuralı atılır |
| Şema stili (M1) | Bağlantılar net etiketiyle; blok içi tel çizimi M1 sonrası. Tek sayfa + blok çerçeveleri; sığmayan tasarımlar için hiyerarşik sayfalar ileride |

## Mimari ilkeler
1. **LLM niyet üretir, geometriyi deterministik motorlar üretir.** LLM blok/parametre/bağlantı/kısıt yazar.
2. **Doğrulanmış bloklar + datasheet'ten blok üretimi.** Vector'ün şema gücü datasheet referans
   tasarımlarını izlemesinden geliyor (LMR36510 FB 100k/43.2k, 22 µH). Biz bunu kalıcı hale getiriyoruz:
   AI datasheet'ten yeni blok önerir → kontroller + insan onayı → kütüphaneye "doğrulanmış" girer.
3. **Blok yerleşim şablonları.** Buck, USB, MCU dekuplaj gibi blokların datasheet'teki önerilen
   *yerleşimi* blokla birlikte gelir; motor bloğu önceden optimize edilmiş küme olarak yerleştirir.
4. **Otomatik yerleşim incelemesi.** Videodaki deneyimli mühendisin eleştirileri ölçülebilir kurallar
   (`DECAP_PROXIMITY`, `BUCK_HOT_LOOP`, `NOISY_KEEPOUT`, `SINGLE_SIDE`, `UI_ACCESS`…); her aday puanlanır.
5. **Her kilometre taşı BM1 ölçümüyle kapanır.**

---

## Ürün yol haritası (Kasım 2026 kararları)

Kararlar (kullanıcı): hedef **profesyonel donanım mühendisi**, ilk sürüm dar kapsamlı ama sistemin gücünü
gösteren; düzenleme **sohbet + blok grafiği** (ince düzenleme KiCad projesi indirerek); kapsam **uçtan uca**,
ilk aşama **şema**; kütüphane **çekirdek elle küratörlü + uzun kuyruk AI taslağı → insan onayı**; API anahtarı
sonraki aşamada; proje **kapalı kaynak**; web ve sunucu **performanslı**; ilk sürümle **profesyonel kullanım videosu**.

| Faz | İçerik | Kabul ölçütü |
|---|---|---|
| **A — Sağlamlaştırma** | CI (hızlı testler + Docker derleme), kapalı lisans, README; Mimar'ı gerçek API ile koş + istem ayarı (anahtar gelince) | Her commit'te yeşil CI; eval seti ≥ %80 |
| **B — AI Şema Stüdyosu v1** | Web: sohbet + canlı şema önizleme + blok grafiği (düğüm = blok, kenar = ağ) + ERC/hesap raporu + varsayımlar + indirme (KiCad/PDF/BOM); değişiklik = önceki tasarım üzerinden onarım; tasarım sürümleri (geri al) | Önizleme < 1 s (sıcak sunucu), değişiklik başına ≤ 1 Mimar turu ortalaması hedefi, ERC temiz |
| **C — Kütüphane ölçeği** | Datasheet → blok taslağı hattı (AI) → otomatik doğrulama (pin, ERC, hesap) → insan onayı; parça kataloğu (LCSC/JLC stok/fiyat); ilk dalga profesyonel çekirdek 20–30 blok (MCU ailesi, güç, arayüz, koruma, sensör) | 50+ onaylı blok; her blok için örnek tasarım + test |
| **D — PCB hizmette** | Yerleşim onay ekranı, sohbetle ECO, derin rota (çok koşu, en iyisi), fab yönlendirme | BM seti temiz rota oranı ölçülür ve raporlanır |
| **E — Ticari** | Ödeme, takım/paylaşım, kurumsal kurulum | — |

Sıra: A → B (+ C ilk dalga paralel) → D → E. **Video**: B bittiğinde, gerçek Mimar koşusuyla (anahtar
gerekli) sahnelenmiş senaryo; Playwright ile kayıt + altyazı, 2–3 dk (istek → şema → değişiklik → KiCad/3D).

**Durum (27 Kasım 2026)**
- A: lisans, README, CI iş akışı hazır; GitHub Actions faturalandırma yüzünden başlamıyor (kullanıcı ayarı). Mimar gerçek API koşusu anahtar bekliyor.
- B: Stüdyo v1 çalışıyor — sohbet (anahtar bekliyor), canlı şema (sıcak 0.2–0.6 s), blok grafiği (parametre, bağlantı/ayırma,
  blok ekle/kaldır), inceleme (ERC + konumlar, hesaplar, pin atamaları, akımlar), sürümler + **fark**, YAML, KiCad/PDF/BOM.
  Mimar yanıtı akışla geliyor (/chat?stream=1).
- C ilk dalga: 13 yeni çekirdek blok (STM32G431, RP2040, AP6320x, AP2112K, RS-485, CAN FD, EEPROM, BME280, INA219, MOSFET
  anahtar, opto giriş, CH340C, saha klemensi) + 4 yeni hesap (LDO ısıl, şönt, opto, MOSFET); toplam 30 blok. Vitrin örnekleri:
  24 V CAN FD/Modbus ağ geçidi (86 parça), RP2040 USB kaydedici. Datasheet → blok AI hattı anahtar bekliyor.
- D başlangıcı: Stüdyo "Kart" sekmesi — sürümden yerleşim+rota işi, PCB görünümü, 3D, üretim/CAD indirme; işçi havuzu.

### Performans hedefleri ve ölçümler (B'nin mimarisi bunlara göre)
Ölçüm (BM1, bu konteyner): derleme 0.1 s; şema yazımı soğuk 4.2 s / sıcak 0.11 s (KiCad kütüphane önbelleği);
kicad-cli SVG 0.35 s; ERC 0.9–1.4 s; yerleşim ~50 s; rota 100–180 s (4 çekirdek).
- **İki şerit**: *hızlı şerit* (derleme + şema + SVG; istek içinde, önceden ısıtılmış süreç havuzu, hedef < 1 s,
  ERC arkadan) ve *ağır şerit* (yerleşim/rota/fab; kuyruk, iş başına 4 çekirdek, çekirdek sayısına göre işçi).
- Isıtma: işçiler açılışta sembol/footprint kütüphanelerini yükler; tasarım içeriğine göre önbellek (aynı tasarım
  tekrar çizilmez).
- Mimar yanıtı akış (stream) ile gelir; araç çağrıları arayüzde canlı görünür. Önizleme her başarılı derlemede güncellenir.
- Statik dosyalar ve çıktılar CDN/nesne deposundan, imzalı bağlantıyla; API yalnız JSON.

## M0 — Temel ✅
- A: kart modeli, KiCad netlist içe aktarma, kural kontrolleri, pin haritası, CLI.
- B1: devre IR, blok kütüphanesi (8 blok, 14 parça), derleyici, `@FUNC` pin atama, KiCad netlist dışa aktarma.
- 26 test yeşil.

## M1 — Şema MVP (hedef: BM1 şeması KiCad'de açılır, ERC temiz)
| Adım | Kapsam |
|---|---|
| M1.1 ✅ | KiCad sembol/footprint kütüphanesi okuyucu (.kicad_sym, .kicad_mod); katalog pinlerini resmi kütüphaneyle doğrulama (`PIN_MISMATCH`) |
| M1.2 ✅ | `.kicad_sch` yazıcı: blok bazlı bölgeler, net etiketleri, güç sembolleri, no-connect bayrakları, notlar (ör. OBD2 pin notu); geri okuma eşlik testi |
| M1.3 ✅ | BM1 blokları: ESP32-S3 modül + BOOT/EN, CP2104 + otomatik programlama (2× MMBT3904), USB-C + CC 5.1k + ESD, LMR36510 buck (FB hesaplı), giriş koruma (sigorta + Schottky + TVS), SN65HVD230 + jumper'lı 120 Ω + NUP2105L, klemens, LED |
| M1.4 ✅ | Hesaplayıcılar (`hardforge/calc`): buck FB/indüktör/aşama kontrolü, LED direnci, iz genişliği (IPC-2221; IPC-2152 düzeltmeleri katman yığını gelince, M2). Bloklarda `calc:` + `auto` parametre |
| M1.5 🟡 | AI Mimar (Anthropic API, araç çağrıları): prompt → tasarım IR → derleme/kontrol hatası → onarım döngüsü; eksik blok için datasheet'ten blok önerisi (onaya düşer). **Kod + sahte istemci testleri + değerlendirme seti hazır** (`hardforge architect`, `architect-eval`); gerçek API koşusu bekliyor |
| M1.6 | BOM: MPN + LCSC/JLC kodu + stok (Vector'ün eksiği) |
| M1.7 | MCP sunucusu + CLI: `design`, `compile`, `schematic`, `check`, `bom` |
| ✔ | **BM1 şema karşılaştırması** (BM1 tablosundaki tüm alt sistemler) |

**Durum (2026-11-24):** M1.1–M1.4 ve M2.1–M2.5 tamam. Buck bloğu RFBB'yi `vout`'tan hesaplıyor (datasheet ile aynı 43.2k). BM1 şeması: 44 parça, 32 net, ERC 0, geri okuma birebir (A2).
Yazıcı KiCad'in 7 demo projesiyle sınandı (`tools/sch_benchmark.py`): 7/7 bağlantı eşliği tam, ERC 5 demoda
orijinalle aynı. Açık: hiyerarşik çıktı (video, kit-dev A1'e sığmıyor), hiyerarşisiz tasarımlarda bağlantıya
göre gruplama, blok içi tel çizimi, OBD2 pin notu (metin) yazımı.

## M2 — Yerleşim MVP (hedef: BM1 50×35 mm, 2 katman, tek yüz, kural ihlali 0)
**Durum (M2.5):** BM1 50×35 mm, 2 katman, tek yüzde yasal yerleşti: inceleme 20/20, DRC'de yalnız beklenen
7 madde (kenar parçalarının kart dışı silk'i, uyarlanmış ESP32 footprint'i), şema eşliği tam. Courtyard doluluğu %74 yüksek; yönlendirilebilirlik M3'te ölçülecek, gerekirse 55×40 önerilecek.
| Adım | Kapsam |
|---|---|
| M2.1 ✅ | Footprint geometrisi: resmi .kicad_mod olduğu gibi kopyalanır; courtyard → dikdörtgen ayrıştırma; anten zarfı (RF modül) tanıma |
| M2.2 ✅ | `.kicad_pcb` + `.kicad_pro` yazıcı: dış hat, 2 katman, JLCPCB profili (`library/fab`), net sınıfları, blok grupları, ilk (paketleme) yerleşimi; KiCad DRC + şema eşliği; yerleşim önizlemesi (ratsnest) |
| M2.3 ✅ | Tasarım niyeti (`board:`): boyut, katman, yüz, fab profili, kenar tercihleri (`edges: {usb: left}`). Montaj delikleri ✅ (M2.9: `mounting_hole_m3` bloğu, köşeye sabit, motor oynatmaz); muhafaza sonra |
| M2.4 ✅ | Yerleşim motoru (`hardforge/place/engine.py`): benzetimli tavlama (HPWL + çakışma + blok kuralları), kademeli ceza, kenar parçaları dışa bakar, anten zarfı, pin erişimi, yasallaştırma + kural onarımı, 8 paralel aday |
| M2.5 ✅ | Yerleşim inceleyici (`hardforge/place/review.py`): .kicad_pcb'den bağımsız ölçüm, BM1 kuralları 1–6 + `EDGE_CONNECTOR`, `ANTENNA_KEEPOUT`, puan; önizlemede kırmızı işaret. Silk referans yazısı yerleşimi (sığmayan gizlenir) |
| M2.6 ✅ | AI yerleşim niyeti (`docs/LLM_PROTOCOL.md`): niyet kuralları `edge`/`region`/`apart`/`relative`, blok rolüyle referans (`usb.J`), her bulguda `fix` önerisi, LLM'den koordinat/açı yasak (`LLM_COORDS`), yerleşim öncesi olurluk (`BOARD_AREA`, `EDGE_FULL` anten kanatları dahil, `REGION_TOO_SMALL`, `apart`↔`near` çelişkisi). Araçlar `hf_infer_constraints / hf_validate / hf_place / hf_modify` + bağımlılıksız MCP stdio sunucusu (`hardforge mcp`) |
| M2.7 ✅ | Hiyerarşik yerleşim: `near` kurallarıyla bağlı uydular çapaya göre bir kez ön yerleşir, tavlamanın ilk yarısında blok rijit hareket eder (BM1: 7 blok, toplam maliyet 820→564; 47×33'te 20/20 kural, düz 17/20). Yazıcı ızgarasına motor içinde yuvarlama |
| M2.8 ✅ | Akış sözleşmesi (`hardforge/place/flow.py`): durum `ok / needs_attention / failed / invalid` + `violations` + `suggestions`; rotalama başarısızsa otomatik cell inflation (≤2 tur, yalnız iyileşirse tutulur); ECO `--eco` (BM1 LED bölge değişikliği 15 sn, 12 parça; kötüleşirse tam yerleşime düşer) |
| ✔ | **BM1 yerleşim karşılaştırması** (Vector'ün 6 zayıf noktasında 0 ihlal) |

## M3 — Yönlendirme ve üretim
**M3.0 ✅ Rotalanabilirlik kontrolü** (`hardforge/route/grid.py`): 2 katman ızgara (adım = iz + açıklık), A* + PathFinder,
anten keep-out'u, GND dökümle (pad başına via yeri kontrolü). BM1 50×35: 73/73 bağlantı, taşma 0; alt katman payı %10'a
zorlansa da rotalanıyor (via 63→124). 46×32'de sınır yerleşim (doluluk %88), rotalama değil.
**M3.1 ✅ Gerçek rota** (`hardforge/route/freeroute.py` + `pcbops.py`, `hardforge pcb --route`): Freerouting 1.9 (Java,
başsızda xvfb; analitik/sürüm kontrolü kapalı), DSN'de GND ayrı sınıf (rotalanmaz, döküme kalır), anten + kart kenarı keep-out'u,
neckdown (iz genişliği komşu pad aralığına göre daraltılır: 0.5 mm güç izi QFN'e bağlanamıyordu), sıfır uzunluklu/sarkan iz temizliği,
sökme turu (açık bağlantı + bakır hatası çevresi sökülür, o ağlar önce rotalanır; yalnız iyileşirse tutulur), GND dökümü iki yüz +
ada grafiği (via/THT ile bağlanan adalar; ana bileşene bağlı olmayana via veya pad+iz+via) + 5 mm dikiş. İki varyant paralel
(GND fanout açık/kapalı), en az açık/hata olan seçilir. BM1 50×35 niyet kurallı: 0 açık, 0 DRC hatası, eşlik tam, ~2 dk
(yerleşim dahil ~3 dk). Kuralsız yerleşimde 1–4 açık bağlantı kalabiliyor → `needs_attention`. `--critical-first` (güç +
diferansiyel önce, kilitli) seçenek; BM1'de sonucu kötüleştirdi, varsayılan kapalı.
**M3.2 ✅ Üretim çıktıları** (`hardforge/fab/export.py`, `hardforge fab`): rota temizse otomatik Gerber (9 katman, protel uzantı)
+ Excellon (PTH/NPTH) zip, JLCPCB BOM (değer+footprint+MPN gruplu) ve CPL. Kabul kontrolü üretilen dosyaları bağımsız okur
(zorunlu katmanlar, Edge.Cuts ölçüsü, delik vuruşu = karttaki delik, min delik, BOM↔CPL, DRC/eşlik). BM1: 50×35, 107/107 delik.
JLC açı düzeltme tablosu (fab/rotation.py) ve LCSC eşleme mekanizması (parça alanı + `<tasarım>.lcsc.csv`, eksikler
`-lcsc-todo.csv`'ye) var; kütüphanede doğrulanmış LCSC numarası henüz yok.
**M3.3 ✅ Yerleşim↔rota döngüsü** (`flow.run(route_rounds=1)`, `--route-rounds`): rota açık bağlantı/bakır hatası bırakırsa
o ağın pad'ine sahip parçalar yalnız sorunlu kenardan şişirilir, kart yeniden yerleştirilip rotalanır; yalnız rota iyileşir ve
inceleme kötüleşmezse tutulur. Kuralsız BM1 50×35: 3 açık → 0, inceleme 26/26.
**M3.4 ✅ Akıma göre iz genişliği**: bloklar ağ akımını bildirir (`currents:`), derleyici üst ağlara taşır, kart yazıcı IPC-2221
(10 °C) genişliği desen sınıfından büyükse ağa özel sınıf açar. Rota dar yapılır, sonra izler yer olan her yerde hedefe genişletilir;
pad boynu dışında dar kalan parça raporlanır. BM1: buck SW 1 A → 0.35 mm (önceden yanlışlıkla 0.2), +3V3 99 mm 0.5'e genişledi.
**M3.5 ✅ Diferansiyel çift kalitesi** (`route/quality.py`): rotadan sonra çift uzunluk farkı ve via sayısı ölçülür; sınır aşılırsa
çift koridoru sökülüp çift önce rotalanır. USB FS/LS varsayılan 20 mm, HS 3.8 mm (`max_skew_mm`). Menderes (uzunluk eşleme) yok.
**M3.6 ✅ Termal bakır**: `heat` kuralının copper_mm2'si (LDO) için tab ağında F.Cu zone; dolu alan raporlanır, rota bozulursa geri
alınır. Yerleşimde `thermal` kuralı (ısıya duyarlı parça her ısı kaynağından ≥ dmin), RUDY ile tohum seçimi, kristal bloğu.
**M3.7 ✅ EMC kontrolleri + rota önlemleri** (`route/emc.py`): dönüş yolu, ESD mesafesi, kenar via çiti, kristal, HV açıklık,
kenar sinyali. Kristal altı iz-yasak alanları (bir rota varyantında), çit boşluk doldurma, konnektör pini antipad'i ölçülmez.
**M3.8 ✅ 4 katman** (`library/fab/jlcpcb_4layer.yaml`, `board.layers: 4`): In1.Cu GND düzlemi (power katmanı), In2.Cu sinyal +
döküm, Gerber g1/g2. gateway (86 parça, 78×46): 2K 4–6 açık / EMC 7–9/11 → 4K 2 açık / EMC 11/11, DRC 0.
**M3.9 ✅ Akım şeritleri**: genişletilemeyen yüksek akım izine aynı ağdan, gereken genişliğin 2 katı bir bölge (GND dökümünün
üstünde öncelik); etkin genişlik = dolgu / uzunluk, %90'ı tutarsa dar sayılmaz. Gereken genişlikten dar pede bağlanan kısa parça
boyun sayılır. Datalogger 4 A Hall yolu: dar 7 mm → yalnız boyun; +24V 18.7 mm → 0.
**M3 durumu (30 Kasım 2026)**: ızgara rota kontrolü iç sinyal katmanını kullanıyor; LQFP GND adacıkları GND kurtarma
turuyla çözülü; kristal (sabit iz + facing yerleşim), tvs_local, rota tamamlama adımı ve açık bağlantıların kullanıcıya
gösterilmesi eklendi; regresyon ölçümü `hardforge bench` (temel: gateway 1, datalogger 3, BM1 0.5 açık). Karar: kalan 1–3
açık bağlantı (MCU pin çıkışı kapasite sınırı; 7 deneme HANDOFF'ta) kullanıcı tarafından KiCad'de tamamlanır; EMC olduğu
gibi kalır. Buck giriş döngüsü 24 Ara'da kısaltıldı (HANDOFF). Kalan M3: HS çift menderesi, yerleşimin katman sayısına göre sıkılığı, doğrulanmış
LCSC verisi; JLCPCB'ye gerçek yükleme testi (kullanıcı).

## M4 — Ürün
KiCad IPC API ile canlı çalışma (açık editörde değişiklik), masaüstü sohbet paneli + hızlı eylemler
(Vector'deki "unrouted net/DRC kontrolü", "footprint ata", "eksik sembol oluştur" gibi), model seçimi,
değişiklik sonrası yalnız etkilenen bakırı yeniden yapma (ECO), takım inceleme, sürümleme.

## Sürekli hat — Q: Değerlendirme altyapısı
BM kart seti (BM1 + sonra basit/orta/karmaşık), her sürümde ölçülenler: ERC/DRC, BM kural ihlalleri,
pin doğruluğu, katman/yüz, BOM eksiksizliği, toplam süre, kullanıcı düzeltme turu. Kötüleşme = sürüm yok.

## Ertelendi — F: Firmware ve emülasyon
`vhal/`, `hardforge/emu/`, `hardforge/firmware/` taslak halde park edildi (test edilmedi).
