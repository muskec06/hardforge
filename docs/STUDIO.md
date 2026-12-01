# AI Şema Stüdyosu — tasarım (Faz B)

Hedef kullanıcı profesyonel donanım mühendisi. Stüdyo; sohbet, canlı şema ve blok grafiği üzerinden çalışır.
İnce düzenleme için KiCad projesi indirilir. Bu belge, ilk sürümün arayüz, veri ve API sözleşmesini tanımlar.

## Ekran

```
┌ Sohbet ─────────────┐┌ Şema (canlı SVG) ─────────────────────┐┌ İnceleme ─────────────┐
│ kullanıcı: …        ││                                       ││ ERC ✔ 0 hata          │
│ Mimar: araç adımları││   [bloklar, etiketli ağlar]           ││ Hesaplar: buck FB …   │
│  (akışla, canlı)    ││                                       ││ Varsayımlar: 12 V …   │
│ [değişiklik iste]   │├ Blok grafiği ──────────────────────────┤│ Uyarılar              │
└─────────────────────┘│  (düğüm = blok, kenar = ağ; sürükle,   ││ Sürümler: v1 v2 v3 ↺  │
                       │   param düzenle, bağla/ayır)           ││ İndir: KiCad PDF BOM  │
                       └───────────────────────────────────────┘└───────────────────────┘
```

## Veri modeli

- **Tasarım (design)**: kimlik, sahibi, ad; sürümler listesi.
- **Sürüm (version)**: tasarım YAML'ı (tek doğruluk kaynağı), kaynak (`user_edit`, `graph_edit`, `architect`),
  açıklama, zaman; derleme özeti (parça, ağ, hata/uyarı). Sürümler değişmez; geri al = eski sürümden yeni sürüm.
- **Grafik görünümü**: YAML'dan türetilir (saklanmaz): düğümler (blok örneği, tip, parametreler, portlar),
  kenarlar (ağ adı → bağlı uç noktalar). Grafik düzenlemesi YAML'a yapısal işlem olarak uygulanır.

## İki şerit (performans)

| Şerit | İş | Hedef | Nasıl |
|---|---|---|---|
| Hızlı | derleme + şema + SVG | < 1 s | istek içinde; ısıtılmış süreç havuzu (KiCad kütüphane önbelleği); sonuç YAML özetine göre önbellekli |
| Arka | ERC, BOM, KiCad paketi | birkaç s | önizlemeden sonra; sonuç sürüme eklenir, arayüz yoklar |
| Ağır | yerleşim/rota/fab (Faz D) | dakikalar | kuyruk + işçi süreçleri |

Ölçüm (BM1): derleme 0.1 s, şema yazımı sıcak 0.11 s, SVG 0.35 s, ERC ~1 s.

## API (v1)

```
POST /api/designs                       {name, design_yaml?}            → {id, version: 1}
GET  /api/designs                                                        → listem
GET  /api/designs/{id}                                                   → sürümler + son sürüm özeti
GET  /api/designs/{id}/versions/{n}                                      → YAML, özet, grafik
POST /api/designs/{id}/versions          {design_yaml, note}             → yeni sürüm (derlenmezse 400 + hatalar)
POST /api/designs/{id}/edit              {ops: [...]}                    → grafik işlemleri → yeni sürüm
POST /api/designs/{id}/chat              {message}                       → Mimar (düzenleme kipi), akış
GET  /api/designs/{id}/versions/{n}/schematic.svg                        → hızlı şerit
GET  /api/designs/{id}/versions/{n}/review                               → ERC, hesaplar, uyarılar
GET  /api/designs/{id}/versions/{n}/export/{kicad|pdf|bom}               → indirme
GET  /api/designs/{id}/versions/{n}/diff?from=m                          → fark (blok, parametre, ağ, parça)
POST /api/designs/{id}/chat?stream=1      {message}                       → NDJSON: text/tool adımları, sonra done
POST /api/designs/{id}/versions/{n}/board {route, deep}                   → kart işi (yerleşim, rota, EMC, fab, CAD)
GET  /api/designs/{id}/boards                                            → işler: durum, özet, dosyalar
```

Kart sekmesi: rotalı bakır görünümü (`<ad>.routed.svg`), GLB 3D (model-viewer, gövdeler renklendirilir), inceleme /
rota / EMC / üretim özeti, öneriler, indirme (CAD paketi, üretim zip, rotalı kart). Açık bağlantı kalırsa "derin rota"
(ikinci rip-up dalgası, ≈2× süre). Kütüphane düğmesi: doğrulanmış blokları kategoriyle listeler.

Grafik işlemleri: `add_block {id, block, params?}`, `remove_block {id}`, `set_param {id, key, value}`,
`connect {net, endpoint}`, `disconnect {net, endpoint}`, `rename_net {from, to}`,
`wire {id, port, net}` (portu ya da açılmış MCU pinini tek ağa taşır; `net: ""` ayırır), `set_board {layers: 2|4, fab: <profil>, size: [w,h]|null}` (Kart sekmesindeki katman ve fab seçimi; fab ailesi katmanla birlikte değişir; fark çıktısında `board`). Her işlem derleyiciden
geçer; derlenmeyen işlem kümesi uygulanmaz ve hatalar döner (Mimar'ın kapısıyla aynı ilke).

Fark: iki sürümün grafikleri (varsayılanlar doldurulmuş parametreler, ağ uçları) ve derlenmiş parça
listeleri karşılaştırılır; bir parametrenin hesaplanan değerlere etkisi de görünür (ör. INA219 `i_max`
2 → 3 A ⇒ şönt 120 mΩ → 82 mΩ). Her yeni sürümden sonra sohbette, sürüm listesinde Δ ile gösterilir.

## Mimar düzenleme kipi

Sohbet mesajı + mevcut sürüm YAML'ı + son derleme bulguları Mimar'a verilir; Mimar `hf_check_design` ve
`hf_submit_design` ile yeni sürümü yazar. Yanıt akışla gelir; araç çağrıları arayüzde adım adım görünür.
Hedef: sıradan bir değişiklik için ≤ 1 gönderim turu.

## Video (ilk sürümle)

Senaryo (2–3 dk): boş stüdyo → Türkçe istek ("12 V araç aküsünden beslenen ESP32-S3 CAN düğümü…") →
Mimar adımları canlı → şema belirir → inceleme paneli (ERC, buck hesabı, varsayımlar) → "USB-C yerine
mikro-USB değil, USB-C kalsın; 3.3 V hattı 1.5 A olsun" → yeni sürüm, fark → blok grafiğinde LED ekleme →
KiCad paketini indir → (Faz D önizlemesi) PCB 3D. Kayıt Playwright ile, sabit pencere, altyazı katmanı.
Gerçek Mimar koşusu gerekir (API anahtarı).
