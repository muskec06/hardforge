Session uses runbrief
Goal: HardForge — heyvector.co benzeri, doğal dilden KiCad ŞEMA + üretime uygun PCB YERLEŞİMİ. Kullanıcıyla adım adım; her adımdan sonra şema/PCB görünümünü göster + onay al. Kullanıcı Türkçe yazıyor.
Plan: docs/ROADMAP.md v3 + Claude Docs "HardForge — Proje Planı" https://claude.ai/artifact/JstDrGrDmkC9eWAcBLUctE (yol haritası diyagramı, kurallar, checklist — her adımda güncelle).
Benchmark: docs/benchmarks/BM1_esp32s3_can.md (Vector'ün 6 yerleşim zayıflığı → ölçülebilir kurallar).
Kararlar (onaylı 2026-11-24): BM1 ilk kart; KiCad 9 biçimi; CLI + MCP önce; 2 katman, tek yüz, JLCPCB; LLM niyet / geometri deterministik.
Ortam (2026-11-24): AĞ AÇIK. apt PPA ile KiCad 9.0.9 + kicad-symbols + kicad-footprints kuruldu (/usr/share/kicad), librsvg2-bin.
  Konteyner geçici: yeni oturumda `add-apt-repository -y ppa:kicad/kicad-9.0-releases && apt-get install -y --no-install-recommends kicad kicad-symbols kicad-footprints librsvg2-bin`.
  Playwright: Node (`NODE_PATH=$(npm root -g) node x.js`), Python paketi yok.
Kod: /home/user/hardforge-src/hardforge (git deposu DEĞİL; arşivden açıldı).
M1.1 TAMAM:
- hardforge/eda/kicad_lib.py: .kicad_sym okuyucu (extends, birimler, overbar ~{X}→nX), .kicad_mod okuyucu (pad, courtyard bbox + kenarlar, F.Fab gövde, mount SMD/SMD+THT/THT, tht_pads), validate_part/validate_library, official_pin_lines.
- hardforge/eda/preview.py: footprint_svg (kendi geometrimizden; M2 PCB önizlemesinde kullanılacak).
- CLI: `python3 -m hardforge libcheck [-v] [--json]`, `libpins <Lib:Sym>`.
- parts.yaml: Conn_01x0N → Connector_Generic (KiCad 9); 14 BM1 parçası eklendi (pinler libpins ile resmi sembolden).
- Kurallar: VDD_1 gibi _N eki tekrar eden resmi adı ayırt eder (izinli); isimsiz resmi pin + katalog adı = PIN_ALIAS (info); yığılmış passive güç pinleri tip uyarısı vermez.
- tests/test_kicad_lib.py; toplam 34 test yeşil. libcheck: 28 parça, 0 hata.
Önizleme: onay noktası 1 sayfası https://claude.ai/artifact/B2sFEEwseNsRv81LD1suZ1 (üretici: scratchpad/gen_parts_page.py; kicad-cli sym export svg → out/preview/sym).
Bulgu: ESP32-S3-WROOM-1 courtyard T şeklinde = anten boşluğu (48 mm genişlik); M2'de ANTENNA_KEEPOUT bundan türetilmeli.
Onay 1 KAPANDI: ESP32 N8, klemens 3.5 mm, 120Ω lehim köprüsü, USB-C HRO, SMAJ24A onaylı. MPN'ler M1.6'ya kadar elle; sonra LCSC/JLCPCB API.
M1.2 TAMAM (onay 2 bekliyor):
- hardforge/eda/kicad_sch.py: SchematicWriter/write_schematic. Gömülü semboller (_flatten: extends + özellik kalıtımı), blok çerçeveleri,
  skyline blok yerleşimi (başlık bloğu engel, PWR_FLAG kutusu), sayfa A4→A1 otomatik, pin stub+etiket; aynı kenardaki bitişik
  güç pinleri bus+junction+tek güç sembolü; yatay/ters yönlü güç pinleri global_label; NC bayrakları; PWR_FLAG. Deterministik (uuid5).
- hardforge/eda/kicad_cli.py: erc(), export_svg() (DOCTYPE siler), schematic_netlist(), roundtrip() (pin gruplarını karşılaştırır).
- sexpr.dumps: int/float tırnaksız (önceden (unit "1") KiCad'i bozuyordu).
- CLI: `python3 -m hardforge schematic <design.yaml> [-o out] [--no-verify] [--json]`.
- Termostat örneği: A3, ERC 0, eşlik 19/19 net. tests/test_kicad_sch.py; toplam 37 test yeşil.
- Ortam: ~/.config/kicad/9.0/{sym,fp}-lib-table şablondan kopyalanmalı (yoksa ERC lib_symbol_issues verir).
Önizleme 2: https://claude.ai/artifact/Nnxr8TUksPBQqrZdPCnPGf (scratchpad/sch-view; svg files ile yayınlandı).
Bilinen eksik: J2 GND global label komşu NRST yazısına değiyor; blok içi bağlantı da etiketle (tel çizimi yok); blok içi parça sırası optimize değil.
Kullanıcıya soruldu: (1) blok içi tel çizimi şimdi mi sonra mı (öneri: sonra), (2) BM1 tek sayfa mı hiyerarşik mi (öneri: tek A3).
Next: onay 2 → M1.3 BM1 blokları (ESP32-S3 + BOOT/EN, CP2104 + oto-prog 2×MMBT3904, USB-C + CC 5.1k + USBLC6, LMR36510 buck FB 100k/43.2k 22µH,
  giriş koruma sigorta+SS110+SMAJ24A, SN65HVD230 + 120Ω lehim köprüsü + NUP2105L, 5p klemens, LED) → BM1 şeması + ERC + önizleme.
