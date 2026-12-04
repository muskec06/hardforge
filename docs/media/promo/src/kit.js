// Shared helpers for v4–v6 (needs engine.js). Camera shots: {id, imgs:[{src,t0}], cam:[[t,x,y,w]],
// hl:[{t0,t1,r:[x,y,w,h],label,pos}], cur:[[t,x,y,click]]} over 1920×1080 screenshots (logical pixels).
function camT(cam,lt){if(lt<=cam[0][0])return cam[0].slice(1);const L=cam[cam.length-1];if(lt>=L[0])return L.slice(1);
 for(let i=0;i<cam.length-1;i++)if(lt>=cam[i][0]&&lt<=cam[i+1][0]){const a=cam[i],b=cam[i+1];const k=E.inout((lt-a[0])/Math.max(.001,b[0]-a[0]));return [lerp(a[1],b[1],k),lerp(a[2],b[2],k),lerp(a[3],b[3],k)]}}
function shotHTML(s){return `<div class="cam"><div class="layer">${s.imgs.map(i=>`<img src="../assets/${i.src}" data-t0="${i.t0||0}">`).join('')}</div>${(s.hl||[]).map(h=>`<div class="hl"></div><div class="lbl2">${h.label||''}</div>`).join('')}${(s.cur||[]).length?`<div class="ring"></div><div class="cursor">${CURSOR}</div>`:''}</div>`}
function shotScene(s){const root=document.getElementById(s.id);root.insertAdjacentHTML('afterbegin',shotHTML(s));
 const layer=root.querySelector('.layer');const imgs=[...layer.querySelectorAll('img')];const hls=[...root.querySelectorAll('.hl')],lbs=[...root.querySelectorAll('.lbl2')];
 return (lt)=>{const [x,y,w]=camT(s.cam,lt);const sc=1920/w;const T=(px,py)=>[(px-x)*sc,(py-y)*sc];
  layer.style.transform=`scale(${sc}) translate(${-x}px,${-y}px)`;
  imgs.forEach((im,i)=>{if(i>0)im.style.opacity=E.inout(prog(lt,+im.dataset.t0,.6))});
  (s.hl||[]).forEach((h,i)=>{const [a,b]=T(h.r[0],h.r[1]);const el=hls[i],lb=lbs[i];Object.assign(el.style,{left:a+'px',top:b+'px',width:h.r[2]*sc+'px',height:h.r[3]*sc+'px'});
   const k=E.out(prog(lt,h.t0,.45))*(1-E.inout(prog(lt,h.t1??99,.4)));el.style.opacity=k;lb.style.opacity=h.label?k:0;
   let lx=a, ly=b+h.r[3]*sc+16; if(h.pos==='above')ly=b-76; const lw=lb.offsetWidth; if(h.pos==='left'){lx=a-24-lw;ly=b+h.r[3]*sc/2-30} if(h.pos==='right'){lx=a+h.r[2]*sc+24;ly=b+h.r[3]*sc/2-30}
   lx=Math.max(30,Math.min(lx,1890-lw)); ly=Math.max(30,Math.min(ly,1000));
   Object.assign(lb.style,{left:lx+'px',top:ly+'px'});});
  if(s.cur&&s.cur.length){const c=root.querySelector('.cursor'),r=root.querySelector('.ring');const cs=s.cur;let px=cs[0][1],py=cs[0][2];
   for(let i=0;i<cs.length-1;i++){if(lt>=cs[i][0]&&lt<=cs[i+1][0]){const k=E.inout((lt-cs[i][0])/(cs[i+1][0]-cs[i][0]));px=lerp(cs[i][1],cs[i+1][1],k);py=lerp(cs[i][2],cs[i+1][2],k)}else if(lt>cs[i+1][0]){px=cs[i+1][1];py=cs[i+1][2]}}
   const [cx,cy]=T(px,py);Object.assign(c.style,{left:cx+'px',top:cy+'px'});c.style.opacity=prog(lt,cs[0][0]-.3,.3);
   let ro=0,rs=1;for(const q of cs)if(q[3]){const d=lt-q[0];if(d>=0&&d<.6){ro=1-d/.6;rs=.5+d*2}}Object.assign(r.style,{left:cx+'px',top:cy+'px',opacity:ro,transform:`scale(${rs})`});}
 }}
// Terminal lines revealed over time: lines = [[t0, html, cps?]] ; cps>0 types the text (plain), else the line pops in.
function termLines(el,lines,lt){let h='';for(const [t0,html,cps] of lines){if(lt<t0)break;
  if(cps){const txt=html.replace(/<[^>]+>/g,'');const n=Math.floor(clamp((lt-t0)*cps,0,txt.length));h+=n<txt.length?esc(txt.slice(0,n))+'<span class="p">▌</span>\n':html+'\n'}else h+=html+'\n'}
 el.innerHTML=h}
function esc(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
function term(title){return `<div class="bar"><i></i><i></i><i></i><span>${title}</span></div><div class="body"></div>`}
function waitImgs(){return Promise.all($$('img').map(i=>i.complete?0:new Promise(r=>{i.onload=i.onerror=r})))}
