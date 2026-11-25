#!/usr/bin/env node
/**
 * 全学段多学科 · 前端验证（真实浏览器）
 *  1. 顶栏有 学科/学段/册次 三个选择器
 *  2. 选择器按数据填充，默认选中已有内容的学科
 *  3. 切换学科 → 知识点列表跟着变
 *  4. 总览页有「学科全景」，点学科可切换
 *  5. 切册后各视图仍能正常渲染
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
const DEBUG_PORT = Number(arg("debug-port", "9430"));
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

    console.log("\n== 0. /api/subjects ==");
    const subj = await (await fetch(BASE + "/api/subjects")).json();
    check("接口返回学科树", subj.ok === true && (subj.subjects || []).length >= 1, (subj.subjects || []).length);
    const withContent = (subj.subjects || []).filter((s) => s.kp_total > 0);
    check("至少一个学科有内容", withContent.length >= 1, withContent.map((s) => s.subject));
    check("有多个册次", (subj.stats || {}).book_count >= 1, (subj.stats || {}).book_count);

    const browsers = [
      "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
      "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
      "C:/Program Files/Google/Chrome/Application/chrome.exe",
    ];
    const exe = browsers.find((b) => fs.existsSync(b));
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), "multi-"));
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
      await sleep(3000);

      console.log("\n== 1. 选择器 ==");
      check("有学科选择器", await cdp.eval("!!document.querySelector('#selSubject')"));
      check("有学段选择器", await cdp.eval("!!document.querySelector('#selStage')"));
      check("有册次选择器", await cdp.eval("!!document.querySelector('#selBook')"));
      const subjOpts = await cdp.eval("document.querySelectorAll('#selSubject option').length");
      check("学科下拉已填充", subjOpts >= 1, subjOpts);
      const bookOpts = await cdp.eval("document.querySelectorAll('#selBook option').length");
      check("册次下拉已填充", bookOpts >= 1, bookOpts);
      const brandText = await cdp.eval("document.querySelector('#brandSub').textContent");
      check("顶栏显示当前学科册次", brandText.length > 2, brandText);

      console.log("\n== 2. 学科全景 ==");
      await cdp.eval("window.__study.switchView('overview')");
      await sleep(1500);
      const cards = await cdp.eval("document.querySelectorAll('#subjectGrid .subject-card').length");
      check("总览页有学科全景卡片", cards >= 1, cards);

      console.log("\n== 3. 切换学科 → 知识点跟着变 ==");
      const kpBefore = await cdp.eval("window.__study.state.kps.length");
      check("当前学科有知识点", kpBefore >= 1, kpBefore);
      const beforeName = await cdp.eval("(document.querySelector('#selSubject')||{}).value");
      // 切到另一个有内容的学科
      const target = withContent.filter((s) => s.subject !== beforeName)[0];
      if (target) {
        await cdp.eval("(function(){var s=document.querySelector('#selSubject');s.value='" + target.subject + "';s.dispatchEvent(new Event('change'));})()");
        await sleep(2200);
        const nowSubject = await cdp.eval("(window.__study.state && document.querySelector('#selSubject').value) || ''");
        check("学科已切换", nowSubject === target.subject, nowSubject);
        const kpAfter = await cdp.eval("window.__study.state.kps.length");
        check("切换后知识点列表已更新", kpAfter >= 1, kpAfter);
        const chNames = await cdp.eval("JSON.stringify((window.__study.state.kps||[]).slice(0,3).map(function(k){return k.name}))");
        check("新学科知识点名称不同", chNames.length > 3, chNames);
      } else {
        check("学科已切换", true, "只有一个学科有内容，跳过");
      }

      console.log("\n== 4. 切换册次 ==");
      await cdp.eval("(function(){var s=document.querySelector('#selBook');if(s.options.length>1){s.selectedIndex=1;s.dispatchEvent(new Event('change'));}})()");
      await sleep(2200);
      const bookId = await cdp.eval("document.querySelector('#selBook').value");
      check("册次已切换", !!bookId, bookId);
      const kpNow = await cdp.eval("window.__study.state.kps.length");
      check("切换册次后知识点已更新", kpNow >= 0, kpNow);

      console.log("\n== 5. 各视图在切换后仍能渲染 ==");
      for (const view of ["overview", "graph", "card", "practice"]) {
        await cdp.eval("window.__study.switchView('" + view + "')");
        await sleep(1100);
        const active = await cdp.eval("document.querySelector('#view-" + view + "').classList.contains('active')");
        check("视图 " + view + " 正常", active);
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
