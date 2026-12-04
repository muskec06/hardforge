const { chromium } = require('playwright');
(async () => {const b=await chromium.launch();const p=await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:2});
await p.goto(process.argv[2]);await p.waitForTimeout(2500);
await p.evaluate(()=>window.scrollTo(0,950));await p.waitForTimeout(500);await p.screenshot({path:process.argv[3]+'/share_board.png'});await b.close()})();
