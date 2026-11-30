# HardForge — Claude Code kuralları

Doğal dilden KiCad şeması + üretime uygun PCB yerleşimi/rotası üreten sistem.

## Okuma sırası (yalnızca bunlar)
1. `STATE.md` — yapılanlar, sıradaki adım, açık kararlar (kısa durum)
2. `HANDOFF.md` başı ("YENİ OTURUM BURADAN BAŞLAR": kurulum, kurallar) — oturum notları yalnızca gerekirse, grep ile
3. `docs/ROADMAP.md` ("Kalan" bölümleri) ve `docs/LLM_PROTOCOL.md` — gerekirse grep ile ilgili bölüm
4. Adımın dokunduğu kod dosyaları
Tüm repoyu tarama.

## Temel kurallar
- LLM niyet üretir (blok/parametre/bağlantı/kısıt); geometri, ölçü, yerleşim, rota deterministik koddur.
- YAML'ı `yamlio` ile oku (YAML 1.1 NO/NC → false tuzağı).
- `docker/ca/*.crt`, `.env`, API anahtarları commit edilmez; e-posta/anahtar paylaşılmaz.

## Kurulum ve komutlar
- Kurulum (konteyner geçici): `HANDOFF.md` başındaki komutlar + `hardforge route-install`.
- Hızlı test: `python -m pytest -q -m "not slow"` (~3 dk) · Yavaş: `-m slow` · xdist yok.
- Yerleşim/rota değişikliği: `hardforge bench -o out/bench` (3 kart × 2 koşu, ~1 sa; temel: evals/bench_baseline.json)
  · ön eleme `--placement-only` (~2 dk). Tek rota koşusuyla karar verme; vekil ölçü rotayı öngörmez.

## Oturum düzeni
- Adım adım ilerle; belirsizlikte en makul seçimi yap, STATE.md "Açık kararlar"a yaz, devam et.
- Kullanıcı onayı gereken yerde (ürün/maliyet/dış hizmet kararı) dur.
- Adım bitince: testler yeşil → commit → `git push origin main` → STATE.md güncelle (aynı push'a girebilir).
- main her zaman yeşil. PR açılmaz.

### Yarım kalan adım
Bağlam dolmak üzereyse veya çözülemeyen sorun varsa durmadan önce:
- Testler yeşilse: commit + push main; STATE.md'de adımı "yarım" yap, "Kalan" listesini yaz.
- Testler kırmızıysa: `wip/<adım-adı>` branch'ine commit + push; main'de yalnızca STATE.md güncellenir.
  Sonraki oturum wip'i bitirir, main'e fast-forward eder, branch'i siler.

### STATE.md bakımı
- En fazla 30 satır: yapılanlar (son birkaç), sıradaki adım, açık kararlar.
- Eski ayrıntı `HANDOFF.md` oturum notlarına taşınır (kısa).

## Token disiplini
- Dosyaları hedefli oku (grep/rg, satır aralığı); aynı dosyayı tekrar okuma.
- Uzun build/test çıktısını dosyaya yaz; yalnızca son satırlara/hatalara bak (`tail`, `grep`; varsa `runbrief`).
- Büyük dosyaları (kicad_pcb, kicad_sch, SVG, GLB, DSN/SES) okuma; sayım/özet çıkaran kısa komut kullan.
- Kullanıcıya son mesaj en fazla 10 satır: ne yapıldı, test durumu, commit hash'i, sıradaki adım. Kod/dosya içeriği tekrar etme.

## Raporlama
- Kullanıcı "rapor" isterse veya bir kilometre taşı (M/Faz) bitince: `docs/reports/YYYY-MM-DD-<konu>.md`, en fazla 40 satır, Türkçe.
- Ham veri: STATE.md, `git log --oneline`, son ölçümler; kodu/geçmişi yeniden okuma.

## Dil
- Kullanıcıyla Türkçe, kısa. Kod yorumları ve commit mesajları İngilizce; STATE/HANDOFF/raporlar Türkçe.
- Commit sonu: Co-Authored-By + Claude-Session satırları.
