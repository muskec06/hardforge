const { chromium } = require('playwright');
(async()=>{const [name,...ts]=process.argv.slice(2);
const b=await chromium.launch({args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--ignore-gpu-blocklist']});const p=await b.newPage({viewport:{width:1920,height:1080}});
p.on('pageerror',e=>console.log('pageerror',e.message));p.on('console',m=>{if(m.type()==='error')console.log('console',m.text())});
await p.goto(`http://localhost:8800/src/${name}.html`);await p.waitForFunction('window.READY===true',null,{timeout:120000});
for(const t of ts){await p.evaluate(t=>window.seek(t),+t);await p.screenshot({path:`${__dirname}/out/prev_${name}_${t}.jpg`,type:'jpeg',quality:70})}
await b.close()})();
