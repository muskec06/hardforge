Session uses runbrief
Goal: HardForge — heyvector.co benzeri, doğal dilden KiCad ŞEMA + üretime uygun PCB YERLEŞİMİ. Kullanıcıyla adım adım; her adımdan sonra gözden geçir + onay al. Kullanıcı Türkçe yazıyor.
Plan: docs/ROADMAP.md v3 (M0 ✅, M1 şema MVP, M2 yerleşim MVP, M3 routing/üretim, M4 ürün, Q benchmark, F emülasyon ertelendi).
Benchmark: docs/benchmarks/BM1_esp32s3_can.md — videodaki (How To Electronics) Vector testi: şema iyi; yerleşim zayıf (istenmeden 4 katman, iki yüz, dekuplaj arka yüzde, buck bobini antene yakın, butonlar arkada, BOM'da MPN yok). Bunlar ölçülebilir kurallara çevrildi.
Kararlar (kullanıcı onaylı, 2026-11-24):
- İlk referans kart: BM1 ESP32-S3 CAN/OBD2 adaptörü.
- KiCad 9 + 10; dosyalar KiCad 9 biçiminde.
- İlk ürün: CLI + MCP sunucusu; masaüstü arayüz M4.
- Varsayılan üretim profili: 2 katman, tek yüz, JLCPCB; artış yalnız gerekçe + onayla.
- İlke: LLM niyet üretir, geometri deterministik; bloklar doğrulanmış + datasheet'ten blok üretimi (onaylı); blok yerleşim şablonları; otomatik yerleşim incelemesi.
Ortam: ağ kapalı (pip yok). Var: gcc, java, pydantic, starlette, uvicorn, pytest, mcp 2.x (mcp.server.mcpserver.MCPServer). Yok: kicad, kicad-cli, KiCad kütüphaneleri, ngspice, freerouting, anthropic SDK (urllib ile çağır).
Kod: hardforge/{core,eda,circuit,library}; CLI python3 -m hardforge {info,check,pinmap,blocks,compile}. YAML her yerde core/yamlio (NO/NC bool olmaz). 26 test yeşil.
Açık konu: KiCad resmi sembol/footprint dosyaları gerekli (M1.1). Kullanıcı Claude masaüstünde klasör eklerse bilgisayarından okunabilir veya dosyaları yükleyebilir; kicad-cli doğrulaması da orada yapılabilir.
Next: M1.1 — .kicad_sym/.kicad_mod okuyucu + katalog doğrulama. Başlamadan kullanıcıya KiCad kütüphane dosyalarına erişimi sor.
