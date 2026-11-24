# HardForge

Doğal dil gereksinimden **KiCad şeması** üreten ve ardından **PCB yerleşimini** yapan AI sistemi.
İlke: AI niyet üretir (bloklar, bağlantılar, kısıtlar); geometriyi deterministik motorlar üretir;
her adımı doğrulayıcılar denetler.

Yol haritası: [docs/ROADMAP.md](docs/ROADMAP.md)

## Hızlı başlangıç

```bash
pip install -e .[dev]
hardforge info   examples/thermostat
hardforge check  examples/thermostat     # tasarım kuralı bulguları (hata varsa çıkış kodu 1)
hardforge pinmap examples/thermostat     # firmware/include/board_pins.h üretir
hardforge blocks                         # doğrulanmış devre blokları
hardforge compile examples/thermostat/design/thermostat.design.yaml   # tasarım → KiCad netlist
hardforge schematic examples/bm1_esp32s3_can/design/bm1.design.yaml   # → .kicad_sch + ERC + geri okuma + SVG
hardforge libcheck                       # katalog ↔ resmi KiCad 9 sembol/footprint doğrulaması
hardforge libpins Interface_USB:CP2104   # resmi sembolden katalog pin satırları
hardforge pcb examples/bm1_esp32s3_can/design/bm1.design.yaml   # şema + kart (yerleşim motoru) + DRC + eşlik
hardforge calc trace.width current=2 temp_rise=10   # hesaplayıcılar (buck.*, led.*, trace.width)
python3 tools/sch_benchmark.py           # yazıcıyı KiCad demo projeleriyle sına (kicad-demos gerekir)
pytest
```

KiCad 9 gereksinimi (Ubuntu): `kicad`, `kicad-symbols`, `kicad-footprints` (+ kıyas için `kicad-demos`),
PPA `ppa:kicad/kicad-9.0-releases`. Başsız ortamda kütüphane tablolarını bir kez kopyalayın:
`cp /usr/share/kicad/template/{sym,fp}-lib-table ~/.config/kicad/9.0/`.

Kendi kartınız için netlisti KiCad'den alın:

```bash
kicad-cli sch export netlist --format kicadxml -o hardware/board.net board.kicad_sch
```

## Dizin yapısı

| Yol | İçerik | Durum |
|---|---|---|
| `hardforge/core` | Kart modeli, proje dosyası, denetim günlüğü, güvenli YAML | A ✅ |
| `hardforge/eda` | KiCad netlist okuma/yazma, MCU/parça veritabanı, kontroller, pin haritası | A ✅ |
| `hardforge/circuit` | Devre IR, blok kütüphanesi yükleyici, derleyici | B1 ✅ |
| `hardforge/calc` | Hesaplayıcılar: buck, LED direnci, iz genişliği; bloklardaki `calc:` girdileri | M1.4 ✅ |
| `hardforge/library` | Parça kataloğu (`parts.yaml`) + doğrulanmış bloklar (`blocks/*.yaml`) | B1 ✅ |
| `hardforge/sim` | SPICE desteleri (taslak) | D |
| `vhal/`, `hardforge/emu`, `hardforge/firmware` | Firmware/emülasyon taslağı | F (ertelendi) |

## Blok tabanlı tasarım (B1)

```yaml
blocks:
  mcu:  {block: stm32f103c8_min, ports: {VDD: +3V3, GND: GND}}
  temp: {block: tmp102_i2c, params: {addr_strap: GND}, ports: {VCC: +3V3, GND: GND}}
connections:
  I2C1_SCL: [mcu.@I2C1_SCL, temp.SCL]    # @FONKSİYON → uygun boş pin otomatik seçilir
```

Derleyici hataları yol + açıklama olarak verir (`blocks.ldo.params.vout: '2.5' not in ['3.3', '5.0']`);
bu yapı AI Mimar'ın (B4) hatayı kendi kendine düzeltmesi için tasarlandı.

Bloklar `calc:` ile hesaplayıcı çağırır; `auto` parametreler hesapla doldurulur, uyarılar derleme
uyarısı olur. Ör. `buck: {block: buck_lmr36510, params: {vout: 5}}` → RFBB 24.9k (E96).

## Tasarım kontrolleri (1.2)

`NET_SINGLE_NODE`, `MCU_POWER_UNCONNECTED`, `DECOUPLING_LOW`, `I2C_NO_PULLUP`, `NO_FLYBACK_DIODE`,
`PIN_MUX` (ağ, pinin alternatif fonksiyonlarıyla uyumsuz), `I2C_ADDR_CONFLICT` (adres strap pinlerinden hesaplanır),
`I2C_DEVICE_ORPHAN`, `SUPPLY_OUT_OF_RANGE`.

Yeni MCU: `hardforge/eda/mcu_db.py` · Yeni parça: `hardforge/eda/parts.py`
