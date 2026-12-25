# HardForge — devir notu

## ▶ YENİ OTURUM BURADAN BAŞLAR (28 Kasım 2026 itibarıyla)
Okuma sırası: bu bölüm → docs/ROADMAP.md (durum + "Kalan") → docs/STUDIO.md → aşağıdaki oturum notları (ayrıntı/tarihçe).
Kurulum (konteyner geçici; her yeni oturumda):
  add-apt-repository -y ppa:kicad/kicad-10.0-releases && apt-get install -y --no-install-recommends kicad kicad-symbols kicad-footprints librsvg2-bin
  apt-get install -y --no-install-recommends kicad-packages3d openjdk-21-jre xvfb   # 3D/STEP, Freerouting
  mkdir -p ~/.config/kicad/10.0 && cp /usr/share/kicad/template/{sym,fp}-lib-table ~/.config/kicad/10.0/
  pip install -e .[dev,server,ai] && hardforge route-install
  Hızlı test: python -m pytest -q -m "not slow"   (~3 dk) · Rota: tests/test_route.py (~5 dk) · Yavaş: -m slow
Kurallar: Türkçe, kısa; her adımda commit + push (main); commit sonu Co-Authored-By + Claude-Session; e-posta/anahtar paylaşma;
  docker/ca/*.crt commit etme; YAML'ı yamlio ile oku (NO/NC tuzağı).
Durum özeti:
  - Kütüphane 65 blok (Faz C dalga 1–4 + tvs_local + W5500/MAX31865/LQFP32 + nRF52840/RFM95W/CR2032 + TLV61070A/TPS22917 + Li-ion JST/UART başlık + TPS2116/LSM6DSO + AO3401A ters kutup + LM74700 ideal diyot + TPS2660 eFuse + LM5164 100 V buck), Blok kapısı (block-check) + Blok Ustası (datasheet → taslak → insan onayı, anahtar ister).
  - Stüdyo (/studio): sohbet (Mimar, akışlı), blok grafiği + bağlantı düzenleme, sürüm farkı, ERC konumları, Kart sekmesi
    (yerleşim+rota işi, 2/4 katman seçimi, 3D GLB, indirme), kütüphane tarayıcı.
  - Akış: şema → yerleşim (SA motoru) → Freerouting (2 varyant) → GND döküm/çit → akım şeritleri → EMC → CAD/üretim paketleri.
  - 4 katman (jlcpcb_4layer: In1 GND düzlemi). gateway örneği 4K: 1–2 açık, DRC 0, EMC 11/11; analog_datalogger 1 açık, DRC 0 (facing kuralı, 29 Kasım).
Sıradaki işler (öncelik):
  1) Yerleşim: STM32G431'de NRST izi OSC_OUT ile kristal arasından geçiyor → kristal OSC pinlerinin dışa bakan tarafına (yön farkında
     yerleşim kuralı); "≤3 mm" denemesi kötüleştirdi (aşağıda). Yoğun kartlarda kalan 1–3 açık bağlantı.
  2) Gerçek API ile: architect-eval (evals/architect_cases.yaml, 8 vaka), Blok Ustası (W5500, MAX31865), gerçek tanıtım videosu
     (tools/video, --rehearsal olmadan).
  3) Kullanıcıdan beklenen: ANTHROPIC_API_KEY (ortam sırrı), GitHub billing (CI), LCSC numaraları, barındırma/fiyat kararları.

## Oturum notları (eskiden yeniye)
Session uses runbrief
Goal: HardForge — heyvector.co benzeri, doğal dilden KiCad ŞEMA + üretime uygun PCB YERLEŞİMİ. Adım adım; her adımda şema/PCB görünümü göster + onay al. Kullanıcı Türkçe yazıyor. İlerleme commit'lerle (ileride birkaç repoya bölünebilir).
Plan: docs/ROADMAP.md + Claude Docs "HardForge — Proje Planı" https://claude.ai/artifact/JstDrGrDmkC9eWAcBLUctE (her adımda güncelle).
Benchmark: docs/benchmarks/BM1_esp32s3_can.md.
Kararlar: ROADMAP "Kesinleşen kararlar" tablosu (BM1 parçaları, MPN elle→M1.6 API, etiketli şema stili, tek sayfa).
Depo: github.com/muskec06/hardforge (private, main). Commit sonuna Co-Authored-By + Claude-Session satırları.
Ortam (geçici konteyner, yeni oturumda tekrar kur):
  add-apt-repository -y ppa:kicad/kicad-10.0-releases && apt-get install -y --no-install-recommends kicad kicad-symbols kicad-footprints kicad-demos librsvg2-bin
  apt-get install -y --no-install-recommends kicad-packages3d   (STEP/3D gövdeleri için; 280 MB indirme, 3.3 GB)
  cp /usr/share/kicad/template/{sym,fp}-lib-table ~/.config/kicad/10.0/   (yoksa ERC lib_symbol_issues verir)
  Playwright: Node (`NODE_PATH=$(npm root -g) node x.js`).
Durum: M1.1–M1.4, M2.1–M2.8 tamam (tam test ~10 dk; yavaşlar test_flow/test_place_engine). libcheck 29 parça 0 hata.
- eda/kicad_lib.py okuyucular + katalog doğrulama; eda/kicad_sch.py yazıcı (skyline blok/parça yerleşimi, güç bus, global label,
  PWR_FLAG pin tipine göre, sayfa A4→A1, taşma uyarısı); eda/kicad_cli.py (erc, svg, roundtrip); eda/netlist_to_sch.py (demo yeniden çizimi).
- BM1: examples/bm1_esp32s3_can/design/bm1.design.yaml, 7 yeni blok (library/blocks). `hardforge schematic` → A2, ERC 0, 32/32 net.
- calc/ (M1.4): units (parse/E-serisi), buck, led, trace (IPC-2221). Blok `calc:` + `auto` param; `hardforge calc <fn> k=v`.
- eda/kicad_pcb.py (M2.2): footprint kopyala+net+grup, skyline paketleme, anten zarfı köşeye sabit, fab profili library/fab/jlcpcb_2layer.yaml,
  .kicad_pro net sınıfları. kicad_cli.pin_nets (KiCad net adları), pcb_drc (--schematic-parity), export_pcb_svg (page-size-mode 1 + kendi kırpma).
  eda/pcb_preview.py: ratsnest'li yerleşim SVG (her KiCad kartını okur). `hardforge pcb <design> [--size 50x35]`.
  BM1: otomatik boyut 70×41 sığar, DRC'de yalnız silk uyarıları + lib_footprint_mismatch (termal via uyarlaması); 50×35'te %74 doluluk, ilk paketleme 50×51 ister.
- place/engine.py (M2.4): SA (HPWL+çakışma+near/hot_loop/noisy+pin erişimi), kademeli ceza HARD_MAX, kenar parçaları (_out_dir, _edge_rot),
  anten şeridi (gövde∩zarf kanadı), legalise (önce kenar parçaları) + repair + refine, paralel tohum. Design.board (M2.3): size/edges/fab.
  `hardforge pcb` varsayılan motor, 8 tohum ×120k ≈ 60 s: BM1 50×35 yasal, 17/17 kural, DRC bakır ihlali 0.
- place/review.py (M2.5): .kicad_pcb + hints → LAYER_BUDGET, SINGLE_SIDE, DECAP_PROXIMITY, BUCK_HOT_LOOP, NOISY_KEEPOUT,
  UI_ACCESS, EDGE_CONNECTOR, ANTENNA_KEEPOUT, NEAR. BM1 motor 20/20, paketleme 9/20. Writer._place_refs: silk ref (0.8 mm), 22/44 gizli.
- place/spec.py: PlacementSpec (block+derived decap/diff/net ağırlığı, kaynak etiketi), validate (PIN_UNKNOWN, NOT_CONNECTED,
  DECAP_TWO_PINS, DMAX_RANGE, EDGE_NOT_CONNECTOR, NET_UNKNOWN, RULE_TYPE, DECAP_UNCOVERED), merge_llm_rules; motor+inceleyici spec okur.
  CLI: <ad>.placement_spec.json yazar, --rules ile LLM/kullanıcı kuralı alır.
- route/grid.py (M3.0): A*+PathFinder ızgara rotalanabilirlik; CLI'da varsayılan, <ad>.routecheck.svg. BM1 50×35: 73/73.
- tools/sch_benchmark.py: 7 KiCad demosu, 7/7 eşlik tam; ERC 5'inde orijinalle eşit, royalblue 1 (orijinal 9), video 1 uyarı.
Önizleme: https://claude.ai/artifact/Nnxr8TUksPBQqrZdPCnPGf (scratchpad/sch-view; sheets/*.svg files ile; DOCTYPE silinmeli).
Parça önizleme: https://claude.ai/artifact/B2sFEEwseNsRv81LD1suZ1.
Açık: hiyerarşik çıktı; hiyerarşisiz tasarımlarda bağlantıya göre gruplama; blok içi tel; OBD2 pin notu metni; CP2104 RST boş (datasheet teyidi);
  J2 GND global label komşuya değiyor; BM1 A3'e sığmıyor (alan ~72k mm² / 89k).
- M2.6–M2.8 (hfplace v0.3 / LLM protokolü uyarlaması, docs/LLM_PROTOCOL.md):
  spec: niyet tipleri apart/relative/region; blok rolü referansı (usb.J → J2, spec.roles/resolve_roles); Finding.fix + did-you-mean;
  LLM_COORDS (llm kuralında x/y/rot/rots/fixed yasak); _check_geometry: BOARD_AREA(>%90 hata)/BOARD_DENSE(>%82), EDGE_FULL (edge_extent
  anten kanatları dahil), REGION_TOO_SMALL/TIGHT, CONFLICT (apart vs near/relative en kısa yol üst sınırı).
  engine: Rule.extra; apart/relative/region maliyet + rule_report; build_clusters/_preplace/place_cluster/_rigid_move (ilk %50 rijit);
  snap() yazıcı ızgarasına (0.05) yuvarlar + itme; envelope_margin 0.75 (=ESP32 courtyard); Placer.fixed; place_incremental (ECO);
  place(inflate=) cell inflation. review: APART/RELATIVE/REGION. flow.run: tek akış (CLI + araçlar), durum sözleşmesi, otomatik onarım
  (_hot_parts, 2 tur, kötüleşirse geri yükle), ECO (--eco; _pin_edges değişmeyen kenar parçalarını kenarında tutar; kötüleşirse tam).
  CLI rc: ok 0, needs_attention 2, diğer 1. agent/place_tools.py (4 araç, TOOLS, SYSTEM_PROMPT, place_tools.json), agent/mcp_server.py
  (`hardforge mcp`, stdio JSON-RPC, SDK'sız).
  Ölçüm: BM1 50×35 8 tohum: düz maliyet 820 / hiyerarşik 564, HPWL ~293–297, 20/20. 47×33 ikisi de yasal değil (alan sınırı); düz 414 s,
  hiyerarşik 330 s (legalise yavaşlığı sonradan giderildi, aşağıya bak). ECO LED bölge: 15 s, 12 parça, 27/27; USB'yi sola: ECO 21/27 → tam yerleşime düştü 26/27.
- M3.1 route/freeroute.py + route/pcbops.py (pcbnew işleri ayrı süreçte; os._exit ile çıkış — pcbnew Remove sonrası SWIG bozuluyor,
  temizlik süreç başına tek tur). flow.run(route=True) → <ad>.routed.kicad_pcb, rapor "routing"; CLI --route, --critical-first,
  `hardforge route-install` (jar ~/.cache/hardforge/freerouting-1.9.0.jar ya da HARDFORGE_FREEROUTING_JAR). Freerouting 2.1 CLI'da
  -mp'yi yok sayıyor ve analitik gönderiyor → 1.9. Yazıcı düzeltmesi: footprint zone'ları kart koordinatına çevriliyor (ESP32 keep-out
  önceden kart dışındaydı). hf_place(route=true). Temizlik tek katmana bağlı sinyal via'larını da siler (via_dangling).
- M3.2 fab/export.py: rota temizse (0 açık, 0 hata) flow otomatik <out>/fab/: <ad>-gerbers.zip (9 katman + PTH/NPTH Excellon),
  <ad>-bom.csv, <ad>-cpl.csv (JLCPCB sütunları). Kabul kontrolü dosyaları bağımsız okur: zorunlu katmanlar, Edge.Cuts ölçüsü,
  delik vuruşu = karttaki delik, min delik ≥ profil, BOM↔CPL, DRC/eşlik. LCSC alanı yok → LCSC_MISSING (needs_attention; M1.6).
  CLI `hardforge fab <routed.kicad_pcb>`. BM1: 50×35, delik 107/107, BOM 29 satır, CPL 43.
- M3.3 yerleşim↔rota döngüsü (flow.run route_rounds=1, CLI --route-rounds): rota açık/hata bırakırsa sorun noktasındaki ağın
  pad'ine sahip çok pinli parçalar (konnektör/pasif hariç) yalnız o pad'lerin olduğu kenardan (footprint çerçevesinde L/T/R/B)
  +0.5 mm şişirilir, yeniden yerleştirilir + rotalanır; rota skoru düşer ve inceleme kötüleşmezse tutulur, yoksa dosyalar geri yüklenir.
  Eşit şişirme dekuplajı uzaklaştırıp incelemeyi 26→23 düşürüyordu. Kuralsız BM1 50×35: 3 açık → 0, inceleme 26/26, durum ok (~6 dk).
- M3.4 akıma göre iz: blok YAML `currents:` (ağ/port → A; birimli ya da "{iout}*{vout}/({vin_min}*0.85)" gibi aritmetik,
  compiler._amps) → CompiledDesign.net_currents (pin üzerinden üst ağa, en büyüğü). PcbWriter.current_classes: IPC-2221
  (fab.current.temp_rise_c, vars. 10 °C; 0.05'e yukarı) desen sınıfından genişse HF_I<w> sınıfı (öncelik 0, desenlerden önce).
  Rota: HF_I* DSN'de Default genişlikte rotalanır (geniş sınıf Freerouting'de komşu ağları açık bırakıyordu), sonra pcbops.widen
  her parçayı hedefe (sınıf genişliği) çıkarır; sığmayan kısa parçalar pad boynu. 2 mm'den uzun dar parça → öneri + needs_attention.
  Not: fab desenleri "*/SW" KiCad adı "/buck_SW" ile eşleşmiyor (eski hata); akım sınıfı bunu kapatıyor.
  Temizlik: birlikte silmek bağlantı açarsa adaylar tek tek denenir (freeroute._clean).
