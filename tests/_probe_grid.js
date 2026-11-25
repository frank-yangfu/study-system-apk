const fs=require("fs"),path=require("path"),os=require("os"),{spawn}=require("child_process");
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),"probe2-"));
  const proc=spawn("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",[
    "--headless=new","--disable-gpu","--no-first-run","--no-default-browser-check","--mute-audio",
    "--window-size=1440,900","--remote-debugging-port=9445","--user-data-dir="+profile,"about:blank"],{stdio:"ignore"});
  try{
    let tg=null;
    for(let i=0;i<60;i++){try{const r=await fetch("http://127.0.0.1:9445/json/list");tg=await r.json();if(tg.length)break;}catch(e){}await sleep(250);}
    const page=tg.find(t=>t.type==="page")||tg[0];
    const ws=new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res,rej)=>{ws.onopen=res;ws.onerror=rej;});
    let id=0;const pend=new Map();
    ws.onmessage=(ev)=>{const m=JSON.parse(ev.data);if(m.id&&pend.has(m.id)){const p=pend.get(m.id);pend.delete(m.id);m.error?p.rej(new Error(m.error.message)):p.res(m.result);}};
    const send=(me,pa)=>new Promise((res,rej)=>{const i=++id;pend.set(i,{res,rej});ws.send(JSON.stringify({id:i,method:me,params:pa||{}}));setTimeout(()=>{if(pend.has(i)){pend.delete(i);rej(new Error("to "+me));}},20000);});
    const ev=async(e)=>{const r=await send("Runtime.evaluate",{expression:e,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)return "EXC:"+(r.exceptionDetails.exception&&r.exceptionDetails.exception.description||r.exceptionDetails.text);return r.result.value;};
    await send("Page.enable");await send("Runtime.enable");
    await send("Page.navigate",{url:"http://127.0.0.1:8765/"});await sleep(3500);
    console.log("API 直连:",await ev("fetch('/api/subjects').then(r=>r.json()).then(d=>'subjects='+d.subjects.length).catch(e=>'ERR '+e.message)"));
    console.log("renderSubjectGrid 类型:",await ev("typeof renderSubjectGrid"));
    console.log("loadSubjects 类型:",await ev("typeof loadSubjects"));
    console.log("scope 类型:",await ev("typeof scope"));
    console.log("手动调 loadSubjects:",await ev("loadSubjects().then(()=>'subjects='+scope.subjects.length).catch(e=>'ERR '+e.message)"));
    console.log("手动调 renderSubjectGrid:",await ev("(function(){try{renderSubjectGrid();return 'cards='+document.querySelectorAll('#subjectGrid .subject-card').length}catch(e){return 'ERR '+e.message}})()"));
  }finally{try{proc.kill();}catch(e){}await sleep(300);try{fs.rmSync(profile,{recursive:true,force:true});}catch(e){}}
})();
