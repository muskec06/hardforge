# HardForge LLM ↔ Yerleşim Motoru Protokolü

Kaynak: hfplace v0.3 protokolü, HardForge'a uyarlanmış ve düzeltilmiş hali.
Kod: `hardforge/agent/place_tools.py` (araçlar), `hardforge/agent/mcp_server.py` (MCP),
`hardforge/place/flow.py` (akış), `hardforge/place/spec.py` (kurallar ve doğrulama).

## Görev bölüşümü
| İş | Kim | Nerede |
|---|---|---|
| Blok kuralları (dekuplaj, buck sıcak döngüsü, ESD, anten) | Doğrulanmış blok kütüphanesi | `blocks/*.yaml` `placement:` → `source: block:<örnek>` |
| Netlistten kesin çıkan kurallar (aynı bloktaki dekuplaj, diferansiyel çift, net ağırlığı) | Motor | `spec.build_spec` → `source: derived` |
| Netlistte olmayan niyet: konnektör kenarı, bölge, uzak tutma, göreli konum | **LLM** | `hf_validate` / `hf_place` → `source: llm` |
| Koordinat, açı, legalizasyon, rotalanabilirlik, onarım | Motor | `place/engine.py`, `route/grid.py`, `place/flow.py` |
| Sabit konum (montaj deliği, ekran, buton) | Kullanıcı veya mekanik çizim | `source: user` / `mechanical` |

Güven sırası: blok > türetilmiş > kullanıcı > LLM. Bir kondansatör iki pine atanırsa önceki
(daha güvenilir) kural kazanır (`DECAP_TWO_PINS`).

## Araçlar
1. **`hf_infer_constraints(design)`**: Uygulanmış kuralları, parça rollerini (`buck.CHF → C3`),
   netleri ve **soruları** döndürür. Örnek sorular: kenarı belirtilmemiş konnektörler, kapsanmamış
   dekuplaj kondansatörleri, kart doluluğu. Bu kuralları tekrar yazma.
2. **Niyet ekle:** Yalnızca şu kural tiplerini kullan. Parçalara mümkünse **blok rolüyle** değin
   (`usb.J`); rol yeniden numaralandırmadan etkilenmez.
   - `{"type":"edge","part":"usb.J","side":"left"}`: Açı **verme**; konnektörün dışa bakan yüzünü
     motor footprint'ten hesaplar.
   - `{"type":"region","parts":[...],"frac":[x0,y0,x1,y1],"hard":false}`: Kesirler kart oranıdır.
   - `{"type":"apart","parts":["buck.U","sensor.U"],"dmin":10}`: Courtyard'lar arası en az mesafe.
   - `{"type":"relative","part":"mem.U","target":{"ref":"mcu.U"},"dx":10,"dy":0,"tol":3}`:
     Merkezden merkeze ofset (mm).
   - `{"type":"near","part":"...","target":{"ref":"...","pin":"..."},"dmax":2}`: Yalnızca blok
     kuralında olmayan bir yakınlık gerekiyorsa.
3. **`hf_validate(design, rules)`:** Reddedilen her kural `code`, `message` ve `fix` taşır
   (örneğin "did you mean: 3V3?"). Düzeltip tekrar dene; **en fazla 2 tur**. Kart düzeyindeki
   kontroller:
   - `BOARD_AREA` / `BOARD_DENSE`: alan;
   - `EDGE_FULL`: kenar uzunluğu (anten keep-out kanatları dahil);
   - `REGION_TOO_SMALL`: bölge kapasitesi;
   - `CONFLICT`: `apart` kuralı, `near`/`relative` zincirleriyle çelişiyor.