- M3.5 route/quality.py: ağ uzunluğu/via (S-expr), diff_pair farkı (kural max_skew_mm; USB vars. 20 mm = FS/LS, HS için 3.8 ver).
  Sınır aşılırsa çift turu: çiftin koridoru (iz uçları ±0.8 mm) sökülür, çift önce rotalanıp kilitlenir, sonra kalanlar; fark düşer
  ve sorun artmazsa tutulur (3.8 sınırla BM1 USB 10.8 → 4.78 mm). Rapor routing.diff_pairs / pair_rounds; aşım → needs_attention.
  Freerouting 1.9'da çift/menderes yok: HS için menderes elle (ya da ileride kendi menderes adımı).
- M2.9 montaj delikleri: blok mounting_hole_m3 (parça MountingHole_M3, NPTH 3.2, params corner tl/tr/bl/br + inset 4) her köşe
  için ayrı örnek. Blok `fixed` kuralı (corner+inset) spec'e, motora Rule("fixed") → Placer.pinned + fixed (tavlama/legalise/ECO
  oynatmaz). block: kaynağı TRUSTED_COORDS'ta; LLM'den gelen fixed yine LLM_COORDS ile reddedilir. Blok ipucu parametreleri artık
  render ediliyor ("{inset}"). BM1 + 3 delik 60×42: inceleme 26/26, eşlik tam; anten modülü boş köşeye gitti.
- Legalise hızlandı: arama halkaları 10 mm'ye kadar 0.25, ötesinde 0.5 mm aralıklı (engine._rings; parça başı ~19.5k konum,
  önce ~115k) ve yer bulunamayan parça sonraki turlarda aranmaz. 44×31 tek tohum: legalise 256 s → 30 s. BM1 50×35 8 tohum
  54 → 48 s, HPWL 324 → 307, inceleme 26/26; 48×34 (sınır) 66 s'de failed. 3 mm'den sonra seyreltmek (1 s) şişirilmiş
  ESP32'nin dar boşluğunu kaçırıp onarım turunu bozuyordu (test_flow).
- M1.5 agent/architect.py (`hardforge architect "<istek>" -o x.design.yaml [--pcb [--route]]`, ekstra `pip install .[ai]`):
  Claude Messages API, manuel araç döngüsü (claude-opus-5-5, adaptive thinking, effort high, strict araçlar, server-side
  fallbacks "default", sistem istemi önbellekli, geçmiş yalnız eklenir). Araçlar: hf_list_blocks, hf_block_info (MCU pinleri +
  @FUNC listesi), hf_check_design, hf_submit_design (derlenmezse araç hatası, yazılmaz), hf_propose_block (doğrulanır,
  <out>/proposed_blocks/ altına onaya). Testler sahte istemciyle (tests/test_architect.py). Gerçek API ile henüz denenmedi:
  oturumda kimlik bilgisi yok (ANTHROPIC_API_KEY ya da `ant auth login`).
