#!/usr/bin/env node
/**
 * 知识点语音讲解回归测试：
 *  1. 知识点卡有「语音讲解」按钮与时长提示
 *  2. 点「语音讲解」→ 队列装填全部段落、语音条出现、进入播放
 *  3. 每个分区有「朗读本节」，每条有「朗读这一条」
 *  4. /api/lecture 讲解稿内容完整、无未转写符号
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
const DEBUG_PORT = Number(arg("debug-port", "9399"));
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

    console.log("\n== 0. /api/lecture 讲解稿 ==");
    const graph = await (await fetch(BASE + "/api/graph")).json();
    const kpId = graph.nodes[0].id;
    const lec = await (await fetch(BASE + "/api/lecture/" + encodeURIComponent(kpId))).json();
    check("接口返回讲解稿", lec.ok === true && (lec.sections || []).length >= 3, (lec.sections || []).length);
    check("讲解稿含开场与易混点", ["intro", "confusions"].every((k) => (lec.sections || []).some((s) => s.key === k)),
      (lec.sections || []).map((s) => s.key));
    check("讲解稿非空", (lec.sentence_count || 0) >= 8, lec.sentence_count);
    const allText = (lec.sections || []).map((s) => s.text).join("");
    // 不应残留未转写的数学符号
    const dirty = ["\u2260", "\u2265", "\u2264", "\u221a", "\u00b2", "\u00d7", "\u00f7"].filter((ch) => allText.indexOf(ch) >= 0);
    check("讲解稿无未转写符号", dirty.length === 0, dirty.join(","));
    check("讲解稿无『减减/加号』误读", !/减减|正负3|加 号/.test(allText), allText.slice(0, 60));

    const browsers = [
      "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
      "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
      "C:/Program Files/Google/Chrome/Application/chrome.exe",
    ];
    const exe = browsers.find((b) => fs.existsSync(b));
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), "lecture-"));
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

      console.log("\n== 1. 知识点卡上的语音入口 ==");
      await cdp.eval("window.__study.switchView('card')");
      await sleep(1000);
      await cdp.eval("document.querySelector('#kpSelect').value='" + kpId + "';document.querySelector('#kpSelect').dispatchEvent(new Event('change'))");
      await sleep(1500);
      check("有「语音讲解」按钮", await cdp.eval("!!document.querySelector('#btnLecturePlay')"));
      const prog = await cdp.eval("(document.querySelector('#lectureProgress')||{}).textContent||''");
      check("显示讲解时长提示", /句/.test(prog), prog);
      const secBtns = await cdp.eval("document.querySelectorAll('#cardBody .sec-speak').length");
      check("每个分区有「朗读本节」", secBtns >= 3, secBtns);
      const liBtns = await cdp.eval("document.querySelectorAll('#cardBody .li-speak').length");
      check("每条内容有单条朗读", liBtns >= 8, liBtns);

      console.log("\n== 2. 点「语音讲解」开始朗读 ==");
      await cdp.eval("window.__study.Voice.stop()");
      await sleep(400);
      await cdp.eval("document.querySelector('#btnLecturePlay').click()");
      await sleep(1600);
      const st = JSON.parse(await cdp.eval("JSON.stringify({q:(window.__study.Voice.queue||[]).length,playing:window.__study.Voice.playing,idx:window.__study.Voice.idx,bar:!document.querySelector('#voiceBar').classList.contains('hidden')})"));
      console.log("     播放状态: " + JSON.stringify(st));
      check("讲解队列已装填全部句子", st.q >= 8, st.q);
      check("语音条已出现", st.bar === true, st.bar);
      check("已进入播放状态", st.playing === true || st.idx >= 0, JSON.stringify(st));
      check("播放时「语音讲解」按钮禁用", await cdp.eval("document.querySelector('#btnLecturePlay').disabled"));
      check("播放时「暂停」可用", !(await cdp.eval("document.querySelector('#btnLecturePause').disabled")));

      console.log("\n== 3. 暂停 / 停止 ==");
      await cdp.eval("document.querySelector('#btnLecturePause').click()");
      await sleep(600);
      const paused = await cdp.eval("window.__study.Voice.paused");
      check("点暂停后进入暂停态", paused === true, String(paused));
      await cdp.eval("document.querySelector('#btnLectureStop').click()");
      await sleep(700);
      const stopped = JSON.parse(await cdp.eval("JSON.stringify({playing:window.__study.Voice.playing,q:(window.__study.Voice.queue||[]).length})"));
      check("点停止后队列清空", stopped.q === 0 && stopped.playing === false, JSON.stringify(stopped));
      check("停止后「语音讲解」按钮恢复", !(await cdp.eval("document.querySelector('#btnLecturePlay').disabled")));

      console.log("\n== 4. 分区朗读 ==");
      await cdp.eval("window.__study.Voice.stop()");
      await sleep(400);
      await cdp.eval("(function(){var b=document.querySelectorAll('#cardBody .sec-speak');if(b.length)b[0].click();})()");
      await sleep(1300);
      const secState = JSON.parse(await cdp.eval("JSON.stringify({q:(window.__study.Voice.queue||[]).length,playing:window.__study.Voice.playing})"));
      check("点「朗读本节」开始朗读该节", secState.q >= 2, JSON.stringify(secState));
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
