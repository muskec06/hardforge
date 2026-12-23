# Kurulum rehberi — LCSC numaraları, KiCad 10, sunucu

## 1. LCSC parça numaraları
JLCPCB montajı (PCBA) her BOM satırı için LCSC numarası ister (C ile başlar, ör. C25744).

Liste: `hardforge/library/lcsc.csv` — galerideki 8 örnekte geçen 106 satır (64 pasif/diyot/kristal, 42 entegre/konnektör).
Sütunlar: Comment (değer veya MPN), Footprint, **LCSC Part #** (boş), adet, hangi örnekler.

Nasıl doldurulur (kolaydan zora):
1. **Liste dolu** (23 Ara): 106 satırın 105'i `hardforge/library/lcsc.csv`'de. Eksik: STM32G431KBT6 (stokta yok; 64 KB flash yeterse
   pin uyumlu STM32G431K8T6 = C730098). Stok değişir: siparişten hemen önce JLCPCB ekranında stoku ve parça yönünü kontrol et.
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
Önerilen: Ubuntu 24.04 VPS, en az 4 çekirdek / 8 GB RAM / 40 GB disk (3D modellerle imaj ~6 GB).
Bir kart işi 2–5 dk tüm çekirdekleri kullanır; aynı anda çok kullanıcı için 8+ çekirdek ve `HF_WORKERS=2`.
Bir alan adı (ör. hardforge.com.tr) ve DNS A kaydı → sunucunun IP'si.

```bash
# 1) Docker
curl -fsSL https://get.docker.com | sudo sh
# 2) Kod ve imaj (~20 dk; 3D'siz: --build-arg WITH_3D=0)
git clone https://github.com/muskec06/hardforge && cd hardforge   # özel depo: GitHub kullanıcı adı + token sorar
sudo docker build -t hardforge .
# 3) Çalıştır (anahtarı sunucuda gir, depoya yazma)
sudo docker run -d --restart unless-stopped -p 127.0.0.1:8080:8080 -v hf-data:/data \
  -e OPENROUTER_API_KEY=... --name hardforge hardforge
# 4) HTTPS: Caddy otomatik sertifika alır
sudo apt install -y caddy
echo 'hardforge.com.tr { reverse_proxy 127.0.0.1:8080 }' | sudo tee /etc/caddy/Caddyfile && sudo systemctl reload caddy
```
- Güncelleme: `git pull && sudo docker build -t hardforge . && sudo docker rm -f hardforge` + 3. adım.
- Yedek: yalnız `hf-data` birimi (işler + hesaplar): `sudo docker run --rm -v hf-data:/d -v $PWD:/b ubuntu tar czf /b/yedek.tgz /d`
- Ayrıntı: docker/README.md. Not: imaj KiCad 10 ile bu ortamda derlenip denenmedi (Docker yok); ilk derlemede hata çıkarsa çıktıyı gönder.
