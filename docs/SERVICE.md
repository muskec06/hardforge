# HardForge web hizmeti — tasarım (taslak v0)

Amaç: HardForge'u tarayıcıdan, üyelikle kullanılan bir hizmet olarak sunmak. Bu belge mimariyi, iş
modelini ve MVP kapsamını tanımlar. Barındırma yeri, hedef kitle ve fiyat aralığı **kullanıcı kararı**
(aşağıda "Açık kararlar"); mimari bu kararlara göre küçük ölçüde değişir.

## 1. Kullanıcı akışı

1. İstek yazar ("12 V'tan beslenen ESP32 CAN düğümü…") ya da tasarım YAML'ı yükler.
2. Mimar tasarımı üretir → **onay A**: blok listesi, varsayımlar, şema PDF/SVG önizlemesi.
3. Yerleşim → **onay B**: 2D yerleşim + 3D görünüm, kural/inceleme raporu, ECO ile düzeltme ("USB'yi sola al").
4. Rota + kalite + EMC + üretim kontrolü → sonuç sayfası: açık/hata, akım, çift, EMC bulguları, uyarılar.
5. İndir: fab zip (Gerber/delik/BOM/CPL), CAD zip (KiCad projesi, STEP/GLB, PDF, ODB++, IPC-2581).
   İsteğe bağlı: fab sağlayıcıya yönlendirme (JLCPCB/PCBWay sepet bağlantısı).

Onaylar zorunlu: hizmet "üretime hazır" ilan etmez; kullanıcı her aşamayı görüp onaylar (sorumluluk metni).

## 2. Mimari

```
tarayıcı ──HTTPS──> web/API (Starlette) ──> iş kuyruğu (Redis/RQ ya da Postgres SKIP LOCKED)
                        │                        │
                        │                        ▼
                        │                 işçi konteynerleri (KiCad 10 + Freerouting + Python)
                        │                 her iş: izole dizin, CPU/zaman/disk sınırı, ağ kapalı
                        ▼                        │
                 Postgres (kullanıcı, proje,      ▼
                 iş, kota, fatura)          nesne deposu (S3 uyumlu): çıktılar, imzalı indirme bağlantısı
                        │
                 Anthropic API (Mimar) — anahtar yalnız sunucuda
```

- **İş = bir aşama**: `design` (Mimar), `place`, `route`, `export`. Her iş girdisini ve çıktısını
  saklar; onay bir sonraki işi başlatır. ECO bir `place` işidir (önceki karttan).
- **İşçi imajı**: bugünkü ortam kurulumu (HANDOFF.md) + `kicad-packages3d`. Tek iş 4 çekirdek,
  ~1–2 GB RAM. İşçiler yatay ölçeklenir; kuyruk derinliği otomatik ölçeklemeyi tetikler.
- **İzolasyon**: kullanıcı YAML'ı kod çalıştırmaz (pydantic şeması), ama KiCad/Freerouting yine de ağ
  erişimi olmayan, salt okunur kök dosya sistemli konteynerde koşar; iş başına zaman aşımı (10 dk).
- **Görüntüleyiciler**: şema ve kart için SVG (kicad-cli), 3D için GLB (three.js/model-viewer),
  kartta katman aç/kapa. Hepsi mevcut dışa aktarımlardan; ek CAD motoru gerekmez.

## 3. Ölçülen kaynak tüketimi (bu depodaki koşular)

| Aşama | BM1 (44 parça, 50×35) | Not |
|---|---|---|
| Yerleşim (8 tohum) | ~50 s, 4 çekirdek | ECO değişikliği ~12 s |
| Rota (2 varyant paralel) | 100–180 s, 4 çekirdek | açık kalırsa yerleşim↔rota turu +2–5 dk |
| Fab + CAD paketi | ~45 s | 3D render dahil |
| Mimar | ölçülmedi | gerçek API koşusu bekliyor; tur sayısı × token |

