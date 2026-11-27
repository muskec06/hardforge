# Kullanım videosu

Senaryo (≈ 2 dk, 1920×1080, Türkçe altyazı): boş stüdyo → Türkçe istek (24 V CAN FD/Modbus ağ geçidi) → Mimar
adımları canlı (bir derleme hatasını kendisi düzeltir) → şema + inceleme → değişiklik isteği (3. izole giriş, 3 A
akım ölçümü) → fark + şönt güç uyarısı → blok grafiğinde parametre → Kart: rotalı kart, 3B, indirmeler.

```bash
# 1) kart sonucu (bir kez, ~7–15 dk): video kart adımında bunu "hızlandırılmış" gösterir
hardforge pcb hardforge/library/examples/gateway.design.yaml -o /tmp/gw --route --deep --json > /tmp/gw/report.json
# 2) sunucu: gerçek Mimar (ANTHROPIC_API_KEY sunucuda) — yayınlanacak video bununla çekilir
python tools/video/server.py --root /tmp/hfvideo --port 8780 --board-cache /tmp/gw
#    prova (anahtarsız, betikli Mimar): --rehearsal ekleyin
# 3) kayıt → MP4
node tools/video/record.js http://127.0.0.1:8780 out/hardforge-studio.mp4
```

Gerçek Mimar koşusunda istek metni `record.js` içindeki REQUEST/CHANGE'dir; Mimar'ın ürettiği blok adları ve
sürüm akışı provadan farklı olabilir (ör. `led_err` bloğu yoksa grafik adımını uyarlayın).
