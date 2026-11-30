// node render.js <name> <fps> : renders http://localhost:8800/src/<name>.html frame by frame into out/<name>/<name>.mp4
const { chromium } = require('playwright'); const { spawn } = require('child_process');
(async () => {
  const [name, fpsS='30', from='0', to=''] = process.argv.slice(2); const fps=+fpsS;
  const b = await chromium.launch({args:['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--ignore-gpu-blocklist']});
  const p = await b.newPage({viewport:{width:1920,height:1080}, deviceScaleFactor:1});
  p.on('console', m => { if (m.type()==='error') console.log('console:', m.text()); });
  p.on('pageerror', e => console.log('pageerror:', e.message));
  await p.goto(`http://localhost:8800/src/${name}.html`); await p.waitForFunction('window.READY===true', null, {timeout:120000});
  const total = await p.evaluate('window.TIMING.total'); const end = to ? +to : total;
  const out = `${__dirname}/out/${name}/${name}${from!=='0'||to?'_part':''}.video.mp4`;
  const ff = spawn('ffmpeg', ['-y','-loglevel','error','-f','image2pipe','-framerate',String(fps),'-i','-','-c:v','libx264','-preset','medium','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart',out], {stdio:['pipe','inherit','inherit']});
  const n0=Math.round(+from*fps), n1=Math.round(end*fps); const t0=Date.now();
  for (let i=n0;i<n1;i++){
    await p.evaluate(async t => { window.seek(t); if (window.afterSeek) await window.afterSeek(t); }, i/fps);
    const buf = await p.screenshot({type:'jpeg', quality:93});
    if (!ff.stdin.write(buf)) await new Promise(r=>ff.stdin.once('drain',r));
    if (i%150===0) console.log(`frame ${i}/${n1} ${((Date.now()-t0)/1000).toFixed(0)}s`);
  }
  ff.stdin.end(); await new Promise(r=>ff.on('close',r)); await b.close(); console.log('done', out);
})();
