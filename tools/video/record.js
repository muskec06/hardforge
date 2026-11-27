// Usage video recorder (Playwright). Drives HardForge Studio through the scenario with captions and a visible
// cursor, records 1920×1080 WebM, then (ffmpeg) MP4.
//   node tools/video/record.js http://127.0.0.1:8780 out/hardforge-studio.mp4
// The server is tools/video/server.py (real Architect with an API key, or --rehearsal).
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs'), path = require('path');

const BASE = process.argv[2] || 'http://127.0.0.1:8780';
const OUT = process.argv[3] || 'hardforge-studio.mp4';
const W = 1920, H = 1080;
const REQUEST = '24 V DC PLC panosu için CAN FD ↔ Modbus RTU ağ geçidi tasarla. STM32G4 kullan; 2 izole dijital ' +
  'giriş (24 V), 2 MOSFET çıkış (valf, 1 A), çıkış hattında akım ölçümü, ayarlar için EEPROM, ortam sensörü ve SWD/UART konnektörü.';
const CHANGE = 'Üçüncü bir izole giriş ekle ve çıkış hattındaki akım ölçümü 3 A\'e kadar çıksın.';

const OVERLAY = `
  #hfcap{position:fixed;left:50%;bottom:44px;transform:translateX(-50%);max-width:1200px;padding:14px 26px;
    background:rgba(8,12,10,.86);color:#f1f5f2;font:500 26px/1.35 "IBM Plex Sans",system-ui;border-radius:10px;
    border:1px solid rgba(224,150,90,.5);z-index:99999;opacity:0;transition:opacity .35s;text-align:center;pointer-events:none}
  #hfcap.on{opacity:1}
  #hfcur{position:fixed;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;border:2px solid #e0965a;
    background:rgba(224,150,90,.25);z-index:99998;pointer-events:none;transition:transform .12s}
  #hfcur.down{transform:scale(.7)}
  #hftitle{position:fixed;inset:0;display:grid;place-items:center;background:#0f1512;z-index:99997;color:#e3ebe6;
    font:600 64px "IBM Plex Sans",system-ui;text-align:center;transition:opacity .6s}
  #hftitle small{display:block;font:400 28px "IBM Plex Sans",system-ui;color:#8fa197;margin-top:14px}`;

