const { chromium } = require('playwright');
(async () => {
  const o=process.argv[2], ex=process.argv[3]; const b = await chromium.launch({args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']});
  const ctx=await b.newContext({viewport:{width:1920,height:1080},deviceScaleFactor:2}); const p=await ctx.newPage();
  await p.goto('http://localhost:8765/studio'); await p.waitForTimeout(1500);
  const idx = await p.$eval('#examplesel', (s,ex)=>[...s.options].find(o=>o.textContent.trim()===ex).value, ex);
  await p.selectOption('#examplesel', idx); await p.waitForTimeout(6000);
  await p.screenshot({path:`${o}/st_${ex}.png`});
  await p.click('#tabpcb'); await p.waitForTimeout(1000);
  await p.click('#mkboard'); await p.waitForTimeout(4000); await p.screenshot({path:`${o}/st_${ex}_running.png`});
  const t0=Date.now();
  while(Date.now()-t0<1500000){ await p.waitForTimeout(10000); const st=await p.$eval('#pcbstat',e=>e.textContent); if(!/queued|running/.test(st)) {console.log('status',st);break;} }
  await p.waitForTimeout(4000); await p.screenshot({path:`${o}/st_${ex}_board.png`});
  await p.click('#sharebtn'); await p.waitForTimeout(2000); await p.screenshot({path:`${o}/st_${ex}_shared.png`});
  const url = await p.evaluate(()=>Object.values(S.shared||{})[0]); console.log('share', url);
  const q=await ctx.newPage(); await q.goto(url); await q.waitForTimeout(3000); await q.screenshot({path:`${o}/share_${ex}.png`});
  console.log('share h', await q.evaluate(()=>document.body.scrollHeight));
  await b.close();
})();
