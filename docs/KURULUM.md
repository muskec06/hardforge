# Kurulum rehberi — LCSC numaraları, KiCad 10, sunucu

## 1. LCSC parça numaraları
JLCPCB montajı (PCBA) her BOM satırı için LCSC numarası ister (C ile başlar, ör. C25744).

Liste: `hardforge/library/lcsc.csv` — galerideki 8 örnek (106 satır) ve kütüphanedeki diğer bloklar (53 satır).
Sütunlar: Comment (değer veya MPN), Footprint, **LCSC Part #**, adet, hangi örnekler.

Nasıl doldurulur (kolaydan zora):
1. **Liste dolu** (23 Ara): 8 örneğin 106 satırının hepsi + diğer blokların 53 satırının 46'sı `hardforge/library/lcsc.csv`'de. JLCPCB'de
   stoku olmayan 7 parça boş: AP63203WU-7, STM32G431CBU6, MAX31865AAP+, RFM95W (868/915), MDBT50Q-1MV2, Keystone 3034. Stok değişir: siparişten hemen önce JLCPCB
   ekranında stoku ve parça yönünü kontrol et. Yeni bir tasarımın listede olmayan parçaları için aşağıdaki yolları kullan.
2. **Kendin ararken**: https://jlcpcb.com/parts → parça adını veya `100nF 0402 50V` yaz → satırdaki `C…` numarası LCSC numarasıdır.
   Paket Footprint ile aynı olmalı (C_0402_1005Metric = 0402), gerilim/tolerans düşük olmamalı, stok yeterli olmalı.
   Pasiflerde "Basic" seç: "Extended" parçada JLCPCB parça çeşidi başına ek kurulum ücreti alır.
3. **Sipariş ekranında**: numarasız BOM da yüklenebilir; JLCPCB eşleşmeyen satırda "Search Parts" ile stoktan seçtirir.

Doldurulunca her tasarımın BOM'u numarayı otomatik alır. Bir tasarıma özel numara için tasarımın yanına
`<ad>.lcsc.csv` konur; o, ortak listeden önce gelir. Eksik kalan satırlar `<ad>-lcsc-todo.csv`'ye yazılır.
Not: numaraları ben uydurmam; stok ve fiyat değiştiği için JLCPCB'de seçim senin onayınla olmalı.

## 2. KiCad 10 (kendi bilgisayarında)
Rota edilmiş kartı (`*.routed.kicad_pcb`) açmak için KiCad 10 gerekir; KiCad 9 açamaz.
Gerber/BOM/CPL/STEP/PDF için KiCad gerekmez.
- Windows / macOS: https://www.kicad.org/download/ → 10.x sürümünü kur (9 ile yan yana kurulabilir).
- Ubuntu: `sudo add-apt-repository ppa:kicad/kicad-10.0-releases && sudo apt install kicad`

## 3. Sunucu (web hizmeti)
Karar (23 Ara): deneme için AB'de tek küçük sunucu: Hetzner CX43 (8 çekirdek, 16 GB, ~16 €/ay + KDV; stok yoksa CX33: 4 çekirdek, 8 GB, ~8.5 €).
Fiyatlar üçüncü taraf listelerden; satın almadan önce hetzner.com'da bak. Ubuntu 24.04 seç, güvenlik duvarında 22, 80, 443 açık olsun.
Alan adının DNS A kaydını sunucunun IP'sine yönlendir (sertifika için şart), sonra sunucuda:

```bash
git clone https://github.com/muskec06/hardforge && cd hardforge   # özel depo: salt okunur "deploy key" veya token gerekir
sudo deploy/server.sh install app.alanadi.com
```
Betik Docker ve Caddy'yi kurar, OpenRouter anahtarını ve deneme parolasını sorar (ekranda görünmez), imajı derler (~20 dk), HTTPS'i ve
gece yedeğini açar. Anahtar yalnız `/etc/hardforge.env`'de durur. Siteye giriş: kullanıcı `deneme` + verdiğin parola; sonra normal kayıt.
Deneme parolası açıkken `Authorization: Bearer` kullanan API istemcileri çalışmaz (tarayıcı çalışır).

- Güncelleme: `git pull && sudo deploy/server.sh update` (önce yedek alır; yeni sürüm açılmazsa öncekine döner).
- Yedek: her gece `/var/backups/hardforge` (14 gün). Aynı makinede durur: arada bir bilgisayarına indir. Geri yükleme: arşivi `/data`'ya aç,
  `*.sqlite.copy` dosyalarının sonundaki `.copy`'yi sil.
- Herkese açma: `/etc/caddy/Caddyfile`'daki `basicauth` bloğunu sil, `sudo systemctl reload caddy`. Mimar tavanı: `HF_ARCHITECT_DAILY` (denemede 100).
- Betik burada Docker olmadan, taklit komutlarla ve gerçek Caddy 2.6.2 ile denendi; gerçek sunucuda ilk kez sende çalışacak. Ayrıntı: docker/README.md.
