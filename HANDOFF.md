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
Durum: M1.1, M1.2, M1.3 tamam. 44 test yeşil (pytest -q). libcheck 29 parça 0 hata.
- eda/kicad_lib.py okuyucular + katalog doğrulama; eda/kicad_sch.py yazıcı (skyline blok/parça yerleşimi, güç bus, global label,
  PWR_FLAG pin tipine göre, sayfa A4→A1, taşma uyarısı); eda/kicad_cli.py (erc, svg, roundtrip); eda/netlist_to_sch.py (demo yeniden çizimi).
- BM1: examples/bm1_esp32s3_can/design/bm1.design.yaml, 7 yeni blok (library/blocks). `hardforge schematic` → A2, ERC 0, 32/32 net.
- tools/sch_benchmark.py: 7 KiCad demosu, 7/7 eşlik tam; ERC 5'inde orijinalle eşit, royalblue 1 (orijinal 9), video 1 uyarı.
Önizleme: https://claude.ai/artifact/Nnxr8TUksPBQqrZdPCnPGf (scratchpad/sch-view; sheets/*.svg files ile; DOCTYPE silinmeli).
Parça önizleme: https://claude.ai/artifact/B2sFEEwseNsRv81LD1suZ1.
Açık: hiyerarşik çıktı; hiyerarşisiz tasarımlarda bağlantıya göre gruplama; blok içi tel; OBD2 pin notu metni; CP2104 RST boş (datasheet teyidi);
  J2 GND global label komşuya değiyor; BM1 A3'e sığmıyor (alan ~72k mm² / 89k).
Onay 3 bekliyor (BM1 şeması). Next: M1.4 hesaplayıcılar (buck FB/L/C, LED R, IPC-2152 iz) VEYA kullanıcı isterse M2'ye (yerleşim) geçiş —
  öneri: M1.4 küçük, sonra M2.1–M2.2 (footprint geometrisi + .kicad_pcb yazıcı) ve ilk PCB görünümü.
