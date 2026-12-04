// Deterministic timeline: window.seek(t) puts every scene in its state at time t (seconds).
const clamp=(x,a=0,b=1)=>Math.min(b,Math.max(a,x));
const E={out:x=>1-Math.pow(1-x,3),inout:x=>x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2,back:x=>{const c=1.4;return 1+(c+1)*Math.pow(x-1,3)+c*Math.pow(x-1,2)}};
const prog=(t,t0,d)=>clamp((t-t0)/d);
const lerp=(a,b,k)=>a+(b-a)*k;
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
// fade/slide an element in at t0 over d, optionally out at t1
function show(el,t,t0,d=.6,{y=30,x=0,s=0,t1=null,d1=.5}={}){
  if(!el)return; let k=E.out(prog(t,t0,d)); if(t1!=null) k*=1-E.inout(prog(t,t1,d1));
  el.style.opacity=k; el.style.transform=`translate(${x*(1-k)}px,${y*(1-k)}px) scale(${1-s*(1-k)})`;
}
const SCENES={}; // id -> {el, update(lt, dur, t)}
function scene(id,update){SCENES[id]={update};}
function caption(sc,lt){
  const c=$('#cap'); if(!sc.vo){c.style.opacity=0;return}
  const vo=sc.vo.replace(/E R C/g,'ERC').replace(/E M C/g,'EMC').replace(/ODB plus plus/g,'ODB++').replace(/IPC 2581/g,'IPC-2581').replace(/M C P/g,'MCP').replace(/D R C/g,'DRC').replace(/hardforge check/g,'hardforge check');
  const parts=vo.match(/[^.!?;:—]+[.!?;:—]*/g).map(s=>s.trim()).filter(Boolean);
  // group into caption chunks of <= ~90 chars
  const chunks=[];let cur='';for(const p of parts){if((cur+' '+p).length>95&&cur){chunks.push(cur);cur=p}else cur=(cur?cur+' ':'')+p}if(cur)chunks.push(cur);
  const total=chunks.reduce((a,s)=>a+s.length,0); let acc=0, k=(lt-sc.vo_start)/sc.vo_dur;
  if(k<0||k>1.02){c.style.opacity=0;return}
  for(const ch of chunks){acc+=ch.length/total; if(k<=acc+1e-6){c.textContent=ch;break}}
  c.style.opacity=1; const top=window.CAP_TOP&&window.CAP_TOP[sc.id]; c.style.bottom=top?'auto':'30px'; c.style.top=top?'40px':'auto';
}
window.seek=function(t){
  const T=window.TIMING;
  for(const sc of T.scenes){
    const el=document.getElementById(sc.id); if(!el)continue;
    const fadeIn=.45, fadeOut=.45, lt=t-sc.start, on=lt>=-fadeIn&&lt<sc.dur+fadeOut;
    el.style.visibility=on?'visible':'hidden';
    if(!on){el.style.opacity=0;continue}
    let o=1; if(lt<0) o=E.inout(clamp(1+lt/fadeIn)); else if(lt>sc.dur) o=1-E.inout(clamp((lt-sc.dur)/fadeOut));
    if(sc===T.scenes[0]&&lt<0)o=0;
    el.style.opacity=o;
    SCENES[sc.id]&&SCENES[sc.id].update(Math.max(-fadeIn,lt),sc.dur,t);
    if(lt>=0&&lt<sc.dur)caption(sc,lt);
  }
  const p=$('#prog'); if(p)p.style.width=(100*t/T.total)+'%';
  const g=$('.bggrid'); if(g)g.style.transform=`translate(${-(t*6)%48}px,${-(t*3)%48}px)`;
  if(window.onSeek)window.onSeek(t);
};
// type text progressively
function typeText(el,full,t,t0,cps=38){const n=Math.floor(clamp((t-t0)*cps,0,full.length));el.textContent=full.slice(0,n);return n>=full.length}
// count-up number
function count(el,v,t,t0,d=1.2,fmt=x=>Math.round(x)){el.textContent=fmt(v*E.out(prog(t,t0,d)))}
// cursor svg
const CURSOR='<svg viewBox="0 0 24 24"><path d="M3 2l7 19 2.6-7.9L21 10.6z" fill="#fff" stroke="#111" stroke-width="1.4" stroke-linejoin="round"/></svg>';