4. **`hf_place(design, rules)`:** Sonuç durumları:
   - `ok`: Sonucu kullanıcıya sun.
   - `needs_attention`: Kart yasal ve rotalanabilir, ama bazı kurallar sağlanmadı ya da önerilen
     kurallar düşürüldü. `violations` ve `suggestions` alanlarını özetle; **tek bir ödünleşim**
     öner, kararı kullanıcıya bırak.
   - `failed`: Yerleşim yasal değil, otomatik onarımdan sonra bile rotalanamıyor, DRC hatası var ya
     da şema uyuşmuyor. Kart boyutu, çift yüz ya da 4 katman öner.
   - `invalid`: 3. adıma dön.
   - `route: true` ile kart ayrıca yönlendirilir (`<ad>.routed.kicad_pcb`, ~2 dk). `routing.unconnected` > 0 ise durum
     `needs_attention` olur; açık ağları (`unconnected_nets`) kullanıcıya bildir ve alan/yerleşim ödünleşimi öner.
     `routing.current` ağ başına gereken genişliği ve dar kalan uzunluğu verir; dar kalan varsa parçaları açmayı öner.
     `routing.diff_pairs` çift uzunluk farkını verir. USB 2.0 high speed bir tasarımda `diff_pair` kuralına
     `max_skew_mm: 3.8` ekle (varsayılan 20 mm full speed içindir).
     Isıya duyarlı parça (sıcaklık sensörü, kristal, elektrolitik) için `{type: thermal, part, dmin?}` kullan; motor onu
     her ısı kaynağından (regülatör, bobin, röle bobini) `dmin` (varsayılan 10) mm uzak tutar. Kaynakları sayma.
     Kapak/ekran/pil altı gibi alçak bölge için `{type: height, frac, max_mm}`; motor daha yüksek (ve yüksekliği bilinmeyen)
     parçaları o bölgeden uzak tutar. `HEIGHT_UNKNOWN` uyarısındaki parçaları kullanıcıya söyle.
     `emc` rotalı kartın EMC kural kontrolüdür (dönüş yolu, ESD mesafesi, kenar dikişi, kenara yakın kritik iz); başarısız
     olanları kullanıcıya düzeltme önerisiyle söyle, "EMC uyumlu" deme — bu bir sertifika değil. `HV_CLEARANCE` şebeke/röle
     kontak ağlarının 3 mm aralığıdır; başarısızsa kartı kullanmaya sunma, kullanıcıya güvenlik riski olarak söyle.
     `routing.heat` regülatör tab'ına eklenen bakır alanını verir (got/need mm²); eksikse parçanın çevresini açmayı öner.
     Akım bilgisi blok parametrelerinden gelir (ör. `usb.i_vbus`, `buck.iout`); kullanıcı daha yüksek akım söylerse parametreyi değiştir.
     Motor önce kendisi bir yerleşim↔rota turu dener (`route_repairs`); bunu ayrıca isteme.
   - Rota temizse `fab` döner (Gerber zip, BOM, CPL; `files` içinde yolları). `fab.errors` boş değilse sipariş verme;
     `LCSC_MISSING` uyarısı yalnız montajı etkiler (çıplak PCB siparişi olur) — kullanıcıya söyle ve `todo` dosyasını
     doldurmasını iste; LCSC numarası uydurma.
   - Montaj deliği isteniyorsa tasarıma köşe başına bir `mounting_hole_m3` bloğu ekle (`params: {corner: tl|tr|bl|br}`);
     anten modülünün köşesini boş bırak. Delik konumunu kural olarak verme (`fixed` LLM'den reddedilir).
5. **`hf_modify(design, rules, changed)`:** Konuşma içi düzenleme ("LED'i sola al") için.
   - Mevcut kart korunur. Yalnız değişen parçalar, yeni kuralların adını verdiği parçalar ve
     çevreleri yeniden yerleşir (BM1'de ~15 sn).
   - Değişmeyen kenar parçaları bulundukları kenarda kalır.
   - Yerel düzenleme kartı kötüleştirecekse akış kendiliğinden tam yerleşime geçer
     (`eco.fallback_to_full`).

## Yasaklar (doğrulayıcı uygular)
- LLM kaynaklı kurallarda `x`, `y`, `rot`, `rots`, `at`, `angle` alanları ve `fixed` tipi bulunamaz
  (`LLM_COORDS`).
- Kenar kuralı yalnızca konnektöre, modüle veya kullanıcıya dönük parçaya verilebilir
  (`EDGE_NOT_CONNECTOR`).
- LLM bir kuralı kendi başına gevşetemez. Gevşetme kullanıcıya önerilir.

## Motor içi otomatik onarım
Rotalanabilirlik kontrolü başarısız olursa motor LLM'e dönmeden en fazla 2 tur onarım dener:
1. En çekişmeli hücrelerin ve başarısız bağlantıların yanındaki çok pinli parçalara (konnektör ve
   pasif hariç) 0.5 mm ek boşluk verir (cell inflation).
2. Kartı yeniden yerleştirir.
3. **Yalnızca iyileşme varsa** yeni kartı tutar; yoksa eski kartı geri yükler.

Her tur raporun `auto_repairs` alanına yazılır.

## Sistem talimatı
`place_tools.SYSTEM_PROMPT`. MCP sunucusu bunu `instructions` alanında gönderir.

## MCP
```
hardforge mcp        # stdio; istemcide: command "hardforge", args ["mcp"]
```
Araç şemaları: `hardforge/agent/place_tools.json` (function-calling biçiminde).
Mimar araçları da MCP'de (3 Ara): `hf_list_blocks / hf_block_info / hf_check_design / hf_submit_design /
hf_propose_block` (submit/propose'a isteğe bağlı `out` dosya yolu). `instructions` = Mimar sistem talimatı +
yerleşim talimatı. Claude Code: `claude mcp add hardforge -- hardforge mcp`.
`hf_review_schematic {path, mcu_ref?}`: mevcut bir KiCad şemasını (kicad-cli netlist) tasarım denetimlerinden geçirir (CLI: `hardforge check <.kicad_sch>`).
