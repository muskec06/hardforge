const { chromium } = require('playwright');
(async () => {
  const o=process.argv[2]; const b = await chromium.launch({args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader']}); const p = await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:2});
  await p.goto('http://localhost:8765/studio'); await p.waitForTimeout(1500);
  await p.click('#designs button[data-id="1c469d06ff9f46ec"]'); await p.waitForTimeout(4000);
  await p.click('#tabpcb'); await p.waitForTimeout(5000);
  await p.screenshot({path:o+'/st_board.png'});
  const btns = await p.$$eval('#pcbbody button, #pcbbody a, #downloads a', e=>e.map(x=>x.textContent.trim()).slice(0,40)); console.log(btns.join(' | '));
  await p.evaluate(()=>document.querySelector('#downloads').scrollIntoView()); await p.waitForTimeout(800);
  await p.screenshot({path:o+'/st_down.png'});
  await p.goto('http://localhost:8765/quality'); await p.waitForTimeout(2500); await p.screenshot({path:o+'/st_quality.png'});
  await b.close();
})();
