const { chromium } = require('playwright');
(async () => {
  const o=process.argv[2]; const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:2});
  await p.goto('http://localhost:8765/studio'); await p.waitForTimeout(1500);
  await p.screenshot({path:o+'/st_empty.png'});
  await p.click('#designs button[data-id="1c469d06ff9f46ec"]'); await p.waitForTimeout(5000);
  await p.screenshot({path:o+'/st_load.png'});
  await p.click('#showlib'); await p.waitForTimeout(1500); await p.screenshot({path:o+'/st_lib.png'});
  await p.keyboard.press('Escape'); await p.click('#libclose').catch(()=>{}); await p.waitForTimeout(500);
  await p.goto('http://localhost:8765/quality'); await p.waitForTimeout(2000); await p.screenshot({path:o+'/st_quality_pre.png'});
  await b.close();
})();