(async () => {
  const tmp = fs.mkdtempSync(path.join(require('os').tmpdir(), 'hfvid-'));
  const b = await chromium.launch({args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader']});
  const ctx = await b.newContext({viewport: {width: W, height: H}, recordVideo: {dir: tmp, size: {width: W, height: H}}});
  const p = await ctx.newPage();
  const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
  let cx = W / 2, cy = H / 2;

  async function setup() {
    await p.addStyleTag({content: OVERLAY});
    await p.evaluate(() => {
      for (const id of ['hfcap', 'hfcur']) { const d = document.createElement('div'); d.id = id; document.body.append(d); }
    });
  }
  const caption = async (text, ms = 3200) => {
    await p.evaluate(t => { const c = document.getElementById('hfcap'); c.textContent = t; c.classList.toggle('on', !!t); }, text);
    if (ms) await p.waitForTimeout(ms);
  };
  async function moveTo(sel) {
    const r = await p.locator(sel).first().boundingBox();
    const tx = r.x + r.width / 2, ty = r.y + r.height / 2;
    for (let i = 1; i <= 18; i++) {
      const x = cx + (tx - cx) * i / 18, y = cy + (ty - cy) * i / 18;
      await p.evaluate(([x, y]) => { const c = document.getElementById('hfcur'); c.style.left = x + 'px'; c.style.top = y + 'px'; }, [x, y]);
      await p.mouse.move(x, y); await p.waitForTimeout(16);
    }
    cx = tx; cy = ty;
  }
  async function click(sel) {
    await moveTo(sel);
    await p.evaluate(() => document.getElementById('hfcur').classList.add('down'));
    await p.click(sel);
    await p.waitForTimeout(150);
    await p.evaluate(() => document.getElementById('hfcur').classList.remove('down'));
  }
  async function type(sel, text) { await click(sel); await p.type(sel, text, {delay: 28}); }

  // 0) title
  await p.goto(BASE + '/studio');
  await setup();
  await p.evaluate(() => { const t = document.createElement('div'); t.id = 'hftitle';
    t.innerHTML = 'HardForge Studio<small>Doğal dilden doğrulanmış şemaya, karta ve üretim dosyalarına</small>'; document.body.append(t); });
  await p.waitForTimeout(3500);
  await p.evaluate(() => { const t = document.getElementById('hftitle'); t.style.opacity = 0; setTimeout(() => t.remove(), 700); });
  await p.waitForTimeout(900);

  // 1) new design + request
  log('request');
  await caption('Boş bir tasarımla başlıyoruz: isteği Türkçe, mühendis diliyle yazıyoruz.', 0);
  await p.evaluate(() => { window.prompt = () => 'gateway'; });
  await click('#newblank');
  await p.waitForTimeout(800);
  await type('#chatin', REQUEST);
  await caption('AI Mimar yalnız doğrulanmış kütüphane bloklarıyla çalışır; her adımı derleyiciden geçer.', 0);
  await click('#send');
  await p.waitForFunction(() => document.querySelector('#sch svg'), null, {timeout: 600000});
  await caption('Şema hazır: KiCad 9 formatında, ERC denetimli. Tasarım bir hatayı kendisi bulup düzeltti.', 4200);

  // 2) review
  log('review');
  await moveTo('#stats'); await caption('İnceleme: ERC, pin atamaları (FDCAN → PA11/PA12), akımlar ve hesaplar.', 4200);
  await p.evaluate(() => document.querySelector('.col.right .scroll, .col.right').scrollBy({top: 420, behavior: 'smooth'}));
  await caption('Her hesap datasheet formülüyle: buck geri besleme, şönt direnci, opto giriş direnci…', 4200);
  await p.evaluate(() => document.querySelector('.col.right .scroll, .col.right').scrollTo({top: 0, behavior: 'smooth'}));

  // 3) change request → diff + warning
  log('change');
  await type('#chatin', CHANGE);
  await click('#send');
  await p.waitForFunction(() => /v2/.test(document.getElementById('vpill').textContent), null, {timeout: 600000});
  await p.waitForTimeout(1500);
  await caption('Değişiklik yeni bir sürüm: fark, hesaplanan değerlere etkisiyle birlikte gösterilir (şönt 120 → 82 mΩ).', 5200);
  await caption('Mimar bir mühendislik riskini de bildiriyor: 3 A\'de şönt güç sınırına yakın.', 4200);

  // 4) block graph edit
  log('graph');
  await caption('İnce ayar blok grafiğinde: bir bloğu seçip parametresini değiştirmek bir tık.', 0);
  await p.evaluate(() => { const n = S.cy.getElementById('led_err'); n.select(); n.emit('tap'); });
  await p.waitForSelector('#inspector:not([hidden])');
  await click('input[data-k="r"]');
  await p.fill('input[data-k="r"]', '');
  await p.type('input[data-k="r"]', '2.2k', {delay: 60});
  await click('#applyp');
  await p.waitForFunction(() => /v3/.test(document.getElementById('vpill').textContent), null, {timeout: 60000});
  await caption('Her düzenleme derlenir; derlenmeyen değişiklik kaydedilmez. Sürümler geri alınabilir.', 4200);

  // 5) board
  log('board');
  await click('#tabpcb');
  await click('#mkboard');
  await caption('Kart: yerleşim motoru, Freerouting ile rota, DRC/EMC kontrolleri, üretim ve CAD paketleri (hızlandırıldı).', 0);
  await p.waitForFunction(() => document.querySelector('#pcbbody figure img'), null, {timeout: 1800000});
  await p.waitForTimeout(6000);
  await caption('Rotalı kart, 3B model ve indirme: KiCad projesi, STEP, Gerber, BOM/CPL, ODB++, IPC-2581.', 6000);
  await caption('HardForge — kapalı beta. Doğrulanmış bloklar, ölçülebilir kalite, dakikalar içinde kart.', 4000);
  await caption('', 600);

  const v = p.video(); await ctx.close(); await b.close();
  const webm = await v.path();
  fs.mkdirSync(path.dirname(path.resolve(OUT)), {recursive: true});
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', webm, '-c:v', 'libx264', '-preset', 'slow', '-crf', '20',
    '-pix_fmt', 'yuv420p', '-movflags', '+faststart', OUT]);
  log('video', OUT);
})();
