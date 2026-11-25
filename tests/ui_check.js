#!/usr/bin/env node
/**
 * 前端真实渲染自测：启动 headless Edge/Chrome，通过 CDP 驱动页面，
 * 逐个视图检查 DOM 是否渲染、有无控制台报错，并截图。
 *
 * 用法：node tests/ui_check.js [--port 8765] [--out tests/shots]
 * 前提：服务已在 8765 端口运行（python app.py），或由本脚本用 --serve 启动。
 */
"use strict";
const fs = require("fs");
const path = require("path");
const os = require("os");
const { spawn } = require("child_process");

const ROOT = path.resolve(__dirname, "..");
const args = process.argv.slice(2);
function arg(name, def) {
  const i = args.indexOf("--" + name);
  return i >= 0 && args[i + 1] ? args[i + 1] : def;
}
const PORT = Number(arg("port", "8765"));
const OUT = path.resolve(ROOT, arg("out", "tests/shots"));
const SERVE = args.includes("--serve");
const BASE = "http://127.0.0.1:" + PORT;
const DEBUG_PORT = Number(arg("debug-port", "9333"));

const BROWSERS = [
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
];
function findBrowser() {
  for (const b of BROWSERS) if (fs.existsSync(b)) return b;
  return null;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const results = [];
function check(name, cond, detail) {
  results.push({ name, ok: !!cond, detail: detail === undefined ? "" : String(detail) });
  console.log("  " + (cond ? "[OK]  " : "[FAIL]") + " " + name + (cond ? "" : "  → " + detail));
}

async function waitHttp(url, timeout = 30000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    try {
      const r = await fetch(url);
      if (r.ok) return true;
    } catch (e) { /* retry */ }
    await sleep(250);
  }
  return false;
}

