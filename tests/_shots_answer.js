const fs=require("fs"),path=require("path"),os=require("os"),{spawn}=require("child_process");
const ROOT=path.resolve(__dirname,"..");
const sleep=(ms)=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),"shotans-"));
  const proc=spawn("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",[
    "--headless=new","--disable-gpu","--no-first-run","--no-default-browser-check","--mute-audio",
    "--window-size=1440,900","--remote-debugging-port=9396","--user-data-dir="+profile,"about:blank"],{stdio:"ignore"});
  try{
    let tg=null;
    for(let i=0;i<60;i++){try{const r=await fetch("http://127.0.0.1:9396/json/list");tg=await r.json();if(tg.length)break;}catch(e){}await sleep(250);}
    const page=tg.find(t=>t.type==="page")||tg[0];
    const ws=new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((res,rej)=>{ws.onopen=res;ws.onerror=rej;});
    let id=0;const pend=new Map();
    ws.onmessage=(ev)=>{const m=JSON.parse(ev.data);if(m.id&&pend.has(m.id)){const p=pend.get(m.id);pend.delete(m.id);m.error?p.rej(new Error(m.error.message)):p.res(m.result);}};
    const send=(me,pa)=>new Promise((res,rej)=>{const i=++id;pend.set(i,{res,rej});ws.send(JSON.stringify({id:i,method:me,params:pa||{}}));setTimeout(()=>{if(pend.has(i)){pend.delete(i);rej(new Error("to "+me));}},25000);});
    const ev=async(e)=>{const r=await send("Runtime.evaluate",{expression:e,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw new Error(r.exceptionDetails.text);return r.result.value;};
    const shot=async(f)=>{try{await ev("(function(){try{window.__study.Voice.stop();document.querySelector('#voiceBar').classList.add('hidden');}catch(e){}return 1})()");}catch(e){}await sleep(250);const r=await send("Page.captureScreenshot",{format:"png"});fs.writeFileSync(f,Buffer.from(r.data,"base64"));};
    await send("Page.enable");await send("Runtime.enable");
    await send("Page.navigate",{url:"http://127.0.0.1:8765/"});await sleep(2500);
    // 1) 讲题答题卡
    await ev("window.__study.switchView('tutor')");await sleep(800);
    await ev("document.querySelector('#btnTutorStart').click()");await sleep(2000);
    await shot(path.join(ROOT,"tests/shots/19-tutor-answer.png"));
    // 2) 选中一个选项
    await ev("(function(){var o=document.querySelectorAll('#tutorOptions .opt');if(o.length)o[1].click();})()");await sleep(400);
    await shot(path.join(ROOT,"tests/shots/20-tutor-answer-selected.png"));
    // 3) 提交后反馈
    await ev("document.querySelector('#tutorSubmit').click()");await sleep(2300);
    await shot(path.join(ROOT,"tests/shots/21-tutor-graded.png"));
    // 4) 卡片页带「做这题」
    await ev("window.__study.switchView('card')");await sleep(900);
    const kp=await ev("window.__study.state.kps[2].id");
    await ev("document.querySelector('#kpSelect').value='"+kp+"';document.querySelector('#kpSelect').dispatchEvent(new Event('change'))");
    await sleep(1400);
    await ev("document.querySelector('#main').scrollTop=520");await sleep(400);
    await shot(path.join(ROOT,"tests/shots/22-card-with-buttons.png"));
    console.log("done");
  }finally{try{proc.kill();}catch(e){}await sleep(300);try{fs.rmSync(profile,{recursive:true,force:true});}catch(e){}}
})();
