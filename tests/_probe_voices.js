const fs=require("fs"),path=require("path"),os=require("os"),{spawn}=require("child_process");
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),"vp-"));
  const proc=spawn("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",[
    "--headless=new","--disable-gpu","--no-first-run","--no-default-browser-check","--mute-audio",
    "--remote-debugging-port=9361","--user-data-dir="+profile,"about:blank"],{stdio:"ignore"});
  try{
    let targets=null;
    for(let i=0;i<60;i++){try{const r=await fetch("http://127.0.0.1:9361/json/list");targets=await r.json();if(targets&&targets.length)break;}catch(e){}await sleep(250);}
    const page=targets.find(t=>t.type==="page")||targets[0];
    const ws=new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res,rej)=>{ws.onopen=res;ws.onerror=rej;});
    let id=0;const pend=new Map();
    ws.onmessage=(ev)=>{const m=JSON.parse(ev.data);if(m.id&&pend.has(m.id)){const{res,rej}=pend.get(m.id);pend.delete(m.id);m.error?rej(new Error(m.error.message)):res(m.result);}};
    const send=(method,params)=>new Promise((res,rej)=>{const i=++id;pend.set(i,{res,rej});ws.send(JSON.stringify({id:i,method,params:params||{}}));setTimeout(()=>{if(pend.has(i)){pend.delete(i);rej(new Error("timeout "+method));}},20000);});
    const ev=async(expr)=>{const r=await send("Runtime.evaluate",{expression:expr,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.text);return r.result.value;};
    await send("Page.enable");await send("Runtime.enable");
    await send("Page.navigate",{url:"http://127.0.0.1:8765/"});
    await sleep(2500);
    const voices=await ev("JSON.stringify(window.speechSynthesis.getVoices().map(v=>({name:v.name,lang:v.lang,local:v.localService,default:v.default})))");
    console.log("VOICES:",voices);
    const ua=await ev("navigator.userAgent");
    console.log("UA:",ua);
    const online=await ev("navigator.onLine");
    console.log("ONLINE:",online);
  }finally{try{proc.kill();}catch(e){}await sleep(300);try{fs.rmSync(profile,{recursive:true,force:true});}catch(e){}}
})();
