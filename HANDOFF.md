Session uses runbrief
Goal: HardForge — heyvector.co benzeri, doğal dilden KiCad ŞEMA + üretime uygun PCB YERLEŞİMİ. Adım adım; her adımda şema/PCB görünümü göster + onay al. Kullanıcı Türkçe yazıyor. İlerleme commit'lerle (kullanıcı sonra GitHub'a yükleyecek; ileride birkaç repoya bölünebilir).
Plan: docs/ROADMAP.md + Claude Docs "HardForge — Proje Planı" https://claude.ai/artifact/JstDrGrDmkC9eWAcBLUctE (her adımda güncelle).
Benchmark: docs/benchmarks/BM1_esp32s3_can.md.
Kararlar: ROADMAP "Kesinleşen kararlar" tablosu (BM1 parçaları, MPN elle→M1.6 API, etiketli şema stili, tek sayfa).
Depo: /home/user/hardforge-repo (git, main). Commit sonuna Co-Authored-By + Claude-Session satırları. Remote yok.
Ortam (geçici konteyner, yeni oturumda tekrar kur):
  add-apt-repository -y ppa:kicad/kicad-9.0-releases && apt-get install -y --no-install-recommends kicad kicad-symbols kicad-footprints kicad-demos librsvg2-bin
  cp /usr/share/kicad/template/{sym,fp}-lib-table ~/.config/kicad/9.0/   (yoksa ERC lib_symbol_issues verir)
  Playwright: Node (`NODE_PATH=$(npm root -g) node x.js`).
Durum: M1.1–M1.4, M2.1–M2.5 tamam. 71 test yeşil (pytest -q). libcheck 29 parça 0 hata.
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
- tools/sch_benchmark.py: 7 KiCad demosu, 7/7 eşlik tam; ERC 5'inde orijinalle eşit, royalblue 1 (orijinal 9), video 1 uyarı.
Önizleme: https://claude.ai/artifact/Nnxr8TUksPBQqrZdPCnPGf (scratchpad/sch-view; sheets/*.svg files ile; DOCTYPE silinmeli).
Parça önizleme: https://claude.ai/artifact/B2sFEEwseNsRv81LD1suZ1.
Açık: hiyerarşik çıktı; hiyerarşisiz tasarımlarda bağlantıya göre gruplama; blok içi tel; OBD2 pin notu metni; CP2104 RST boş (datasheet teyidi);
  J2 GND global label komşuya değiyor; BM1 A3'e sığmıyor (alan ~72k mm² / 89k).
Onay 3 (şema) + onay 4 (PCB yerleşimi) bekliyor. Next: M2.6 (AI yerleşim niyeti) veya M3 yönlendirme (kritik ağlar + Freerouting + DRC döngüsü); %74 doluluğun yönlendirilebilirliği M3'te ölçülecek.
