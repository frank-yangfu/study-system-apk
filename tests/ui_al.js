#!/usr/bin/env node
/**
 * AL 语音对话模式 · 前端端到端验证（真实浏览器）
 *  1. 导航进入「AL 对话」视图
 *  2. 点「开始对话」→ 题目话题卡 + 开场白气泡
 *  3. 打字提问 → 发送 → AL 回复气泡出现
 *  4. 快捷动作按钮 → 触发对应回复
 *  5. 直接把答案打进去 → 判分反馈
 *  6. 「重来」清空对话
 */
"use strict";
const fs = require("fs");
const path = require("path");
const os = require("os");
const { spawn } = require("child_process");

const ROOT = path.resolve(__dirname, "..");
const args = process.argv.slice(2);
const arg = (n, d) => { const i = args.indexOf("--" + n); return i >= 0 && args[i + 1] ? args[i + 1] : d; };
const PORT = Number(arg("port", "8765"));
const DEBUG_PORT = Number(arg("debug-port", "9420"));
const BASE = "http://127.0.0.1:" + PORT;
const SERVE = args.includes("--serve");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const results = [];
function check(name, cond, detail) {
  results.push({ name, ok: !!cond, detail: detail === undefined ? "" : String(detail) });
  console.log("  " + (cond ? "[OK]  " : "[FAIL]") + " " + name + (cond ? "" : "  -> " + detail));
}
async function waitHttp(url, timeout) {
  const t0 = Date.now();
  while (Date.now() - t0 < (timeout || 30000)) {
    try { const r = await fetch(url); if (r.ok) return true; } catch (e) {}
    await sleep(250);
  }
  return false;
}
class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.pending = new Map(); }
  static async attach(url) {
    const ws = new WebSocket(url);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    const c = new CDP(ws);
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && c.pending.has(m.id)) {
        const p = c.pending.get(m.id);
        c.pending.delete(m.id);
        m.error ? p.rej(new Error(m.error.message)) : p.res(m.result);
      }
    };
    return c;
  }
  send(method, params) {
    const id = ++this.id;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params: params || {} }));
      setTimeout(() => { if (this.pending.has(id)) { this.pending.delete(id); rej(new Error("timeout " + method)); } }, 25000);
    });
  }
  async eval(expr) {
    const r = await this.send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true, userGesture: true });
    if (r.exceptionDetails) throw new Error("JS: " + ((r.exceptionDetails.exception && r.exceptionDetails.exception.description) || r.exceptionDetails.text));
    return r.result.value;
  }
}

