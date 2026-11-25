const fs=require("fs"),path=require("path"),os=require("os"),{spawn}=require("child_process");
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),"g2-"));
  const proc=spawn("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",[
    "--headless=new","--disable-gpu","--no-first-run","--no-default-browser-check","--mute-audio",
    "--window-size=1440,900","--remote-debugging-port=9450","--user-data-dir="+profile,"about:blank"],{stdio:"ignore"});
  try{
    let tg=null;
    for(let i=0;i<60;i++){try{const r=await fetch("http://127.0.0.1:9450/json/list");tg=await r.json();if(tg.length)break;}catch(e){}await sleep(250);}
    const page=tg.find(t=>t.type==="page")||tg[0];
    const ws=new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res,rej)=>{ws.onopen=res;ws.onerror=rej;});
    let id=0;const pend=new Map();const errs=[];
    ws.onmessage=(ev)=>{const m=JSON.parse(ev.data);if(m.id&&pend.has(m.id)){const p=pend.get(m.id);pend.delete(m.id);m.error?p.rej(new Error(m.error.message)):p.res(m.result);}else if(m.method==="Runtime.exceptionThrown"){errs.push(m.params.exceptionDetails.text)}};
    const send=(me,pa)=>new Promise((res,rej)=>{const i=++id;pend.set(i,{res,rej});ws.send(JSON.stringify({id:i,method:me,params:pa||{}}));setTimeout(()=>{if(pend.has(i)){pend.delete(i);rej(new Error("to "+me));}},20000);});
    const ev=async(e)=>{const r=await send("Runtime.evaluate",{expression:e,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)return "EXC:"+(r.exceptionDetails.exception&&r.exceptionDetails.exception.description||r.exceptionDetails.text);return r.result.value;};
    await send("Page.enable");await send("Runtime.enable");
    await send("Page.navigate",{url:"http://127.0.0.1:8765/"});await sleep(4000);
    console.log("cards:",await ev("document.querySelectorAll('#subjectGrid .subject-card').length"));
    console.log("grid innerHTML len:",await ev("(document.querySelector('#subjectGrid')||{}).innerHTML?.length"));
    console.log("toast:",await ev("document.querySelector('#toast').textContent"));
    console.log("exc:",JSON.stringify(errs));
    console.log("statRow:",await ev("document.querySelectorAll('#statRow .stat').length"));
    console.log("weakTop:",await ev("document.querySelectorAll('#weakTop .row').length"));
  }finally{try{proc.kill();}catch(e){}await sleep(300);try{fs.rmSync(profile,{recursive:true,force:true});}catch(e){}}
})();