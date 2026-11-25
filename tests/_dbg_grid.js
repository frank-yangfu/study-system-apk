const fs=require("fs"),os=require("os"),path=require("path"),{spawn}=require("child_process");
const sleep=(m)=>new Promise(r=>setTimeout(r,m));
(async()=>{
 const p=fs.mkdtempSync(path.join(os.tmpdir(),"g3-"));
 const proc=spawn("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",["--headless=new","--disable-gpu","--no-first-run","--mute-audio","--remote-debugging-port=9452","--user-data-dir="+p,"about:blank"],{stdio:"ignore"});
 try{
  let tg;for(let i=0;i<40;i++){try{tg=await(await fetch("http://127.0.0.1:9452/json/list")).json();if(tg.length)break}catch(e){}await sleep(250)}
  const ws=new WebSocket((tg.find(t=>t.type==="page")||tg[0]).webSocketDebuggerUrl);
  await new Promise(r=>ws.onopen=r);
  let id=0;const pend=new Map();
  ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id&&pend.has(m.id)){const q=pend.get(m.id);pend.delete(m.id);m.error?q.rej(new Error(m.error.message)):q.res(m.result)}};
  const send=(me,pa)=>new Promise((res,rej)=>{const i=++id;pend.set(i,{res,rej});ws.send(JSON.stringify({id:i,method:me,params:pa||{}}));setTimeout(()=>{if(pend.has(i)){pend.delete(i);rej(new Error("timeout"))}},15000)});
  const ev=async x=>{const r=await send("Runtime.evaluate",{expression:x,returnByValue:true,awaitPromise:true});return r.exceptionDetails?("EXC "+(r.exceptionDetails.exception&&r.exceptionDetails.exception.description||r.exceptionDetails.text)):r.result.value};
  await send("Runtime.enable");await send("Page.enable");await send("Page.navigate",{url:"http://127.0.0.1:8765/"});await sleep(4000);
  console.log("typeof scope:",await ev("typeof scope"));
  console.log("typeof renderSubjectGrid:",await ev("typeof renderSubjectGrid"));
  console.log("call result:",await ev("(function(){try{renderSubjectGrid();return "ok"}catch(e){return "ERR "+e.message}})()"));
  console.log("cards after direct call:",await ev("document.querySelectorAll('#subjectGrid .subject-card').length"));
  console.log("grid html:",await ev("(document.querySelector('#subjectGrid')||{}).innerHTML||"NONE""));
 }finally{try{proc.kill()}catch(e){}await sleep(200);try{fs.rmSync(p,{recursive:true,force:true})}catch(e){}}
})();