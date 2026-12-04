const { chromium } = require('playwright');
(async () => {
  const o=process.argv[2], sch=process.argv[3]; const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:2});
  await p.goto('http://localhost:8765/'); await p.waitForTimeout(1500);
  await p.screenshot({path:o+'/home.png'});
  console.log('rev hidden:', await p.$eval('#rev', e=>e.hidden));
  await p.$eval('#rev', e=>{e.hidden=false; e.scrollIntoView({block:'center'})}); await p.waitForTimeout(400);
  await p.screenshot({path:o+'/rev_empty.png'});
  await p.setInputFiles('#schfile', sch); await p.click('#revgo'); await p.waitForTimeout(9000);
  console.log('msg:', await p.$eval('#revmsg', e=>e.textContent), '|', (await p.$eval('#revout', e=>e.innerText)).slice(0,400));
  await p.$eval('#rev', e=>e.scrollIntoView({block:'center'})); await p.waitForTimeout(300);
  await p.screenshot({path:o+'/rev_result.png'});
  await p.goto('http://localhost:8765/library'); await p.waitForTimeout(2000);
  await p.screenshot({path:o+'/lib_top.png'});
  console.log('lib height', await p.evaluate(()=>document.body.scrollHeight), 'cards', await p.$$eval('a', a=>a.filter(x=>x.href.includes('?req=')).length));
  await p.evaluate(()=>window.scrollTo(0,1400)); await p.waitForTimeout(400); await p.screenshot({path:o+'/lib_mid.png'});
  await b.close();
})();