Kabaca iş başına 5–10 çekirdek-dakika + Mimar token maliyeti. Fiyatlandırma bu ikisinden türetilmeli;
Mimar koşuları ölçülünce tablo güncellenecek.

## 4. Üyelik modeli (öneri)

| Katman | İçerik | Sınır örneği |
|---|---|---|
| Ücretsiz | Mimar + şema + yerleşim önizlemesi, 2D/3D görüntüleme | ayda birkaç proje, rota yok |
| Pro | rota, EMC/DFM raporu, fab + CAD paketleri, ECO | ayda N rota dakikası |
| Takım | ortak blok kütüphanesi, özel kurallar/fab profilleri, proje paylaşımı, öncelikli kuyruk | koltuk başı |
| Kurumsal | kendi sunucusunda kurulum, SSO, denetim kaydı | sözleşme |

Kota birimi olarak "rota dakikası" ve "Mimar isteği" ayrı tutulmalı: maliyetin iki kaynağı bunlar.
Ödeme: Stripe abonelik + kullanım fazlası. Fab sağlayıcı ortaklığı (yönlendirme komisyonu) ek gelir olabilir.

## 5. Lisans ve hukuk (teyit edilmeli)

- KiCad (GPL-3.0+) ve Freerouting (GPL-3.0) sunucuda ayrı süreç olarak çalıştırılır, dağıtılmaz:
  GPL'in kaynak açma yükümlülüğü SaaS kullanımında tetiklenmez. Kurumsal "kendi sunucunda" sürümünde
  bu araçlar dağıtılır → GPL koşulları (kaynak sunma) geçerli olur; HardForge kodu ayrı süreçle
  konuştuğu için kendi lisansını koruyabilir.
- KiCad sembol/footprint/3D kütüphaneleri CC-BY-SA 4.0 + "üretilen tasarımlar için istisna": kullanıcı
  çıktıları serbest.
- Kullanıcı tasarımları gizli veri: saklama süresi, silme hakkı, Mimar'a giden içerik (KVKK/GDPR).
- Sorumluluk: çıktılar "mühendis onayı gerektirir" — EMC/güvenlik kontrolleri sertifika değildir.

## 6. MVP kapsamı (ilk sürüm)

1. Tek kullanıcı tipi, e-posta ile giriş; kota sabit.
2. Tasarım YAML yükleme **ve** Mimar ile istek (anahtar sunucuda).
3. İşler: place → route → export; durum sayfası; onay A/B düğmeleri.
4. Görüntüleyiciler: şema SVG, kart SVG, 3D GLB; rapor (inceleme, rota, EMC, fab uyarıları).
5. İndirme: fab zip + CAD zip.
6. Gözlem: iş süresi, açık/hata oranı, Mimar puanı (evals) — kalite panosu.

MVP dışı: ödeme, takım, özel kütüphane, fab sepet entegrasyonu, kendi sunucusunda kurulum.

## 7. Depodaki başlangıç noktası

`hardforge/service/` — Starlette ile iş API'si (MVP çekirdeği): iş oluştur, durum sorgula, çıktı
indir; işler disk üstünde, tek işçi iş parçacığı. Hesaplar (SQLite): kayıt/giriş, oturum çerezi ya da
Bearer belirteci, plan kotası (free/pro/team), işler sahibine özel; basit web sayfası (giriş, projelerim,
2D/3D sonuç, indirme). Ödeme yok: plan yönetici komutuyla değişir (`hardforge account`). Kuyruk/depo/kimlik doğrulama sonraki adımda
Redis/Postgres/S3 ile değiştirilir; iş sözleşmesi (`JobSpec`, durum alanları) aynı kalır.

## Açık kararlar (kullanıcı)

- Barındırma: kendi sunucu mu, bulut mu (hangi sağlayıcı), veri hangi ülkede?
- Hedef kitle: hobi/maker mı, KOBİ/kurumsal donanım ekipleri mi? (fiyat ve özellik önceliği değişir)
- Fiyat aralığı ve ücretsiz katmanın cömertliği.
- Marka/alan adı.
