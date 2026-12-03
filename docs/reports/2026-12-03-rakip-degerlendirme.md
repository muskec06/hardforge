# Proje ve rakip değerlendirmesi — 3 Aralık 2026

## Proje durumu (ölçülmüş)
- Uçtan uca: doğal dil → blok tasarımı → şema/ERC → yerleşim → rota → DRC/EMC → üretim + CAD paketi; Stüdyo + hesaplar.
- Kütüphane 65 doğrulanmış blok / 94 parça (datasheet devreleri + hesaplar: buck, LDO ısıl, eFuse, ideal diyot, şönt…).
- Mimar kör eval 23 vaka 210/211; tasarım denetimleri (pin mux, CAN denetleyici, TVS kenetleme rayı, şarj/yük paylaşımı).
- Rota: örnek sette temiz koşu 5/14, ort. 1.5 açık; basit 2 katman kartlar temiz, yoğun MCU kartları 2–3 açık.

## Rakipler (2026; kaynaklar çoğunlukla satıcıya yakın bloglar — yön gösterici)
| Ürün | Odak | Bize göre |
|---|---|---|
| Flux | Tarayıcıda ECAD + AI ajan, ACU ile ölçülü ücret | Geniş, işbirlikli; şema doğrulaması bizim blok+hesap kadar derin değil |
| Quilter | Fizik tabanlı otomatik yerleşim + rota (şema girdi) | Rotada güçlü; şema üretmez. Bizim rota tamamlama oranımız gerisinde |
| DeepPCB | AI otorouter (iddia %97 tamamlama) | Yalnız rota |
| JITX | Kodla tasarım (Python), yerel, HF doğrulama | Profesyonel/kod odaklı; doğal dil değil |
| Celus | Doğal dil → devre seçenekleri → Siemens/Altium/KiCad | En yakın şema rakibi; yerleşim/rota yok |
| HeyPCB, SpeedUp | Doğal dil → KiCad şema (+ yerleşim) | Doğrudan rakip, olgunluğu belirsiz |
| KiCad MCP + Claude Code | Kullanıcı kendi aboneliğiyle KiCad'i sürer | Trend; MCP sunucumuz bu kitleye kapı |
| Akademik (SchGen, pcbGPT, CircuitLM) | LLM → KiCad şema; geçerli devre %60–82 | Bizim blok yaklaşımı "uydurma" riskini kapatıyor |

## Farkımız
- LLM yalnız niyet üretir; değerler datasheet hesabından, devre doğrulanmış bloklardan → hatasız şema güvencesi.
- Şema + yerleşim + rota + üretim tek hatta, KiCad açık formatında (kilit yok).
- Zayıf yan: rota tamamlama (Quilter/DeepPCB), parça/stok verisi (LCSC), dağıtım (barındırma/CI).

## Zor olmayan ilaveler (öneri sırası)
1. **MCP'ye Mimar araçları** (list/info/check/submit): Claude Code/Desktop kullanıcısı kendi aboneliğiyle tasarım yapar;
   bizim API maliyetimiz sıfır. Şu an MCP yalnız yerleşim araçlarını veriyor. (~yarım gün)
2. **Galeriye yeni örnekler**: kamyon CAN düğümü (LM5164), motor + akım ölçümü, Li-ion + USB buck-boost düğümü,
   24 V eFuse PLC — yeni koruma/güç ailesini vitrinde gösterir. (~yarım gün, her biri 2 rota koşusu)
3. **Stüdyo'da isteğe bağlı "2 koşu, iyisini seç"**: ort. açık ~1.5 → ~0.7; varsayılan kapalı (sunucu süresi). (~2 saat)
4. **Herkese açık blok kataloğu sayfası** (/library): blok, devre, hesap, datasheet kaynağı — güven ve arama
   görünürlüğü; veri /api/blocks'ta hazır. (~yarım gün)
5. **Salt okunur paylaşım bağlantısı** (tasarım sürümü + şema + rapor). (~yarım gün)
6. Orta zorluk: **mevcut KiCad şemasını denetleme** (kicad-cli netlist → denetimler: pin mux, TVS, CAN, şarj, I2C)
   — "AI design review" rakiplerde öne çıkan özellik; bizim denetimlerimiz hazır. (~1–2 gün)

## Kaynaklar
- jlcpcb.com/blog/ai-tools-for-pcb-design · buildpcb.tech/guides/best-ai-pcb-design-tools.html ·
  trycherryblossom.com/blog/ai-pcb-routing-companies · blogs.sw.siemens.com (Celus, Şubat 2026) ·
  arxiv.org/html/2605.30345v1 (SchGen) · jlcpcb.com/blog/kicad-mcp-how-to-design-a-pcb-with-claude-code
