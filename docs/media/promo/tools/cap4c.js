const { chromium } = require('playwright');
(async () => {
  const o=process.argv[2]; const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:2});
  await p.goto('http://localhost:8765/library'); await p.waitForTimeout(1500);
  const ids = await p.$$eval('[id]', e=>e.map(x=>x.id).filter(i=>/lm5164|buck/.test(i))); console.log(ids);
  await p.evaluate(()=>{const e=document.getElementById('buck_lm5164')||[...document.querySelectorAll('code,span,h3')].find(x=>x.textContent.trim()==='buck_lm5164'); (e.closest('section,article,div')||e).scrollIntoView({block:'start'}); window.scrollBy(0,-20)});
  await p.waitForTimeout(500); await p.screenshot({path:o+'/lib_buck.png'});
  await p.evaluate(()=>window.scrollBy(0,900)); await p.waitForTimeout(300); await p.screenshot({path:o+'/lib_buck2.png'});
  await p.fill('input', 'CAN'); await p.waitForTimeout(800); await p.evaluate(()=>window.scrollTo(0,0)); await p.screenshot({path:o+'/lib_filter.png'});
  const href = await p.$eval('a[href*="?req="]', a=>a.href); console.log(href);
  await p.goto(href); await p.waitForTimeout(1500); await p.screenshot({path:o+'/home_req.png'});
  await b.close();
})();
