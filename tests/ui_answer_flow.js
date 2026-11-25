#!/usr/bin/env node
/**
 * 「先答题、再讲题」回归测试
 *  1. 讲题打开即进入 answer 阶段，展示可交互题目
 *  2. 答错 → 判分/正确答案/进入讲解
 *  3. 作答后允许查看完整解析
 *  4. 知识点卡「做这题」→ 单题练习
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
const DEBUG_PORT = Number(arg("debug-port", "9392"));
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
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), "ansflow-"));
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

      console.log("\n== 1. 讲题打开即进入答题 ==");
      await cdp.eval("window.__study.switchView('tutor')");
      await sleep(800);
      await cdp.eval("document.querySelector('#btnTutorStart').click()");
      await sleep(1900);
      const phase = await cdp.eval("((window.__study.state.tutor||{}).step||{}).phase || ''");
      check("讲题初始阶段是 answer", phase === "answer", phase);
      check("显示了答题卡", await cdp.eval("!!document.querySelector('#tutorAnswerCard')"));
      const optCount = await cdp.eval("document.querySelectorAll('#tutorOptions .opt').length");
      const fillExists = await cdp.eval("!!document.querySelector('#tutorFill')");
      check("可交互作答（选项或填空）", optCount >= 2 || fillExists, "opts=" + optCount + " fill=" + fillExists);
      const stemShown = await cdp.eval("(document.querySelector('#tutorAnswerCard .q-stem')||{}).textContent || ''");
      check("答题卡展示完整题干", stemShown.length > 12, stemShown.slice(0, 40));
      check("有「提交答案」按钮", await cdp.eval("!!document.querySelector('#tutorSubmit')"));

      console.log("\n== 2. 答完 → 判分 + 正确答案 + 进入讲解 ==");
      const fillExists2 = fillExists;
      if (fillExists2) {
        await cdp.eval("document.querySelector('#tutorFill').value='__wrong__'");
      } else {
        await cdp.eval("(function(){var o=document.querySelectorAll('#tutorOptions .opt');if(o.length)o[o.length-1].click();})()");
      }
      await sleep(300);
      await cdp.eval("document.querySelector('#tutorSubmit').click()");
      await sleep(2300);
      check("提交后显示判分结果", await cdp.eval("!!document.querySelector('#tutorGrade .verdict')"));
      const verdictText = await cdp.eval("(document.querySelector('#tutorGrade .verdict')||{}).textContent || ''");
      check("判分含对错信息", /答对|答错/.test(verdictText), verdictText.slice(0, 40));
      const phaseAfter = await cdp.eval("((window.__study.state.tutor||{}).step||{}).phase || ''");
      check("答完后进入讲解流程", phaseAfter !== "answer", phaseAfter);
      const bubble = await cdp.eval("document.querySelectorAll('#tutorBody .bubble').length");
      check("出现 AI 讲解气泡", bubble >= 1, bubble);

      console.log("\n== 3. 作答后可看完整解析 ==");
      const canReveal = await cdp.eval("!!((window.__study.state.tutor||{}).step||{}).can_reveal");
      check("作答后允许看完整解析", canReveal === true, String(canReveal));
      const expected = await cdp.eval("JSON.stringify(((window.__study.state.tutor||{}).step||{}).expected||[])");
      check("返回正确答案", JSON.parse(expected).length >= 1, expected);
      await cdp.eval("(function(){var all=Array.prototype.slice.call(document.querySelectorAll('#tutorChoices .choice'));var rv=all.filter(function(x){return /完整解析/.test(x.textContent)})[0];if(rv)rv.click();})()");
      await sleep(1900);
      const revealed = await cdp.eval("document.querySelectorAll('#tutorStage .steps li').length");
      check("点「看完整解析」展示分步解析", revealed >= 2, revealed);

      console.log("\n== 4. 知识点卡「做这题」 ==");
      await cdp.eval("window.__study.switchView('card')");
      await sleep(1000);
      const kp = await cdp.eval("window.__study.state.kps[1].id");
      await cdp.eval("document.querySelector('#kpSelect').value='" + kp + "';document.querySelector('#kpSelect').dispatchEvent(new Event('change'))");
      await sleep(1400);
      const doBtns = await cdp.eval("document.querySelectorAll('#cardBody [data-practice-q]').length");
      check("卡片每题有「做这题」按钮", doBtns >= 3, doBtns);
      await cdp.eval("document.querySelector('#cardBody [data-practice-q]').click()");
      await sleep(1900);
      check("点「做这题」进入练习视图", (await cdp.eval("window.__study.state.view")) === "practice");
      check("单题练习已出题", await cdp.eval("!!document.querySelector('#practiceBody .q-stem')"));
      const paperLen = await cdp.eval("((window.__study.state.paper||{}).questions||[]).length");
      check("单题练习只含 1 题", paperLen === 1, paperLen);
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
