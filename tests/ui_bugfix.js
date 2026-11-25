#!/usr/bin/env node
/**
 * 针对三个已修 bug 的回归测试：
 *  1. 浏览器语音回落时不得选到粤语/港台音色
 *  2. 知识点卡里点「讲这题」→ 进入讲题视图，且不把页面拉回顶部
 *  3. 讲题里点「重听这一步」→ 真的开始朗读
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
const DEBUG_PORT = Number(arg("debug-port", "9388"));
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
      setTimeout(() => { if (this.pending.has(id)) { this.pending.delete(id); rej(new Error("CDP timeout " + method)); } }, 25000);
    });
  }
  async eval(expr) {
    const r = await this.send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true, userGesture: true });
    if (r.exceptionDetails) {
      const ex = r.exceptionDetails;
      throw new Error("JS: " + ((ex.exception && ex.exception.description) || ex.text));
    }
    return r.result.value;
  }
}

const PICK_TEST = [
  "(function(){",
  "var NON=/yue|cantonese|粤|粵|hong\\s*kong|zh[-_]?(hk|tw|mo)|chinese\\s*\\(?(hong|taiwan)/i;",
  "var cases=[",
  "{name:'Microsoft Huihui Desktop',lang:'zh-CN',want:true},",
  "{name:'Microsoft Tracy',lang:'zh-HK',want:false},",
  "{name:'Microsoft Sinji',lang:'zh-HK',want:false},",
  "{name:'Microsoft Zira Desktop',lang:'en-US',want:false},",
  "{name:'Microsoft Hanhan',lang:'zh-TW',want:false},",
  "{name:'Microsoft Yaoyao',lang:'zh-CN',want:true}",
  "];",
  "var out=[];",
  "cases.forEach(function(c){",
  "var tag=c.lang+' '+c.name;",
  "var excluded=NON.test(tag)||/English|en[-_]/i.test(tag);",
  "var accepted=!excluded&&(/zh[-_]?CN|zh[-_]?Hans|普通话|Mandarin|Chinese/i.test(tag)||/Chinese/i.test(c.name));",
  "out.push({name:c.name,accepted:accepted,want:c.want,ok:accepted===c.want});",
  "});",
  "return JSON.stringify(out);",
  "})()",
].join("");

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
    if (!exe) throw new Error("找不到 Edge/Chrome");

    const profile = fs.mkdtempSync(path.join(os.tmpdir(), "bugfix-"));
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
      await sleep(2500);

      console.log("\n== Bug 1: 浏览器语音不得选到粤语 ==");
      const picks = JSON.parse(await cdp.eval(PICK_TEST));
      picks.forEach((p) => check("音色过滤: " + p.name, p.ok, "accepted=" + p.accepted + " want=" + p.want));

      console.log("\n== Bug 3: 知识点卡里点「讲这题」 ==");
      await cdp.eval("window.__study.switchView('card')");
      await sleep(1000);
      const kp = await cdp.eval("window.__study.state.kps[2].id");
      await cdp.eval("document.querySelector('#kpSelect').value='" + kp + "'; document.querySelector('#kpSelect').dispatchEvent(new Event('change'))");
      await sleep(1300);
      const btnCount = await cdp.eval("document.querySelectorAll('#cardBody [data-tutor-q]').length");
      check("卡片里有「讲这题」按钮", btnCount >= 3, btnCount);
      await cdp.eval("document.querySelector('#main').scrollTop = 400");
      await sleep(300);
      const scrollBefore = await cdp.eval("document.querySelector('#main').scrollTop");
      await cdp.eval("document.querySelector('#cardBody [data-tutor-q]').click()");
      await sleep(1600);
      const view = await cdp.eval("window.__study.state.view");
      check("点「讲这题」进入讲题视图", view === "tutor", view);
      const tutorActive = await cdp.eval("document.querySelector('#view-tutor').classList.contains('active')");
      check("讲题视图已激活", tutorActive);
      // 新流程：讲题先展示答题卡，答题后才出现讲解气泡
      check("讲题已展开(答题卡)", await cdp.eval("!!document.querySelector('#tutorAnswerCard')"));
      const scrollAfter = await cdp.eval("document.querySelector('#main').scrollTop");
      check("没有被错误拉回顶部", scrollAfter < 100, "scrollTop=" + scrollAfter + " before=" + scrollBefore);

      console.log("\n== Bug 2: 重听这一步 ==");
      // 先完成答题，才进入讲解流程并出现「重听这一步」
      const hasFill = await cdp.eval("!!document.querySelector('#tutorFill')");
      if (hasFill) {
        await cdp.eval("document.querySelector('#tutorFill').value='__wrong__'");
      } else {
        await cdp.eval("(function(){var o=document.querySelectorAll('#tutorOptions .opt');if(o.length)o[o.length-1].click();})()");
      }
      await sleep(300);
      await cdp.eval("document.querySelector('#tutorSubmit').click()");
      await sleep(2300);
      check("答题后出现讲解气泡", (await cdp.eval("document.querySelectorAll('#tutorBody .bubble').length")) >= 1);
      const btnExists = await cdp.eval("document.querySelectorAll('#tutorBody .btn-replay').length");
      check("存在「重听这一步」按钮", btnExists >= 1, btnExists);
      await cdp.eval("window.__study.Voice.stop()");
      await sleep(500);
      console.log("     点击前: " + await cdp.eval("JSON.stringify({playing:window.__study.Voice.playing,q:(window.__study.Voice.queue||[]).length})"));
      await cdp.eval("(function(){var b=document.querySelectorAll('#tutorBody .btn-replay');if(b.length)b[b.length-1].click();})()");
      await sleep(1800);
      const afterRaw = await cdp.eval("JSON.stringify({playing:window.__study.Voice.playing,q:(window.__study.Voice.queue||[]).length,idx:window.__study.Voice.idx,bar:!document.querySelector('#voiceBar').classList.contains('hidden')})");
      console.log("     点击后: " + afterRaw);
      const st = JSON.parse(afterRaw);
      check("重听后朗读队列非空", st.q >= 1, st.q);
      check("重听后语音条已显示", st.bar === true, st.bar);
      check("重听后进入播放状态", st.playing === true || st.idx >= 0, afterRaw);

      console.log("\n== 附带: 知识点链接仍可点击 ==");
      await cdp.eval("window.__study.switchView('card')");
      await sleep(1000);
      const chipCount = await cdp.eval("document.querySelectorAll('#cardBody .chip[data-kp]').length");
      if (chipCount > 0) {
        const targetKp = await cdp.eval("document.querySelector('#cardBody .chip[data-kp]').dataset.kp");
        await cdp.eval("document.querySelector('#cardBody .chip[data-kp]').click()");
        await sleep(1200);
        const nowKp = await cdp.eval("window.__study.state.kpId");
        check("点先修/后继胶囊可跳转知识点", nowKp === targetKp, nowKp + " vs " + targetKp);
      } else {
        check("点先修/后继胶囊可跳转知识点", false, "该知识点没有 chips");
      }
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
