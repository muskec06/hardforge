const { chromium } = require('playwright');
(async () => {
  const o=process.argv[2]; const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:2});
  await p.goto('http://localhost:8765/library'); await p.waitForTimeout(1500);
  const href = await p.$$eval('a[href*="?req="]', a=>a.map(x=>x.href).find(h=>h.includes('lm5164'))); console.log(href);
  await p.goto(href); await p.waitForTimeout(1500); await p.screenshot({path:o+'/home_req.png'});
  console.log(await p.$eval('#req', e=>e.value));
  await b.close();
})();
