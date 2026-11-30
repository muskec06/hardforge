const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({viewport:{width:1600,height:900}});
  await p.goto('http://localhost:8765/studio'); await p.waitForTimeout(1500);
  for (const ex of process.argv.slice(3)) {
    await p.selectOption('#examplesel', {label: ex}); await p.waitForTimeout(6000);
    await p.screenshot({path: `${process.argv[2]}/ex_${ex}.png`});
    await p.click('#tabpcb'); await p.waitForTimeout(800);
    await p.screenshot({path: `${process.argv[2]}/pcbtab_${ex}.png`});
    await p.click('#mkboard'); await p.waitForTimeout(3000);
    await p.screenshot({path: `${process.argv[2]}/job_${ex}.png`});
    await p.click('#tabsch');
  }
  await b.close();
})();
