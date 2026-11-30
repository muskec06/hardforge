// node raster.js in.svg out.png width bg
const { chromium } = require('playwright'); const fs=require('fs');
(async()=>{const [i,o,w,bg='#f4f1ea']=process.argv.slice(2);const svg=fs.readFileSync(i,'utf8');
const m=/viewBox="([\d.\s-]+)"/.exec(svg);const [,,vw,vh]=m[1].trim().split(/\s+/).map(Number);const W=+w,H=Math.round(W*vh/vw);
const b=await chromium.launch();const p=await b.newPage({viewport:{width:W,height:H}});
await p.setContent(`<html><body style="margin:0;background:${bg}">${svg.replace(/<\?xml[^>]*>|<!DOCTYPE[^>]*>/g,'').replace(/width="[^"]*mm" height="[^"]*mm"/,`width="${W}" height="${H}"`)}</body></html>`);
await p.waitForTimeout(500);await p.screenshot({path:o});await b.close();console.log(o,W,H)})();
