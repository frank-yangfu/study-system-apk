const fs=require("fs"),path=require("path"),os=require("os"),{spawn}=require("child_process");
const ROOT=path.resolve(__dirname,"..");
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),"shotal-"));
  const proc=spawn("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",[
    "--headless=new","--disable-gpu","--no-first-run","--no-default-browser-check","--mute-audio",
    "--window-size=1440,900","--remote-debugging-port=9422","--user-data-dir="+profile,"about:blank"],{stdio:"ignore"});
  try{
    let tg=null;
    for(let i=0;i<60;i++){try{const r=await fetch("http://127.0.0.1:9422/json/list");tg=await r.json();if(tg.length)break;}catch(e){}await sleep(250);}
    const page=tg.find(t=>t.type==="page")||tg[0];
    const ws=new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res,rej)=>{ws.onopen=res;ws.onerror=rej;});
    let id=0;const pend=new Map();
    ws.onmessage=(ev)=>{const m=JSON.parse(ev.data);if(m.id&&pend.has(m.id)){const p=pend.get(m.id);pend.delete(m.id);m.error?p.rej(new Error(m.error.message)):p.res(m.result);}};
    const send=(me,pa)=>new Promise((res,rej)=>{const i=++id;pend.set(i,{res,rej});ws.send(JSON.stringify({id:i,method:me,params:pa||{}}));setTimeout(()=>{if(pend.has(i)){pend.delete(i);rej(new Error("to "+me));}},25000);});
    const ev=async(e)=>{const r=await send("Runtime.evaluate",{expression:e,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.text);return r.result.value;};
    const shot=async(f)=>{try{await ev("window.__study.Voice.stop()");}catch(e){}await sleep(280);const r=await send("Page.captureScreenshot",{format:"png"});fs.writeFileSync(f,Buffer.from(r.data,"base64"));};
    await send("Page.enable");await send("Runtime.enable");
    await send("Page.navigate",{url:"http://127.0.0.1:8765/"});await sleep(2600);
    await ev("window.__study.switchView('al')");await sleep(1200);
    await shot(path.join(ROOT,"tests/shots/26-al-empty.png"));
    await ev("document.querySelector('#btnAlStart').click()");await sleep(2400);
    await shot(path.join(ROOT,"tests/shots/27-al-started.png"));
    // 一次完整对话
    await ev("document.querySelector('#alInput').value='这题怎么做'");
    await ev("document.querySelector('#btnAlSend').click()");await sleep(2400);
    await ev("document.querySelector('#alInput').value='我还是不太懂'");
    await ev("document.querySelector('#btnAlSend').click()");await sleep(2400);
    await ev("document.querySelector('#alInput').value='我算出来是 2 个'");
    await ev("document.querySelector('#btnAlSend').click()");await sleep(2500);
    await shot(path.join(ROOT,"tests/shots/28-al-conversation.png"));
    console.log("done");
  }finally{try{proc.kill();}catch(e){}await sleep(300);try{fs.rmSync(profile,{recursive:true,force:true});}catch(e){}}
})();