- Silk: kart kenarından taşan footprint'lerin (konnektör, RF modül) silk çizgileri/dikdörtgen kenarları kenardan 0.1 mm içeride
  kırpılır (PcbWriter._clip_silk, Liang–Barsky), dışarıda kalan poligon/yay düşer. BM1 DRC: silk_edge_clearance 6 → 0,
  lib_footprint_mismatch 1 → 3 (J1, J2 silk'i kütüphaneden farklı; beklenen).
- CPL açı tablosu (fab/rotation.py, topluluk tablosu: SOT-23/223 180, QFN/SOIC/LQFP… 270, 2 uçlu çipler 0; yalnız üst yüz).
  CPL_ROTATION_UNVERIFIED artık yalnız tabloda olmayan/alt yüz parçaları listeler (BM1: ESP32, USB-C, SOT-563, D_SMA…).
- Termal kural: blok ipuçları `thermal` (ısı kaynağı: LDO U, buck U/L, röle bobini) ve `thermal_isolate` (TMP102) →
  spec `heat`/`thermal`; expand_thermal her ısı kaynağı (başka blok) için apart dmin=10 üretir. LLM niyet tipi `thermal`
  {part, dmin?}. copper_mm2 henüz denetlenmiyor.
- RUDY: Placer.rudy (1 mm ızgara, GND hariç, en yoğun %5 bin ortalaması) breakdown.rudy_peak; engine.pick maliyeti en iyiye
  %3 yakın tohumlar arasında RUDY'si düşük olanı seçer. BM1'de yalnız 1 tohum yasal+kuralsız çıktığı için seçim değişmedi
  (etki ölçülemedi).
- LCSC: PartDef.lcsc (sabit parçalar) → bileşen alanı "LCSC" → PCB özelliği → BOM. Pasifler için tasarımın yanındaki
  `<tasarım>.lcsc.csv` (BOM sütunları: Comment, Footprint, LCSC Part #; boş Footprint = her paket), `fab --lcsc`.
  Numarası olmayan satırlar `<ad>-lcsc-todo.csv`'ye yazılır (doldur → .lcsc.csv). C-formatı dışı → LCSC_FORMAT hatası.
  Kütüphanede henüz hiçbir LCSC numarası yok (uydurmamak için; doğrulanmış kaynakla doldurulmalı).
- ECO kenar değişikliği yeniden ölçüldü: BM1 USB (J2) sola → ECO 12 s, 9 parça serbest, inceleme 27/27, tam yerleşime düşmedi.
- Kristal: blok crystal_hse (Crystal_3225 Device:Crystal_GND24 + CL1/CL2 "{cload}", XIN/XOUT/GND portları). Yeni near
  hedefi `to: peer` = parçanın sinyal ağındaki başka bloğun pini (kristal → STM32 PD0, pin 5, ≤4 mm). Kristal
  thermal_isolate 5 mm. Termostat+kristal: inceleme 25/25, rota kontrolü 44/44.
- .kicad_dru: kart yazıcısı `<ad>.kicad_dru` yazar — aynı footprint'in pad'leri arası fab minimumu (0.15) ("A.Parent ==
  B.Parent"); freeroute kopyalarına _copy_pro ile taşınır. Termostat (TMP102 SOT-563) clearance 4 → 0, durum failed → ok.
- M3.6 termal bakır: spec `heat` kuralının copper_mm2'si (LDO: 100) → rota sonunda pcbops `heat`: parçanın en büyük pad'inin
  (tab) ağında, pad merkezli kare F.Cu zone (kenar √A·1.4, öncelik 10, ada temizleme), dolu alan ölçülür. Açık/hata artarsa
  geri alınır (routing.heat.kept=false, why). <%90 ise öneri. Termostat: U1 +3V3 164.7/100 mm², tutuldu.
- Neckdown payı: _neckdown sınırı 2·(gap − clearance − 0.025); tam sınırda Freerouting SOT-563 (TMP102) pad 5'e hiç
  giremiyordu (tüm aşamalarda açık). Termostat: sinyaller tam, kalan 2 açık GND = STM32 VSSA(8)/VSS_2(35) F.Cu dökümü
  adacıkları. İnceleme: adacık (2.85 mm²) VDDA/VDD +3V3 izleriyle tamamen çevrili; pad→ana döküm düz/iki parçalı iz
  denendi (yol yok), via için yer yok → geri alındı. Çözüm adayı: fanout'ta LQFP GND pinlerine via önceliği (şu an C6/C8
  dekuplajları dış tarafı kapatıyor; holes_near'ı "bağlı via" yapmak denendi: fanout via'sı 18 → 18, pad çevresinde 0.7–1.7 mm
  halkada yer yok).
  ÇÖZÜM — GND kurtarma turu (freeroute, en çok 2 tur): döküm sonrası pcbops `stranded` (ana döküme bağlanmayan adacıklardaki
  SMD pad'ler) → döküm öncesi karttan bu pad'lerin 1.5 mm çevresindeki sinyal bakırı sökülür → yalnız bu pad'lere kilitli
  via (pour fanout `only`) → Freerouting → genişletme + döküm yeniden. Açık azalır, hata artmazsa tutulur (routing.gnd_rescue).
  Termostat: açık 3 → 0, DRC hata 0, 69 s; BM1 testleri geçiyor. Kurtarma da rip turları gibi önce sökülen ağları rotalayıp
  kilitler. BM1'de D3.2 (USB ESD) adacığı 2 koşuda kurtarılamadı ([1,0]→[1,0], geri alındı). Freerouting koşudan koşuya
  değişken: aynı kodla termostat bir koşuda 3 açık, diğerinde 0; BM1 oturum başı kodla da 1 açık (USB_DP) verdi.
  4 varyant (+passes 30/rip_radius 3.5) denendi: BM1 0 açık/172 s, termostat 1 açık/135 s (2 varyantta ~70–100 s) → geri
  alındı (kazanç belirsiz, süre 1.7×).
- tools/route_bench.py: tasarımı bir kez yerleştirir, aynı kartı N kez rotalar (yerleşim↔rota turu yok), açık/hata/süre ve
  ortalama verir; --kw ile route_best argümanı. Termostat 3 koşu: 3/3 1 açık, ~75 s (U2 pin 35/36 + TMP102 çevresi sıkışık;
  rip turları açığı +3V3 ↔ I2C1_SDA arasında taşıyor, puan düşmediği için tutulmuyor — doğru davranış).
- M1.5 değerlendirme seti: evals/architect_cases.yaml (5 vaka: termostat, 12V CAN düğümü, HSE kristal, kütüphane dışı
  BME280 → blok önerisi beklenir, 4 montaj deliği) + agent/evals.py (derlenir mi, beklenen/yasak bloklar, parametre
  [birimli sayısal eşitlik, blok varsayılanı dahil], adet, ağ sayısı, öneri). `hardforge architect-eval [--only id]`.
  Referans tasarımlar kendi vakalarını geçiyor; gerçek API ile koşulmadı (anahtar yok).
- Çift bağlaşıklığı: quality.coupling = A izinin B'ye ≤0.6 mm (merkez-merkez, aynı katman) giden uzunluk payı;
  diff_pairs girdilerinde `coupled` (CLI "yan yana %"). Yalnız ölçüm (Freerouting çift rotalamıyor).
- Yükseklik kuralı: LLM niyeti `{type: height, frac|rect, max_mm}` → spec'te place/height.tall_parts (PartDef.height_mm, yoksa
  paket ailesi JEDEC maksimumu tablosu; bilinmeyen = yüksek sayılır + HEIGHT_UNKNOWN uyarısı) → motor Rule("exclude", örtüşme
  alanı maliyeti) + inceleme HEIGHT. ESP32 3.1, SRN6045 4.5 mm girildi. Termostat 60×40, sağ yarı ≤2 mm: 21/21, J1–J3/K1
  bilinmeyen → dışarıda. frac için kart boyutu gerekir (region gibi).
- CAD paketi (fab/cad.py, `hardforge cad <routed.pcb>`, rota temizse flow otomatik; `pcb --no-cad`): <ad>-cad.zip =
  kicad/ (tek isimli proje: pro/sch/routed pcb/dru — DRC+eşlik temiz açılıyor), 3d/ (STEP --subst-models, GLB, üst/alt PNG
  render [xvfb-run]), docs/ (şema PDF, kart PDF çok sayfa), exchange/ (ODB++, IPC-2581 [MPN alanı], netlist KiCad/OrCAD/SPICE).
  Her çıktı ayrı denenir; başarısız olan EXPORT_FAILED uyarısı. 3D modeli olmayan footprint → MODEL_MISSING (BM1: J2 HRO
  USB-C). BM1: 38 s, 3.9 MB.
- M3.7 EMC v1 (route/emc.py, pcbnew alt süreç; flow rota sonrası report["emc"], başarısızlar öneri + needs_attention):
  RETURN_PATH (kritik ağ: diff pair, noisy SW, XIN/CLK… — altında karşı katmanda GND dolgusu yok uzunluğu, en uzun boşluk >1 mm
  → hata), ESD_DISTANCE (J/P/CN/X konnektör pini → aynı ağdaki koruyucu [USBLC6/NUP2105/SMAJ/PESD…] ≤10 mm), EDGE_STITCH
  (kenar 3 mm bandında GND via aralığı ≤10 mm, anten keep-out hariç), EDGE_SIGNAL (kritik iz kenara <1 mm). Kural rehberidir,
  sertifika değil. İlk BM1 bulguları: CAN ESD D4 J1 pinlerinden 19–23 mm (blok kuralı "≤6 mm konnektöre" gövdeye ölçüyordu →
  `to: connector` artık paylaşılan ağdaki konnektör PİNİNİ hedefler), USB_DN 20/39 mm düzlemsiz, kenar dikişi seyrek.
- Kenar çiti (EMC): pour op ilk turda kenardan (edge + via/2 + 0.2) mm içeride her 5 mm'de GND via dener (yakında via varsa
  atlar, dökümün iki yüzde olduğu yerde). BM1: üst kenar boşluğu 43 → 0; kalan 10.4/10.6 mm boşluk klemens kenarında.
- Rota güvenilirliği ölçümü (tools/route_bench.py, BM1 tek yerleşim, yerleşim↔rota turu yok): temel 0/5 temiz, ort. 1.8 açık,
  182 s — açıklar hep U3 (CP2104 QFN) pin 23 DTR + ESP_EN, yani yerel sıkışma. rip_rounds 4: 1/3, 1.33, 203 s. İkinci dalga
  (ESCALATION, açık kalırsa 2 varyant daha): 1/4, 1.25, 388 s → varsayılan kapalı (route_best(escalate=ESCALATION) ile açılır).
  Termostat temel: 2/5 temiz, 0.6. Tam akış (`route_bench --flow`, yerleşim↔rota turu dahil) BM1: 0/4 temiz, her koşu 1 açık,
  her seferinde başka yerde (USB_DP saplama, prot/FUSED, GND adacığı, C6 +3V3). C6 örneği: GND kurtarma 2→1 tutuldu ama
  söktüğü +3V3'ü geri bağlayamadı (açık takası). Kalan tek açıklar tekil Freerouting sonuçları → kullanıcıya KiCad projesiyle
  "elle tamamla" önerisi + ileride hizmette "derin rota" (çok koşu, en iyisi) seçeneği.
- Web hizmeti: docs/SERVICE.md (mimari, ölçülen maliyet, üyelik katmanları, lisans, MVP, açık kararlar). Çekirdek:
  hardforge/service/app.py (Starlette; `hardforge serve --root DIR`): POST /api/jobs (derleme kapısı, boyut sınırı) →
  disk üstü iş + tek işçi iş parçacığı (flow.run, enjekte edilebilir runner) → GET durum/özet/dosya listesi → GET dosya
  (yol kaçışı engelli). tests/test_service.py sahte runner'la; httpx dev bağımlılığı.
- Yüksek gerilim: blok ipucu `high_voltage` (röle kontakları, klemens; clearance_mm 3) artık etkin. PcbWriter.hv_nets →
  PcbResult.hv; proje net sınıfı HF_HV<clr>_W<genişlik> (öncelik 0, akım genişliği dahil) → Freerouting, GND dökümü ve KiCad
  DRC 3 mm tutar. EMC HV_CLEARANCE: HV bakırı ↔ diğer ağ pad/iz/via/döküm (aynı footprint pad'leri hariç). Bulunan iki hata
  düzeltildi: pour via/iz yerleştirici ve widen artık nesnenin kendi sınıf aralığını kullanır (GetOwnClearance); SES içe
  aktarımı halkası fab minimumunun altındaki viaların deliğini küçültür (0.6/0.4 → 0.6/0.3). Termostat: DRC 2 → 0, HV 3/3.
- EMC CRYSTAL: Crystal/XTAL/Resonator footprint'li her parça için osilatör izi toplamı ≤15 mm ve courtyard'ının altından
  başka sinyal izi geçmemesi. Kristal pinlerindeki ağlar addan bağımsız kritik ağ (RETURN_PATH). Termostat+kristal rotalı:
  Y1 14.1 mm, altında sinyal yok.
- Hizmet hesapları (service/accounts.py, SQLite): kayıt/giriş/çıkış, scrypt parola, oturum belirteci (DB'de SHA-256),
  HttpOnly+SameSite=strict çerez (tarayıcı) ya da Bearer (API); POST'lar yalnız application/json (CSRF). Planlar free
  (5 iş/ay, rota yok) / pro (100, rota) / team (1000); kota ve rota hakkı iş oluştururken; işler sahibine özel (başkasına
  404). /api/me: kullanım + projelerim. `hardforge serve [--no-auth]`, `hardforge account <e-posta> --plan pro` (yönetici).
  Sayfa: giriş/kayıt, projelerim listesi, plan kullanımı. Playwright ile denendi (kayıt → iş → liste).
  Doğal dil işi: POST /api/jobs {"request": "..."} → işçi önce Architect (design.yaml'ı yazar) sonra flow; özet "architect"
  (durum, tur, özet, öneriler, token). Sunucuda Anthropic kimliği yoksa 503 + sayfada istek kutusu kapalı ve gerekçeli.
  create_app(architect_client=...) testte sahte istemci.
- Docker (Dockerfile, docker/README.md): ubuntu 24.04 + KiCad 9 PPA + openjdk-21-jre (TAM JRE: headless sürümde Freerouting
  HeadlessException ile çöker, akış yalnız "37 açık" gösteriyordu → artık routing.router_failed + öneri) + xvfb + venv
  (--system-site-packages, pcbnew için) + `.[server,ai]` + route-install; kök olmayan hf (UID 10001; 1000 ubuntu'da dolu);
  /data hacmi; WITH_3D=1 varsayılan. Vekil arkasında: docker/ca/*.crt (git dışı) + --network host --build-arg HTTPS_PROXY;
  apt yalnız o CA ile HTTPS. Docker Hub 429 verirse --build-arg BASE=mirror.gcr.io/library/ubuntu:24.04. Bu oturumda
  WITH_3D=0 imaj (2.1 GB) derlendi; kapsayıcıda termostat işi: rota temiz, fab + CAD paketi, 200 s.
- Docker'ın yakaladığı paketleme hatası: wheel blok kütüphanesi YAML'larını içermiyordu (kurulu paket kütüphanesiz) →
  package-data (library/*.yaml, blocks, fab, examples; agent/*.json; service/static). Mimar'ın sistem istemi örneği pakete
  taşındı (hardforge/library/examples/bm1.design.yaml; test depo örneğiyle eşitliği denetler).
- CAD paketi artık rotalı kart olduğu sürece üretilir (açık kalsa da: KiCad'de elle tamamlamak için, cad.note); fab dosyaları
  yalnız temiz kartta.
ÜRÜN KARARLARI (Kasım 2026, docs/ROADMAP.md "Ürün yol haritası"): profesyonel hedef, kapalı kaynak, AI Şema Stüdyosu
(sohbet + blok grafiği) ilk aşama, sonra uçtan uca PCB; performans hedefi önizleme < 1 s; ilk sürümle kullanım videosu.
Faz sırası A (CI/lisans/README/Mimar gerçek API) → B (Stüdyo v1) + C ilk dalga (20–30 blok) → D (PCB hizmette) → E.
- Faz A: LICENSE (kapalı; KiCad/Freerouting ayrı süreç notu), README güncel, CI (.github/workflows/ci.yml: Docker `test`
  hedefi; push'ta `-m "not slow"` ~1 dk yerel, gece tam paket; hizmet duman testi). Yavaş (>30 s) 6 test @pytest.mark.slow.
- Faz B çekirdeği (service/studio.py, docs/STUDIO.md): sürümlü tasarımlar (SQLite studio.sqlite; sürümler değişmez, geri al =
  eski sürümden yeni sürüm), YAML'dan türetilen blok grafiği, grafik işlemleri (add/remove_block, set_param, set_port,
  connect/disconnect, rename_net; toplu, derlenmezse reddedilir), hızlı önizleme (içerik özetiyle önbellek; Studio.warm
  katalogdaki 17 sembol kütüphanesi + 31 footprint'i açılışta yükler, 7 s → ilk önizleme 4.3 s yerine 0.38–0.48 s), inceleme
  (ERC + hesaplar + pin atamaları + akımlar), Mimar düzenleme kipi (Architect.run(request, base=yaml)). API: /api/designs…
  (bkz. STUDIO.md); /chat 503 anahtarsız. tests/test_studio.py.
- Stüdyo arayüzü (/studio, static/studio.html, derleme adımı yok): giriş, tasarımlar + örnekten başla (/api/examples:
  paket içi bm1 + thermostat), sohbet (Mimar düzenleme kipi; anahtarsızsa kapalı ve gerekçeli), şema (inline SVG +
  svg-pan-zoom), blok grafiği (Cytoscape; tasarım sırasıyla ızgara; iki uçlu sinyal = etiketli kenar, çok uçlu = ağ düğümü,
  güç/toprak rayları düğüm ipucunda), seçili blok parametre düzenleme / kaldırma, paletten blok ekleme (port→ağ formu),
  inceleme (parça/ağ/ERC/pin/akım/hesaplar/uyarılar), sürümler (geri dön = yeni sürüm), YAML düzenleme, indir (KiCad/PDF/BOM).
  Kütüphaneler pakete gömülü (static/vendor, MIT/BSD-2, NOTICE), /static uzun önbellek; GZip ara katmanı. Playwright ölçümü
  (sıcak sunucu): örnekten açılış 0.3–1.1 s, şema 0.2–0.65 s, grafik düzenlemesi → yeni sürüm ~0.2 s.
Onay 3 (şema) + onay 4 (PCB yerleşimi) bekliyor. Next (öncelik): 1) LCSC numaralarını doğrulanmış kaynakla doldur (JLC parça listesi);
  2) konnektör/röle/buton height_mm verisi (datasheet'ten); diff pair bağlaşık rota; termostat rotası temiz; +3V3 dar kalan uzunluk (13 mm); 3) M1.5: `hardforge architect-eval` gerçek API ile koş, puana göre istem ayarı.
OTURUM 27 Kasım (Faz B tamam, C ilk iki dalga, D başlangıcı):
- Kütüphane 37 blok / 61 katalog parçası. Dalga 1: stm32g431_min (FDCAN PA11/12; PB8-BOOT0 çekili → FDCAN/I2C adayı değil; PG10=NRST),
  rp2040_min (W25Q128 flash, 12 MHz, USB 27 Ω, BOOTSEL/RESET, 0402 pasifler), buck_ap6320x, ldo_ap2112k, rs485_thvd1450,
  canfd_tcan332 (bölünmüş sonlandırma), eeprom_24lc02, bme280_i2c, ina219_monitor, mosfet_lowside, opto_input_pc817,
  usb_uart_ch340c, terminal_3pin_lv (terminal_3pin şebeke klemensidir: 3 mm HV açıklık zorlar!). Dalga 2: esp32c3_module,
  sht31_i2c, ads1115_adc, liion_charger_mcp73831, motor_drv8871, lis3dh_i2c (SA0 0 Ω), level_shift_txs0102.
  mcu_db: STM32G431, RP2040 (GPIO26+ adları 'GPIO26/ADC0'), ESP32-C3. calc/power.py: ldo.thermal, shunt.design, opto.input,
  mosfet.lowside, charger.prog, drv.ilim. Derleyici: `U.IOVDD` aynı adlı tüm pinleri bağlar.
- Örnekler (paket içi, Stüdyo'da "örnekten başla"): gateway (24 V CAN FD/Modbus, STM32G431, 86 parça), rp2040_logger,
  esp32c3_tracker. Kart: rp2040_logger 56×36 yerleşim 30/31, rota 1 açık (DRC 0), CAD paketi; gateway yeniden koşuyor.
- Blok kapısı agent/blockcheck.py (`hardforge block-check`): katalog↔resmi sembol, şema, tek bloklu test tasarımında derleme,
  IC beslemesinde dekuplaj, yerleşim kuralları, ERC (port ağlarında "sürülmüyor" dış blok işidir, sayılmaz). Tüm bloklar geçer.
- Blok Ustası agent/blocksmith.py (`hardforge block-draft --datasheet x.pdf "..."`, anahtar gerekir): resmi sembol/footprint
  arama araçları, kapıdan geçmeyen taslak gönderilemez, öneri <root>/library_proposals → `hardforge block-review --approve`
  → <root>/library_approved (HF_LIBRARY_DIRS; hizmet kendi kökününkini otomatik yükler).
- Stüdyo: sürüm farkı (/diff; sohbette ve Δ), bağlantı düzenleme (wire işlemi), ERC bulgu konumları, Mimar adımları canlı
  (/chat?stream=1 NDJSON), Kart sekmesi (/versions/{n}/board → iş; PCB SVG, GLB 3D (model-viewer gömülü), bulgular, indirme).
  İşçi havuzu HF_WORKERS; yeniden başlatmada kuyruk sürer. YAML 1.1 tuzağı (NO/NC → false) yamlio ile kapatıldı.
- W5500 Ethernet bilerek eklenmedi (analog uç ağı datasheet'ten doğrulanmalı → Blok Ustası ile).
OTURUM 28 Kasım (rota/EMC + 4 katman):
- Kristal altı: iz-yasak kural alanları (pcbops.crystal_rects: komşu katmanda courtyard, kendi katmanında ped arası; döküm
  ve via serbest). route_best iki varyant: (fanout, kristal yasaklı) / (fanout yok, yasak yok) — yasak kristalin kendi izini
  uzatabiliyor (RP2040 22.8 mm), en az açık bağlantılı seçilir. EMC CRYSTAL aynı geometriyle ölçer.
- Kenar çiti: engellenen noktanın bıraktığı >1.6×5 mm boşluklara ikinci geçiş (EMC şeridindeki vialar sayılır).
- RETURN_PATH: ağın kendi THT pedinin antipad'i (konnektör pini) ölçülmez (PIN_MM 0.6).
- DSN açıklık payı (CLEARANCE_MARGIN) kapalı: 5 µm BM1'de 3/3 koşuda 3 açık bıraktı.
- 4 katman: library/fab/jlcpcb_4layer.yaml (In1.Cu GND düzlemi 'power' katmanı → Freerouting rota koymaz; In2.Cu sinyal +
  GND döküm). board.layers: 4 profili kendisi seçer. Gerber g1/g2, kart PDF iç katmanlar, EMC referansı komşu katman.
  Ölçüm: rp2040_logger 4K EMC 13/13, 2 açık; gateway 4K EMC 11/11, 2 açık, DRC 0 (2K: 4–6 açık, 7–9/11). gateway örneği 4 katman.
  Eksik: ızgara rota kontrolü (route/grid.py) hâlâ 2 katman varsayar (4K'da kötümser); yerleşim motoru katman sayısını bilmez.
- Kütüphane dalga 3 (42 blok): rs232_max3232, current_loop_4_20ma (150 Ω 2512 şönt, 50 mA PTC, SMAJ33A, 10k/10 nF),
  rtc_ds3231m (MEMS, CR2032 Keystone 3034), current_hall_acs722 (±5 A, BW seçimi, akım yolu `currents`). MAX31865 KiCad'de yok
  → Blok Ustası. Eval: analog_datalogger (referans tests/data/analog_datalogger.design.yaml, 58 parça, ERC 0); eval `board:` alanı.
- Stüdyo Kart sekmesi: 2/4 katman seçimi (set_board işlemi → yeni sürüm; farkta `board`).
- Akım şeritleri (pcbops.widen straps): genişletilemeyen yüksek akım izine aynı ağ bölgesi; datalogger DRC 0.
- Denendi, geri alındı: stm32g431_min'de kristal ≤3 mm (PF0+PF1) + NRST kondansatörü ≤6 mm → datalogger 3→6 açık + 3 DRC,
  gateway 1–2→7 açık + 6 DRC, 3 mm kuralı da tutmadı (3.7 mm). OSC_OUT'un açık kalma nedeni: NRST (pin 7) izi OSC_OUT (pin 6)
  ile kristal arasından geçiyor; çözüm yerleşimde yön/sıra farkındalığı (kristal OSC pinlerinin dışa bakan tarafında) — açık iş.
- Şerit DRC hatası (aynı öncelikli çakışan bölgeler) düzeltildi: ağ+katman başına tek bölge, ağ başına ayrı öncelik (20+).
  Regresyon: tests/test_four_layer.py::test_gateway_routes_on_four_layers (slow, ~8 dk): DRC 0, ≤3 açık, EMC ≥ toplam−1.
- Üçüncü paralel rota varyantı ölçüldü, alınmadı (CPU çekişmesi: rota 190 → 295 s, kazanç yok).
OTURUM 29 Kasım (facing kuralı ölçümü):
- stm32g431_min facing (yalnız PF0) ölçüldü: gateway 4K 2 açık (DI_COM, BOOT0), DRC 0, EMC 11/11 (684 s).
  analog_datalogger: önce 3 açık, EMC 7/8 (kristal altından +3V3/NRST) → sonra 1 açık (OSC_OUT ya da +3V3, koşuya göre), DRC 0,
  EMC 6/8: CRYSTAL yalnız uzunluk (>15 mm, altından iz yok), ESD_DISTANCE +24V (yeni). Kural tutuldu.
- Oturum kuralları planowl'dan uyarlandı; kısa durum artık kökteki STATE.md'de.
- ESD_DISTANCE +24V (datalogger): J2 sahaya +24V döngü beslemesi veriyor; +24V'deki tek TVS giriş korumasında (bilerek D_REV
  yanında, 50 mm). Yerleşimle çözülmez → yeni blok tvs_local (tek TVS, near→connector 6 mm); datalogger'a ai_tvs eklendi.
  Ölçüm: J2.3→D5 6.8 mm, 1 açık, DRC 0, EMC 7/8, inceleme 40/40.
- CRYSTAL hâlâ düşüyor, iki varyantta da: yasaklı (v0) iz 16.1 mm (OSC_IN köşegen uzak pede 2 via ile dolanıyor), yasaksız
  (v1) 14.7 mm ama altından NRST. Fikir: varyant eşitliğinde EMC'yi (kristal) bağ kırıcı yap; kristal yönü/kondansatör yeri.
- Kristal (CRYSTAL) çözümü: (1) route_best eşit açık/DRC'de EMC hatası az olanı seçer; (2) pcbops.crystal_stubs: 4 pedli
  kristalde uzak sinyal pedinden merkez hattı → yakın pedler arası → 45° → MCU pinine sabit iz (Freerouting öncesi, yasak
  şeritlerden koridoru kesilir, yolundaki GND fanout silinir, rip-up dokunmaz); (3) yerleşim facing kuralı: hedefin diğer
  uyduları (C_NRST) koridora girmez (guards), uzun kenar IC kenarına paralel, pin sırasına uygun yön, merkez hattı uzak
  pine hizalı; ön yerleştirmede facing parça önce. Ölçüm: datalogger 1 açık (AI2), DRC 0, EMC 8/8, kristal 11.6 mm (2/2 koşu);
  gateway 4K 1 açık (NRST), DRC 0, EMC 11/11, kristal 11.8 mm.
- deep (ikinci dalga, ESCALATION) ölçümü: datalogger 0 açık, DRC 0, EMC 8/8 (726 s; kazanan fanout'suz rip_radius 3.5
  varyantı) → üretime uygun temiz kart. Gateway 4K: 3 açık (DBG_RX, FDCAN_TX, RS485_TX), 1656 s; ilk dalga bu koşuda 3,
  önceki koşuda 1 açık (Freerouting koşudan koşuya değişiyor). deep varsayılanı kapalı kaldı.
- Denendi, alınmadı (wip/edge-mate): tavlamada konnektör kenarda atlarken en çok sinyal ağı paylaştığı kümeyi (CAN
  alıcı-verici) de taşıyan eşli hamle. Yerleşim deterministik; aynı tohumlarla maliyet/sinyal HPWL kötüleşti: gateway
  962/707 → 1111/849, datalogger 534/432 → 569/460. Gateway'de FDCAN uzaklığının asıl nedeni MCU yönü (pinlerin baktığı
  taraf) — HPWL pin tarafını zayıf cezalandırıyor. Vekil ölçü: yalnız yerleşim (route=False) maliyet + HPWL + RUDY, ~1 dk.
- Stüdyo kart işi varsayılan deep (ikinci dalga yalnız açık kalınca çalışır).
- Kart büyütme denemesi (gateway 4K, tek koşu): 78×46 → 1–3 açık; 86×50 → 2 açık (+3V3, DBG_RX), HPWL 874, RUDY 1.62;
  94×55 → 2 açık (FDCAN_TX, RS485_DIR), HPWL 649, RUDY 1.34. DRC 0, EMC 11/11, inceleme 50/50 hepsinde. Büyütme açıkları
  kapatmadı: darboğaz MCU pin çıkışı/yönü, kart alanı değil.
- Denendi, alınmadı (wip/mcu-orient): tavlama sonrası MCU'yu 4 yönde soğuk ince ayarla deneyip en iyisini seçmek.
  Vekil ölçü iyileşti (gateway maliyet 962→858, HPWL 707→607; BM1 609→580) ama rota kötüleşti: gateway 3 açık,
  datalogger 3 açık (önce 1–2). Ders: HPWL/RUDY rotayı öngörmüyor; daha sıkı yerleşim MCU çıkışını daraltıyor.
  Yerleşim değişikliği ancak rota ölçümüyle (çok koşu) kabul edilmeli; gerçek ihtiyaç pin çıkışı (escape) farkında bir
  sıkışma ölçüsü (ör. IC kenarı başına çıkış izi talebi / kanal kapasitesi).
- Freerouting geçiş sayısı (aşama başı en fazla) denendi: 8 → ~%22 hızlı ama gateway 2/6, datalogger 2/3 açık (EMC
  6–7/8); 12 → ~%10 hızlı, gateway 2/1, datalogger 2/3. 20'de kaldı (HF_ROUTE_PASSES ile değiştirilebilir). Tek aşama
  testi (8 geçişte 20 ile aynı) yanıltıcıydı: rip-up turları geçiş azalınca daha çok açık bırakıyor.
- Karar: EMC olduğu gibi kalır, yeni EMC geliştirmesi bekleme listesinde; odak 0 açık bağlantı.
- Yerleşim↔rota onarım turu (ROUTE_ROUNDS=1) ölçüldü, 2'şer koşu: gateway 8→2 ve 10→3 (tutuldu), BM1 1→1 ve 2→0
  (temiz kart), datalogger 3→4 iki kez (tutulmadı). Asıl açık azaltıcı bu tur; açık sayısına göre eşik yok → değişmedi.
  Süre: gateway toplam 715–786 s (ilk rota ~263 s), datalogger 396–493 s, BM1 292–347 s.
- İkinci onarım turu (route_rounds=2) gateway'de 2 koşu: 1. tur 9→1 ve 8→2, 2. tur 1→2 ve 2→3 (tutulmadı), +4–8 dk.
  ROUTE_ROUNDS=1 kaldı. Kalan 1–3 açık için gerçek çözüm yerleşimin MCU pin çıkışını (escape) hesaba katması.
- MCU pin çıkışı (escape) ölçüsü, 41 rotalı kart: açıkların neredeyse tamamı MCU'ya değiyor; kenarın 3 mm çıkış şeridi
  ≥%75 kapalıysa pin başına 0.21 açık, <%60'ta 0.06–0.09; kart düzeyinde r=0.63. Yerleşim kuralı (wip/escape: sinyal pini ×
  (kapatılma−0.6)) şeritleri ≤%60'a indirdi; gateway ilk rota 8–10 → 3–4 açık, ama onarım turu sonrası 3/2 (önce 1–3),
  datalogger 2/2 (önce 1–3); yerleşim 60→134 s, toplam süre uzadı → alınmadı. Onarım turu aynı kazancı zaten sağlıyor.
- Rota tamamlama adımı (wip/finish, route/finish.py): Freerouting sonrası açık bağlantılara 0.05 mm ızgarada 3B A*
  (F/In2/B + via), yerel rip-up (1–2 mm, kristal ağları hariç), her bağlantı KiCad DRC ile kabul. 45 rotalı kartta açık
  90 → 81, DRC hatası eklenmedi, yeni temiz kart yok; kart başına 1–150 s. 0.1 mm ızgara 0.5 mm aralıklı pinler
  arasındaki ~0.14 mm koridoru siliyordu. Sınır: MCU pini komşu izlerle kapalıysa rip-up sonrası sökülen ağ da
  kapanıyor → bölgedeki ağları birlikte rotalayan müzakereli (PathFinder) yerel yeniden rota gerekiyor. Akışa eklenmedi.
- Müzakereli yerel yeniden rota (wip/finish, PathFinder): kapalı MCU pininin 1–3.5 mm çevresindeki ağlar sökülüp birlikte
  rotalandı (iz/via ayrı yakınlık maskeleri, 30 tur). Gateway'de kapalı iki bağlantı için uzlaşma yok / tek başına yol yok
  (4–11 ağ); ilk sürümün DRC hataları (via–via, ped kenarı) giderildi. Sonuç: MCU çevresi bu bağlantıları aynı anda
  taşımıyor — Freerouting'in sınırı gerçek. Tekli mod 45 kartta açık 90→81 (DRC-güvenli); akışa eklenmedi.
- Karar (30 Kas, kullanıcı onayı): kalan 1–3 açık otomatik kapatılmıyor; kullanıcı KiCad'de tamamlıyor. Akış: rota +
  onarım turu → route/finish.py tekli mod (her bağlantı DRC ile kabul; 45 kartta 90→81) → kalan açıklar raporda
  routing.open_connections (ağ, iki uç, konum), rotalı SVG'de camgöbeği işaret (flow.mark_open), Stüdyo Kart sekmesinde
  "Açık bağlantılar" listesi. Müzakereli mod kodda, kapalı (finish(negotiate=True)). Uçtan uca gateway: 460 s, 6 açık
  listelendi ve işaretlendi.
- Regresyon ölçümü: `hardforge bench` (hardforge/place/bench.py, evals/bench.yaml). Tam akış 3 kart × 2 koşu; temel
  evals/bench_baseline.json (gateway 1/1 açık, 607 s; datalogger 3/3, 397 s; BM1 1/0, 194 s; EMC 11/11, 8/8, 11–13/16).
  Kötüleşme: açık ort. +0.75, DRC hatası, EMC −0.5, süre ×1.35 (çıkış kodu 1). --placement-only vekil (~2 dk, deterministik,
  maliyet/HPWL +%5) yalnız ön eleme. Temel ölçümü yalnız kabul edilen bir değişiklikten sonra yenile.
- Izgara rota kontrolü (route/grid.py) artık fab profilindeki iç sinyal katmanlarını (4K: In2) rotalıyor; düzlem
  katmanı (In1) dışarıda, THT pad ve yasak alanlar tüm katmanlarda. Gateway/datalogger yerleşimlerinde eski kontrol de
  0 hata veriyordu (onarım tetiklenmiyordu): via tahmini 96→78, 46→41; yerleşim bench'i "aynı".
- Stüdyo uçtan uca (Playwright, yerel `hardforge serve --no-auth`): datalogger kart işi derin rota ile TEMİZ (0 açık,
  EMC 8/8, 765 s), 3D + CAD/rotalı kart/üretim indirmeleri çalışıyor, konsol hatasız. Düzeltmeler: hoş geldin mesajı
  tasarım açılınca kalkar; durumlar Türkçe (tamam, açık bağlantı var, dikkat gerekiyor…); açık bağlantı listesi "U2.9 ↔ R8.2".
- Site İngilizce (30 Kas, kullanıcı kararı): Stüdyo + giriş sayfası arayüzü, API/servis mesajları, inceleme (review)
  ayrıntıları, üretim/CAD uyarıları, blockcheck/kicad_cli/kicad_sch/kicad_lib mesajları, 42 blok YAML'ının başlık/açıklama/
  parametre metinleri (yorumlar Türkçe kaldı), örnek tasarım açıklamaları (examples/ kopyaları eşlendi). Mimar özeti
  İngilizce ister. CLI (cli.py) ve iç belgeler (STATE/HANDOFF/ROADMAP) Türkçe kaldı.
- Hesap güvenliği: giriş sınırı (e-posta başına 15 dk'da 10 başarısız → 429), DELETE /api/designs/{id} (sürüm, kart,
  iş dosyaları), DELETE /api/me (parola onayı; tüm tasarım/iş/oturum). Stüdyo tasarım listesinde × sil, ana sayfada
  "delete account". Sorumluluk notu (mühendis onayı; DRC/EMC/inceleme sertifika değildir) kart sonucunda ve ana sayfada.
  Parola sıfırlama yok (e-posta servisi gerekir — barındırma kararına bağlı).
- Kalite panosu: /quality (Stüdyo başlığında "Quality"), /api/quality (hesaplı modda kullanıcının işleri, yerelde
  hepsi): iş/bitmiş/başarısız, temiz kart oranı, kart başına açık, DRC hatalı kart, EMC ve inceleme geçme oranı,
  medyan süre, son 25 iş (tasarım adıyla) + bench temel ölçümü (evals/ varsa). hardforge/service/quality.py.
- Kütüphane dalga 4 (45 blok, elle küratörlü, mevcut katalog parçaları): spi_flash_w25q128 (SPI NOR, /CS-/WP-/HOLD
  10k çekme), ntc_input (10k NTC bölücü, 1k + 100 nF, JST-XH), button_input (10k çekme, 1k + 100 nF debounce, ui kuralı).
  Testte STM32G431'e SPI1/ADC/GPIO ile bağlanan wave4 tasarımı temiz derleniyor. Parça kataloğu açıklamaları İngilizce.
- stm32l433_min (46. blok): STM32L433CC LQFP48, AN4555 dekuplajı, VDDUSB ayrı 100 nF, PH3-BOOT0 10k, NRST 100 nF,
  isteğe bağlı 8 MHz HSE (varsayılan kapalı: USB kristalsiz). mcu_db STM32L433 (DS11449 AF, ortak çevre birimleri).
  Derleyici: `when` ile devre dışı parçanın yerleşim kuralı düşer (önceden REF_UNKNOWN). L433 + flash + NTC + CAN FD
  tasarımı: 45×26 mm, 0 açık, DRC 0, EMC 6/6, inceleme 21/21.
- stm32g031_min (47. blok): STM32G031K8 LQFP32 (ucuz M0+; USB/CAN yok), VDD 100 nF + 4.7 µF, NRST (PF2) 100 nF, kristal
  ve BOOT0 yok (seçenek baytı). mcu_db STM32G031 (DS12992; "PA9/PA11"/"PA10/PA12" adlarıyla). Tasarım testi 39×23 mm,
  0 açık, DRC 0, EMC 2/2, inceleme 15/15.
- Derleyici: '@FONKSİYON' atamaları artık MCU başına eşleştirme (her uç ayrı istek; önce boş aday = ilk uygun, yoksa
  önceki isteği başka adaya kaydır). G031'de SPI1_MOSI PA2'yi alıp USART2_TX'i pinsiz bırakıyordu. Tüm örneklerin ve
  test tasarımlarının pin atamaları değişmedi (eski/yeni karşılaştırıldı).
- esp32c6_module (48. blok): ESP32-C6-MINI-1 (Wi-Fi 6, BLE 5, Thread/Zigbee), 10 µF + 100 nF, EN 10k + 1 µF, IO9 BOOT,
  IO8 10k; mcu_db ESP32C6 (GPIO matrisi, ADC1 IO0–6, USB IO12/IO13, RXD0/TXD0). Tasarım testi (USB-C + LDO + SHT31 +
  NTC + buton + LED): 51×30 mm, 0 açık, DRC 0, inceleme 17/17, anten kenarda ve altı boş.
- EMC EDGE_STITCH düzeltmesi: kenardaki yasak alan (anten) uçları boşluğu böler; anten kenarındaki via'sız uzunluk artık
  hata sayılmıyor (önceden boşluğun orta noktası antenin dışına düşünce düşüyordu). Antenli kartlarda EMC +1.
- CLI İngilizce (30 Kas): tüm `hardforge` çıktıları, yardım metinleri ve hata mesajları; blockcheck/kicad_lib/accounts
  kalan Türkçe mesajları da. Paket içinde Türkçe dizge kalmadı (yorumlar hariç). Not: blok sayısı 48 (önceki notlarda
  bir fazla sayılmıştı).

### 30 Kas — tanıtım videoları ve yatırımcı sunumu
- docs/media/promo: 3 video kaynağı (HTML sahne motoru, three.js GLB, Piper seslendirme, ffmpeg); README'de yeniden üretim.
  Görseller gerçek Studio işinden: gateway derin rota 26 dk (CPU paylaşımlı), 2 açık, 0 DRC, EMC 11/11, inceleme 50/50, 91 via.
  BM1 aynı oturumda 1 açık + 1 DRC hatası (rota varyansı); datalogger TEMİZ (0 açık, 0 DRC, EMC 8/8, 234 s rota). Sunum: https://claude.ai/artifact/RJQAveo171PCTBcA3qWrmd

### 30 Kas (gece) — eth_w5500
- Blok: W5500 (LQFP-48) + Hanrun HR911105A (entegre manyetik, LED yeşil 9A/10K, sarı 12A/11K — sembol çiziminden).
  Değerler W5500 referans şemasından: TX 49.9 Ω→3V3, RX 49.9+49.9 orta nokta 6.8 nF, EXRES1 12.4k %1, TOCAP 4.7 µF,
  1V2O 10 nF, RSVD→GND, PMODE=111, 25 MHz + 18 pF. TCT→3V3, RCT 100 nF→GND. Datasheet PDF'si ağdan indirilemedi.
- Deneme (G431+W5500+USB, 44 parça, 58×34): inceleme 37/37, 0 DRC, 5 açık (+3V3 2, ETH_INT, CC1, GND), EMC 15/22.
- Düzeltme: blok-yerel net (/eth/ETH_TX_P) kartta /eth_ETH_TX_P; diff pair ölçümü ve critical-first listesi artık eşliyor.
- rtd_max31865: Adafruit MAX31865 açık donanım şemasından (datasheet indirilemedi): RREF BIAS/REFIN+ ↔ REFIN−/ISENSOR
  (430 Ω PT100, 4.3k PT1000, %0.1 25 ppm), 100 nF RTDIN±, FORCE2→GND (2/4 tel), 4'lü klemens. W5500 ile ortak SPI testi.
- Gözlem: otomatik kart boyutu eth (58×34) ve eth+rtd (63×37) tasarımlarında küçük kaldı; 68×40 ile yasal, inceleme 42/42.
  lib_footprint_mismatch DRC uyarısı JST ve klemenslerde (kenar konnektörleri) — önceden de var.
- DFM (Sierra Circuits protoexpress.com, açık KB sayfaları): fab profiline min_silk_to_pad 0.15 (özel .kicad_dru kuralı
  silk_clearance, B.Type=='Pad'; KiCad'in kendi silk kontrolleri bunu ölçmüyor; "(severity warning)" eklenince
  KiCad 9.0.9 kuralı yok sayıyor) ve solder_mask_min_width 0.1. Dört referans kartta 0 ihlal. Kapılı (e-posta)
  DFM/Clearance el kitapları okunmadı: kenar, via–via, bileşen–kenar değerleri onlarda olabilir.
- Kart büyütme: flow.run, boyut verilmemişse ve yerleşim yasal değilse GROW=1.08 × en çok 3 adım; rapor auto_grow.
- sierra_2layer/4layer: 4 mil iz/aralık, 6 mil delik+halka, maske köprüsü 5 mil, 4 katmanda delik–bakır 0.33; kenar ve delik–delik JLC değerinde (sayfada yok). Studio set_board {fab}; katman değişince aile korunur.
- Deneme eth + sierra_4layer: inceleme 37/37, 0 DRC, 3 açık (ETH_INT/MISO/MOSI), EMC 21/22, 151 s (2 katman JLC: 5 açık, EMC 15/22).
- 3B yer tutucu: fab/stepbox.py (AP214 kutu, 6 yüz), cad.placeholder_models → kicad/3dmodels/<model>.step, ${KIPRJMOD}; uyarı MODEL_PLACEHOLDER. Yükseklik parts.yaml height_mm (HR911105A 13.5, USB-C 3.3), yoksa paket tablosu, yoksa 2 mm.
- lib_footprint_mismatch: .kicad_pro rule_severities ignore (fark yalnız bizim silk kırpma + pad uyarlaması).
- Denendi, alınmadı (1 Ara): 4 katmanlı kartta ilk boyut tahmini için daha yüksek courtyard doluluğu
  (fab placement_fill). Gateway bench ×2: 0.45 (temel) açık 1 · 0.50 → 2.5 (hpwl 712, rudy 1.57) · 0.55 → 6
  (rudy 1.98). GND düzlemi sinyal katmanı kazandırmıyor; MCU çevresi tıkanıyor. Kod: wip/placement-fill (arşiv).

### 1 Ara — Sierra el kitapları, DFA, model sağlayıcıları
- PDF'ler (kullanıcı yükledi, repoya girmez): Clearance & Tolerance (CTH), DFM 2024, DFA 2022, Via Design Guide.
  sierra_*: iz/aralık 0.127 (1 oz dış 5 mil), kenar 0.254 (2K) / 0.381 (4K iç düzlem 15 mil), silk–bakır 0.2 (8 mil),
  delik–delik 0.254 (VDG 8–10 mil). JLC profilleri değişmedi.
- review PART_TO_EDGE (DFA 6.5): kenar kuralı olmayan parçaların pad'leri SMD ≥0.635, THT ≥0.254 mm; H* hariç.
  Referans kartlar geçiyor (debug header'lar 0.40 mm, THT sınırı içinde).
- agent/providers.py: client_for(model) — Claude: Anthropic SDK; kimi*: KimiClient (OpenAI uyumlu, urllib,
  KIMI_API_KEY/MOONSHOT_API_KEY, KIMI_BASE_URL). PRICES + cost_usd; eval raporu model ve $ gösterir. Kimi fiyatı ikincil kaynak.
- Deneme eth + sierra_4layer (el kitabı kuralları): 0 DRC, 2 açık, EMC 20/22, rota 204 s.

### 2026-12-01 — OpenRouter / Gemini 4 Hydrogen
- providers.py: ChatClient tabanı (Kimi, OpenRouter); model adında "/" → OpenRouter. Gemini'nin reasoning_details'i
  thinking bloğunda saklanıp sonraki turda geri gönderilir (araç çağrısı imzası).
- Anahtar: openrouter.ai ortam ağ sırrı (proxy ekler); komutta OPENROUTER_API_KEY=proxy-injected yer tutucu yeterli.
- Eval: "a|b" eşdeğer blok (STM32 ailesi belirtilmeyen istekte stm32*_min, LDO ams1117|ap2112k, akım ina219|acs722).
- Gemini 4 Hydrogen ($1.5/$7.5 /1M): koşu 1 63/63, koşu 2 62/63 (termostatta UART konnektörü eksik); $1.38 / $1.52.
- OpenRouter Claude: effort → reasoning.effort; sistem + son mesaja cache_control (termostat $0.38 → $0.12);
  maliyet usage.cost (faturalı). Sonnet 5.5 (anthropic/claude-sonnet-5.5): 63/63 ×2, $1.16 / $1.08, vaka 19–82 sn.
- İlk Sonnet koşu 2 ConnectionReset ile düştü → ChatClient._post 4 yeniden deneme (408/429/5xx, bağlantı hatası).
- Ön eleme (thermostat, gateway, datalogger, out_of_library; 1 koşu, $): Haiku 5.5 33/33 0.06; MiniMax M3.1 Flash
  33/33 0.02; GLM 5.3 Flash 33/33 0.04; GLM 5.3 FlashX 33/33 0.10; DeepSeek V4.1 Flash 33/33 0.10; Kimi K3 33/33 0.49;
  GPT-6.1 Terra 32/33 0.22; Qwen4 Max 32/33 0.36; GPT-6 Luna 29/30 0.03; Gemini 3.8 Flash 21/23 0.65;
  DeepSeek V4 Pro 20/22 0.48 (gateway'de göndermeden bitti). Yeni kuralla gerçek hata: GLM Flash/FlashX I2C'yi PB6'ya (G431).
- GLM 5.3 FlashX tam: 63/63 ×2, $0.16/$0.15; yeni denetimle koşu 2'de 1 gerçek PIN_MUX (I2C PB6).
- Ön eleme son: Qwen 3.8 Flash 33/33 $0.07 (107–292 sn/vaka), MiMo V2.6 Flash 33/33 $0.08 (229–776 sn; yavaş).
  DeepSeek V4 Pro gateway tekrar: 9 turda temiz gönderim ($0.20) — ilk başarısızlık rastgele.
- Zor vakalar (2026-12-01): three_i2c_temps, g031_can_trap, battery_motion_logger, five_volt_i2c_bridge,
  motor_with_current_sense, dual_pt100_usb, eth_modbus_gateway, ble_tag_out_of_library; yeni denetim same_net,
  distinct, design_optional. Sonnet kalibrasyonu 2 beklenti hatası buldu (buck kabul, MCU yoksa yalnız öneri).
- Final hataları: Haiku termostatta UART konnektörü yok; MiniMax BLE'de öneri yok; DeepSeek ve GLM FlashX birer
  gönderimsiz vaka; GLM crystal freq "8"/"8m" → derleyici artık Hz/F birimsiz değeri reddeder.
- Hata: blok params kısayolu (`freq: 8MHz`) default yerine type'a gidiyordu (crystal_hse default None) → düzeldi.
- Uçtan uca (pcb --route, final r1 tasarımları; Sonnet tasarımları kayıttan, yeni Sonnet çağrısı yok):
  kaydedici 0 açık (üçü), DRC hole_to_hole 16 → ESP32-C3 termal via dizisi; hf_footprint_via_array 0.25 mm (JLC teyit).
  ağ geçidi açık S8/H6/G7, EMC S9/10 H4/9 G7/9; motor açık S3/H0/G0, EMC S12/15 H14/15 G11/15. Fark tutarlı değil.
- Hata: blok yerleşim kuralı port adı (motor `noisy OUT1`) bağlı ağa çevrilmiyordu → motor kartı geçersizdi; düzeldi.
- Karar (kullanıcı): testlerde Sonnet ve Haiku OpenRouter'dan çağrılmaz; bu ortamda alt ajan (Agent model sonnet/haiku)
  `hardforge architect-tool` ile tasarlar, `architect-eval --score-only -o DIR` puanlar. GLM vb. OpenRouter'dan.
- Haiku (alt ajan, architect-tool) 8 zor vaka pilotu: 60/64. Kayıplar: pil→buck (tek Li-ion hücreden yanlış), 5V köprü
  sahte I2C_NO_PULLUP (TXS0102 iç pull-up'ı sayılmıyordu → düzeldi). Ajan raporu: @I2C iki ağda tek satır görünüyordu
  (pin_assignments anahtarı ezildi; pinler aslında farklıydı) → düzeldi. Ajan izinsiz create_session denedi, reddedildi.
- Uçtan uca 2. tur (Sonnet/Haiku alt ajan, GLM OpenRouter; DRC hepsi 0): açık (ağ geçidi/motor/kaydedici)
  Sonnet 5/3/0, Haiku 9/2/0, GLM 11/2/1. İki tur toplam açık: Sonnet 19, Haiku 17, GLM 21 → model farkı gürültü.
  Tasarım puanı: Sonnet 33/33, GLM 33/33 ($0.02), Haiku 30/33 (pilde buck; istem kuralı eklendi c7bbafa).
- stm32*_min NRST keep_exposed blok bilgisinde görünmüyordu → exposed_nets (d5179e9).
- DÜZELTME: yukarıdaki uçtan uca "açık" sayıları ilk rotanın son aşamasıydı (routing.stages[-1].unrouted). Son açık
  = routing.open_connections (onarım turu + finish sonrası). İki tur toplam: Sonnet 13, Haiku 9, GLM 8; kaydedici ve
  motor 0–1, ağ geçidi (2 katman) S 5/6, H 5/4, G 3/3. Açıkların hepsi MCU (LQFP48) pinlerinde.
- Denendi, alınmadı (wip/four-layer-hint): 2 katmanda ≥3 açıkta "4 katman" önerisi. Ölçüm (ağ geçidi tasarımları
  ×2 koşu, açık): 2 kat G 3/7 H 4/3 S 6/3 = 26; 4 kat G 7/7 H 2/3 S 2/6 = 27 → açık azalmıyor; yalnız EMC 6/9 → 9/9.
  Neden: 4 katman profilinde iç katman GND düzlemi; MCU pin çıkışında sinyal katmanı yine iki. Kart boyutu da değil
  (GLM 80×60, %33 doluluk: 3–7 açık). Açıkların hepsi LQFP48 pinlerinde; varyans büyük (aynı tasarım 3↔7).
- (Not: "LQFP48" yazılanlar aslında QFN48 0.5 mm, STM32G431CBU.) Çözüm: stm32g431k_min (STM32G431KB, LQFP32 0.8 mm,
  pin verisi KiCad MCU_ST_STM32G4 sembolünden; 421d161). Aynı 3 ağ geçidi tasarımı LQFP32'ye çevrildi (yok olan pinler
  boş GPIO'ya, Haiku USART3→USART1), 2 katman ×2 koşu: açık G 0/0, H 0/0, S 0/0 (önce 3–7); DRC 0; EMC 7–9/9–10.
  Mimar istemine kural: ≤~20 sinyal pini → stm32g431k_min. GLM (OpenRouter) 3 ağ geçidi vakası 30/30, üçünde de
  stm32g431k_min seçti ($0.02). Bench örneği gateway.design.yaml (QFN48, 4 katman) temel için değiştirilmedi.
- Diğer MCU'lar (2 Ara, tek/iki koşu): datalogger (bench kartı, 4 kat) QFN48 1 açık; LQFP32'ye çevrilince 0/0, EMC 8/8.
  F103 LQFP48 (0.5 mm): mounting_holes 0 açık; thermostat 3 açık ama hepsi röle kontak ağları (HEAT_COM/NC/NO), MCU
  değil → sorun QFN48'e özgü, LQFP48 için yeni blok gerekmiyor. Bench kartları temel bozulmasın diye değiştirilmedi.
  Açık: L433 dual_pt100 (Haiku tasarımı, kart 50×40 sabit) yerleşim yasal değil (çakışma 0.041 mm²) → başarısız;
  sabit boyutlu kartta büyütme yok, tasarımcı boyutu dar vermiş. Röle kontak ağlarında açık ayrıca incelenmeli.
- Röle kontak açıkları (2 Ara): termostat i_contact 5 A → HV sınıfı 2.8 mm iz + 3 mm açıklık; 5.08 mm klemenste
  (2.6 mm pad) böyle iz pad'e hiç değemez → 3 kontak ağı da açıktı. Düzeltme (bac942c): PcbWriter.hv_width_cap —
  HV sınıf genişliği pad'den çıkabilecek değere sınırlanır (burada 1.55 mm), rota sonrası widen hedefi 2.8 kalır,
  uyarı yazılır. Sonuç 3 → 2 açık. Kalan: röle NC üstte / NO altta, klemens sırası COM-NO-NC → 2 katmanda 3 mm
  açıklıkla kesişme. Aday çözüm: klemens pinleri eşdeğer → yerleşimden sonra pin değiş-tokuşu (şema yeniden üretilir)
  veya HV ağ kesişmesini yerleşim maliyetine eklemek.
- Klemens pin değiş-tokuşu (2 Ara): terminal_3pin'e `swappable` ipucu; PcbWriter.swap_pins yerleşimden sonra klemens
  pinlerine ağları en kısa eşleşmeyle dağıtır (kesişmesiz; >1 mm kazanç şartı), flow.apply_swaps derlenmiş tasarımı ve
  pin_nets'i günceller, şema yeniden yazılır (parite temiz). Hata bulundu: PcbWriter pin_nets sözlüğünü kopyalamıyordu
  (çift değişim → parite hatası) → kopya. Termostat 5 A: 2 açık → 0/0 (2 koşu), DRC 0. Termostat örneği (1 A):
  değişim tetiklenmedi; 3 koşuda 1/0/0 (GND, gürültü; eski kod 0). Bench kartlarında terminal_3pin yok → bench gerekmedi.
  Not: tasarımdaki P1/P2/P3 sırası korunmaz; rapor uyarısı "interchangeable pins reassigned" yazar.
- Snap düzeltmesi (2 Ara, 88982b8/8432e43): 0.05 mm ızgara yuvarlaması yoğun kümede parçayı komşunun açıklığına itiyordu
  (pt100 50×40: 8 tohumun hepsi 0.02–0.14 mm² yasadışı). snap sonrası legalise(radius 10); böyle tohum yalnızca başka yasal
  tohum yoksa seçilir (ilk sürümde gateway farklı tohum seçti, açık 1→3). Bench (mutlak -o): yerleşimler main ile aynı;
  datalogger 2/2 (temel 3), bm1 1/1 (temelde aralık 0–1, süre konteyner kaynaklı yavaş), gateway wip 2/2 vs main 2/3 —
  temel 1 bu konteynerde yeniden üretilemedi (rota varyansı). Göreli `bench -o out/bench` Freerouting'i bozuyordu (cwd).

- LV klemens swap (2 Ara): terminal_3pin_lv swappable; gateway J3.1↔3, J3.2↔3, J4.2↔3; datalogger J4.1↔3, J4.2↔3. Bench: open gw 2/2, dl 2/2, bm1 1/1 (önceki ölçümle aynı), gw run2 EMC 10/11 CRYSTAL Y1 altında +3V3 (rota varyansı).
- Yeni bloklar (2 Ara, Blok Ustası işi oturumda Opus ile, datasheet'ten): nrf52840_module (Raytac MDBT50Q-1MV2; ref. devre
  8.3 normal gerilim: VDD=VDDH, 10 µF+100 nF; usb: VBUS 10 µF, D+/D− doğrudan; lfxo: 32.768 kHz + 12 pF; anten kenarda),
  lora_rfm95w (RFM95W-{band}S2, 868/915; 120 mA TX → 10 µF+100 nF; NSS 10k; RESET çekmesiz; U.FL ≤4 mm), battery_cr2032
  (MYOUNG BS-07; 47 µF darbe tamponu; ters takma zararsız). Test tasarımları (scratchpad): ble_tag 0 açık/DRC 0, lora_node
  0/0, ble_tag_usb (40×24, USB-C+LDO) 2 koşu: 1 açık (VBUS, sonra USB_DP; elle bitirme sınırında). Yan düzeltmeler: F.Fab yay/daire gövdeye dahil (CR2032 yuvası 5×7 mm sanılıyordu → zarf
  sınıfı yanlış); ayak izi keepout bölgeleri (footprints not_allowed) yerleşim dikdörtgenine girer (MDBT50Q ±6.2 mm);
  `when` ile kapanan parçalar MCU pinini tek düğümlü ağda bırakmaz (P0.00 GPIO kalır); pinmap USB'ye ayrık pinleri
  (nRF D+/D−) kabul eder; F.Mask çizimli ayak izine allow_soldermask_bridges (U.FL, lehim köprüsü); blockcheck: seçeneğe
  bağlı kondansatörü olan isteğe bağlı besleme uyarı vermez. mcu_db nRF52840: MDBT50Q eşleşir, P1.00–15, AIN0–7,
  gpio_matrix. Eval: out_of_library → lora_node (artık kütüphanede) + yeni out_of_library (VL53L1X); ble_tag tasarım bekler.
  Bench kartlarında yerleşim aynı (674.4/424.4/317.0) → bench gerekmedi.
- Boost + yük anahtarı (2 Ara, datasheet'ten): boost_tlv61070a (TI SLVSGK6B §7.2: VREF 0.5 V, R1 470k → R2 E96 hesaplanır
  (5 V 52.3k, 3.3 V 84.5k, R2 < 100k), L 2.2 µH 4×4 (XAL4030 ayak izi; XGL4030/Würth 74438357 aynı), CIN 10 µF, COUT 2×22 µF
  (<40 µF → ileri besleme C yok), EN 1M ile VIN'e, isteğe bağlı EN portu). Yeni hesap boost.stage: IL_DC, dalgalanma,
  tepe/vadi; vadi > 2.5 A ve VIN_max ≥ VOUT (geçiş modu) uyarır. load_switch_tps22917 (SLVSDW8B: CT 1 nF CT→VIN
  (`slew`), QOD VOUT'a RQOD 100 Ω ile (doğrudan bağ KiCad ERC'de açık kollektör+güç çıkışı hatası), ON 100k aşağı çekme).
  KiCad'de TPS61023/TPS22918 sembolü yok → TLV61070A/TPS22917 seçildi.
- Yerleşim düzeltmesi: high_voltage pinleri (röle kontakları, şebeke klemensi) yerleşimde "hale" alır: ped ± açıklık,
  başka parça giremez (Geo.halo, keepout mekanizmasıyla; rect'e eklenmez → kenar parçaları kenarda kalır; radyo modülü
  sayılmaz). Önce: bat_relay test kartında 100k direnç röle NC pedine 2.4 mm → 2 DRC hatası, 1 açık (2 koşu aynı).
  Sonra: 2 koşu 0 açık / DRC 0. Bench yerleşimi aynı (674.4/424.4/317.0) → tam bench gerekmedi.
  Test kartı (scratchpad, commit yok): bat_relay = USB-C + MCP73831 + Li-ion + AP2112K + ESP32-C3 + boost 5 V → röle +
  TPS22917 → SHT31, 73×43 mm.
- Mimar değerlendirmesi (2 Ara, API anahtarı/OpenRouter yok): oturum içi 3 Sonnet alt ajanı `architect-tool` ile 18 vakayı
  kör çözdü (evals/ ve tests/ okunmadı), `architect-eval --score-only` ile puanlandı: 152/153 → lora_node'da LDO yerine
  buck_ap6320x (S3 + LoRa ≈ 0.6 A; doğru mühendislik) → beklenti genişletildi → 153/153. Ajan geri bildiriminden düzeltmeler:
  (1) GPIO matrisli MCU'larda (ESP32, nRF52840) I2C ağı veri yolu tablosuna yazılmıyordu → her I2C cihazı I2C_DEVICE_ORPHAN
  uyarısı veriyordu ve adres çakışması denetimi hiç çalışmıyordu; artık veri yolu = paylaşılan hat kümesi.
  (2) buck.stage/inductor dalgalanmayı max(IOUT, i_rated)'e göre ölçer (AP6320x 2 A, LMR36510 1 A): hafif yükte datasheet
  bobini uyarı vermez (PFM); ajanlar uyarıyı susturmak için 47–68 µH seçiyordu → artık büyük L uyarı alır. AP6320x
  ripple 0.3 (datasheet tablosu 4.7/6.8 µH). (3) header_uart_swd TX/RX yön açıklaması netleşti.
  Açık geri bildirim (yapılmadı): Li-ion pil konnektörü bloğu yok (conn_power_2pin vekil), yalnız-UART başlık bloğu yok
  (ESP32), terminal pasif pinleri boş bırakılamıyor, G031 SWD portu yok, ADC işlev adları MCU'lar arası tutarsız.
- Li-ion konnektörü + UART başlığı (2 Ara, ajan geri bildirimi): battery_liion_jst (JST-PH S2B-PH-K-S yan giriş, 2 A,
  10 µF; kutup standardı yok → plus_pin1 parametresi, varsayılan pin1 = −; ölçü aletiyle kontrol uyarısı),
  header_uart (1×4: GND, TX, RX, VCC isteğe bağlı/NC; ESP32 için). Derleyici: `when: "!{param}"` olumsuzlama
  (blocksmith şemasına eklendi). Eval battery_motion_logger artık battery_liion_jst + VBAT ortak ağını bekler; kör
  Sonnet ajanı kendisi buldu (12/12). bat_relay test kartı (JST + UART başlık ile) 2 koşu 0 açık / DRC 0.
  Ajan notu "C3 @USB_DP çalışmıyor" doğrulanmadı (IO19/IO18 atanıyor).
- Güç yolu + IMU (2 Ara): power_mux_tps2116 (SLVSFG1A öncelik modu: MODE=VIN1, PR1 bölücü VREF 1.0 V → v_switch 4.0 V
  (300k/100k, hesap buck.feedback ile), VIN1 = USB, VIN2 = pil, ST açık akaç isteğe bağlı, COUT 22 µF; VOUT USB'de 5 V
  → sonraki regülatör 5.5 V kabul etmeli). imu_lsm6dso (KiCad'de DSO yok → LSM6DSL sembolü, DS12140 ile pin uyumu
  doğrulandı; CS=VDDIO, SDx/SCx GND (ERC 1 uyarı: sembol SDx'i çift yönlü tanımlıyor), OCS_Aux/SDO_Aux açık, INT1
  VDDIO'ya bağlanmaz (I3C), SA0 0 Ω ile 0x6A/0x6B). I2C adres tablosu: LIS3DH, LSM6DSx, SHT3x eklendi; SA0 0 Ω seçim
  direnci üzerinden okunur (_strap_high). Mimar: GPIO matrisli MCU'da @I2C_SCL/@I2C0_SDA/@UART_TX genel işleve eşlenir;
  bulunamayan işlevde hata bloktaki işlevleri listeler. Yeni eval vakası imu_power_path (zor): kör Sonnet 13/13.
- Rota bulgusu (wip/pour-keepout, bench bekliyor): pour'un "kopuk GND pedi" düzeltmesi via'yı keepout dışına koyuyor
  ama pede giden izi kontrol etmiyordu → anten keepout'unu kesen iz (imu_node: 2 koşuda items_not_allowed 2). Düzeltme
  izi de keepout'a karşı örnekler; sonuç DRC 0, GND 1 açık (C3 modülünün EN kondansatörü anten kenarında; elle bitirme).
  Bench (wip): gateway 4/2, datalogger 3/2, bm1 1/2 (+1 DRC: JP1 CANL Freerouting açıklığı) — karışık; ama 18 pour turu
  + 8 GND fanout adımı aynı girdilerle eski/yeni kodla yeniden oynatıldı: bakırın tamamı birebir aynı → değişiklik
  bench kartlarında etkisiz, fark rota varyansı. main'e alındı (yeniden oynatma betiği: girdiler route_work/work/).


## 2 Ara (devam) — koruma blokları, LM5164, pin değişimi geri alma
- reverse_protection_pmos (AO3401A), input_protection_ideal_diode (LM74700+DMN6140L+SMAJ33CA), efuse_tps2660
  (TPS26600, RTN ayrı net, TI §10.2 değerleri), buck_lm5164 (COT, Type-3 dalgalanma, TI Table 7-1 ile aynı).
- fuse.select (sigorta i_max/0.75), efuse.tps2660, buck.cot_lm5164 hesaplayıcıları; TVS_CLAMP_OVER_RATING denetimi.
- Hatalar: LM5164 ThermalVias ayak izi halka 0.10 mm < fab 0.15 → düz HSOP-8; klemens NC pin değişimi
  şema eşleşmesini bozuyordu (iki yerde düzeldi: swap_pins NC adı + reddedilen turda geri alma).
- Bench (wip/swap-undo): gateway 2/2, datalogger 2/2, bm1 0/1. Gateway'de geri alma hiç tetiklenmedi (casusla
  doğrulandı) → fark rota varyansı; merge edildi. Kör Sonnet eval yeni vakalar: 13/13, 7/7, 10/10, 12/12.
- Model finali notu (STATE'ten taşındı): derleyici Hz/F parametresini birimsiz reddeder; param kısayolu hatası düzeldi.

## 3 Ara — tam eval ve düzeltmeler
- Tam mimar eval (23 vaka, kör Sonnet) 210/211; kayıp: motor_with_current_sense i_trip 1.8 (fuse.select 2 A FET uyarısı).
- input_protection_ideal_diode: `fet: DMN6140L|NTMFS016N06` (SO-8FL, ≤5 A; PASS_LIMITS power.py). Tekrar 10/10; motor kartı 2 koşu 0/0, parite 0.
- buck.stage: i_rated verilince "çok büyük L" kontrolü max(vin_max, 2·VOUT)'ta; 5 V girişli LMR36510/AP6320 yanlış uyarısı kalktı, 68 µH testi hâlâ uyarır.
- Yavaş büyüme testi önceden onarıldı (START_UTILISATION). Silinebilir uzak branch: wip/pour-keepout, wip/swap-undo.
- Derleyici: bilinmeyen port hatası MCU fonksiyonunda `inst.@FUNC` + hizmet eden pinleri, aksi halde difflib yakın adları ve 24 porta kadar listeyi verir.
- buck.stage `ic_vin_min/ic_vin_max` (LMR36510 4.2–65 V, AP6320x 3.8–32 V). shunt.design `ranges` (INA219 160/80/40 mV): 2.3 A → 51 mΩ @160 mV, 0.27 W; sonuç `v_shunt_fs` firmware PGA ayarı.
- hf_list_blocks / `architect-tool list`: BlockDef.catalog_line (ad — başlık. ilk cümle | ports (? isteğe bağlı) | params). Kör eval 23 vaka 210/211 (kayıp: thermostat header_uart_swd yerine header_uart) — liste yeterli bulundu.
- TVS_CLAMP_OVER_RATING: `_rails` sigorta/ferrit/<1 Ω şönt/DMN6140L/NTMFS016N06/AO3401A/SS110 üzerinden netleri birleştirir; raydaki EN DÜŞÜK kenetleme esas (yerel tvs_local çözer). DRV8871 45 V. Test: tests/data/motor_tvs.design.yaml.
- Eski STATE satırı: model finali zor vakalar ≥63/64 doydu.
- buckboost_tps63001: TPS63001 (VSON-10 DRC0010J, ısıl viasız), L XAL4030 2.2 µH, CIN 10 µF, COUT 2×10 µF, VINA 100 Ω+100 nF, PS/SYNC GND (güç tasarrufu). imu_power_path tasarımında LDO yerine: 2 rota koşusu 0/0, parite 0. 94 parça.
- STATE'ten taşındı: reverse_protection_pmos (Li-ion ters kutup); klemens pinleri isteğe bağlı. power_mux_tps2116, imu_lsm6dso; Mimar eval 153/153 + yeni vakalar tam.
- STATE'ten taşındı: Model finali (17 vaka = 9 + 8 zor, ×2, OpenRouter): Sonnet 5.5 1.000 $1.90/koşu; Haiku 5.5 0.996 $0.19;   MiniMax M3.1 Flash 0.996 $0.29; DeepSeek V4.1 Flash 0.996 $0.36; GLM 5.3 Flash 0.993 $0.12; GLM FlashX 0.992 $0.35. 
- Faz D temiz rota ölçümü: docs/reports/2026-12-03-temiz-rota-orani.md; route/quality.switch_nodes rota raporunda (✔/▲ SW satırı, >8 mm veya via → öneri).
- freeroute._shave: DRC'de ≤10 µm clearance açığı → o segment inceltilir (fab min altına inmez); BM1 0.1975 mm hatası 0. Bench 3 Ara: gateway 2–4 (_shave çalışmadı, varyans), datalogger 2/2, BM1 0/1 → run2 temiz (_shave 1 segment).
- Denendi, alınmadı (3 Ara): rp2040_min FLASH facing:true → QSPI açıkları 0/4 ama her koşu 3 açık (USB_DM_I + 2 GND; önce 2,2,2 + 8 aykırı). Darboğaz USB tarafına kaydı; wip/rp2040-flash-facing silinebilir.
- Kör eval Li-ion 3 vaka (3 Ara): 12/12, 13/13, 14/14; buckboost_tps63001 yalnız imu_power_path'te (USB+pil yolu) seçildi. hf_check_design artık 'calcs' (blok başına hesap sonuçları tek satır) döndürür.
- CHARGER_LOAD_SHARING (uyarı): MCP73831 V_BAT rayında (pass elemanları dahil) TPS2116 dışı power_in yük → AN1149 notu; esp32c3_tracker örneği uyarır (görev döngülü düğüm, bilinçli), mux'lu tasarım uyarmaz.

## 3 Ara (devam) — rakip raporundaki 6 kolay ilave
- Rapor: docs/reports/2026-12-03-rakip-degerlendirme.md (Flux, Quilter, DeepPCB, JITX, Celus, HeyPCB, KiCad MCP).
- 1 MCP Mimar araçları (12ec095): `hardforge mcp` artık hf_list_blocks/info/check/submit/propose + yerleşim araçları; submit/propose `out` alır. README "Use it from Claude Code".
- 4 /library (cbb9ac1): service/library_page.py sunucu tarafı HTML (gruplar, filtre, port/param/hesap/parça+MPN); ana sayfa ve Stüdyo'dan bağlı.
- 3 'iki koşu, iyisini seç' (07f0c6b): app._best_of yalnız kart temiz değilse ikinci koşu; Stüdyo'da derin rota açık bırakınca düğme (tries=2). Varsayılan tek koşu.
- 5 Paylaşım bağlantısı (07f0c6b): studio.shares tablosu, POST/DELETE /api/designs/{id}/versions/{n}/share, /s/{token} salt okunur (şema SVG, hesaplar, uyarılar, YAML; noindex).
- 6 Mevcut KiCad şeması denetimi (1188780): eda/sch_review.py (load_design: .kicad_sch/.kicad_pro/klasör/.net → kicad_cli.schematic_netlist), `hardforge check <dosya>` ve MCP `hf_review_schematic`. Test: G031 CAN ve yerel TVS'siz motor şeması kicad-cli'den geçip aynı bulguları verir.
- 2 Galeri (07f0c6b, afe8cc6): library/examples truck_can_node (LM5164), motor_driver (DRV8871+INA219), imu_powerpath (TPS63001); hepsi 2×0/0. Kamyon SW 9.7 mm; imu reg_L2 22.8/11.4 mm (2 via) → yerleşim kuralı adayı (bench gerekir). Düzeltme: konnektörsüz tvs_local (sürücü VM'inde) 'near connector' hedefi bulamayıp spec'i geçersiz kılıyordu → hattaki U* pinine yakın; diğer 14 tasarımın spec'i bayt bayt aynı.
- STATE'ten taşındı (3 Ara): Faz D ölçümü, buckboost_tps63001, tek satır blok listesi, tam eval 210/211 + NTMFS016N06, buck_lm5164 + SMAJ58A, efuse_tps2660, input_protection_ideal_diode — ayrıntılar yukarıda.
- SW ölçütü (9c7d74f): limit = 8 mm + 3 mm × (düğümdeki ped − 2); LM5164 SW'de U/L/CBST/RA → 14 mm.
- TPS63001 (5eaa57b): ikinci near kuralı L→U.L2 (≤3 mm). 'facing' denendi: L1/L2 uzunluğu yer değiştirdi, bir koşuda 1 açık → alınmadı. Yeni kural: imu_powerpath ve imu_mux 2'şer koşu 0/0, L1 5.6 / L2 8.1 mm. Diğer tasarımların spec'i aynı.
- /library kartlarında "Start a board with this block" → /?req=… ana sayfa isteğini doldurur (4a643d3; Playwright ile denendi).
- 2. temiz rota ölçümü (ab62899): 9 kart 10/18 temiz, ort. açık 0.78; hizmet açık kalan kartı varsayılan 2. kez rota eder (434392d; tries=1 kapatır). Paylaşım sayfası sürümün en yeni bitmiş kartını (routed.svg) ve kalan açığı gösterir.
- Denendi, alınmadı (3 Ara, gece): rp2040 FLASH facing → U.nQSPI_SS (USB'den uzak uç). 1. koşu 4 açık (USB_DM/DP, I2C_SCL, SWCLK; temel 2). Kök neden geometrik: QFN56'da QSPI (51–56) ve USB (46–47) aynı kenarda, USB konnektörü QSPI ucunun tarafında → USB izleri QSPI grubunun üstünden geçmek zorunda; flaşın yeri bunu çözmez. Çözüm adayı (tasarım düzeyi): USB konnektörünü MCU'nun USB ucuna bakan kenara koymak (edge kuralı) — kart bazlı, kütüphane kuralı değil. RP2040 kalan 2 açık kararı (kullanıcı KiCad'de bitirir) geçerli.
- Denendi, alınmadı: usb_c_device J → 'peer' (D+ ağındaki MCU tarafı R_DP, ≤12 mm; spec'e peer+pin seçeneği). rp2040 1. koşu 7 açık (USB, QSPI, XOUT, GND). Konnektörü MCU'ya çekmek pin çıkış bölgesini sıkıştırıyor. RP2040'ta yerleşim ipuçlarıyla ilerleme yok (10 deneme); 2 açık kullanıcıya kalır.
- MPN (5c7250c): JST B2B-XH-A(LF)(SN), TL3342F160QG, Phoenix MKDS 1,5/ 3-5,08 ve PT 1,5/ n-3,5-H (tip adı). Değere bağlı parçalar (sigorta, kristal) ve pin başlıkları boş: MPN_MISSING uyarısı onlar için kalır.
- Web şema denetimi (069e035, 8c3b530): POST /api/review-schematic {filename, schematic: .kicad_sch veya .net metni}, oturum gerekir, 8 MB, kicad-cli 120 s; ana sayfada kart (Playwright ile denendi). Alt sayfalı şemada not döner.
- Gerçek dünya denemesi: Raspberry Pi RP2040 Minimal KiCad projesi KiCad 10 biçiminde (20260306); kicad-cli 9.0.9 okuyamıyor (sürüm başlığını düşürmek de yetmiyor). Artık açık mesaj: "daha yeni KiCad → Netlist dışa aktar, .net'i denetle". KiCad 10 netlist'inin bizim ayrıştırıcıyla okunduğu henüz doğrulanmadı.

## 3 Ara (akşam) — KiCad 10'a geçiş (rapor: docs/reports/2026-12-03-kicad10-gecis.md)
- Kurulum artık PPA kicad-10.0-releases (10.0.8) + ~/.config/kicad/10.0 kütüphane tabloları (yukarıdaki komutlar güncel).
- Uyarlamalar: kicad_netlist._function ('<ad>_<pin>' soneki), USB_C_16P kalkan pini SH, kicad_pcb footprint'e sembol
  alanları (türetilmiş sembolde üst sembolün alanları dahil, ki_* hariç), kicad_sch ki_* alanlarını örneğe yazmaz,
  pcbops._no_fill / emc HasField uyumluluğu, cad.py çok sayfalı PDF yolu.
- Ölçüm: hızlı 0 hata, yavaş 73/73, bench gateway 2/3 datalogger 2/3 bm1 0/1 (aynı gün KiCad 9: 4/2, 2/2, 1/0).
- Bilinen bedel: rota edilmiş .kicad_pcb 20260206 biçiminde (KiCad 9 açamaz); arayüzde not. SWIG 11'de kalkacak → IPC API planı.
- Denetim: RPi RP2040 Minimal (KiCad 10) okunuyor (34 parça, 52 ağ). KiCad 9 kurulum gerekirse: kicad=9.0.9 + USB-C SH→S1 geri.
- SWIG → IPC API incelendi (3 Ara): kicad-python 0.9.3 var ama IPC API çalışan KiCad GUI'si ister; kicad-cli 10'da api/server komutu,
  Specctra DSN dışa aktarımı ve bölge doldurma yok → başsız sunucuda SWIG tek yol. KiCad 11 çıkınca yeniden değerlendir.
- Bench temeli yenilendi (evals/bench_baseline.json, KiCad 10, a33b282): gateway 2.5, datalogger 2.5, bm1 0.5. Eski temel
  (30 Kas, gateway 1, HPWL 746) o günden beri kabul edilmiş yerleşim değişikliklerinden önceydi; her bench yanlış "WORSE" veriyordu.
  Yerleşim temeli (placement-only) KiCad 10'da "same".
- KiCad 10 doğrulaması (3 Ara): kicad-demos 10 ile atlanan 5 test de geçti; libcheck 94 parça 0 hata. Docker imajı bu konteynerde denenemedi (docker daemon yok) — barındırmada ilk iş `docker build --build-arg WITH_3D=0 .`.
- KiCad 10 ek kırılmalar (wip/k10-net-format → main): (1) pcbnew 10 kartı ağ tablosu yazmıyor, ağ adı satır içi
  `(net "ad")` → quality.net_of/net_names, pcb_preview, freeroute._SEG iki biçimi okur (SW/CAN çifti 0 mm görünüyordu).
  (2) SWIG BOARD.GetItem yok → finish._item (ResolveItem); bitirme adımı alt süreçte hata verip hiçbir açığı bağlamıyordu
  (kamyon/motor +3V3 açıkları buydu; motor 1→0). SWIG çağrı taraması: başka eksik yok. Bench: gateway 2.5, datalogger 1.5,
  bm1 0.5 → yeni temel.

- k10 rp2040: galeri (finish düzeltmesiyle) tracker/thermostat/plc/truck/motor/imu 0 açık; rp2040_logger 6,2,10,7,5,5 (seed 5,
  HPWL 285.9) ve --seeds 4 ile 6,5 (seed 3, HPWL 310.4; bir koşuda 5 DRC). KiCad 9 (rate/m2 günlükleri): seed 3/7 → 2, seed 5 → 8.
  QFN-56 pedleri 9/10 aynı (yalnız silk); USB-C HRO pedleri rect→roundrect. Freerouting "rest" açıkları 5–8 (9'da 0–3).
  Ayrıştırma önerisi: aynı yerleşimi (9'da üretilmiş kicad_pcb yok) sabitleyip DSN'i kaydet; USB-C pedlerini rect'e çevirip dene.

### 22 Ara — gözden geçirme
- Sohbet kotasızdı (free hesapla 30/30 istek modele gitti): `accounts.reserve_chat`, `chats` tablosu, PLANS `chats_per_month`;
  başarısız koşu da sayılır. Kota denetimi + kayıt aynı kilitte. E-posta doğrulaması yok → çok hesap: OpenRouter harcama sınırı önerildi.
- Docker'da vekil 127.0.0.1 değil → uvicorn X-Forwarded-Proto'yu yok sayıyordu; imajda FORWARDED_ALLOW_IPS=* (gerçek sunucuyla denendi, imaj derlenmedi).
- rp2040: KiCad 10 suçlu değil ("k10 rp2040" notundaki DSN/USB-C pedi şüphesi düştü; aynı kart KiCad 9'da da 8 açık vermişti).
  İlk yerleşim deterministik (rotasız 2 koşu bayt bayt aynı, tohum 5), ama flow.run rota sonrası onarım turunda sorunlu parçaları
  şişirip kartı yeniden yerleştirir; bu rotaya bağlı olduğundan son yerleşim koşudan koşuya değişir. Onarım tutmayınca (ilk
  yerleşim kalır) 6,7 açık; tutunca 5,1,2,3. Yani servisin 2. denemesi zaten başka bir yerleşimle bitebiliyor.
- Denendi, alınmadı (wip/alt-placement-try, `flow.run(seed_base=)`, 2. deneme tohum 9–16), 2'şer koşu, açık (DRC 0):
  rp2040 3,1 (önce 5–10) · gateway 4,4 (temel 2.5; eşik +0.75 aşıldı) · datalogger 2,2 (1.5) · bm1 0,0 (0.5).
  Yeni tohumlar genel olarak daha iyi değil.
- Denendi, alınmadı (aynı wip, dar kural: 1. deneme ≥5 açıksa yeni tohum, yoksa aynısı), rp2040 3 tur, [1. deneme, aynı tohum, yeni
  tohum]: 6,5,2 · 7,1,3 · 2,3,4 (DRC 0). 2 denemenin iyisi: bugünkü 5,1,2 (2.67), dar kural 2,3,2 (2.33). Fark 0.33 < önceden
  konan 0.75; 3 tur küçük fark için yetersiz, zararlı olduğu da görülmedi. wip/alt-placement-try silinebilir.
- 23 Ara: hesap silip aynı e-postayla yeniden açmak Mimar kotasını sıfırlıyordu; çok hesapla da aşılıyordu. `accounts._count_model_run`:
  sunucu geneli 24 saatlik tavan (`model_runs`, kullanıcı kimliği tutmaz, hesap silinince kalır), sohbet + /api/jobs `request` sayılır,
  aşımda 503. Ücretsiz hesaplar tavanın yarısını kullanabilir. IP başına kayıt sınırı konmadı: FORWARDED_ALLOW_IPS=* ile istemci IP'si taklit edilebilir.
- 23 Ara: depo CI için geçici public. Geçmiş tarandı: anahtar/sertifika/PDF yok. LICENSE yeniden yazıldı (görünürlük lisans değildir), PyPI yükleme engeli,
  CI token salt okunur. LCSC adayları: jlcsearch.tscircuit.com `/api/search?q=&full=true` (JLCPCB stok verisi) + lcsc.com ürün sayfası başlığıyla doğrulama (98/99).
  Bulunamayan: 3.5 A 1206 sigorta, XAL4030-222, STM32G431KBT6, MKDS 1,5/3-5,08. plc_node 8 MHz: 12 pF kristal için 10 pF → 15 pF kondansatör önerilir.
- CI ilk kez çalıştı ve yeşil (62828d8): Docker imajı (test hedefi, WITH_3D=0) derlendi, hızlı testler ve servis duman testi geçti.
- LCSC bitti (105/106). Yöntem: EasyEDA `api/products/C<no>/components` ped konumu/delik/pin adı ↔ KiCad footprint. Bulunan katalog hataları:
  SRD röle pinleri (doğrusu 1 COM, 2/5 bobin, 3 NO, 4 NC; sembolde pin adı yok, libcheck yalnız "info" diyordu) → bundan önce üretilen
  röleli kartlar çalışmaz; PC817X2NSZ9F (DIP) → X2CSP9F + SMDIP-4_W9.53mm. Yeni kural: >2 pinli adsız sembol + `pins_source` yok = PIN_UNVERIFIED hatası.
  Kartlar: thermostat 0 açık, plc_node 0,0, gateway 3,3 (temel 2.5, eşik 3.25), DRC 0. Az stok: LIS3DHTR 5, XGL4030-222 170, NTMFS016N06 202, LMR36510 334.
- STM32G431KBTx parçasının MPN'i K8T6 oldu (64 KB flash, aynı sembol/pin/footprint, C730098, stok 227): kullanıcı onayı. LCSC 106/106.
- Örneklerde geçmeyen 30 parça da EasyEDA ile karşılaştırıldı: pin/ped hatası yok. 53 yeni LCSC satırı (46 dolu). MAX3232ECSE+ → MAX3232EIDR (TI, aynı pinler).
  32.768 kHz için 9 pF kristal (12 pF kondansatörlere uyar), 25 MHz için 12 pF (18 pF kondansatör). `test_every_block_has_its_lcsc_numbers` yeni bloğu satırsız geçirmez.
- BM1 testi CI'da bir kez 2 açıkla düştü (devre ve rota kodu yeşil sürümle aynı; 4 yerel koşu 0,0,0,0): test artık sınırı aşan koşuyu bir kez yineler, sınır 1.
  examples/thermostat/hardware/thermostat.net elle tutulan bir dosya: röle pinleri orada da düzeltildi.
- **Docker imajında numpy yoktu** (pyproject'te bildirilmemiş): finish adımı alt süreçte ImportError ile çöküp "yol yok" sayılıyordu, açık kapatmıyordu.
  Kanıt: numpy'siz 4→4, 4→4, 3→3; numpy ile 4→3, 4→3, 3→3. numpy + pillow bağımlılık oldu, eksikse finish() hata verir. CI'da BM1'in 2 açığı
  buna bağlı olabilir ama kesin değil: yerelde v1 rotası finish'ten önce de 0 açık. Yerleşim işlemci/Python sürümünden bağımsız (aynı karma).
- **CPL düzeltmesi** (thermostat'ı JLCPCB'ye hazırlarken): genel açı tablosu TMP102, USBLC6, NUP2105, MCP73831, LM74700, RP2040, TSOT-23-6'da yanlıştı; konnektör/röle
  konumu 1. pine göre yazılıyordu (JLCPCB gövde merkezini bekler). Artık parça başına `library/jlc_placement.csv` (LCSC no + footprint → açı, dX, dY), EasyEDA
  çiziminden `tools/jlc_placement.py <önbellek>` üretir; lcsc.csv değişince yeniden çalıştır. 149 satırın 146'sı; kalan 3 genel tablo + "unverified" uyarısı.
  Denetim: CPL'den konan JLC pedleri ↔ karttaki pedler: thermostat 24/24, BM1 43/43. Gerçek JLCPCB önizlemesi henüz görülmedi (kullanıcıda).
- `deploy/server.sh` (install/update/backup/status): Caddy basicauth ile deneme kapısı, /etc/hardforge.env 0600, açılmayan güncellemede geri dönüş, iki SQLite'ın
  güvenli kopyası. tests/test_deploy.py taklit docker/caddy ile; hash + giriş gerçek Caddy 2.6.2'de denendi. `test_every_lcsc_number_has_its_placement` eklendi.
- **İz kuyrukları:** 4e63a4e'nin tam CI koşusu iki rota testinde düştü (aynı rota koduyla main e5c3a12 yeşildi). BM1: `track_dangling`; iz bağlantı taşıdığı için
  `_clean` silemiyordu ama ucu bağlantıyı geçip boşta kalıyordu. Yeni `pcbops trim` ucu son bağlantıya kadar keser; yalnızca bitmiş kartta ve finish'ten sonra
  çalışır (rotayı yönlendirmez, bench alınmadı). Kayıtlı boşta uçlu 10 kart dosyasının 10'unda uç gitti, açık/hata artmadı. Gateway: 4 açık (sınır 3) koşu değişkenliği;
  test BM1 gibi sınırı aşan koşuyu bir kez yineler, sınır 3 kaldı (art arda iki kötü koşu yine düşer).
- **Buck giriş döngüsü (24 Ara):** kurallar kondansatörün yalnız VIN pedini yakın tutuyordu; GND dönüşü 4,7–8,5 mm'ydi ya da üst katmanda kopuktu. Üç parça:
  (1) `Placer.tighten_loops`: seçilen yerleşimde yalnız döngü kondansatörleri (gerekirse aynı bloğun 2 pedli parçaları) oynar; iki ped birden sayılır.
  Aynı terim tavlama maliyetindeyken kart kaydı: gateway 6 açık, HPWL +%13 → alınmadı. (2) `pcbops loop_straps`: rotadan önce kondansatör↔IC GND arasına
  kilitli iz (≤3 mm; besleme izi araya giremez). (3) finish adımı kritik ağların (`emc.critical_nets`) altından geçmez, başka yol yoksa geçer: motor_driver'da
  +3V3'ü buck_SW altından geçirip toprağı kesiyordu. Blok kuralındaki net adı yerel ("SW"), kartta "buck_SW": emc.critical_nets ikisini de verir.
  Ölçüm: en yakın kondansatörün GND yolu 6 kartta 2,1–2,7 mm. BM1 aynı bench, 3'er koşu: main 0,67 açık/EMC 12,7 → 0,33/14. motor_driver 2 koşu 0/0, 5/5.
  Kalan: imu_powerpath'te VSYS kondansatörünün besleme tarafı bazı koşularda ~13 mm dolanıyor; büyük kondansatörün dönüşü sınırlanmıyor.
- Denendi, alınmadı (24 Ara, imu_powerpath VSYS): (a) besleme pedine de sabit iz: L2'ye 2 via, tek koşu >10 dk (main ~5 dk); (b) sıkılaştırmada "kondansatör
  switch pini↔bobin doğrusunu kapatmasın" cezası: yerleşim değişmedi (bobin IC'nin altında, pinler yanda). Çözüm TPS63001 bloğuna özel yerleşim şablonu ister.
- CI: gece koşusu ayrı eşzamanlılık grubunda (main'e push onu iptal ediyordu, 24 Ara 08:53) ve commit zaten tam koşudan yeşil geçtiyse atlanır (75 dk/gece;
  depo private olunca Actions dakikası sınırlı). Push koşusu yalnız hızlı testleri çalıştırır; tam koşu gerekiyorsa workflow_dispatch.
- Bench (25 Ara, 12bff43, boş makine, 2'şer koşu): gateway 3/3, datalogger 2/2, BM1 0/1, DRC 0, EMC 11/8/12 → gateway ve datalogger "same", BM1 yalnız EMC 13→12
  (aynı yerleşimde koşular 12–15 arası). Temel DEĞİŞTİRİLMEDİ: yenisi açık bağlantı sınırını gevşetirdi (gateway 2.5→3, datalogger 1.5→2). Önceki yanlış "worse"
  uyarılarının süre kısmı ölçümü başka işlerle aynı anda çalıştırmaktandı: bench'i tek başına çalıştır.