class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.pending = new Map(); this.events = []; }
  static async attach(wsUrl) {
    const ws = new WebSocket(wsUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    const c = new CDP(ws);
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && c.pending.has(msg.id)) {
        const { res, rej } = c.pending.get(msg.id);
        c.pending.delete(msg.id);
        msg.error ? rej(new Error(msg.error.message)) : res(msg.result);
      } else if (msg.method) {
        c.events.push(msg);
      }
    };
    return c;
  }
  send(method, params) {
    const id = ++this.id;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params: params || {} }));
      setTimeout(() => { if (this.pending.has(id)) { this.pending.delete(id); rej(new Error("CDP timeout: " + method)); } }, 30000);
    });
  }
  async eval(expr) {
    const r = await this.send("Runtime.evaluate", {
      expression: expr, returnByValue: true, awaitPromise: true, userGesture: true,
    });
    if (r.exceptionDetails) throw new Error("JS 异常: " + (r.exceptionDetails.exception && r.exceptionDetails.exception.description || r.exceptionDetails.text));
    return r.result.value;
  }
  async shot(file) {
    const r = await this.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
    fs.writeFileSync(file, Buffer.from(r.data, "base64"));
  }
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  let server = null;
  try {
    if (SERVE) {
      console.log("启动服务 python app.py --port " + PORT);
      server = spawn(process.env.PYTHON || "python", [path.join(ROOT, "app.py"), "--port", String(PORT), "--quiet"], {
        cwd: ROOT, stdio: "ignore", env: { ...process.env, PYTHONIOENCODING: "utf-8" },
      });
    }
    if (!(await waitHttp(BASE + "/api/health"))) throw new Error("后端未就绪：" + BASE);

    const browserPath = findBrowser();
    if (!browserPath) throw new Error("找不到 Edge/Chrome");
    console.log("浏览器：" + browserPath);
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), "studyshot-"));
    const proc = spawn(browserPath, [
      "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
      "--no-default-browser-check", "--disable-extensions", "--mute-audio",
      "--window-size=1440,900",
      "--remote-debugging-port=" + DEBUG_PORT,
      "--user-data-dir=" + profile,
      "about:blank",
    ], { stdio: "ignore" });

    try {
      let targets = null;
      for (let i = 0; i < 60; i++) {
        try {
          const r = await fetch("http://127.0.0.1:" + DEBUG_PORT + "/json/list");
          targets = await r.json();
          if (targets && targets.length) break;
        } catch (e) { /* retry */ }
        await sleep(250);
      }
      if (!targets || !targets.length) throw new Error("浏览器调试端口未就绪");
      const page = targets.find((t) => t.type === "page") || targets[0];
      const cdp = await CDP.attach(page.webSocketDebuggerUrl);
      // 截图前停掉朗读，避免语音条遮挡内容（带超时保护，绝不阻塞主流程）
      const withTimeout = (p, ms, tag) => Promise.race([
        p, new Promise((res) => setTimeout(() => res("timeout:" + tag), ms)),
      ]);
      const shotClean = async (file) => {
        await withTimeout(cdp.eval("(function(){try{window.__study.Voice.stop();document.querySelector('#voiceBar').classList.add('hidden');}catch(e){}return 1;})()"), 5000, "stopvoice");
        await sleep(250);
        await cdp.shot(file);
      };

      const consoleErrors = [];
      cdp.ws.addEventListener("message", (ev) => {
        try {
          const m = JSON.parse(ev.data);
          if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") {
            consoleErrors.push((m.params.args || []).map((a) => a.value || a.description || "").join(" "));
          }
          if (m.method === "Runtime.exceptionThrown") {
            const d = m.params.exceptionDetails;
            consoleErrors.push("未捕获异常: " + (d.exception && d.exception.description || d.text));
          }
        } catch (e) { /* ignore */ }
      });
      await cdp.send("Page.enable");
      await cdp.send("Runtime.enable");
      await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

      console.log("\n打开首页 " + BASE);
      await cdp.send("Page.navigate", { url: BASE + "/" });
      await sleep(1800);

      const title = await cdp.eval("document.title");
      check("页面标题正确", /学习系统/.test(title), title);
      check("无控制台错误（首屏）", consoleErrors.length === 0, consoleErrors.join(" | "));

      const health = await cdp.eval("document.querySelector('#healthPill').textContent");
      check("顶栏显示已连接", /已连接/.test(health || ""), health);

      const views = [
        ["overview", "总览", "#statRow .stat", "shots/01-overview.png"],
        ["graph", "知识图谱", "#graphSvg .gnode", "shots/02-graph.png"],
        ["card", "知识点卡", "#cardBody .card", "shots/03-card.png"],
        ["practice", "练习测评", "#practiceBody", "shots/04-practice.png"],
        ["tutor", "引导讲题", "#tutorBody", "shots/05-tutor.png"],
        ["mistakes", "错题本", "#mistakesBody", "shots/06-mistakes.png"],
        ["plan", "学习计划", "#planBody", "shots/07-plan.png"],
        ["export", "导出", "#exportsList", "shots/08-export.png"],
      ];
      for (const [view, name, sel, file] of views) {
        await cdp.eval("window.__study.switchView('" + view + "')");
        await sleep(1100);
        const n = await cdp.eval("document.querySelectorAll('" + sel + "').length");
        const active = await cdp.eval("document.querySelector('#view-" + view + "').classList.contains('active')");
        check("视图「" + name + "」已激活", active);
        check("视图「" + name + "」有内容", n > 0, "选择器 " + sel + " 命中 " + n);
        if (view === "graph") {
          const nodes = await cdp.eval("document.querySelectorAll('#graphSvg .gnode').length");
          check("图谱节点渲染", nodes >= 20, nodes);
        }
        await shotClean(path.join(OUT, file.split("/").pop()));
      }

      console.log("\n交互自测：练习作答");
      await cdp.eval("window.__study.switchView('practice')");
      await sleep(500);
      await cdp.eval("document.querySelector('#practiceMode').value='chapter'; document.querySelector('#practiceMode').dispatchEvent(new Event('change'));");
      await sleep(300);
      await cdp.eval("document.querySelector('#btnStartPractice').click()");
      await sleep(1200);
      const hasQ = await cdp.eval("!!document.querySelector('#practiceBody .q-stem')");
      check("章测出题成功", hasQ);
      await cdp.eval("(function(){var o=document.querySelectorAll('#optionList .opt'); if(o.length) o[0].click(); var f=document.querySelector('#fillInput'); if(f) f.value='-4'; document.querySelector('#btnSubmit').click();})()");
      await sleep(1500);
      const feedback = await cdp.eval("!!document.querySelector('#feedback .verdict')");
      check("提交后有判分反馈", feedback);
      const steps = await cdp.eval("document.querySelectorAll('#feedback .steps li').length");
      check("反馈含分步解析", steps >= 2, steps);
      await shotClean(path.join(OUT, "09-practice-feedback.png"));

      console.log("\n交互自测：引导讲题");
      await cdp.eval("window.__study.switchView('tutor')");
      await sleep(600);
      await cdp.eval("document.querySelector('#btnTutorStart').click()");
      await sleep(1500);
      // 新流程：讲题第一步是「先自己做一遍」的答题卡（answer 阶段）
      const answerCard = await cdp.eval("!!document.querySelector('#tutorAnswerCard')");
      check("讲题答题卡渲染", answerCard);
      const tutorStem = await cdp.eval("(document.querySelector('#tutorAnswerCard .q-stem')||{}).textContent || ''");
      check("讲题给出题目内容", (tutorStem || "").length > 4, tutorStem);
      // 作答后应进入讲解气泡
      await cdp.eval("(function(){var o=document.querySelector('#tutorAnswerCard .options .opt'); if(o) o.click(); var f=document.querySelector('#tutorAnswerCard .fill-input'); if(f) f.value='-4'; var b=document.querySelector('#tutorAnswerCard .btn.primary'); if(b) b.click();})()");
      await sleep(1800);
      const bubbles = await cdp.eval("document.querySelectorAll('#tutorBody .bubble').length");
      check("讲题推进到讲解气泡", bubbles >= 1, bubbles);
      await shotClean(path.join(OUT, "10-tutor-step.png"));

      console.log("\n交互自测：知识点卡与草稿板");
      const kpId = await cdp.eval("window.__study.state.kps[2].id");
      await cdp.eval("window.__study.switchView('card')");
      await sleep(400);
      await cdp.eval("document.querySelector('#kpSelect').value='" + kpId + "'; document.querySelector('#kpSelect').dispatchEvent(new Event('change'))");
      await sleep(1200);
      const cardName = await cdp.eval("(document.querySelector('#cardBody h2')||{}).textContent || ''");
      check("知识点卡显示对应名称", cardName.length > 2, cardName);
      const preLinks = await cdp.eval("document.querySelectorAll('#cardBody .chip').length");
      check("知识点卡含先修/后继链接", preLinks >= 1, preLinks);
      const cardOk = await cdp.eval("document.querySelectorAll('#cardBody .card-sec').length");
      check("知识点卡分区渲染", cardOk >= 4, cardOk);
      const canvasOk = await cdp.eval("(function(){var c=document.querySelector('#scratchCanvasCard'); return c && c.width>100;})()");
      check("手写草稿板已初始化", canvasOk);
      await shotClean(path.join(OUT, "11-card-detail.png"));

      console.log("\n交互自测：导出");
      await cdp.eval("window.__study.switchView('export')");
      await sleep(600);
      await cdp.eval("document.querySelector('#btnExport').click()");
      await sleep(2500);
      const modalOpen = await cdp.eval("!document.querySelector('#modal').classList.contains('hidden')");
      check("导出后弹出结果面板", modalOpen);
      const fileRows = await cdp.eval("document.querySelectorAll('#modalBody .row').length");
      check("导出结果列出文件", fileRows >= 20, fileRows);
      await shotClean(path.join(OUT, "12-export.png"));
      await cdp.eval("document.querySelector('#modalClose').click()");

      console.log("\n交互自测：语音设置");
      await cdp.eval("document.querySelector('#btnVoiceSet').click()");
      await sleep(700);
      const voiceModalOpen = await cdp.eval("!document.querySelector('#voiceSetModal').classList.contains('hidden')");
      check("语音设置弹窗可打开", voiceModalOpen);
      const voiceChips = await cdp.eval("document.querySelectorAll('#voiceOptions .chip').length");
      check("语音设置列出多个音色", voiceChips >= 4, voiceChips);
      const ttsPill = await cdp.eval("document.querySelector('#ttsPill').textContent");
      check("顶栏显示语音引擎状态", /神经语音|系统语音/.test(ttsPill || ""), ttsPill);
      const neuralOn = await cdp.eval("window.__study.Voice.neural");
      check("神经语音已启用", neuralOn === true, String(neuralOn));
      await cdp.eval("document.querySelector('#voiceSetClose').click()");
      await sleep(300);

      console.log("\n交互自测：题目质量（题干必须完整）");
      const stemQuality = await cdp.eval("(function(){" +
        "var bad=0,total=0;" +
        "var stems=[];" +
        "document.querySelectorAll('#practiceBody .q-stem').forEach(function(e){stems.push(e.textContent)});" +
        "return JSON.stringify({count:stems.length,sample:stems[0]||''});})()");
      const sq = JSON.parse(stemQuality);
      check("练习题干非空且完整", sq.count >= 1 && (sq.sample || "").length >= 12, stemQuality);

      console.log("\n交互自测：浅色主题与平板横屏");
      await cdp.eval("document.body.classList.add('light'); window.__study.switchView('overview');");
      await sleep(800);
      await shotClean(path.join(OUT, "13-light-overview.png"));
      await cdp.eval("document.body.classList.remove('light')");
      await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
      await sleep(600);
      await shotClean(path.join(OUT, "14-tablet-1280.png"));

      console.log("\n控制台错误汇总（交互阶段）");
      const realErrors = consoleErrors.filter((e) => !/favicon|speechSynthesis|not-allowed/.test(e));
      check("交互全过程无控制台错误", realErrors.length === 0, realErrors.slice(0, 3).join(" | "));

      await cdp.eval("1");
      fs.writeFileSync(path.join(OUT, "console.log.txt"), consoleErrors.join("\n"), "utf8");
    } finally {
      try { proc.kill(); } catch (e) { /* ignore */ }
      await sleep(400);
      try { fs.rmSync(profile, { recursive: true, force: true }); } catch (e) { /* ignore */ }
    }
  } catch (e) {
    console.error("自测异常：" + (e && e.stack || e));
    results.push({ name: "脚本执行", ok: false, detail: String(e) });
  } finally {
    if (server) { try { server.kill(); } catch (e) {} }
  }

  const failed = results.filter((r) => !r.ok);
  console.log("\n" + "=".repeat(56));
  console.log("通过 " + (results.length - failed.length) + " 项，失败 " + failed.length + " 项");
  if (failed.length) {
    failed.forEach((f) => console.log("  FAIL " + f.name + " → " + f.detail));
    process.exit(1);
  }
  console.log("全部通过 ✅  截图目录：" + OUT);
})();
