# HardForge Docker imajı

Tek imaj hem web hizmetini hem de işçiyi taşır: KiCad 10 (kicad-cli + pcbnew Python modülü),
Freerouting 1.9 (Java 21), xvfb (3D görüntü), HardForge (`.[server,ai]`).

```bash
docker build -t hardforge .                          # 3D parça modelleriyle (+3.3 GB)
docker build -t hardforge --build-arg WITH_3D=0 .    # modelsiz: STEP'te parça gövdesi olmaz
docker run -d -p 8080:8080 -v hf-data:/data -e OPENROUTER_API_KEY=... --name hardforge hardforge
```

- `HF_WORKERS=2`: aynı anda iki kart işi (bir iş tüm çekirdekleri kullanır; ≥ 8 çekirdekli sunucuda anlamlı).
  Sunucu yeniden başlarsa kuyruktaki işler kaldığı yerden sürer, yarıda kalanlar "başarısız" işaretlenir.
- `/data`: işler (`jobs/`), hesaplar (`accounts.sqlite`), sohbet ve tasarımlar (`studio.sqlite`). Yedeklenecek tek yer.
- Tek sunuculu kurulum, güncelleme ve yedek: `deploy/server.sh` (docs/KURULUM.md bölüm 3).
- AI Mimar modeli: `HARDFORGE_MODEL` (varsayılan `anthropic/claude-haiku-5.5`, OpenRouter) ve hata/gönderimsiz
  bitişte `HARDFORGE_FALLBACK_MODEL` (varsayılan `z-ai/glm-5.3-flash`; boş = yedek yok). `vendor/model` adları
  `OPENROUTER_API_KEY`, `claude-*` adları `ANTHROPIC_API_KEY` ister. Anahtar yoksa hizmet çalışır, ama doğal dil
  istekleri 503 döner (yalnız YAML).
- Plan değiştirme (yönetici): `docker exec hardforge hardforge account kisi@ornek.com --root /data --plan pro`
- Bir iş tüm çekirdekleri kullanır (yerleşim tohumları, rota varyantları); öneri en az 4 çekirdek, 4 GB RAM.
- Kapsayıcı kök olmayan `hf` kullanıcısıyla çalışır. Önüne HTTPS sonlandıran bir ters vekil (Caddy/nginx)
  koyun: oturum çerezi HTTPS'te `Secure` olur (imajda `FORWARDED_ALLOW_IPS=*`; vekil `X-Forwarded-Proto` göndermeli).
- Aylık kota: iş 5/100/1000, Mimar mesajı 20/300/3000 (free/pro/team; `service/accounts.py` `PLANS`). Kayıtta e-posta
  doğrulaması yok; çok hesap açılmasına karşı sunucu geneli tavan var: `HF_ARCHITECT_DAILY` (varsayılan 24 saatte 500 Mimar
  koşusu, yarısı ücretsiz hesaplara; 0 = Mimar kapalı). Yine de OpenRouter anahtarına harcama sınırı koyun.

## TLS araya giren vekil arkasında derleme

Vekilin CA sertifikasını `docker/ca/<ad>.crt` olarak koyun (git'e girmez) ve:

```bash
docker build --network host --build-arg HTTPS_PROXY=$HTTPS_PROXY -t hardforge .
```

apt bu durumda depolara HTTPS ile, yalnız bu CA'ya güvenerek gider; pip ve Freerouting indirmesi de
sistem CA demetini kullanır. Vekil ayarları imajın çalışma ortamında kalmaz.