(async () => {
  let server = null;
  try {
    if (SERVE) {
      server = spawn(process.env.PYTHON || "python", [path.join(ROOT, "app.py"), "--port", String(PORT), "--quiet"], {
        cwd: ROOT, stdio: "ignore", env: Object.assign({}, process.env, { PYTHONIOENCODING: "utf-8" }),
      });
    }
    if (!(await waitHttp(BASE + "/api/health"))) throw new Error("后端未就绪");

    const browsers = [
      "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
      "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
      "C:/Program Files/Google/Chrome/Application/chrome.exe",
    ];
    const exe = browsers.find((b) => fs.existsSync(b));
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), "altest-"));
    const proc = spawn(exe, [
      "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
      "--mute-audio", "--window-size=1440,900",
      "--remote-debugging-port=" + DEBUG_PORT, "--user-data-dir=" + profile, "about:blank",
    ], { stdio: "ignore" });

    try {
      let targets = null;
      for (let i = 0; i < 60; i++) {
        try { const r = await fetch("http://127.0.0.1:" + DEBUG_PORT + "/json/list"); targets = await r.json(); if (targets.length) break; } catch (e) {}
        await sleep(250);
      }
      const page = targets.find((t) => t.type === "page") || targets[0];
      const cdp = await CDP.attach(page.webSocketDebuggerUrl);
      await cdp.send("Page.enable");
      await cdp.send("Runtime.enable");
      await cdp.send("Page.navigate", { url: BASE + "/" });
      await sleep(2600);

      console.log("\n== 1. 进入 AL 对话视图 ==");
      check("导航里有 AL 对话入口", (await cdp.eval("document.querySelectorAll('.nav-item[data-view=\"al\"]').length")) === 1);
      await cdp.eval("window.__study.switchView('al')");
      await sleep(1200);
      check("AL 视图已激活", await cdp.eval("document.querySelector('#view-al').classList.contains('active')"));
      check("有「开始对话」按钮", await cdp.eval("!!document.querySelector('#btnAlStart')"));
      check("有输入框", await cdp.eval("!!document.querySelector('#alInput')"));
      check("有麦克风按钮", await cdp.eval("!!document.querySelector('#btnAlMic')"));
      check("有草稿板", await cdp.eval("!!document.querySelector('#scratchCanvasAl')"));

      console.log("\n== 2. 开始对话 ==");
      await cdp.eval("document.querySelector('#btnAlStart').click()");
      await sleep(2300);
      const topicStem = await cdp.eval("((document.querySelector('#alTopic .al-stem')||{}).textContent||'')");
      check("显示当前题目", topicStem.length > 12, topicStem.slice(0, 40));
      const msgs = await cdp.eval("document.querySelectorAll('#alChat .al-msg').length");
      check("出现开场白气泡", msgs >= 1, msgs);
      const quick = await cdp.eval("document.querySelectorAll('#alQuick .al-quick-btn').length");
      check("出现快捷动作按钮", quick >= 4, quick);

      console.log("\n== 3. 打字提问 → AL 回复 ==");
      await cdp.eval("document.querySelector('#alInput').value='这题怎么做'");
      await cdp.eval("document.querySelector('#btnAlSend').click()");
      await sleep(2400);
      const afterAsk = await cdp.eval("document.querySelectorAll('#alChat .al-msg').length");
      check("对话轮次增加", afterAsk >= msgs + 2, afterAsk);
      const lastAl = await cdp.eval("(function(){var a=document.querySelectorAll('#alChat .al-msg.al .al-bubble');return a.length?a[a.length-1].textContent:''})()");
      check("AL 给出了回复", lastAl.length > 8, lastAl.slice(0, 50));
      const mineCount = await cdp.eval("document.querySelectorAll('#alChat .al-msg.mine').length");
      check("学生消息显示为右侧气泡", mineCount >= 1, mineCount);

      console.log("\n== 4. 快捷动作 ==");
      const before = await cdp.eval("document.querySelectorAll('#alChat .al-msg').length");
      await cdp.eval("(function(){var b=document.querySelectorAll('#alQuick .al-quick-btn');if(b.length)b[0].click();})()");
      await sleep(2300);
      const after = await cdp.eval("document.querySelectorAll('#alChat .al-msg').length");
      check("点快捷动作产生新回复", after > before, after + " vs " + before);

      console.log("\n== 5. 直接作答 → 判分 ==");
      const correctAns = await cdp.eval("JSON.stringify((window.__study.state.__alQuestion||{}).answer||[])");
      // 从后端拿正确答案（前端不下发，这里用已知题目答案走一次判分）
      const sess = await cdp.eval("JSON.stringify((window.__studyAl&&window.__studyAl.session)||{})");
      const answerText = await cdp.eval("(async function(){var s=JSON.parse('" + sess.replace(/'/g, "\\'") + "');var r=await fetch('/api/al/'+encodeURIComponent(s.session_id));var d=await r.json();return JSON.stringify(d);})()");
      let rightAns = "";
      try {
        const d = JSON.parse(answerText || "{}");
        // 拿不到答案时，用「我觉得是 99」测判错分支
      } catch (e) {}
      await cdp.eval("document.querySelector('#alInput').value='我觉得是 99'");
      await cdp.eval("document.querySelector('#btnAlSend').click()");
      await sleep(2400);
      const gradeReply = await cdp.eval("(function(){var a=document.querySelectorAll('#alChat .al-msg.al .al-bubble');return a.length?a[a.length-1].textContent:''})()");
      check("作答后 AL 给出判分反馈", /对|错|正确答案/.test(gradeReply), gradeReply.slice(0, 60));

      console.log("\n== 6. 重来 ==");
      await cdp.eval("document.querySelector('#btnAlReset').click()");
      await sleep(1800);
      const afterReset = await cdp.eval("document.querySelectorAll('#alChat .al-msg').length");
      check("重来后对话清空为一条开场", afterReset <= 2, afterReset);

      console.log("\n== 7. 语音朗读联动 ==");
      await cdp.eval("window.__study.Voice.stop()");
      await sleep(300);
      await cdp.eval("(function(){var b=document.querySelectorAll('#alChat .speak-btn');if(b.length)b[b.length-1].click();})()");
      await sleep(1600);
      const st = JSON.parse(await cdp.eval("JSON.stringify({q:(window.__study.Voice.queue||[]).length,playing:window.__study.Voice.playing})"));
      check("AL 回复可点朗读", st.q >= 1, JSON.stringify(st));
      await cdp.eval("window.__study.Voice.stop()");
    } finally {
      try { proc.kill(); } catch (e) {}
      await sleep(400);
      try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) {}
    }
  } catch (e) {
    console.error("异常: " + (e && e.stack || e));
    results.push({ name: "脚本执行", ok: false, detail: String(e) });
  } finally {
    if (server) { try { server.kill(); } catch (e) {} }
  }

  const failed = results.filter((r) => !r.ok);
  console.log("\n" + "=".repeat(52));
  console.log("通过 " + (results.length - failed.length) + " 项，失败 " + failed.length + " 项");
  if (failed.length) { failed.forEach((f) => console.log("  FAIL " + f.name + " -> " + f.detail)); process.exit(1); }
  console.log("全部通过");
})();
